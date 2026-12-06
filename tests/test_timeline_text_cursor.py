"""Gõ/xóa trong ô nội dung phụ đề và ô lời đọc: con trỏ không được nhảy về đầu."""
import json
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import TimelineEditor


class TextCursorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        job = Path(self._tmp.name)
        (job / "dub_segments").mkdir()
        entry = {"id": 1, "start": 0.0, "end": 2.0, "text": "Xin chào", "audio": "seg_0001.wav",
                 "raw_audio": "seg_0001_raw.wav", "raw_duration": 1.8, "duration": 2.0}
        path = job / "dub_timeline.json"
        path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": [entry]}), encoding="utf-8")
        self.editor = TimelineEditor({})
        self.editor.load_path(path)
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()
        self.editor.show()

    def tearDown(self):
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def _check(self, box, model_text):
        box.setFocus()
        box.moveCursor(QTextCursor.End)
        QTest.keyClick(box, Qt.Key_Backspace)
        QTest.keyClick(box, Qt.Key_Backspace)
        self.assertEqual(box.toPlainText(), "Xin ch")
        QTest.keyClicks(box, "ms ")  # 'm', 's' trùng phím tắt của timeline
        self.assertEqual(box.toPlainText(), "Xin chms ")
        QTest.keyClick(box, Qt.Key_Left)
        QTest.keyClick(box, Qt.Key_Left)
        QTest.keyClick(box, Qt.Key_Delete)  # xóa giữa câu
        QTest.keyClicks(box, "ab")
        self.assertEqual(box.toPlainText(), "Xin chmab ")
        self.assertEqual(box.textCursor().position(), len("Xin chmab"))
        self.assertEqual(model_text(), "Xin chmab ")

    def test_subtitle_box_keeps_cursor_while_typing(self):
        self._check(self.editor.sub_text_edit, lambda: self.editor.project.subtitles[0].text)

    def test_dub_text_box_keeps_cursor_while_typing(self):
        self._check(self.editor.text_edit, lambda: self.editor.project.dub_track.clips[0].text)

    def test_boxes_still_follow_undo(self):
        box = self.editor.sub_text_edit
        box.moveCursor(QTextCursor.End)
        QTest.keyClicks(box, "!")
        self.editor.undo()
        self.assertEqual(box.toPlainText(), "Xin chào")
        self.assertEqual(self.editor.text_edit.toPlainText(), "Xin chào")


if __name__ == "__main__":
    unittest.main()
