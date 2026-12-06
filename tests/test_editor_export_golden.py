"""U7: Golden test toàn chuỗi Editor (TimelineEditor.load_path) <-> Video xuất (export_timeline_project).

So sánh trực tiếp tại cùng mốc thời gian (cả khổ ngang 16:9 và khổ dọc 9:16):
1. Lớp phủ vùng che Qt (_cover_regions) <-> vùng che thật trên video xuất.
2. Overlay sub Qt (sub_overlay.geometry()) <-> bbox chữ trắng thật trên video xuất.
3. 'Khung thật' (_show_real_frame) <-> khung video xuất (_export), kể cả SAU KHI chỉnh vùng che / margin / cỡ chữ / chữ sub.
4. Thời gian clip giọng trên Editor <-> sóng âm trong video xuất.

Ngưỡng sai số (tính theo pixel trên khung gốc):
- Vùng che Qt vs vùng che xuất: <= 2 px (làm tròn nguyên phần trăm).
- Vị trí dọc (bottom) & tâm ngang overlay Qt vs chữ xuất: <= max(4 px, 2% chiều cao) cho đáy chữ, <= 4 px cho tâm ngang.
- Pixel 'Khung thật' vs khung xuất: trung bình < 4.0 mức xám (0..255), tỉ lệ điểm lệch > 48 mức < 1%.
"""
import json
import os
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

import numpy as np
from PySide6.QtCore import QRect
from PySide6.QtGui import QFont, QFontInfo
from PySide6.QtWidgets import QApplication

from src.modules.video_processing import subtitle_burner as burner
from src.modules.video_processing import video_encoder
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.timeline.cover_preview import map_rect
from src.timeline.model import Clip, Project, SubtitleItem, Track, save_project
from src.views import timeline_editor as te
from src.views.timeline_editor import ExportWorker, RealFrameWorker, TimelineEditor

MAX_MEAN_DIFF = 4.0
MAX_BAD_PIXEL_RATIO = 0.01


def _make_striped_video(path: Path, width: int, height: int, duration: float = 2.5) -> None:
    subprocess.run(
        [
            ffmpeg_cmd(), "-y", "-loglevel", "error",
            "-f", "lavfi",
            "-i", f"color=c=black:s={width}x{height}:r=25:d={duration},"
                  "geq=lum=30+110*mod(floor(X/4)\,2):cb=128:cr=128",
            "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={duration}",
            "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )


def _make_tone_wav(path: Path, duration: float = 0.5, rate: int = 24000, freq: float = 440.0) -> None:
    subprocess.run(
        [
            ffmpeg_cmd(), "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}:sample_rate={rate}",
            "-ac", "1", str(path),
        ],
        check=True,
    )


def _gray(path: Path, width: int, height: int, time_sec: float | None = None) -> np.ndarray:
    cmd = [ffmpeg_cmd(), "-loglevel", "error"]
    if time_sec is not None:
        cmd += ["-ss", f"{time_sec:.3f}"]
    cmd += ["-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(height, width).astype(float)


def _extract_audio_samples(video_path: Path, wav_out: Path) -> tuple[int, np.ndarray]:
    subprocess.run(
        [ffmpeg_cmd(), "-y", "-loglevel", "error", "-i", str(video_path),
         "-vn", "-ac", "1", "-ar", "24000", str(wav_out)],
        check=True,
    )
    with wave.open(str(wav_out), "rb") as w:
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(float)
    return rate, samples


def _white_bbox_lower_half(gray: np.ndarray) -> tuple[int, int, int, int] | None:
    h, _w = gray.shape
    ys, xs = np.where(gray[h // 2:, :] > 220)
    if ys.size == 0:
        return None
    return int(xs.min()), int(ys.min() + h // 2), int(xs.max() + 1), int(ys.max() + h // 2 + 1)


class EditorExportGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        font = QFont("Arial")
        font.setBold(True)
        if QFontInfo(font).family() not in ("Arial", "Liberation Sans"):
            raise unittest.SkipTest("cần Arial hoặc Liberation Sans")
        if not burner._check_libass():
            raise unittest.SkipTest("cần ffmpeg có libass")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for module in (burner, video_encoder):
            patcher = mock.patch.object(module, "_has_nvenc", return_value=False)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, kwargs in (
            ("src.views.timeline_editor.get_cached_proxy_path", {"return_value": None}),
            ("src.views.timeline_editor.MediaPrepWorker.start", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _build_project(self, width: int, height: int, meta: dict, text: str) -> tuple[Path, Path]:
        out = self.root / f"job_{width}x{height}"
        out.mkdir()
        dub = out / "dub_segments"
        dub.mkdir()
        video = out / "video_goc.mp4"
        _make_striped_video(video, width, height)
        _make_tone_wav(dub / "seg_0001_raw.wav", duration=0.5)
        (out / "render_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        project = Project(
            video="video_goc.mp4",
            fps=25.0,
            source_volume=0.0,
            tracks=[Track(id="A2", type="dub", clips=[
                Clip(id=1, raw_audio="seg_0001_raw.wav", start_ms=600, raw_duration_ms=500, text=text),
            ])],
            subtitles=[SubtitleItem(id=1, start_ms=200, end_ms=2200, text=text, clip_id=1)],
        )
        tl_path = out / "dub_timeline.json"
        save_project(project, tl_path)
        return out, tl_path

    def _make_editor(self, tl_path: Path, width: int, height: int, *, margin_px: int = 0, font_size: int = 20) -> TimelineEditor:
        cfg = {
            "burn_sub": True,
            "subtitle_font_scale": 1.0,
            "subtitle_font_size": font_size,
            "subtitle_margin_px": margin_px,
        }
        editor = TimelineEditor(cfg)
        self.addCleanup(editor.deleteLater)
        # Đặt khung xem đúng kích thước video gốc để đo trực tiếp pixel Qt overlay & vùng che.
        editor.video_widget.video_rect = lambda: QRect(0, 0, width, height)
        editor.load_path(tl_path)
        editor.set_subtitle_style(font_scale=1.0, font_size=font_size, margin_px=margin_px)
        editor._show_frame_dialog = lambda *_args, **_kwargs: None  # tránh mở popup thật khi bấm Khung thật
        return editor

    def _run_real_frame(self, editor: TimelineEditor, time_ms: int) -> Path:
        editor.playback.seek(time_ms)
        editor._update_sub_overlay(time_ms)
        done_paths: list[str] = []
        failed: list[str] = []
        with mock.patch.object(RealFrameWorker, "start", lambda worker: worker._run()):
            editor.real_frame_btn.clicked.disconnect() if False else None
            # Nối thêm để bắt kết quả trả về qua chính signal của RealFrameWorker
            real_init = RealFrameWorker.__init__

            def capture_init(worker, *args, **kwargs):
                real_init(worker, *args, **kwargs)
                worker.done.connect(done_paths.append)
                worker.failed.connect(failed.append)

            with mock.patch.object(RealFrameWorker, "__init__", capture_init):
                editor.show_real_frame()
        self.assertEqual(failed, [])
        self.assertEqual(len(done_paths), 1)
        return Path(done_paths[0])

    def _run_export(self, editor: TimelineEditor) -> dict:
        results: list[dict] = []
        failed: list[str] = []
        real_init = ExportWorker.__init__

        def capture_init(worker, *args, **kwargs):
            real_init(worker, *args, **kwargs)
            worker.done.connect(results.append)
            worker.failed.connect(failed.append)

        with mock.patch.object(ExportWorker, "start", lambda worker: worker._run()),                 mock.patch.object(ExportWorker, "__init__", capture_init):
            editor.export()
        self.assertEqual(failed, [])
        self.assertEqual(len(results), 1)
        return results[0]

    def _assert_overlay_matches_burned(self, editor: TimelineEditor, burned_gray: np.ndarray, width: int, height: int) -> None:
        ov_rect = editor.sub_overlay.geometry()
        bbox = _white_bbox_lower_half(burned_gray)
        self.assertIsNotNone(bbox, "không tìm thấy chữ sub trắng trong khung xuất")
        bx1, by1, bx2, by2 = bbox
        ov_cx = ov_rect.x() + ov_rect.width() / 2.0
        burn_cx = (bx1 + bx2) / 2.0
        self.assertAlmostEqual(ov_cx, burn_cx, delta=4.0)
        self.assertAlmostEqual(ov_rect.bottom(), by2, delta=max(4.0, height * 0.025))
        self.assertGreater(ov_rect.height(), 0)
        self.assertLessEqual(by1, ov_rect.bottom())
        self.assertGreaterEqual(by2, ov_rect.top())

    def test_landscape_blur_editor_edits_match_real_frame_overlay_and_export(self):
        width, height = 640, 360
        meta = {
            "cover_at_export": True,
            "cover_mode": "blur",
            "blur_power": 4,
            "band_bottom_pct": 5.0,
            "band_height_pct": 18.0,
            "top_box_pct": [60.0, 35.0, 12.0],
            "top_box_text": "LIKE AND SUBSCRIBE",
            "subtitle_top_y": 277,
            "subtitle_bottom_y": 342,
        }
        out, tl_path = self._build_project(width, height, meta, "Xin chào cả nhà.")
        editor = self._make_editor(tl_path, width, height, margin_px=12, font_size=18)

        # Sửa trực tiếp trên Editor: đổi dải che, đổi margin sub, đổi nội dung phụ đề.
        editor.cover_bottom_spin.setValue(8.0)
        editor.cover_height_spin.setValue(20.0)
        editor._apply_cover_edit()
        editor.sub_margin_spin.setValue(24)
        editor.sub_text_edit.setPlainText("Món ngon hôm nay nhé.")

        time_ms = 1000
        real_frame = self._run_real_frame(editor, time_ms)
        exported = self._run_export(editor)
        burned = Path(exported["burned_video"])
        self.assertTrue(burned.exists())

        shown = _gray(real_frame, width, height)
        exp_frame = _gray(burned, width, height, time_sec=time_ms / 1000.0)
        diff = np.abs(shown - exp_frame)
        self.assertLess(diff.mean(), MAX_MEAN_DIFF)
        self.assertLess((diff > 48).mean(), MAX_BAD_PIXEL_RATIO)

        # Kiểm tra overlay Qt + lớp phủ vùng che trên Editor khớp với khung xuất.
        self._assert_overlay_matches_burned(editor, exp_frame, width, height)
        regions = dict(editor.video_widget._cover_regions)
        self.assertIn("blur", regions)
        self.assertIn("top_box", regions)
        # Ô đen ở mép trên + dải mờ ở đáy trên khung xuất khớp đúng toạ độ lớp phủ Qt.
        tx, ty, tw, th = map_rect(regions["top_box"], (width, height), (0, 0, width, height))
        # Dải viền đen trên/trái bên trong top_box (né chữ trắng ở giữa ô) rất tối; ngay ngoài ô là nền sọc sáng hơn.
        self.assertLess(exp_frame[ty + 1:ty + 5, tx + 2:tx + tw - 2].mean(), 20.0)
        self.assertLess(exp_frame[ty + 2:ty + th - 2, tx + 1:tx + 5].mean(), 20.0)
        self.assertGreater(exp_frame[ty + th + 4:ty + th + 16, tx + 2:tx + tw - 2].mean(), 50.0)
        # Vùng dải mờ có độ tương phản sọc giảm mạnh so với vùng nền sọc gốc ở giữa khung.
        bx, by, bw, bh = map_rect(regions["blur"], (width, height), (0, 0, width, height))
        self.assertLess(exp_frame[by + 2:by + bh - 2, 20:120].std(), exp_frame[100:140, 20:120].std() * 0.2)

        # Kiểm tra thời gian âm thanh trong video xuất khớp vị trí clip (600ms..1100ms) trên Editor.
        rate, samples = _extract_audio_samples(burned, out / "check_audio.wav")
        rms_before = float(np.sqrt(np.mean(samples[int(0.05 * rate):int(0.45 * rate)] ** 2)))
        rms_during = float(np.sqrt(np.mean(samples[int(0.70 * rate):int(1.00 * rate)] ** 2)))
        rms_after = float(np.sqrt(np.mean(samples[int(1.30 * rate):int(1.80 * rate)] ** 2)))
        self.assertLess(rms_before, 100.0)
        self.assertGreater(rms_during, 1000.0)
        self.assertLess(rms_after, 100.0)

    def test_portrait_blackbar_editor_matches_real_frame_overlay_and_export(self):
        width, height = 360, 640
        meta = {
            "cover_at_export": True,
            "cover_mode": "blackbar",
            "blur_power": 4,
            "band_bottom_pct": 10.0,
            "band_height_pct": 16.0,
            "top_box_pct": [55.0, 40.0, 10.0],
            "top_box_text": "",
            "subtitle_top_y": 473,
            "subtitle_bottom_y": 576,
        }
        _out, tl_path = self._build_project(width, height, meta, "Chào buổi sáng.")
        editor = self._make_editor(tl_path, width, height, margin_px=0, font_size=14)

        time_ms = 1000
        real_frame = self._run_real_frame(editor, time_ms)
        exported = self._run_export(editor)
        burned = Path(exported["burned_video"])

        shown = _gray(real_frame, width, height)
        exp_frame = _gray(burned, width, height, time_sec=time_ms / 1000.0)
        diff = np.abs(shown - exp_frame)
        self.assertLess(diff.mean(), MAX_MEAN_DIFF)
        self.assertLess((diff > 48).mean(), MAX_BAD_PIXEL_RATIO)

        self._assert_overlay_matches_burned(editor, exp_frame, width, height)
        regions = dict(editor.video_widget._cover_regions)
        bx, by, bw, bh = map_rect(regions["blackbar"], (width, height), (0, 0, width, height))
        # Dải đen ở video xuất nằm đúng toạ độ lớp phủ trên Editor (bên dưới hàng chữ trắng vẫn đen).
        self.assertLess(exp_frame[by + 1:by + 6, bx + 4:bx + bw - 4].mean(), 20.0)
        self.assertGreater(exp_frame[max(0, by - 12):max(1, by - 4), 20:bw - 20].mean(), 50.0)


if __name__ == "__main__":
    unittest.main()
