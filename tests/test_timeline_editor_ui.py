import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import TimelineEditor


class TimelineEditorUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_300_clip_16min_load_paint_edit_undo_autofit(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            entries = [
                {
                    "id": i + 1,
                    "start": i * 3.1,
                    "end": i * 3.1 + 2.0,
                    "text": f"Cụm thoại số {i + 1}",
                    "audio": f"seg_{i + 1:04d}.wav",
                    "raw_audio": f"seg_{i + 1:04d}_raw.wav",
                    "raw_duration": 2.8 if i % 10 == 0 else 1.8,
                    "duration": 2.0,
                }
                for i in range(300)
            ]
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")

            editor = TimelineEditor({})
            editor.resize(1200, 720)
            editor.load_path(json_path)
            if editor._prep_worker:
                editor._prep_worker.cancel()

            self.assertIsNotNone(editor.project)
            self.assertTrue(json_path.with_suffix(".json.bak").exists())
            self.assertEqual(editor.clip_model.rowCount(), 300)

            # Virtualized paint benchmark on 300-clip 16-min timeline (target <16ms for 60fps)
            img = QImage(QSize(1180, 260), QImage.Format_ARGB32)
            editor.canvas.resize(1180, 260)
            t0 = time.perf_counter()
            for _ in range(10):
                editor.canvas.render(img)
            per_frame_ms = (time.perf_counter() - t0) * 100.0
            self.assertLess(per_frame_ms, 25.0)

            # Zoom + scroll
            editor.canvas.set_zoom(0.25, anchor_x=500)
            editor.canvas.set_scroll_ms(120_000)

            # Move + split + delete + autofit + undo/redo
            editor._commit_move([1], 350)
            self.assertEqual(editor.project.dub_track.clip_by_id(1).start_ms, 350)
            editor.undo()
            self.assertEqual(editor.project.dub_track.clip_by_id(1).start_ms, 0)
            editor.redo()
            self.assertEqual(editor.project.dub_track.clip_by_id(1).start_ms, 350)

            editor.playback.seek(900)
            editor.canvas.selected_ids = {1}
            editor.split_at_playhead()
            self.assertEqual(len(editor.project.dub_track.clips), 301)
            editor.undo()
            self.assertEqual(len(editor.project.dub_track.clips), 300)

            editor.autofit_all()
            self.assertIn("Auto-fit xong", editor.status.text())
            editor.only_issues_chk.setChecked(True)
            self.assertLess(editor.clip_model.rowCount(), 300)

            editor.add_marker()
            self.assertEqual(len(editor.project.markers), 1)
            editor.playback.stop()
            editor.deleteLater()
            self.app.processEvents()


    def test_subtitle_overlay_follows_target_window_and_is_editable(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            entries = [
                {
                    "id": 1, "start": 1.0, "end": 3.0, "text": "Xin chào",
                    "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav",
                    "raw_duration": 1.8, "duration": 2.0,
                }
            ]
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")

            editor = TimelineEditor({})
            editor.resize(1200, 720)
            editor.show()
            editor.load_path(json_path)
            if editor._prep_worker:
                editor._prep_worker.cancel()

            editor._on_playback_pos(500)
            self.assertFalse(editor.sub_overlay.isVisible())
            editor._on_playback_pos(1500)
            self.assertTrue(editor.sub_overlay.isVisible())
            self.assertEqual(editor.sub_overlay.text(), "Xin chào")

            # Edit display window from the inspector: show at 2.0s, hide at 2.5s.
            editor.canvas.selected_ids = {1}
            editor._on_canvas_selection([1])
            editor.sub_start_spin.setValue(2.0)
            editor.sub_end_spin.setValue(2.5)
            clip = editor.project.dub_track.clip_by_id(1)
            self.assertEqual((clip.target_start_ms, clip.target_end_ms), (2000, 2500))
            editor._on_playback_pos(1500)
            self.assertFalse(editor.sub_overlay.isVisible())
            editor._on_playback_pos(2200)
            self.assertEqual(editor.sub_overlay.text(), "Xin chào")

            # Undo restores the original window and the overlay follows.
            editor.undo()
            editor.undo()
            editor._on_playback_pos(1500)
            self.assertEqual(editor.sub_overlay.text(), "Xin chào")

            # Toggle off hides it.
            editor.show_sub_chk.setChecked(False)
            self.assertFalse(editor.sub_overlay.isVisible())

            editor.playback.stop()
            editor.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
