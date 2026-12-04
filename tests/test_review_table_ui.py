import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from src.qt_app import STYLESHEET, StudioWindow

SOURCE = "https://example.test/video"
RISKY_COLOR = QColor("#fff3c4")
SEGS = [
    {"start": 0.0, "end": 1.2346, "text": "Xin chào.", "timing_source": "word_map"},
    {"start": 1.5, "end": 3.0, "text": "Tạm biệt.", "timing_source": "ratio_fallback"},
    {"start": 3.0, "end": 4.0, "text": "Google dịch."},
]


class ReviewTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        icon_dir = Path("src/assets/icons").resolve().as_posix()
        cls.app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", icon_dir))

    def _make_window(self):
        with patch("src.qt_app.load_app_config", return_value={"enable_dub": True, "review_before_dub": True}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            win = StudioWindow()
        win.timer.stop()
        return win

    def _pause(self, win, segs=SEGS):
        win._pending_options = {"source_input": SOURCE, "stop_after_translate": True}
        with patch("src.qt_app.load_pending_segments", return_value=[dict(seg) for seg in segs]):
            win._complete("/out")

    def test_table_hidden_until_translation_pauses(self):
        win = self._make_window()
        self.assertFalse(win.review_panel.isVisibleTo(win))
        self.assertEqual(win.review_table.rowCount(), 0)

    def test_pause_fills_table_with_timecodes_and_text(self):
        win = self._make_window()
        self._pause(win)
        table = win.review_table
        self.assertTrue(win.review_panel.isVisibleTo(win))
        self.assertEqual(table.rowCount(), 3)
        self.assertEqual(table.item(0, 0).text(), "00:00.000")
        self.assertEqual(table.item(0, 1).text(), "00:01.235")
        self.assertEqual(table.item(1, 2).text(), "Tạm biệt.")

    def test_only_ratio_fallback_rows_are_highlighted(self):
        win = self._make_window()
        self._pause(win)
        table = win.review_table
        for column in range(3):
            self.assertEqual(table.item(1, column).background().color(), RISKY_COLOR)
            self.assertTrue(table.item(1, column).toolTip())
            for row in (0, 2):
                self.assertNotEqual(table.item(row, column).background().color(), RISKY_COLOR)
                self.assertEqual(table.item(row, column).toolTip(), "")

    def test_no_timing_source_means_nothing_highlighted(self):
        win = self._make_window()
        self._pause(win, [{"start": 0.0, "end": 1.0, "text": "a"}, {"start": 1.0, "end": 2.0, "text": "b"}])
        for row in range(2):
            for column in range(3):
                self.assertNotEqual(win.review_table.item(row, column).background().color(), RISKY_COLOR)

    def test_table_is_hidden_when_processing_completes_or_fails(self):
        win = self._make_window()
        self._pause(win)
        win._pending_options = {"source_input": SOURCE}
        with patch("src.qt_app.load_pending_segments", return_value=None):
            win._complete("/out")
        self.assertFalse(win.review_panel.isVisibleTo(win))
        self._pause(win)
        win._failed("boom")
        self.assertFalse(win.review_panel.isVisibleTo(win))


if __name__ == "__main__":
    unittest.main()
