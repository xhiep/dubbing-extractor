"""K-e: tab Chỉnh lồng tiếng phải xuất theo đúng ô 'Ghi phụ đề Việt vào video xuất' đang hiển thị."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.qt_app import StudioWindow


def _win(config):
    with patch("src.qt_app.load_app_config", return_value=dict(config)), \
            patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
        win = StudioWindow()
    win.timer.stop()
    return win


def _exported_burn_flag(win) -> bool:
    """Chạy TimelineEditor.export thật, chỉ thay ExportWorker để bắt tham số."""
    editor = win.timeline_editor
    with tempfile.TemporaryDirectory() as tmp:
        video = Path(tmp) / "raw.mp4"
        video.write_bytes(b"x")
        project = type("P", (), {"subtitles": []})()
        editor.project, editor.output_dir, editor.video = project, Path(tmp), video
        with patch.object(editor, "save"), patch("src.views.timeline_editor.ExportWorker") as worker:
            editor.export()
        editor.project = None
    return worker.call_args.kwargs["burn_sub"]


class BurnFlagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_ticking_after_startup_is_used_by_timeline_export(self):
        win = _win({"burn_sub": False})
        win.burn.setChecked(True)
        self.assertTrue(_exported_burn_flag(win))
        win.deleteLater()

    def test_unticking_after_startup_is_used_by_timeline_export(self):
        win = _win({"burn_sub": True})
        win.burn.setChecked(False)
        self.assertFalse(_exported_burn_flag(win))
        win.deleteLater()

    def test_timeline_checkbox_starts_from_config(self):
        for value in (False, True):
            win = _win({"burn_sub": value})
            self.assertEqual(win.timeline_editor.burn_sub_check.isChecked(), value)
            win.deleteLater()

    def test_ticking_in_timeline_tab_updates_studio_tab_and_export(self):
        win = _win({"burn_sub": False})
        win.timeline_editor.burn_sub_check.setChecked(True)
        self.assertTrue(win.burn.isChecked())
        self.assertTrue(win.config["burn_sub"])
        self.assertTrue(_exported_burn_flag(win))
        win.timeline_editor.burn_sub_check.setChecked(False)
        self.assertFalse(win.burn.isChecked())
        self.assertFalse(_exported_burn_flag(win))
        win.deleteLater()

    def test_ticking_in_studio_tab_updates_timeline_checkbox(self):
        win = _win({"burn_sub": False})
        win.burn.setChecked(True)
        self.assertTrue(win.timeline_editor.burn_sub_check.isChecked())
        win.burn.setChecked(False)
        self.assertFalse(win.timeline_editor.burn_sub_check.isChecked())
        win.deleteLater()


if __name__ == "__main__":
    unittest.main()
