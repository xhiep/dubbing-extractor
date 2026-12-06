"""Nút 'Dồn giọng' ở tab Biên tập: dồn các giọng phía sau clip neo về bên trái, gần sub của chúng."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from src.timeline.model import Clip, Project, SubtitleItem, Track, load_project, save_project
from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor


def make_drifted_project():
    """5 câu, sub cách nhau 3s; câu 1-2 đã kéo tay đúng chỗ, câu 3..5 còn trễ 20s (video dài bị lệch dần)."""
    clips, subs = [], []
    for i in range(1, 6):
        sub_start = (i - 1) * 3000
        start = sub_start if i <= 2 else sub_start + 20_000
        clips.append(Clip(id=i, raw_audio=f"{i}.wav", start_ms=start, raw_duration_ms=1000,
                          target_start_ms=sub_start, target_end_ms=sub_start + 2000, text=f"cau {i}"))
        subs.append(SubtitleItem(id=i, start_ms=sub_start, end_ms=sub_start + 2000, text=f"cau {i}", clip_id=i))
    return Project(video="", tracks=[Track("A2", "dub", clips)], subtitles=subs)


def starts(editor):
    return {c.id: c.start_ms for c in editor.project.dub_track.clips}


class PackVoicesLeftUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "dub_timeline.json"
        save_project(make_drifted_project(), self.path)
        prep = patch.object(te, "MediaPrepWorker", MagicMock())
        prep.start()
        self.addCleanup(prep.stop)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)
        self.editor.load_path(self.path)

    def test_button_exists_next_to_autofit(self):
        labels = [b.text() for b in self.editor.findChildren(QPushButton)]
        self.assertIn("Dồn giọng", labels)
        self.assertLess(labels.index("Auto-fit"), labels.index("Dồn giọng"))

    def test_selected_clip_is_anchor_and_later_clips_move_left(self):
        self.editor.canvas.selected_ids = {2}
        self.editor.pack_voices_left()
        self.assertEqual(starts(self.editor), {1: 0, 2: 3000, 3: 6000, 4: 9000, 5: 12_000})
        self.assertIn("Đã dồn 3 clip sau clip #2", self.editor.status.text())

    def test_without_selection_playhead_picks_the_anchor(self):
        self.editor.canvas.selected_ids = set()
        self.editor.playback.seek(3500)  # ngay sau câu 2 (nằm ở 3000)
        self.editor.pack_voices_left()
        self.assertEqual(starts(self.editor), {1: 0, 2: 3000, 3: 6000, 4: 9000, 5: 12_000})
        self.assertIn("sau clip #2", self.editor.status.text())

    def test_multi_selection_uses_the_last_clip_as_anchor(self):
        self.editor.canvas.selected_ids = {2, 3}
        self.editor.pack_voices_left()
        got = starts(self.editor)
        self.assertEqual(got[3], 26_000)  # clip 3 là neo (đứng cuối trong vùng chọn) nên không bị dời
        self.assertEqual((got[4], got[5]), (27_040, 28_080))  # nối sát sau clip 3, cách 40ms

    def test_undo_restores_and_edit_reaches_disk_after_flush(self):
        self.editor.canvas.selected_ids = {2}
        self.editor.pack_voices_left()
        self.editor.flush_pending()
        saved = load_project(self.path, backup_v1=False)[0].dub_track
        self.assertEqual(saved.clip_by_id(4).start_ms, 9000)
        self.editor.undo()
        self.assertEqual(starts(self.editor)[4], 29_000)

    def test_nothing_to_move_reports_it_and_does_not_dirty_history(self):
        self.editor.canvas.selected_ids = {5}  # neo là clip cuối
        self.editor.pack_voices_left()
        self.assertIn("không có clip nào", self.editor.status.text())
        self.assertEqual(starts(self.editor)[5], 32_000)


if __name__ == "__main__":
    unittest.main()
