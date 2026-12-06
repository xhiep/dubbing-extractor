"""Y2d: sau 'Nhận diện lại', tạo giọng tuần tự cho các phụ đề mới."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor

SEGS = [
    {"start": 3.0, "end": 4.0, "text": "Mới một", "original": "一"},
    {"start": 5.0, "end": 6.0, "text": "Mới hai", "original": "二"},
]


class VoiceQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        job = Path(self._tmp.name)
        (job / "dub_segments").mkdir()
        (job / "audio_giong_noi.wav").write_bytes(b"\0" * 200)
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
        self.worker_patch = patch.object(te, "RegenerateVoiceWorker")
        self.worker = self.worker_patch.start()
        self.addCleanup(self.worker_patch.stop)
        peaks = patch.object(te, "extract_peaks", return_value=None)
        peaks.start()
        self.addCleanup(peaks.stop)

    def tearDown(self):
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def _redetect(self, auto_voice=True):
        with patch.object(te, "RedetectWorker"):
            self.editor.redetect_range(3000, 7000, auto_voice=auto_voice)
        self.editor._on_redetect_done(SEGS)

    def _new_subs(self):
        return [s for s in self.editor.project.subtitles if s.text.startswith("Mới")]

    def test_dialog_has_voice_checkbox_checked_by_default(self):
        dlg = self.editor._build_redetect_dialog(3000, 7000)
        self.assertTrue(dlg.voice_chk.isChecked())

    def test_without_auto_voice_nothing_is_synthesized(self):
        self._redetect(auto_voice=False)
        self.worker.assert_not_called()
        self.assertIn("Tạo lại giọng", self.editor.status.text())

    def test_first_sub_starts_immediately_with_its_text(self):
        self._redetect()
        self.assertEqual(self.worker.call_count, 1)
        self.assertEqual(self.worker.call_args.args[1], "Mới một")
        self.assertEqual(self.editor._regen_sub_id, self._new_subs()[0].id)
        self.assertEqual(len(self.editor._voice_queue), 1)

    def test_queue_runs_one_by_one_then_reports_total(self):
        self._redetect()
        first, second = self._new_subs()
        self.editor._on_regen_done(3, "a.wav", 900, "Mới một")
        self.assertEqual(self.worker.call_count, 2)
        self.assertEqual(self.worker.call_args.args[1], "Mới hai")
        self.assertEqual(self.worker.call_args.args[0], 4)  # id clip kế tiếp, sau khi clip đầu đã có
        self.editor._on_regen_done(4, "b.wav", 900, "Mới hai")
        self.assertEqual(self.worker.call_count, 2)
        for sub in (first, second):
            self.assertIsNotNone(self.editor.project.dub_track.clip_by_id(sub.clip_id))
        self.assertIn("2/2", self.editor.status.text())
        self.assertTrue(self.editor.regen_btn.isEnabled())

    def test_failure_stops_queue_and_says_how_many_are_left(self):
        self._redetect()
        self.editor._on_regen_failed("VoiceStudio tắt")
        self.assertEqual(self.editor._voice_queue, [])
        self.assertIn("còn 1 phụ đề chưa có giọng", self.editor.status.text())
        self.assertEqual(self.worker.call_count, 1)

    def test_sub_deleted_while_waiting_is_skipped(self):
        self._redetect()
        second = self._new_subs()[1]
        self.editor.project.subtitles.remove(second)
        self.editor._on_regen_done(3, "a.wav", 900, "Mới một")
        self.assertEqual(self.worker.call_count, 1)
        self.assertIn("1/2", self.editor.status.text())

    def test_refused_while_another_regen_is_running(self):
        self.editor.regen_btn.setEnabled(False)
        self.assertFalse(self.editor.start_voice_queue([1]))
        self.worker.assert_not_called()
        self.assertIn("chờ xong", self.editor.status.text())


if __name__ == "__main__":
    unittest.main()
