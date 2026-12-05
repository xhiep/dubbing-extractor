"""Giao diện + cấu hình cho xoá logo bằng ProPainter."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

import src.config as app_config
from src.qt_app import StudioWindow, build_options

BASE = {
    "source": "x.mp4", "cover_mode": "blur", "video_speed": 1.0, "subtitle_offset_sec": 0.0,
    "subtitle_timing_scale": 1.0, "srt_max_chars_per_line": 45, "subtitle_font_scale": 1.0,
    "subtitle_font_size": 0, "subtitle_margin_px": 0, "cover_band_bottom_pct": 5.0,
    "cover_band_height_pct": 14.0, "blur_power": 4, "burn_sub": False, "enable_dub": False,
    "voice": "",
}


class BuildOptionsTests(unittest.TestCase):
    def test_logo_off_by_default_and_missing_keys_tolerated(self):
        opts = build_options(dict(BASE))
        self.assertIsNone(opts["logo_box_pct"])

    def test_logo_enabled_passes_box_and_dir(self):
        opts = build_options({**BASE, "logo_remove_enabled": True, "logo_box_x_pct": 70.0,
                              "logo_box_y_pct": 3.0, "logo_box_w_pct": 25.0, "logo_box_h_pct": 9.0,
                              "propainter_dir": "tools/PP"})
        self.assertEqual(opts["logo_box_pct"], (70.0, 3.0, 25.0, 9.0))
        self.assertEqual(opts["propainter_dir"], "tools/PP")

    def test_logo_disabled_ignores_box_numbers(self):
        opts = build_options({**BASE, "logo_remove_enabled": False, "logo_box_x_pct": 70.0,
                              "logo_box_y_pct": 3.0, "logo_box_w_pct": 25.0, "logo_box_h_pct": 9.0})
        self.assertIsNone(opts["logo_box_pct"])


class LogoUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patches = [
            patch.object(app_config, "CONFIG_FILE", Path(self._tmp.name) / "config.json"),
            patch("src.qt_app.list_voicestudio_voices", return_value=["v"]),
        ]
        for p in self._patches:
            p.start()
        self.windows = []

    def tearDown(self):
        for win in self.windows:
            win.close()
            win.deleteLater()
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()

    def _window(self):
        win = StudioWindow()
        win.timer.stop()
        self.windows.append(win)
        return win

    def test_defaults_off_with_top_right_box(self):
        win = self._window()
        self.assertFalse(win.logo_check.isChecked())
        self.assertEqual((win.logo_x.value(), win.logo_y.value(), win.logo_w.value(), win.logo_h.value()),
                         (78.0, 2.0, 20.0, 8.0))
        for spin in (win.logo_x, win.logo_y, win.logo_w, win.logo_h):
            self.assertFalse(spin.isEnabled())

    def test_ticking_enables_the_four_boxes(self):
        win = self._window()
        win.logo_check.setChecked(True)
        for spin in (win.logo_x, win.logo_y, win.logo_w, win.logo_h):
            self.assertTrue(spin.isEnabled())

    def test_propainter_cover_mode_is_offered(self):
        win = self._window()
        self.assertGreaterEqual(win.cover.findData("propainter"), 0)

    def test_settings_survive_reopening(self):
        win = self._window()
        win.logo_check.setChecked(True)
        win.logo_x.setValue(60.5)
        win.logo_y.setValue(4.0)
        win.logo_w.setValue(30.0)
        win.logo_h.setValue(12.5)
        win.cover.setCurrentIndex(win.cover.findData("propainter"))
        self.assertTrue(win._settings_timer.isActive())
        win.close()
        again = self._window()
        self.assertTrue(again.logo_check.isChecked())
        self.assertEqual((again.logo_x.value(), again.logo_y.value(), again.logo_w.value(), again.logo_h.value()),
                         (60.5, 4.0, 30.0, 12.5))
        self.assertEqual(again.cover.currentData(), "propainter")

    def test_ticking_alone_schedules_a_save_and_survives_reopening(self):
        win = self._window()
        win.logo_check.setChecked(True)  # chỉ tick, không đụng ô số nào
        self.assertTrue(win._settings_timer.isActive())
        win.close()
        self.assertTrue(self._window().logo_check.isChecked())

    def test_preview_gets_logo_box_only_when_ticked(self):
        win = self._window()
        self.assertIsNone(win._logo_pct())
        win.logo_check.setChecked(True)
        self.assertEqual(win._logo_pct(), (78.0, 2.0, 20.0, 8.0))


if __name__ == "__main__":
    unittest.main()
