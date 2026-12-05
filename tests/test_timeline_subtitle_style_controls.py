"""Ô chỉnh sub Việt (lên/xuống + cỡ chữ) trong tab Chỉnh lồng tiếng, đồng bộ hai chiều với tab Xem trước (K3).

Chủ repo chốt phạm vi: CHỈ lên/xuống và cỡ chữ (căn giữa ngang giữ nguyên). Hai giá trị dùng chung khóa
config ``subtitle_margin_px`` / ``subtitle_font_size`` với tab Xem trước; ``ExportWorker`` và ``_export``
đã đọc ``TimelineEditor._sub_margin_px/_sub_font_size`` nên xuất video dùng đúng giá trị đang chỉnh.
"""
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from src.qt_app import STYLESHEET, StudioWindow
from src.views.timeline_editor import TimelineEditor

META = {"video_width": 1920, "video_height": 1080, "subtitle_top_y": 930, "subtitle_bottom_y": 1000}


def _editor(config=None) -> TimelineEditor:
    editor = TimelineEditor(config or {})
    editor.video_widget.video_rect = lambda: QRect(0, 0, 640, 360)
    editor._render_meta = dict(META)
    editor.sub_overlay.setText("Chào mọi người nhé.")
    return editor


class EditorStyleControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_controls_start_from_config(self):
        editor = _editor({"subtitle_margin_px": 12, "subtitle_font_size": 30})
        self.assertEqual(editor.sub_margin_spin.value(), 12)
        self.assertEqual(editor.sub_fontsize_spin.value(), 30)

    def test_ranges_match_preview_tab(self):
        editor = _editor()
        self.assertEqual((editor.sub_margin_spin.minimum(), editor.sub_margin_spin.maximum()), (-240, 240))
        self.assertEqual((editor.sub_fontsize_spin.minimum(), editor.sub_fontsize_spin.maximum()), (0, 96))

    def test_margin_change_moves_overlay_up_and_emits(self):
        editor = _editor()
        editor._layout_sub_overlay()
        y_before = editor.sub_overlay.y()
        got = []
        editor.subtitleStyleEdited.connect(lambda f, m: got.append((f, m)))
        editor.sub_margin_spin.setValue(40)
        self.assertEqual(editor._sub_margin_px, 40)
        self.assertLess(editor.sub_overlay.y(), y_before)  # số dương = nâng lên
        self.assertEqual(got, [(0, 40)])

    def test_negative_margin_moves_overlay_down(self):
        editor = _editor()
        editor._layout_sub_overlay()
        y_before = editor.sub_overlay.y()
        editor.sub_margin_spin.setValue(-20)
        self.assertGreater(editor.sub_overlay.y(), y_before)

    def test_font_size_change_resizes_overlay_font_and_emits(self):
        editor = _editor()
        got = []
        editor.subtitleStyleEdited.connect(lambda f, m: got.append((f, m)))
        editor.sub_fontsize_spin.setValue(48)
        self.assertEqual(editor._sub_font_size, 48)
        self.assertEqual(got, [(48, 0)])
        auto_px = None
        editor.sub_fontsize_spin.setValue(0)
        auto_px = editor.sub_overlay._custom_font.pixelSize()
        editor.sub_fontsize_spin.setValue(48)
        self.assertNotEqual(editor.sub_overlay._custom_font.pixelSize(), auto_px)

    def test_set_subtitle_style_updates_controls_without_emitting(self):
        editor = _editor()
        got = []
        editor.subtitleStyleEdited.connect(lambda f, m: got.append((f, m)))
        editor.set_subtitle_style(font_size=28, margin_px=20)
        self.assertEqual((editor.sub_fontsize_spin.value(), editor.sub_margin_spin.value()), (28, 20))
        self.assertEqual(got, [])  # chặn vòng lặp tín hiệu với tab Xem trước

    def test_reset_button_restores_defaults_and_emits_once(self):
        editor = _editor({"subtitle_margin_px": 24, "subtitle_font_size": 40})
        got = []
        editor.subtitleStyleEdited.connect(lambda f, m: got.append((f, m)))
        editor.sub_style_reset_btn.click()
        self.assertEqual((editor._sub_font_size, editor._sub_margin_px), (0, 0))
        self.assertEqual((editor.sub_fontsize_spin.value(), editor.sub_margin_spin.value()), (0, 0))
        self.assertEqual(got[-1], (0, 0))

    def test_style_change_does_not_dirty_the_project(self):
        editor = _editor()
        editor._dirty = False
        editor.sub_margin_spin.setValue(16)
        editor.sub_fontsize_spin.setValue(36)
        self.assertFalse(editor._dirty)


class StudioWindowSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        icon_dir = Path("src/assets/icons").resolve().as_posix()
        cls.app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", icon_dir))

    def _win(self):
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            win = StudioWindow()
        win.timer.stop()
        return win

    def test_editing_in_timeline_tab_updates_preview_tab_and_config(self):
        win = self._win()
        win.timeline_editor.sub_margin_spin.setValue(36)
        win.timeline_editor.sub_fontsize_spin.setValue(44)
        self.assertEqual(win.preview_margin.value(), 36)
        self.assertEqual(win.preview_font_size.value(), 44)
        self.assertEqual(win.config["subtitle_margin_px"], 36)
        self.assertEqual(win.config["subtitle_font_size"], 44)
        win.deleteLater()

    def test_editing_in_preview_tab_updates_timeline_controls(self):
        win = self._win()
        win.preview_margin.setValue(-12)
        win.preview_font_size.setValue(52)
        self.assertEqual(win.timeline_editor.sub_margin_spin.value(), -12)
        self.assertEqual(win.timeline_editor.sub_fontsize_spin.value(), 52)
        self.assertEqual(win.timeline_editor._sub_margin_px, -12)
        win.deleteLater()

    def test_round_trip_settles_without_loop(self):
        win = self._win()
        win.timeline_editor.sub_margin_spin.setValue(8)
        win.preview_margin.setValue(8)
        self.assertEqual(win.timeline_editor.sub_margin_spin.value(), 8)
        self.assertEqual(win.preview_margin.value(), 8)
        win.deleteLater()


if __name__ == "__main__":
    unittest.main()
