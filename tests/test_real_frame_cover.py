"""U5c-2: 'Khung thật' che sub gốc + ô đen giống video xuất. Dùng FFmpeg thật, không cần Qt."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.modules.video_processing import subtitle_burner as burner
from src.modules.video_processing import video_encoder
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.timeline.export import export_timeline_project, render_export_preview_frame
from src.timeline.model import Clip, Project, SubtitleItem, Track

W, H = 640, 360
TEXT = "Hôm nay mình sẽ nấu món canh chua cá thật ngon."
STYLE = dict(font_scale=1.0, font_size_override=20, margin_offset=24)
BASE = {
    "cover_at_export": True, "cover_mode": "blur", "blur_power": 4,
    "band_bottom_pct": 5.0, "band_height_pct": 20.0,
    "top_box_pct": [60.0, 35.0, 12.0], "top_box_text": "LIKE AND SUBSCRIBE",
}
# Video xuất được mã hoá hai lần (che, rồi ghi sub) còn khung xem thì không: cho phép nhiễu nén.
MAX_MEAN_DIFF = 4.0          # mức xám trung bình, thang 0..255
MAX_BAD_PIXEL_RATIO = 0.01   # tỉ lệ điểm ảnh lệch hơn 48 mức


def gray(path: Path, time_sec: float = 0.0) -> np.ndarray:
    raw = subprocess.run(
        [ffmpeg_cmd(), "-loglevel", "error", "-ss", f"{time_sec:.3f}", "-i", str(path), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W).astype(float)


class RealFrameCoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not burner._check_libass():
            raise unittest.SkipTest("cần ffmpeg có libass")
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.root = Path(cls._tmp.name)
        cls.video = cls.root / "video_goc.mp4"
        subprocess.run(
            [ffmpeg_cmd(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             f"color=c=black:s={W}x{H}:r=25:d=3,geq=lum=40+120*mod(floor(X/4)\\,2):cb=128:cr=128",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
             "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.video)],
            check=True)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        for module in (burner, video_encoder):
            patcher = mock.patch.object(module, "_has_nvenc", return_value=False)
            patcher.start()
            self.addCleanup(patcher.stop)

    def preview(self, meta, text=TEXT, burn=True, video=None):
        return gray(render_export_preview_frame(
            video or self.video, 1.0, text, self.out / "cache", burn, meta, **STYLE))

    def export(self, meta, burn=True) -> Path:
        dub = self.out / "dub_segments"
        dub.mkdir(exist_ok=True)
        subprocess.run([ffmpeg_cmd(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=220:duration=0.5", str(dub / "seg_0001_raw.wav")], check=True)
        project = Project(
            video=str(self.video), fps=25.0,
            tracks=[Track(id="A2", type="dub", clips=[Clip(
                id=1, raw_audio="seg_0001_raw.wav", start_ms=200, raw_duration_ms=500, text=TEXT)])],
            subtitles=[SubtitleItem(id=1, start_ms=0, end_ms=3000, text=TEXT, clip_id=1)],
        )
        result = export_timeline_project(
            self.video, self.out, project, burn_sub=burn, cover_meta=meta,
            subtitle_font_scale=STYLE["font_scale"], subtitle_font_size=STYLE["font_size_override"],
            subtitle_margin_px=STYLE["margin_offset"])
        return result["burned_video" if burn else "dub_video"]

    def assert_matches(self, shown, exported):
        diff = np.abs(shown - exported)
        self.assertLess(diff.mean(), MAX_MEAN_DIFF)
        self.assertLess((diff > 48).mean(), MAX_BAD_PIXEL_RATIO)

    def test_blur_box_text_and_subtitle_match_exported_file(self):
        shown = self.preview(BASE)
        self.assert_matches(shown, gray(self.export(BASE), 1.0))

    def test_blackbar_without_subtitle_matches_exported_file(self):
        meta = {**BASE, "cover_mode": "blackbar", "top_box_text": ""}
        shown = self.preview(meta, burn=False)
        self.assert_matches(shown, gray(self.export(meta, burn=False), 1.0))

    def test_comparison_is_strict_enough_to_see_a_missing_cover(self):
        covered, plain = self.preview(BASE), self.preview({})
        self.assertGreater(np.abs(covered - plain).mean(), MAX_MEAN_DIFF * 2)

    def test_band_and_box_are_covered_and_the_rest_is_untouched(self):
        meta = {**BASE, "cover_mode": "blackbar", "top_box_text": ""}
        shown, source = self.preview(meta, burn=False), gray(self.video, 1.0)
        # dải: cao 72px, cách đáy 18px -> y 270..341; ô đen: x 384..607, y 0..42
        self.assertLess(shown[272:340].mean(), 20)
        self.assertLess(shown[2:40, 388:604].mean(), 20)
        self.assertLess(np.abs(shown[60:260] - source[60:260]).mean(), 3)

    def test_top_box_only(self):
        meta = {**BASE, "cover_mode": "none", "top_box_text": ""}
        shown, source = self.preview(meta, burn=False), gray(self.video, 1.0)
        self.assertLess(shown[2:40, 388:604].mean(), 20)
        self.assertLess(np.abs(shown[272:340] - source[272:340]).mean(), 3)

    def test_without_the_flag_nothing_is_covered(self):
        meta = {**BASE, "cover_at_export": False}
        shown, source = self.preview(meta, burn=False), gray(self.video, 1.0)
        self.assertLess(np.abs(shown - source).mean(), 3)

    def test_flag_with_nothing_to_cover(self):
        meta = {"cover_at_export": True, "cover_mode": "none"}
        shown, source = self.preview(meta, burn=False), gray(self.video, 1.0)
        self.assertLess(np.abs(shown - source).mean(), 3)

    def test_time_past_end_still_raises_with_cover(self):
        self.preview(BASE)
        with self.assertRaises(RuntimeError):
            render_export_preview_frame(self.video, 60.0, TEXT, self.out / "cache", True, BASE, **STYLE)


if __name__ == "__main__":
    unittest.main()
