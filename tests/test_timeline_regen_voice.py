"""U4a: đổi clip trong lúc đang tạo lại giọng không được ghi nhầm chữ sang clip được tạo."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import TimelineEditor


class RegenVoiceTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        job = Path(self._tmp.name)
        (job / "dub_segments").mkdir()
        entries = [
            {"id": i, "start": start, "end": start + 2.0, "text": text, "audio": f"seg_{i:04d}.wav",
             "raw_audio": f"seg_{i:04d}_raw.wav", "raw_duration": 1.8, "duration": 2.0}
            for i, start, text in ((1, 0.0, "Câu một"), (2, 3.0, "Câu hai"))
        ]
        path = job / "dub_timeline.json"
        path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")
        self.editor = TimelineEditor({})
        self.editor.load_path(path)
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()

    def tearDown(self):
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def _select(self, clip_id):
        self.editor.canvas.selected_sub_ids = set()
        self.editor.canvas.selected_ids = {clip_id}
        self.editor._populate_inspector(self.editor.project.dub_track.clip_by_id(clip_id))

    def _finish_regen(self, clip_id, spoken=None):
        spoken = spoken or self.editor.project.dub_track.clip_by_id(clip_id).text
        with patch("src.views.timeline_editor.extract_peaks", return_value=None):
            self.editor._on_regen_done(clip_id, "seg_new_raw.wav", 1500, spoken)

    def test_selecting_another_clip_while_waiting_keeps_both_texts(self):
        self._select(1)
        self._select(2)  # đổi clip trong lúc giọng clip 1 đang tạo
        self._finish_regen(1)
        project = self.editor.project
        for clip_id, text in ((1, "Câu một"), (2, "Câu hai")):
            self.assertEqual(project.dub_track.clip_by_id(clip_id).text, text)
            self.assertEqual(project.subtitle_for_clip(clip_id).text, text)
        self.assertEqual(project.dub_track.clip_by_id(1).raw_audio, "seg_new_raw.wav")
        self.assertEqual(project.dub_track.clip_by_id(2).raw_audio, "seg_0002_raw.wav")

    def test_edited_text_is_kept_after_regen(self):
        self._select(1)
        self.editor.text_edit.setPlainText("Câu một đã sửa")
        self._finish_regen(1)
        self.assertEqual(self.editor.project.dub_track.clip_by_id(1).text, "Câu một đã sửa")
        self.assertEqual(self.editor.project.subtitle_for_clip(1).text, "Câu một đã sửa")

    def _edit_text(self, clip_id, text):
        self._select(clip_id)
        self.editor.text_edit.setPlainText(text)

    def _label(self, row):
        return self.editor.clip_model.data(self.editor.clip_model.index(row, 0))

    def test_regen_then_edit_marks_clip_until_voice_is_remade(self):
        self._select(1)
        self._finish_regen(1)
        self.assertNotIn("GIỌNG CŨ", self._label(0))
        self._edit_text(1, "Câu một đã sửa")
        self.assertIn("GIỌNG CŨ", self._label(0))
        self.assertNotIn("GIỌNG CŨ", self._label(1))
        self.assertIn("1 giọng cũ", self.editor.issue_summary.text())
        self.assertIn("Giọng cũ", self.editor.insp_warning.text())
        self._finish_regen(1)
        self.assertNotIn("GIỌNG CŨ", self._label(0))
        self.assertNotIn("giọng cũ", self.editor.issue_summary.text())

    def test_text_edited_while_waiting_stays_marked(self):
        self._edit_text(1, "Chữ mới nhất")
        self._finish_regen(1, spoken="Câu một")  # giọng được đọc từ chữ trước khi sửa
        self.assertTrue(self.editor.project.dub_track.clip_by_id(1).voice_stale)
        self.assertIn("GIỌNG CŨ", self._label(0))


if __name__ == "__main__":
    unittest.main()
