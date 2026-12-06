"""U9: đổi thông số vùng che / ô đen (cả hai nhóm ô) thì khung video bên cạnh đổi và được lưu."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src import qt_app
from src.qt_app import StudioWindow
from tests.test_timeline_cover_edit_ui import META


class CoverLivePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        saver = patch.object(qt_app, "save_app_config")
        saver.start()
        self.addCleanup(saver.stop)
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            self.win = StudioWindow()
        self.win.timer.stop()
        self.addCleanup(self.win.deleteLater)
        self.editor = self.win.timeline_editor

    def open_with(self, meta):
        e = self.editor
        e.project, e.output_dir, e.video = object(), self.out, self.out / "video_goc.mp4"
        e._probed_video_dims, e._render_meta = (640, 360), dict(meta)
        e._sync_cover_form()

    def fire(self):
        """Hết thời gian trễ của bộ đếm."""
        self.assertTrue(self.editor._cover_timer.isActive())
        self.editor._cover_timer.timeout.emit()

    def saved(self):
        return json.loads((self.out / "render_meta.json").read_text(encoding="utf-8"))

    def regions(self):
        return dict(self.editor.video_widget._cover_regions)

    def test_loading_a_project_writes_nothing(self):
        self.open_with(META)
        self.assertFalse(self.editor._cover_timer.isActive())
        self.assertFalse((self.out / "render_meta.json").exists())

    def test_editor_fields_apply_without_pressing_the_button(self):
        self.open_with(META)
        self.editor.cover_height_spin.setValue(10.0)
        self.fire()
        self.assertEqual(self.saved()["band_height_pct"], 10.0)
        self.assertIn("blur", self.regions())

    def test_top_box_controls_below_move_the_preview(self):
        self.open_with(META)
        self.win.top_box_check.setChecked(True)
        self.win.top_box_height.setValue(20.0)
        self.win.top_box_text.setText("XIN CHAO")
        self.fire()
        self.assertEqual(self.saved()["top_box_pct"][2], 20.0)
        self.assertEqual(self.regions()["top_box"][3], 72)  # 20% của 360
        self.assertEqual(self.editor.video_widget._cover_text, "XIN CHAO")
        self.win.top_box_check.setChecked(False)
        self.fire()
        self.assertNotIn("top_box", self.regions())

    def test_band_and_blur_controls_below_are_applied(self):
        self.open_with(META)
        self.win.preview_band_height.setValue(12.0)
        self.win.preview_band_bottom.setValue(30.0)
        self.win.preview_power.setValue(9)
        self.fire()
        saved = self.saved()
        self.assertEqual((saved["band_height_pct"], saved["band_bottom_pct"], saved["blur_power"]), (12.0, 30.0, 9))

    def test_already_covered_video_is_left_alone_and_says_why(self):
        self.open_with({**META, "cover_at_export": False})
        self.win.preview_band_height.setValue(12.0)
        self.assertFalse(self.editor._cover_timer.isActive())
        self.assertIn("đã che sub sẵn", self.editor.status.text())


if __name__ == "__main__":
    unittest.main()
