"""Thiết lập đổi trên giao diện phải được lưu ngay, không đợi bấm 'Xử lý video'."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

import src.config as app_config
from src.qt_app import StudioWindow


class SettingsPersistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patches = [
            patch.object(app_config, "CONFIG_FILE", Path(self._tmp.name) / "config.json"),
            patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a", "voice-b"]),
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

    def test_opening_the_app_does_not_schedule_a_save(self):
        self.assertFalse(self._window()._settings_timer.isActive())

    def test_preview_settings_survive_reopening(self):
        win = self._window()
        win.preview_font_scale.setValue(1.3)
        win.preview_font_size.setValue(23)
        win.preview_margin.setValue(-104)
        win.preview_chars.setValue(44)
        win.preview_band_bottom.setValue(20)
        win.preview_band_height.setValue(8)
        win.preview_power.setValue(6)
        win.preview_sub_offset.setValue(0.3)
        win.preview_timing_scale.setValue(1.05)
        self.assertTrue(win._settings_timer.isActive())
        win.close()
        again = self._window()
        self.assertAlmostEqual(again.preview_font_scale.value(), 1.3)
        self.assertEqual(again.preview_font_size.value(), 23)
        self.assertEqual(again.preview_margin.value(), -104)
        self.assertEqual(again.preview_chars.value(), 44)
        self.assertEqual(again.preview_band_bottom.value(), 20)
        self.assertEqual(again.preview_band_height.value(), 8)
        self.assertEqual(again.preview_power.value(), 6)
        self.assertAlmostEqual(again.preview_sub_offset.value(), 0.3)
        self.assertAlmostEqual(again.preview_timing_scale.value(), 1.05)

    def test_processing_and_timeline_toggles_survive_reopening(self):
        win = self._window()
        win.cover.setCurrentIndex(win.cover.findData("blackbar"))
        win.model.setCurrentText("small")
        win.speed.setValue(1.25)
        win.burn.setChecked(True)
        win.isolate_vocals.setChecked(False)
        win.dub.setChecked(True)
        win.review_before_dub.setChecked(False)
        win.ai_model.setText("m1")
        win.voice.setCurrentText("voice-b")
        win.voice.textActivated.emit("voice-b")
        win.timeline_editor.snap_chk.setChecked(False)
        win.timeline_editor.ripple_chk.setChecked(True)
        win.timeline_editor.show_sub_chk.setChecked(False)
        win._settings_timer.timeout.emit()
        again = self._window()
        self.assertEqual(again.cover.currentData(), "blackbar")
        self.assertEqual(again.model.currentText(), "small")
        self.assertAlmostEqual(again.speed.value(), 1.25)
        self.assertTrue(again.burn.isChecked())
        self.assertFalse(again.isolate_vocals.isChecked())
        self.assertTrue(again.dub.isChecked())
        self.assertFalse(again.review_before_dub.isChecked())
        self.assertEqual(again.ai_model.text(), "m1")
        self.assertEqual(again.voice.currentText(), "voice-b")
        self.assertFalse(again.timeline_editor.snap_chk.isChecked())
        self.assertTrue(again.timeline_editor.ripple_chk.isChecked())
        self.assertFalse(again.timeline_editor.show_sub_chk.isChecked())
        self.assertFalse(again.timeline_editor.canvas.snap_enabled)

    def test_offline_voice_list_does_not_erase_saved_voice(self):
        app_config.save_app_config({"dub_preset_voice": "voice-b"})
        with patch("src.qt_app.list_voicestudio_voices", side_effect=OSError):
            win = self._window()
            win.voice.setCurrentText("")
            win.preview_power.setValue(7)
            win.close()
        self.assertEqual(app_config.load_app_config()["dub_preset_voice"], "voice-b")


if __name__ == "__main__":
    unittest.main()
