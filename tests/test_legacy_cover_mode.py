"""Config cũ còn cover_mode="propainter" (tính năng đã gỡ) phải tự về làm mờ, không lộ sub gốc."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

import src.config as app_config
from src.modules import workflow
from src.modules.video_processing import video_encoder
from src.qt_app import StudioWindow
from src.utils.cover_band import band_from_percent
from tests.test_cover_band import H, make_striped_video, read_frame, sharpness

REMOVED_MODE = "propainter"


@unittest.skipUnless(shutil.which("ffmpeg"), "cần ffmpeg")
class LegacyCoverModeRenderTests(unittest.TestCase):
    def test_step4_blurs_when_given_the_removed_mode(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            src = Path(tmp) / "raw.mp4"
            make_striped_video(src, seconds=3.0)
            with patch.object(video_encoder, "_has_nvenc", return_value=False):
                result = workflow.step4_cover(str(src), tmp, REMOVED_MODE,
                                              band_bottom_pct=10, band_height_pct=20)
            frame = read_frame(Path(result["final_video"]), 1.0)
            top, bottom = band_from_percent(H, 10, 20)
            self.assertLess(sharpness(frame, top + 3, bottom - 3), 20.0)
            self.assertGreater(sharpness(frame, 20, top - 3), 40.0)


class LegacyCoverModeUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_saved_removed_mode_selects_blur(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(app_config, "CONFIG_FILE", Path(tmp) / "config.json"), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            app_config.save_app_config({"cover_mode": REMOVED_MODE})
            win = StudioWindow()
            win.timer.stop()
            try:
                self.assertEqual(win.cover.currentData(), "blur")
                self.assertEqual(win.cover.findData(REMOVED_MODE), -1)
            finally:
                win.close()
                win.deleteLater()


if __name__ == "__main__":
    unittest.main()
