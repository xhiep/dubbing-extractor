"""Tới đoạn lồng tiếng (có bản dở đầu tiên) thì tự sang tab 'Biên tập video', một lần mỗi lượt."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src import qt_app
from src.qt_app import PAGE_EDITOR, PAGE_LOG, PAGE_VOICE, StudioWindow
from src.timeline.model import Clip, Project, Track, save_project
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te


def make_project(n):
    clips = [Clip(id=i + 1, raw_audio=f"{i}.wav", start_ms=i * 1000, raw_duration_ms=900) for i in range(n)]
    return Project(video="", tracks=[Track("A2", "dub", clips)])


class AutoOpenEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.partial = self.out / PARTIAL_FILENAME
        save_project(make_project(1), self.partial)
        for patcher in (patch.object(te, "MediaPrepWorker", MagicMock()), patch.object(qt_app, "save_app_config"),
                        patch.object(qt_app.Worker, "start")):
            patcher.start()
            self.addCleanup(patcher.stop)
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            self.win = StudioWindow()
        self.win.timer.stop()
        self.addCleanup(self.win.deleteLater)
        self.start_run()

    def start_run(self):
        self.win.pages.setCurrentIndex(PAGE_LOG)
        self.win._run_worker({"source_input": "x"})

    def partial_arrives(self, done=1):
        self.win.worker.partial.emit(str(self.partial), done, 9)

    def test_first_partial_opens_the_editor_with_the_new_timeline(self):
        self.partial_arrives()
        self.assertEqual(self.win.pages.currentIndex(), PAGE_EDITOR)
        self.assertEqual(self.win.nav.checkedId(), PAGE_EDITOR)
        self.assertEqual(self.win.timeline_editor.path, self.partial)

    def test_user_is_not_pulled_back_by_later_partials(self):
        self.partial_arrives()
        self.win.pages.setCurrentIndex(PAGE_VOICE)
        self.partial_arrives(5)
        self.assertEqual(self.win.pages.currentIndex(), PAGE_VOICE)

    def test_next_run_opens_the_editor_again(self):
        self.partial_arrives()
        self.start_run()
        self.partial_arrives()
        self.assertEqual(self.win.pages.currentIndex(), PAGE_EDITOR)

    def test_no_switch_while_the_editor_still_plays_another_timeline(self):
        self.win.timeline_editor.playback.playing = True
        self.partial_arrives()
        self.assertEqual(self.win.pages.currentIndex(), PAGE_LOG)
        self.win.timeline_editor.playback.playing = False
        self.partial_arrives(5)
        self.assertEqual(self.win.pages.currentIndex(), PAGE_EDITOR)


if __name__ == "__main__":
    unittest.main()
