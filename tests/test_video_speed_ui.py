"""Z5: ô 'Tốc độ video' ở tab Biên tập (FFmpeg thật, Qt offscreen)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.timeline.model import save_project
from src.timeline.video_speed import speed_control_state
from src.views.timeline_editor import TimelineEditor
from tests.test_editor_video_plan import _make_video


class SpeedControlStateTests(unittest.TestCase):
    def test_states(self):
        self.assertEqual(speed_control_state(True, True), (True, ""))
        ok, why = speed_control_state(False, True)
        self.assertFalse(ok)
        self.assertIn("video_goc", why)
        ok, why = speed_control_state(True, False)
        self.assertFalse(ok)
        self.assertIn("che", why)
        self.assertFalse(speed_control_state(False, False)[0])


class VideoSpeedSpinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.job = Path(self._tmp.name)
        (self.job / "dub_segments").mkdir()
        _make_video(self.job / "video_nen.mp4", 4)
        _make_video(self.job / "video_goc.mp4", 12)
        (self.job / "render_meta.json").write_text(json.dumps({"cover_at_export": True, "video_speed": 1.5}), encoding="utf-8")
        entries = [{"id": 1, "start": 0.0, "end": 1.0, "text": "Câu một", "audio": "seg_0001.wav",
                    "raw_audio": "seg_0001_raw.wav", "raw_duration": 0.9, "duration": 1.0}]
        self.path = self.job / "dub_timeline.json"
        self.path.write_text(json.dumps({"version": 1, "video": "video_nen.mp4", "entries": entries}), encoding="utf-8")
        self.editor = TimelineEditor({})
        self.editor.load_path(self.path)
        self._cancel()

    def _cancel(self):
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()

    def tearDown(self):
        self.editor._video_speed_timer.stop()
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def test_initial_value_comes_from_meta_without_overriding(self):
        self.assertEqual(self.editor.video_speed_spin.value(), 1.5)
        self.assertIsNone(self.editor.project.video_speed)
        self.assertFalse(self.editor._video_plan.overridden)
        self.assertTrue(self.editor.video_speed_spin.isEnabled())

    def test_loading_does_not_mark_dirty_or_set_speed(self):
        self.assertFalse(self.editor._dirty)

    def test_change_sets_project_speed_and_marks_dirty(self):
        self.editor.video_speed_spin.setValue(2.0)
        self.assertEqual(self.editor.project.video_speed, 2.0)
        self.assertTrue(self.editor._dirty)
        self.assertTrue(self.editor._video_speed_timer.isActive())

    def test_apply_switches_to_original_and_rescales_timeline(self):
        self.editor.video_speed_spin.setValue(2.0)
        self.editor._video_speed_timer.stop()
        self.editor._apply_video_speed()
        self._cancel()
        self.assertTrue(self.editor._video_plan.overridden)
        self.assertEqual(self.editor.playback.video_speed, 2.0)
        self.assertEqual(self.editor.playback.current_source.name, "video_goc.mp4")
        self.assertAlmostEqual(self.editor.duration_ms, 6000, delta=300)
        self.assertEqual(self.editor._prep_worker.video_path.name, "video_goc.mp4")
        self.assertEqual(self.editor._prep_worker.video_speed, 2.0)
        self.assertEqual(self.editor.project.scene_cuts, [])
        self.assertIsNone(self.editor.mixer.source_audio)

    def test_apply_clears_old_scene_cuts_and_old_stems(self):
        self.editor.project.scene_cuts = [1000, 2000]
        self.editor.mixer.source_audio = object()
        self.editor.mixer.music_audio = object()
        self.editor.video_speed_spin.setValue(2.0)
        self.editor._video_speed_timer.stop()
        self.editor._apply_video_speed()
        self._cancel()
        self.assertEqual(self.editor.project.scene_cuts, [])
        self.assertIsNone(self.editor.mixer.source_audio)
        self.assertIsNone(self.editor.mixer.music_audio)

    def test_loading_another_file_cancels_pending_apply(self):
        self.editor.video_speed_spin.setValue(2.0)
        self.assertTrue(self.editor._video_speed_timer.isActive())
        self.editor.load_path(self.path)
        self._cancel()
        self.assertFalse(self.editor._video_speed_timer.isActive())

    def test_read_only_state_reevaluates_enabled(self):
        self.editor.video_speed_spin.setEnabled(False)
        self.editor._read_only = True
        self.editor._apply_read_only_state()
        self.assertTrue(self.editor.video_speed_spin.isEnabled())

    def test_apply_keeps_undo_history_and_playhead(self):
        self.editor.add_subtitle_at_playhead()
        self.assertTrue(self.editor.commands.can_undo)
        self.editor.playback.seek(800)
        self.editor.video_speed_spin.setValue(1.25)
        self.editor._video_speed_timer.stop()
        self.editor._apply_video_speed()
        self._cancel()
        self.assertTrue(self.editor.commands.can_undo)
        self.assertEqual(self.editor.playback.playhead_ms, 800)

    def test_speed_survives_save_and_reload(self):
        self.editor.video_speed_spin.setValue(1.25)
        save_project(self.editor.project, self.path)
        self.editor.load_path(self.path)
        self._cancel()
        self.assertEqual(self.editor.project.video_speed, 1.25)
        self.assertEqual(self.editor.video_speed_spin.value(), 1.25)
        self.assertTrue(self.editor._video_plan.overridden)

    def test_disabled_without_original(self):
        (self.job / "video_goc.mp4").unlink()
        self.editor.load_path(self.path)
        self._cancel()
        self.assertFalse(self.editor.video_speed_spin.isEnabled())
        self.assertIn("video_goc", self.editor.video_speed_spin.toolTip())

    def test_disabled_when_cover_already_baked(self):
        (self.job / "render_meta.json").write_text(json.dumps({"video_speed": 1.5}), encoding="utf-8")
        self.editor.load_path(self.path)
        self._cancel()
        self.assertFalse(self.editor.video_speed_spin.isEnabled())
        self.assertIn("che", self.editor.video_speed_spin.toolTip())

    def test_enabled_in_read_only_partial_state(self):
        self.editor._read_only = True
        self.editor._apply_read_only_state()
        self.assertTrue(self.editor.video_speed_spin.isEnabled())

    def test_read_only_change_goes_to_live_edits(self):
        calls = []
        self.editor._read_only = True
        self.editor._store_live_edits = lambda: calls.append(1)
        self.editor.video_speed_spin.setValue(2.0)
        self.assertEqual(calls, [1])
        self.assertFalse(self.editor._dirty)

    def test_speed_spin_shows_value_under_app_stylesheet(self):
        from src.qt_app import STYLESHEET
        old_qss = self.app.styleSheet()
        self.addCleanup(self.app.setStyleSheet, old_qss)
        self.app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", "assets/icons"))
        self.editor.show()
        self.app.processEvents()
        le = self.editor.video_speed_spin.lineEdit()
        needed_w = le.fontMetrics().horizontalAdvance("4.00x") + 4
        self.assertGreaterEqual(le.width(), needed_w)
        self.assertGreater(le.height(), 10)


if __name__ == "__main__":
    unittest.main()
