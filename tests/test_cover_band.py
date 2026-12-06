"""[J1] Dải che chỉnh tay (ngang full), che suốt cả video. Dùng ffmpeg thật."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.modules import workflow
from src.modules.video_processing import video_encoder
from src.utils.cover_band import band_from_percent

W, H = 640, 360


def make_striped_video(path: Path, seconds: float = 16.0) -> None:
    """Sọc dọc cố định: vùng bị làm mờ mất sọc, vùng giữ nguyên còn sọc."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"color=c=black:s={W}x{H}:r=25:d={seconds},geq=lum=255*mod(floor(X/4)\\,2):cb=128:cr=128",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )


def read_frame(path: Path, time_sec: float) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{time_sec:.3f}", "-i", str(path), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W).astype(float)


def sharpness(frame: np.ndarray, top: int, bottom: int) -> float:
    return float(np.abs(np.diff(frame[top:bottom], axis=1)).mean())


class BandFromPercentTests(unittest.TestCase):
    def test_bottom_and_height_are_percent_of_video_height(self):
        self.assertEqual(band_from_percent(1000, 10, 20), (700, 899))

    def test_band_stays_inside_frame_and_never_collapses(self):
        top, bottom = band_from_percent(360, 99, 50)
        self.assertGreaterEqual(top, 0)
        self.assertLessEqual(bottom, 359)
        self.assertGreaterEqual(bottom - top + 1, 8)
        top, bottom = band_from_percent(360, -5, 0)
        self.assertEqual(bottom, 359)
        self.assertGreaterEqual(bottom - top + 1, 8)


@unittest.skipUnless(shutil.which("ffmpeg"), "cần ffmpeg")
class Step4ManualBandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / "raw.mp4"
        make_striped_video(self.src)

    def _cover(self, speed: float, mode: str = "blur"):
        with patch.object(video_encoder, "_has_nvenc", return_value=False):
            return workflow.step4_cover(str(self.src), str(self.dir), mode, video_speed=speed,
                                        band_bottom_pct=10, band_height_pct=20)

    def _assert_covered_for_whole_video(self, speed: float):
        out = Path(self._cover(speed)["final_video"])
        top, bottom = band_from_percent(H, 10, 20)
        for source_sec in (0.2, 5.0, 11.0, 15.5):
            frame = read_frame(out, source_sec / speed)
            with self.subTest(speed=speed, source_sec=source_sec):
                self.assertLess(sharpness(frame, top + 3, bottom - 3), 20.0)
                # sát trên và sát dưới dải giữ nguyên: che vừa khít
                self.assertGreater(sharpness(frame, 20, top - 3), 40.0)
                self.assertGreater(sharpness(frame, bottom + 4, H), 40.0)

    def test_band_is_blurred_for_the_whole_video(self):
        self._assert_covered_for_whole_video(1.0)

    def test_band_is_blurred_for_the_whole_video_when_sped_up(self):
        self._assert_covered_for_whole_video(1.25)

    def test_blackbar_covers_the_same_band(self):
        out = Path(self._cover(1.0, "blackbar")["final_video"])
        top, bottom = band_from_percent(H, 10, 20)
        frame = read_frame(out, 3.0)
        self.assertLess(float(frame[top + 3:bottom - 3].mean()), 20.0)
        self.assertGreater(sharpness(frame, 20, top - 3), 40.0)

    def test_band_does_not_depend_on_detection_and_is_recorded(self):
        meta = self._cover(1.0)["cover_meta"]
        self.assertTrue(meta["applied"])
        self.assertEqual((meta["cover_top_y"], meta["cover_bottom_y"]), band_from_percent(H, 10, 20))

    def test_original_video_is_kept_beside_the_covered_one(self):
        self._cover(1.0)
        self.assertEqual((self.dir / "video_goc.mp4").read_bytes(), self.src.read_bytes())

    def test_band_spans_full_width(self):
        out = Path(self._cover(1.0)["final_video"])
        top, bottom = band_from_percent(H, 10, 20)
        frame = read_frame(out, 10.0)
        for left, right in ((0, 60), (W - 60, W)):
            self.assertLess(float(np.abs(np.diff(frame[top + 3:bottom - 3, left:right], axis=1)).mean()), 25.0)


if __name__ == "__main__":
    unittest.main()
