"""step4_cover + ProPainter: dùng bộ chạy GIẢ và ffmpeg thật; không cần GPU."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from src.modules import workflow
from src.utils.inpaint_regions import Box

FF = shutil.which("ffmpeg")
W, H, FPS, FRAMES = 320, 180, 10, 12


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-800:])


def _first_frame(video: Path, out: Path) -> np.ndarray:
    _run([FF, "-y", "-i", str(video), "-frames:v", "1", str(out)])
    return np.asarray(Image.open(out).convert("RGB")).astype(int)


class FillRunner:
    """Giả ProPainter: tô trắng phần mask, ghi nhớ số lần gọi."""

    def __init__(self):
        self.calls = 0

    def __call__(self, frames_dir, mask_path, out_dir, width, height):
        self.calls += 1
        out_dir.mkdir(parents=True, exist_ok=True)
        mask = np.asarray(Image.open(mask_path).convert("L")) > 127
        for f in sorted(Path(frames_dir).glob("*.png")):
            arr = np.asarray(Image.open(f).convert("RGB")).copy()
            arr[mask] = 255
            Image.fromarray(arr).save(out_dir / f.name)


def boom(*_a, **_k):
    raise RuntimeError("ProPainter hỏng giả")


@unittest.skipUnless(FF and shutil.which("ffprobe"), "cần ffmpeg + ffprobe")
class Step4InpaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="test_s4_"))
        cls.raw = cls.tmp / "raw.mp4"
        # nền xám đậm (40) phẳng, có tiếng
        _run([FF, "-y", "-f", "lavfi", "-i", f"color=c=0x282828:s={W}x{H}:r={FPS}:d={FRAMES / FPS}",
              "-f", "lavfi", "-i", f"sine=frequency=440:duration={FRAMES / FPS}",
              "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.raw)])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _out(self, name):
        d = self.tmp / name
        d.mkdir(exist_ok=True)
        return d

    def test_logo_box_is_inpainted_and_rest_untouched(self):
        out = self._out("logo")
        runner = FillRunner()
        res = workflow.step4_cover(
            str(self.raw), str(out), "none", logo_box_pct=(70, 5, 25, 20), inpaint_runner=runner)
        self.assertGreaterEqual(runner.calls, 1)
        frame = _first_frame(Path(res["final_video"]), self.tmp / "logo.png")
        self.assertGreater(frame[20, 270].mean(), 200)   # trong ô logo -> đã tô trắng
        self.assertLess(frame[120, 40].mean(), 60)       # ngoài ô -> nguyên nền xám
        self.assertFalse((out / "_inpaint_tmp.mp4").exists())  # file trung gian đã dọn

    def test_original_video_is_kept_without_logo_removal(self):
        out = self._out("orig")
        workflow.step4_cover(str(self.raw), str(out), "none", logo_box_pct=(70, 5, 25, 20),
                             inpaint_runner=FillRunner())
        gocs = list(out.glob("video_goc.*"))
        self.assertEqual(len(gocs), 1)
        frame = _first_frame(gocs[0], self.tmp / "orig.png")
        self.assertLess(frame[20, 270].mean(), 60)  # video_goc vẫn còn logo (nguyên bản)

    def test_propainter_mode_inpaints_band_and_fills_cover_meta(self):
        out = self._out("band")
        runner = FillRunner()
        res = workflow.step4_cover(str(self.raw), str(out), "propainter",
                                   band_bottom_pct=5, band_height_pct=20, inpaint_runner=runner)
        frame = _first_frame(Path(res["final_video"]), self.tmp / "band.png")
        self.assertGreater(frame[150, 100].mean(), 200)  # trong dải
        self.assertLess(frame[40, 100].mean(), 60)       # trên dải
        meta = res["cover_meta"]
        self.assertTrue(meta["applied"])
        self.assertEqual(meta["mode"], "propainter")
        self.assertEqual((meta["subtitle_top_y"], meta["subtitle_bottom_y"]), (135, 170))
        self.assertEqual((meta["cover_top_y"], meta["cover_bottom_y"]), (135, 170))

    def test_logo_failure_keeps_going_without_removal(self):
        out = self._out("logofail")
        logs = []
        res = workflow.step4_cover(str(self.raw), str(out), "none", logo_box_pct=(70, 5, 25, 20),
                                   inpaint_runner=boom, log_cb=logs.append)
        frame = _first_frame(Path(res["final_video"]), self.tmp / "logofail.png")
        self.assertLess(frame[20, 270].mean(), 60)
        self.assertTrue(any("ProPainter" in m and "⚠" in m for m in logs), logs)

    def test_band_failure_falls_back_to_blur_so_sub_is_still_covered(self):
        out = self._out("bandfail")
        res = workflow.step4_cover(str(self.raw), str(out), "propainter",
                                   band_bottom_pct=5, band_height_pct=20, inpaint_runner=boom)
        self.assertEqual(res["cover_meta"]["mode"], "blur")
        self.assertTrue(res["cover_meta"]["applied"])

    def test_not_installed_is_a_warning_not_a_crash(self):
        out = self._out("noinstall")
        logs = []
        res = workflow.step4_cover(str(self.raw), str(out), "none", logo_box_pct=(70, 5, 25, 20),
                                   propainter_dir=str(self.tmp / "khong_co"), log_cb=logs.append)
        self.assertTrue(Path(res["final_video"]).exists())
        self.assertTrue(any("install_propainter" in m for m in logs), logs)

    def test_without_options_runner_is_never_called(self):
        out = self._out("plain")
        runner = FillRunner()
        workflow.step4_cover(str(self.raw), str(out), "none", inpaint_runner=runner)
        self.assertEqual(runner.calls, 0)


if __name__ == "__main__":
    unittest.main()
