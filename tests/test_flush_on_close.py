"""Đóng app ngay sau khi sửa ở tab Biên tập thì chỉnh sửa vẫn phải nằm trên đĩa (autosave 1,2s không kịp chạy)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import src.config as app_config
from src.qt_app import StudioWindow
from src.timeline.model import Clip, Project, SubtitleItem, Track, load_project, save_project
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor


def make_project():
    clips = [Clip(id=i, raw_audio=f"{i}.wav", start_ms=i * 2000, raw_duration_ms=1000, text=f"cau {i}") for i in (1, 2)]
    subs = [SubtitleItem(id=i, start_ms=i * 2000, end_ms=i * 2000 + 1000, text=f"cau {i}", clip_id=i) for i in (1, 2)]
    return Project(video="", tracks=[Track("A2", "dub", clips)], subtitles=subs)


def start_of(path, cid=1):
    return load_project(path, backup_v1=False)[0].dub_track.clip_by_id(cid).start_ms


class FlushPendingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.path = self.out / "dub_timeline.json"
        save_project(make_project(), self.path)
        prep = patch.object(te, "MediaPrepWorker", MagicMock())
        prep.start()
        self.addCleanup(prep.stop)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)
        self.editor.load_path(self.path)

    def test_edit_is_not_on_disk_until_flush(self):
        self.editor._commit_move([1], 300)
        self.assertEqual(start_of(self.path), 2000)  # chứng minh timer chưa chạy
        self.editor.flush_pending()
        self.assertEqual(start_of(self.path), 2300)
        self.assertFalse(self.editor._dirty)
        self.assertFalse(self.editor._autosave_timer.isActive())

    def test_flush_without_edit_does_not_touch_file(self):
        before = self.path.read_bytes()
        self.editor.flush_pending()
        self.assertEqual(self.path.read_bytes(), before)

    def test_pending_cover_edit_is_flushed(self):
        self.editor._cover_timer.start()
        with patch.object(self.editor, "_apply_cover_edit") as apply:
            self.editor.flush_pending()
        apply.assert_called_once()
        self.assertFalse(self.editor._cover_timer.isActive())

    def test_read_only_partial_is_not_written(self):
        partial = self.out / PARTIAL_FILENAME
        save_project(make_project(), partial)
        self.editor.load_path(partial)
        before = partial.read_bytes()
        self.editor.project.dub_track.clip_by_id(1).start_ms = 9999  # nếu bị ghi thì byte phải khác
        self.editor._dirty = True
        self.editor.flush_pending()
        self.assertEqual(partial.read_bytes(), before)

    def test_write_error_keeps_dirty_flag(self):
        self.editor._commit_move([1], 300)
        with patch.object(te, "save_project", side_effect=OSError("disk full")):
            self.editor.flush_pending()
        self.assertTrue(self.editor._dirty)


class CloseWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_closing_the_window_saves_pending_timeline_edit(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / "dub_timeline.json"
            save_project(make_project(), path)
            with patch.object(app_config, "CONFIG_FILE", Path(tmp) / "config.json"), \
                 patch("src.qt_app.list_voicestudio_voices", return_value=["v"]), \
                 patch.object(te, "MediaPrepWorker", MagicMock()):
                win = StudioWindow()
                win.timer.stop()
                try:
                    win.timeline_editor.load_path(path)
                    win.timeline_editor._commit_move([1], 300)
                    self.assertEqual(start_of(path), 2000)
                    win.close()
                    self.assertEqual(start_of(path), 2300)
                finally:
                    win.deleteLater()


if __name__ == "__main__":
    unittest.main()
