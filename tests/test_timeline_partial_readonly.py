"""U6d-2: nạp bản timeline dở (dub_timeline.partial.json) thì tab Biên tập chỉ xem + nghe thử. Cần PySide6."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.timeline.model import Project, save_project
from src.timeline.subtitle_edits import lock_subtitle_edits
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor


class PartialReadOnlyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.partial = self.out / PARTIAL_FILENAME
        self.real = self.out / "dub_timeline.json"
        save_project(Project(video=""), self.partial)
        save_project(Project(video=""), self.real)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)
        prep = patch.object(te, "MediaPrepWorker", MagicMock())
        prep.start()
        self.addCleanup(prep.stop)

    def open(self, path):
        self.editor.load_path(path)
        return self.editor

    def test_partial_is_read_only_and_actions_are_disabled(self):
        lock_subtitle_edits(self.out)
        e = self.open(self.partial)
        self.assertTrue(e._read_only)
        self.assertFalse(e._subs_open)
        for button in (e.export_btn, e.undo_btn, e.redo_btn):
            self.assertFalse(button.isEnabled())
        self.assertFalse(e.cover_group.isEnabled())
        self.assertIn("đã có giọng", e.status.text())

    def test_unlocked_empty_partial_is_preview_with_editable_subtitles(self):
        e = self.open(self.partial)
        self.assertTrue(e._read_only)
        self.assertTrue(e._subs_open)
        self.assertFalse(e.export_btn.isEnabled())
        self.assertFalse(e.cover_group.isEnabled())
        self.assertIn("sửa được phụ đề", e.status.text())

    def test_real_timeline_is_editable(self):
        e = self.open(self.real)
        self.assertFalse(e._read_only)
        self.assertTrue(e.export_btn.isEnabled())

    def test_reading_the_real_file_after_partial_clears_read_only(self):
        self.open(self.partial)
        e = self.open(self.real)
        self.assertFalse(e._read_only)
        self.assertTrue(e.export_btn.isEnabled())

    def test_nothing_is_written_while_read_only(self):
        e = self.open(self.partial)
        before = self.partial.read_bytes()
        with patch.object(te, "save_project") as save:
            e._mark_dirty()
            self.assertFalse(e._dirty)
            e._dirty = True  # ép thẳng vào guard của _autosave, không nhờ _mark_dirty chặn hộ
            e._autosave()
            e.save()
            e._on_media_ready({"scene_cuts": [1000, 2000]})
            e._on_scenes_ready([1000, 2000])
            e.video = self.out / "video_goc.mp4"
            e.video.write_bytes(b"x")  # có video thật để chỉ guard chỉ-đọc mới chặn được Xuất
            with patch.object(te, "ExportWorker") as export_worker:
                e.export()
            export_worker.assert_not_called()
            e.undo()
            e.redo()
        save.assert_not_called()
        self.assertEqual(self.partial.read_bytes(), before)

    def test_reload_from_partial_does_not_save_it(self):
        e = self.open(self.partial)
        e._dirty = True
        with patch.object(te, "save_project") as save, patch.object(e, "load_path") as load:
            self.assertTrue(e.load_after_processing(str(self.out)))
        save.assert_not_called()
        load.assert_called_once_with(self.real)

    def test_real_timeline_still_saves(self):
        e = self.open(self.real)
        with patch.object(te, "save_project") as save:
            e.save()
        save.assert_called_once()


if __name__ == "__main__":
    unittest.main()
