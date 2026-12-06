"""H2: card "Dịch thủ công bằng AI ngoài (Gemini)" trong tab Xử lý."""
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.modules import workflow
from src.qt_app import StudioWindow
from src.utils.translation_io import CONTEXT_FILE_NAME, MANUAL_EXPORT_FILE_NAME, MANUAL_PROMPT_FILE_NAME

SEGS = [
    {"start": 0.0, "end": 1.0, "text": "你好"},
    {"start": 1.0, "end": 2.5, "text": "再见"},
]


class ManualTranslationUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch("src.qt_app.load_app_config", return_value={"enable_dub": True}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            self.win = StudioWindow()
        self.win.timer.stop()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out_dir = self.root / "job"
        self.out_dir.mkdir()
        self.source = f"https://example.test/{uuid.uuid4().hex}"
        workflow._save_checkpoint(self.source, {
            "out_dir": str(self.out_dir), "current_step": 2, "segs": SEGS,
            "translation_progress": ["Xin chào"],
        })
        self.addCleanup(workflow._ACTIVE_CHECKPOINTS.pop, workflow._source_key(self.source), None)
        self.win.source.setText(self.source)

    def _state(self):
        path = workflow._ACTIVE_CHECKPOINTS[workflow._source_key(self.source)]
        return json.loads(path.read_text(encoding="utf-8"))

    def _file(self, texts):
        rows = [{"id": i, "start": "00:00.000", "end": "00:01.000", "original": "x", "text": t}
                for i, t in enumerate(texts, start=1)]
        path = self.root / "dich.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def _import(self, path):
        with patch("src.qt_app.QFileDialog.getOpenFileName", return_value=(path, "")):
            self.win.manual_import_button.click()

    def test_panel_hidden_until_processing_fails_at_step_2(self):
        self.assertTrue(self.win.manual_panel.isHidden())
        self.win._failed("Google 429")
        self.assertFalse(self.win.manual_panel.isHidden())

    def test_panel_stays_hidden_when_nothing_waits_at_step_2(self):
        self.win.source.setText(f"https://example.test/{uuid.uuid4().hex}")
        self.win._failed("loi khac")
        self.assertTrue(self.win.manual_panel.isHidden())

    def test_export_writes_files_into_job_folder(self):
        self.win.manual_export_button.click()
        self.assertTrue((self.out_dir / MANUAL_EXPORT_FILE_NAME).exists())
        self.assertTrue((self.out_dir / MANUAL_PROMPT_FILE_NAME).exists())
        self.assertTrue((self.out_dir / CONTEXT_FILE_NAME).exists())
        self.assertIn(MANUAL_EXPORT_FILE_NAME, self.win.status.text())

    def test_export_without_checkpoint_reports_clear_error(self):
        self.win.source.setText(f"https://example.test/{uuid.uuid4().hex}")
        self.win.manual_export_button.click()
        self.assertIn("Chưa xuất được", self.win.status.text())
        self.assertFalse((self.out_dir / MANUAL_EXPORT_FILE_NAME).exists())
        self.assertFalse((self.out_dir / MANUAL_PROMPT_FILE_NAME).exists())

    def test_import_moves_checkpoint_to_step_3_and_hides_panel(self):
        self.win._failed("Google 429")
        self._import(self._file(["Xin chào", "Tạm biệt"]))
        state = self._state()
        self.assertEqual(state["current_step"], 3)
        self.assertEqual([s["text"] for s in state["segs_vi"]], ["Xin chào.", "Tạm biệt."])
        self.assertNotIn("translation_progress", state)
        self.assertTrue(self.win.manual_panel.isHidden())
        self.assertIn("bước 4", self.win.status.text())

    def test_bad_file_keeps_checkpoint_and_names_the_line(self):
        self.win._failed("Google 429")
        self._import(self._file(["Xin chào"]))  # thiếu dòng 2
        self.assertEqual(self._state()["current_step"], 2)
        self.assertIn("Chưa nhập được", self.win.status.text())
        self.assertFalse(self.win.manual_panel.isHidden())

    def test_cancelled_dialog_changes_nothing(self):
        self._import("")
        self.assertEqual(self._state()["current_step"], 2)


if __name__ == "__main__":
    unittest.main()
