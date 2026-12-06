"""Y1c: nút 'Thêm sub' + tạo giọng cho phụ đề chưa có clip ở tab Biên tập."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor


class AddSubtitleUITests(unittest.TestCase):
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
            for i, start, text in ((1, 0.0, "Câu một"), (2, 8.0, "Câu hai"))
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

    def _add_at(self, ms):
        self.editor.playback.seek(ms)
        self.editor.add_subtitle_at_playhead()
        return next(iter(self.editor.canvas.selected_sub_ids))

    def test_button_exists(self):
        self.assertIn("Thêm sub", [b.text() for b in self.editor.findChildren(QPushButton)])

    def test_adds_empty_sub_at_playhead_and_selects_it(self):
        sub_id = self._add_at(4000)
        sub = self.editor.project.subtitle_by_id(sub_id)
        self.assertEqual((sub.start_ms, sub.end_ms, sub.text, sub.clip_id), (4000, 6000, "", None))
        self.assertEqual(self.editor.canvas.selected_ids, set())
        self.assertIn(f"#{sub_id}", self.editor.status.text())

    def test_end_is_cut_at_next_sub(self):
        sub_id = self._add_at(7000)  # câu 2 bắt đầu ở 8000
        self.assertEqual(self.editor.project.subtitle_by_id(sub_id).end_ms, 8000)

    def test_undo_removes_it(self):
        sub_id = self._add_at(4000)
        self.editor.undo()
        self.assertIsNone(self.editor.project.subtitle_by_id(sub_id))

    def test_refused_while_read_only(self):
        self.editor._read_only = True
        before = len(self.editor.project.subtitles)
        self.editor.playback.seek(4000)
        self.editor.add_subtitle_at_playhead()
        self.assertEqual(len(self.editor.project.subtitles), before)
        self.assertIn("Chờ tạo giọng xong", self.editor.status.text())

    def test_regen_with_sub_without_clip_starts_worker_with_sub_text_and_new_id(self):
        sub_id = self._add_at(4000)
        self.editor.sub_text_edit.setPlainText("Chữ gõ tay")
        with patch.object(te, "RegenerateVoiceWorker") as worker:
            self.editor.regenerate_selected_voice()
        args = worker.call_args.args
        self.assertEqual((args[0], args[1]), (3, "Chữ gõ tay"))
        self.assertEqual(self.editor._regen_sub_id, sub_id)
        worker.return_value.start.assert_called_once()

    def test_regen_with_empty_text_does_not_start(self):
        self._add_at(4000)
        with patch.object(te, "RegenerateVoiceWorker") as worker:
            self.editor.regenerate_selected_voice()
        worker.assert_not_called()
        self.assertIn("trống", self.editor.status.text())
        self.assertIsNone(self.editor._regen_sub_id)

    def test_done_creates_clip_linked_to_sub_and_undo_removes(self):
        sub_id = self._add_at(4000)
        self.editor.sub_text_edit.setPlainText("Chữ gõ tay")
        with patch.object(te, "RegenerateVoiceWorker"):
            self.editor.regenerate_selected_voice()
        with patch.object(te, "extract_peaks", return_value=None):
            self.editor._on_regen_done(3, "seg_new_raw.wav", 1700, "Chữ gõ tay")
        project = self.editor.project
        sub = project.subtitle_by_id(sub_id)
        clip = project.dub_track.clip_by_id(sub.clip_id)
        self.assertEqual((clip.start_ms, clip.target_start_ms, clip.target_end_ms), (4000, 4000, 6000))
        self.assertEqual((clip.text, clip.raw_audio, clip.raw_duration_ms), ("Chữ gõ tay", "seg_new_raw.wav", 1700))
        self.assertEqual(self.editor.canvas.selected_ids, {clip.id})
        self.assertIsNone(self.editor._regen_sub_id)
        self.editor.undo()
        self.assertIsNone(project.dub_track.clip_by_id(clip.id))
        self.assertIsNone(project.subtitle_by_id(sub_id).clip_id)

    def test_sub_deleted_while_waiting_creates_no_clip(self):
        sub_id = self._add_at(4000)
        self.editor.sub_text_edit.setPlainText("Chữ gõ tay")
        with patch.object(te, "RegenerateVoiceWorker"):
            self.editor.regenerate_selected_voice()
        self.editor.delete_selected()
        clips_before = len(self.editor.project.dub_track.clips)
        with patch.object(te, "extract_peaks", return_value=None):
            self.editor._on_regen_done(3, "seg_new_raw.wav", 1700, "Chữ gõ tay")
        self.assertEqual(len(self.editor.project.dub_track.clips), clips_before)
        self.assertIsNone(self.editor.project.subtitle_by_id(sub_id))

    def test_failed_clears_pending_sub(self):
        self._add_at(4000)
        self.editor.sub_text_edit.setPlainText("x")
        with patch.object(te, "RegenerateVoiceWorker"):
            self.editor.regenerate_selected_voice()
        self.editor._on_regen_failed("lỗi")
        self.assertIsNone(self.editor._regen_sub_id)
        self.assertTrue(self.editor.regen_btn.isEnabled())

    def test_regen_with_sub_that_has_clip_regenerates_that_clip(self):
        self.editor.canvas.selected_ids = set()
        self.editor.canvas.selected_sub_ids = {1}
        with patch.object(te, "RegenerateVoiceWorker") as worker:
            self.editor.regenerate_selected_voice()
        args = worker.call_args.args
        self.assertEqual((args[0], args[1]), (1, "Câu một"))
        self.assertIsNone(self.editor._regen_sub_id)


if __name__ == "__main__":
    unittest.main()
