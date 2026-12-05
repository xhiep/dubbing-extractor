"""U5e-2b: ô chỉnh vùng che trong tab Biên tập. Cần PySide6."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import TimelineEditor

META = {
    "cover_at_export": True, "cover_mode": "blur", "blur_power": 4,
    "band_bottom_pct": 5.0, "band_height_pct": 20.0, "top_box_pct": None, "top_box_text": "",
    "subtitle_top_y": 270, "subtitle_bottom_y": 341,
}


class CoverEditUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)

    def open_with(self, meta):
        """Giả lập trạng thái sau ``load_path``: đã có timeline, cỡ video và render_meta."""
        editor = self.editor
        editor.project, editor.output_dir, editor.video = object(), self.out, self.out / "video_goc.mp4"
        editor._probed_video_dims, editor._render_meta = (640, 360), dict(meta)
        editor._sync_cover_form()

    def test_form_is_filled_and_enabled_for_cover_at_export(self):
        self.open_with({**META, "cover_mode": "blackbar", "top_box_pct": [10.0, 50.0, 7.0], "top_box_text": "HI"})
        e = self.editor
        self.assertTrue(e.cover_group.isEnabled())
        self.assertEqual(e.cover_mode_combo.currentData(), "blackbar")
        self.assertEqual((e.cover_bottom_spin.value(), e.cover_height_spin.value()), (5.0, 20.0))
        self.assertTrue(e.cover_box_chk.isChecked())
        self.assertEqual((e.cover_box_left_spin.value(), e.cover_box_width_spin.value(), e.cover_box_height_spin.value()), (10.0, 50.0, 7.0))
        self.assertEqual(e.cover_box_text_edit.text(), "HI")

    def test_form_is_disabled_when_video_is_already_covered(self):
        self.open_with({**META, "cover_at_export": False})
        self.assertFalse(self.editor.cover_group.isEnabled())
        self.assertIn("đã che sub sẵn", self.editor.cover_note.text())

    def test_apply_saves_meta_and_updates_overlay(self):
        self.open_with(META)
        e = self.editor
        e.cover_mode_combo.setCurrentIndex(e.cover_mode_combo.findData("blackbar"))
        e.cover_bottom_spin.setValue(50.0)
        e.cover_height_spin.setValue(10.0)
        e.cover_box_chk.setChecked(True)
        e.cover_box_left_spin.setValue(20.0)
        e.cover_box_width_spin.setValue(60.0)
        e.cover_box_height_spin.setValue(9.0)
        e.cover_box_text_edit.setText("LIKE")
        e.project = object()
        with patch.object(e, "_layout_sub_overlay", wraps=e._layout_sub_overlay) as relayout:
            e.cover_apply_btn.click()
        saved = json.loads((self.out / "render_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, e._render_meta)
        self.assertEqual((saved["subtitle_top_y"], saved["subtitle_bottom_y"]), (144, 179))
        self.assertEqual((saved["cover_mode"], saved["top_box_pct"], saved["top_box_text"]), ("blackbar", [20.0, 60.0, 9.0], "LIKE"))
        self.assertEqual([kind for kind, _rect in e.video_widget._cover_regions], ["blackbar", "top_box"])
        relayout.assert_called_once()

    def test_apply_on_already_covered_video_changes_nothing(self):
        self.open_with({**META, "cover_at_export": False})
        e = self.editor
        e.project = object()
        before = dict(e._render_meta)
        self.assertFalse(e.cover_apply_btn.isEnabled())  # nút tắt theo nhóm; vẫn gọi thẳng hàm để chắc hàm tự chặn
        e._apply_cover_edit()
        self.assertFalse((self.out / "render_meta.json").exists())
        self.assertEqual(e._render_meta, before)


if __name__ == "__main__":
    unittest.main()
