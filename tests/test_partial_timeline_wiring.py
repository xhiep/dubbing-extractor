"""U6d-4: bản timeline dở trong lúc tạo giọng được nạp vào tab Biên tập (chỉ xem) và tự đổi sang bản thật khi xong."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src import qt_app
from src.qt_app import StudioWindow
from src.timeline.model import Clip, Project, Track, save_project
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor


def make_project(n=1):
    clips = [Clip(id=i + 1, raw_audio=f"{i}.wav", start_ms=i * 1000, raw_duration_ms=900) for i in range(n)]
    return Project(video="", tracks=[Track("A2", "dub", clips)])


class EditorPartialHandlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.partial = self.out / PARTIAL_FILENAME
        self.real = self.out / "dub_timeline.json"
        save_project(make_project(2), self.partial)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)
        prep = patch.object(te, "MediaPrepWorker", MagicMock())
        prep.start()
        self.addCleanup(prep.stop)

    def test_first_partial_opens_read_only_with_progress_status(self):
        e = self.editor
        e.on_partial_timeline(str(self.partial), 50, 120)
        self.assertTrue(e._read_only)
        self.assertEqual(len(e.project.dub_track.clips), 2)
        self.assertIn("50/120", e.status.text())

    def test_next_partial_reloads_and_keeps_playhead(self):
        e = self.editor
        e.on_partial_timeline(str(self.partial), 1, 4)
        save_project(make_project(3), self.partial)
        e.playback.playhead_ms = 700
        with patch.object(e.playback, "seek") as seek:
            e.on_partial_timeline(str(self.partial), 3, 4)
        self.assertEqual(len(e.project.dub_track.clips), 3)
        seek.assert_called_with(700)
        self.assertIn("3/4", e.status.text())

    def test_not_reloaded_while_playing(self):
        e = self.editor
        e.on_partial_timeline(str(self.partial), 1, 4)
        save_project(make_project(3), self.partial)
        e.playback.playing = True
        e.on_partial_timeline(str(self.partial), 3, 4)
        self.assertEqual(len(e.project.dub_track.clips), 2)

    def other_folder_timeline(self, clips=1):
        other = self.out / "video_khac"
        other.mkdir()
        save_project(make_project(clips), other / "dub_timeline.json")
        return other / "dub_timeline.json"

    def test_partial_of_a_new_run_replaces_an_open_timeline_of_another_video(self):
        e = self.editor
        old = self.other_folder_timeline()
        e.load_path(old)
        self.assertFalse(e._read_only)
        e.on_partial_timeline(str(self.partial), 1, 9)
        self.assertTrue(e._read_only)
        self.assertEqual(e.path, self.partial)
        self.assertIn("1/9", e.status.text())

    def test_unsaved_edits_of_the_old_timeline_are_saved_before_switching(self):
        e = self.editor
        old = self.other_folder_timeline()
        e.load_path(old)
        e._dirty = True
        with patch.object(te, "save_project") as save:
            e.on_partial_timeline(str(self.partial), 1, 9)
        save.assert_called_once()
        self.assertEqual(save.call_args.args[1], old)
        self.assertTrue(e._read_only)

    def test_clean_old_timeline_is_not_saved_needlessly(self):
        e = self.editor
        e.load_path(self.other_folder_timeline())
        with patch.object(te, "save_project") as save:
            e.on_partial_timeline(str(self.partial), 1, 9)
        save.assert_not_called()

    def test_stale_copy_of_the_same_folder_is_not_saved_over_the_new_run(self):
        e = self.editor
        save_project(make_project(1), self.real)
        e.load_path(self.real)
        e._dirty = True
        with patch.object(te, "save_project") as save:
            e.on_partial_timeline(str(self.partial), 5, 10)
        save.assert_not_called()
        self.assertTrue(e._read_only)
        self.assertEqual(e.path, self.partial)

    def test_open_timeline_is_kept_while_playing(self):
        e = self.editor
        old = self.other_folder_timeline()
        e.load_path(old)
        e._dirty = True
        e.playback.playing = True
        with patch.object(te, "save_project") as save:
            e.on_partial_timeline(str(self.partial), 1, 9)
        save.assert_not_called()
        self.assertEqual(e.path, old)
        self.assertFalse(e._read_only)

    def test_missing_partial_file_is_ignored(self):
        e = self.editor
        e.on_partial_timeline(str(self.out / "khong_co.json"), 1, 2)
        self.assertIsNone(e.project)
        self.assertNotIn("Lỗi", e.status.text())  # bỏ qua im lặng, không phải thử nạp rồi báo lỗi

    def test_finished_run_switches_to_the_real_timeline(self):
        e = self.editor
        e.on_partial_timeline(str(self.partial), 1, 2)
        save_project(make_project(2), self.real)
        with patch.object(te, "save_project") as save:
            self.assertTrue(e.load_after_processing(str(self.out)))
        save.assert_not_called()
        self.assertFalse(e._read_only)
        self.assertEqual(e.path, self.real)


class WindowWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_worker_partial_reaches_editor_and_status(self):
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            win = StudioWindow()
        win.timer.stop()
        self.addCleanup(win.deleteLater)
        with patch.object(qt_app.Worker, "start"), \
                patch.object(win.timeline_editor, "on_partial_timeline") as handler:
            win._run_worker({"source_input": "x"})
            win.worker.partial.emit("p.json", 5, 10)
        handler.assert_called_once_with("p.json", 5, 10)
        self.assertIn("5/10", win.status.text())


class LoadButtonDuringNewRunTests(unittest.TestCase):
    """Lỗi chủ repo báo 2026-12-06: lượt của video 2 chưa chạy xong, bấm 'Tải' lại ra video 1."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.first, self.second = root / "video_1", root / "video_2"
        for folder, name, clips in ((self.first, "dub_timeline.json", 1), (self.second, PARTIAL_FILENAME, 2)):
            folder.mkdir()
            (folder / "file_sub_viet.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nA\n", encoding="utf-8")
            save_project(make_project(clips), folder / name)
        self.editor = TimelineEditor({"last_render_dir": str(self.first)})
        self.addCleanup(self.editor.deleteLater)
        self.window = MagicMock(config=self.editor.config, timeline_editor=self.editor)
        for patcher in (patch.object(te, "MediaPrepWorker", MagicMock()), patch.object(qt_app, "save_app_config")):
            mock = patcher.start()
            self.addCleanup(patcher.stop)
        self.save_config = mock

    def test_load_button_stays_on_the_video_being_processed(self):
        StudioWindow._on_partial_timeline(self.window, str(self.second / PARTIAL_FILENAME), 1, 9)
        self.editor._on_load_clicked()
        self.assertEqual(self.editor.output_dir, self.second)

    def test_folder_is_remembered_across_app_restart(self):
        StudioWindow._on_partial_timeline(self.window, str(self.second / PARTIAL_FILENAME), 1, 9)
        self.save_config.assert_called_once_with({"last_render_dir": str(self.second)})


    def test_load_button_stays_on_new_video_even_at_preview_step_before_dub(self):
        StudioWindow._on_partial_timeline(self.window, str(self.second / PARTIAL_FILENAME), 0, 0)
        self.editor._on_load_clicked()
        self.assertEqual(self.editor.output_dir, self.second)

if __name__ == "__main__":
    unittest.main()
