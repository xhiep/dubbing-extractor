"""E4: nút xuất/nhập bản dịch trong card "Kiểm tra bản dịch"."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.qt_app import StudioWindow

SEGS = [
    {"start": 0.0, "end": 1.2346, "text": "Xin chào.", "original": "你好", "timing_source": "word_map"},
    {"start": 1.5, "end": 3.0, "text": "Tạm biệt.", "original": "再见", "timing_source": "ratio_fallback"},
]


class TranslationFileButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch("src.qt_app.load_app_config", return_value={"enable_dub": True}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            self.win = StudioWindow()
        self.win.timer.stop()
        self.win._show_review_table(SEGS)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def _export(self, folder):
        with patch("src.qt_app.QFileDialog.getExistingDirectory", return_value=folder):
            self.win.export_button.click()

    def _import(self, path):
        with patch("src.qt_app.QFileDialog.getOpenFileName", return_value=(path, "")):
            self.win.import_button.click()

    def _exported_rows(self):
        self._export(str(self.folder))
        return json.loads((self.folder / "ban_dich_can_sua.json").read_text(encoding="utf-8"))

    def _write(self, rows):
        path = self.folder / "sua.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_export_includes_hand_edits_and_guide(self):
        self.win.review_table.item(0, 2).setText("Chào bạn")
        rows = self._exported_rows()
        self.assertEqual([row["text"] for row in rows], ["Chào bạn.", "Tạm biệt."])
        self.assertTrue((self.folder / "huong_dan_cho_AI.txt").exists())
        self.assertTrue((self.folder / "ngu_canh_ai.txt").exists())

    def test_export_with_invalid_row_writes_nothing(self):
        self.win.review_table.item(1, 2).setText("  ")
        self._export(str(self.folder))
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertIn("Dòng 2", self.win.status.text())

    def test_import_fills_table_and_continue_saves_imported_text(self):
        rows = self._exported_rows()
        rows[1]["text"] = "Hẹn gặp lại"
        self._import(self._write(rows))
        self.assertEqual(self.win.review_table.item(1, 2).text(), "Hẹn gặp lại.")
        self.win._pending_options = {"source_input": "video", "stop_after_translate": True}
        with patch("src.qt_app.save_reviewed_segments") as saved, \
                patch.object(self.win, "_run_worker"):
            self.win._continue_after_review()
        segs = saved.call_args.args[1]
        self.assertEqual(segs[1]["text"], "Hẹn gặp lại.")
        self.assertEqual(segs[1]["original"], "再见")
        self.assertEqual(segs[1]["timing_source"], "ratio_fallback")
        self.assertEqual(segs[0]["end"], 1.2346)

    def test_bad_import_keeps_table_and_names_the_row(self):
        rows = self._exported_rows()
        self._import(self._write(rows[:1]))
        self.assertIn("Dòng 2", self.win.status.text())
        self.assertEqual(self.win.review_table.rowCount(), 2)
        self.assertEqual(self.win.review_table.item(1, 2).text(), "Tạm biệt.")

    def test_cancelled_dialogs_do_nothing(self):
        before = self.win.status.text()
        self._export("")
        self._import("")
        self.assertEqual(self.win.status.text(), before)
        self.assertEqual(self.win.review_table.rowCount(), 2)


if __name__ == "__main__":
    unittest.main()
