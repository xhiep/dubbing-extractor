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

    def _continue(self, win, save_error=None):
        with patch("src.qt_app.save_reviewed_segments") as saved, patch.object(win, "_run_worker") as run_worker:
            if save_error is not None:
                saved.side_effect = save_error
            win._continue_after_review()
        return saved, run_worker

    def test_continue_saves_edited_rows_then_resumes(self):
        win = self._make_window()
        self._pause(win)
        win.review_table.item(1, 2).setText("  Hẹn gặp lại.  ")
        win.review_table.item(1, 0).setText("1.6")
        saved, run_worker = self._continue(win)
        saved.assert_called_once()
        source, segs = saved.call_args.args
        self.assertEqual(source, SOURCE)
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[1]["text"], "Hẹn gặp lại.")
        self.assertEqual(segs[1]["start"], 1.6)
        self.assertEqual(segs[1]["timing_source"], "ratio_fallback")
        self.assertEqual(segs[0]["end"], 1.2346)  # untouched cell keeps the exact original value
        self.assertFalse(run_worker.call_args.args[0]["stop_after_translate"])
        self.assertFalse(win.review_panel.isVisibleTo(win))
        self.assertIsNone(win._pending_options)

    def test_invalid_row_blocks_continue_and_names_the_row(self):
        win = self._make_window()
        self._pause(win)
        win.review_table.item(2, 2).setText("   ")
        saved, run_worker = self._continue(win)
        saved.assert_not_called()
        run_worker.assert_not_called()
        self.assertIn("Dòng 3", win.status.text())
        self.assertIsNotNone(win._pending_options)
        self.assertTrue(win.review_panel.isVisibleTo(win))
        self.assertTrue(win.continue_button.isVisibleTo(win))

    def test_checkpoint_error_blocks_continue(self):
        win = self._make_window()
        self._pause(win)
        _saved, run_worker = self._continue(win, save_error=ValueError("Không có bản dịch nào đang chờ kiểm tra cho nguồn này."))
        run_worker.assert_not_called()
        self.assertIn("Không có bản dịch", win.status.text())
        self.assertIsNotNone(win._pending_options)


if __name__ == "__main__":
    unittest.main()
