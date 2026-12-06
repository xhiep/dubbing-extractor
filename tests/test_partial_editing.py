"""U6e-2: ở bản dở, câu ĐÃ có giọng chỉnh bình thường; câu chưa có giọng và thiết lập cả video thì khoá."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QGroupBox

from src.timeline.live_edits import EDITS_FILENAME
from src.timeline.model import Clip, Project, SubtitleItem, Track, load_project, save_project
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor


def make_project(done, total=4):
    """``done`` câu đã có giọng; phụ đề đủ ``total`` câu."""
    clips = [Clip(id=i, raw_audio=f"{i}.wav", start_ms=i * 2000, raw_duration_ms=1000, text=f"câu {i}")
             for i in range(1, done + 1)]
    subs = [SubtitleItem(id=i, start_ms=i * 2000, end_ms=i * 2000 + 1000, text=f"câu {i}",
                         clip_id=i if i <= done else None) for i in range(1, total + 1)]
    return Project(video="", tracks=[Track("A2", "dub", clips)], subtitles=subs)


class PartialEditingTests(unittest.TestCase):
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
        prep = patch.object(te, "MediaPrepWorker", MagicMock())
        prep.start()
        self.addCleanup(prep.stop)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)
        self.editor.load_path(self.partial)

    def clip(self, cid):
        return self.editor.project.dub_track.clip_by_id(cid)

    def sub(self, sid):
        return self.editor.project.subtitle_by_id(sid)

    def select(self, cid):
        self.editor.canvas.selected_ids = {cid}
        self.editor.canvas.selected_sub_ids = set()
        self.editor._populate_inspector(self.clip(cid))

    def next_snapshot(self, done=3):
        save_project(make_project(done), self.partial)
        self.editor.on_partial_timeline(str(self.partial), done, 4)

    def test_dragged_clip_survives_the_next_snapshot(self):
        before = self.partial.read_bytes()
        self.editor._commit_move([1], 300)
        self.assertEqual(self.partial.read_bytes(), before)  # không ghi vào file của lượt đang chạy
        self.next_snapshot()
        self.assertEqual(self.clip(1).start_ms, 2300)
        self.assertEqual(len(self.editor.project.dub_track.clips), 3)

    def test_inspector_speed_volume_mute_and_text(self):
        self.select(1)
        e = self.editor
        e.speed_spin.setValue(1.25)
        e.vol_spin.setValue(50)
        e.mute_clip_chk.setChecked(True)
        e.text_edit.setPlainText("chữ mới")
        self.next_snapshot()
        clip = self.clip(1)
        self.assertEqual((clip.speed, clip.volume, clip.mute, clip.text), (1.25, 0.5, True, "chữ mới"))
        self.assertEqual(self.sub(1).text, "chữ mới")

    def test_split_piece_does_not_collide_with_later_sentences(self):
        self.editor.playback.playhead_ms = 2500
        self.select(1)
        self.editor.split_at_playhead()
        self.next_snapshot(done=4)
        ids = sorted(c.id for c in self.editor.project.dub_track.clips)
        self.assertEqual(ids[:4], [1, 2, 3, 4])
        self.assertEqual(len(ids), 5)

    def test_delete_and_undo(self):
        self.select(2)
        self.editor.delete_selected()
        self.assertIsNone(self.clip(2))
        self.editor.undo()
        self.assertIsNotNone(self.clip(2))
        self.assertFalse((self.out / EDITS_FILENAME).exists())

    def test_unvoiced_subtitle_cannot_be_changed(self):
        e = self.editor
        before = (self.sub(3).start_ms, self.sub(3).end_ms)
        e._commit_sub_move([3], 500)
        e.canvas.selected_sub_ids = {3}
        e.delete_selected()
        e._populate_inspector(None, self.sub(3))
        self.assertEqual((self.sub(3).start_ms, self.sub(3).end_ms), before)
        self.assertFalse(e.sub_text_edit.isEnabled())
        self.assertFalse((self.out / EDITS_FILENAME).exists())
        e._populate_inspector(self.clip(1))
        self.assertTrue(e.sub_text_edit.isEnabled())

    def press(self, rect):
        centre = QPointF(rect.center())
        self.editor.canvas.mousePressEvent(
            QMouseEvent(QEvent.MouseButtonPress, centre, centre, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        return self.editor.canvas._mode

    def test_canvas_drags_voiced_items_only(self):
        canvas = self.editor.canvas
        canvas.resize(1600, 300)
        canvas.set_zoom(0.1)
        canvas.set_scroll_ms(0)
        self.assertEqual(self.press(canvas._clip_rect(self.clip(1))), "move")
        canvas._mode = ""
        self.assertEqual(self.press(canvas._sub_rect(self.sub(1))), "sub_move")
        canvas._mode = ""
        self.assertEqual(self.press(canvas._sub_rect(self.sub(3))), "scrub")

    def test_no_reload_in_the_middle_of_a_drag(self):
        self.editor.canvas._mode = "move"
        self.next_snapshot()
        self.assertEqual(len(self.editor.project.dub_track.clips), 2)

    def test_selection_is_kept_across_snapshots(self):
        self.select(2)
        self.next_snapshot()
        self.assertEqual(self.editor.canvas.selected_ids, {2})

    def test_render_controls_stay_locked_but_the_audio_mix_is_editable(self):
        e = self.editor
        for widget in (e.export_btn, e.cover_group):
            self.assertFalse(widget.isEnabled())
        # U12: mức trộn tiếng (giọng gốc, nhạc, A2, duck, mute/solo A2) chỉnh được ở mọi giai đoạn.
        for widget in (e.a1_vol, e.music_vol, e.a2_vol, e.ducking_chk, e.track_mute_chk, e.track_solo_chk,
                       e.speed_spin, e.vol_spin, e.start_spin, e.text_edit, e.mute_clip_chk, e.regen_btn):
            self.assertTrue(widget.isEnabled())

    def test_original_voice_volume_changes_the_project_and_the_mixer_input(self):
        e = self.editor
        self.assertEqual(e.project.source_volume, 0.0)
        before = self.partial.read_bytes()
        e.a1_vol.setValue(60)
        self.assertAlmostEqual(e.project.source_volume, 0.6)
        self.assertEqual(self.partial.read_bytes(), before)  # vẫn không ghi vào file của lượt đang chạy
        self.assertTrue((self.out / EDITS_FILENAME).exists())

    def test_app_setting_sections_stay_locked_in_a_partial_and_open_after(self):
        # Mở khoá âm lượng không được kéo theo các nhóm thiết lập của cửa sổ chính (che sub, phụ đề...).
        section = QGroupBox("Cài đặt app")
        self.editor.add_inspector_section(section)
        self.editor._apply_read_only_state()
        self.assertFalse(section.isEnabled())
        save_project(make_project(4), self.real)
        self.partial.unlink()
        self.assertTrue(self.editor.load_after_processing(str(self.out)))
        self.assertTrue(section.isEnabled())

    def test_original_voice_becomes_audible_in_the_real_mixer(self):
        import numpy as np
        e = self.editor
        e.mixer.source_audio = np.full((4800, e.mixer.channels), 0.5, dtype=np.float32)
        self.assertEqual(float(np.abs(e.mixer.render_chunk(0, 480)).max()), 0.0)  # mặc định: giọng gốc tắt
        e.a1_vol.setValue(60)
        self.assertAlmostEqual(float(e.mixer.render_chunk(0, 480).max()), 0.3, places=4)  # 0.5 * 0.6

    def test_original_voice_volume_survives_the_next_snapshot(self):
        e = self.editor
        e.a1_vol.setValue(60)
        e.music_vol.setValue(30)
        e.a2_vol.setValue(150)
        e.ducking_chk.setChecked(True)
        e.track_mute_chk.setChecked(True)
        self.next_snapshot()
        project = e.project
        self.assertEqual((project.source_volume, project.music_volume, project.dub_volume), (0.6, 0.3, 1.5))
        self.assertTrue(project.ducking)
        self.assertTrue(project.dub_track.mute)
        self.assertEqual((e.a1_vol.value(), e.music_vol.value(), e.a2_vol.value()), (60, 30, 150))
        self.assertTrue(e.a1_vol.isEnabled())

    def test_original_voice_volume_reaches_the_real_timeline_when_the_run_finishes(self):
        self.editor.a1_vol.setValue(60)
        save_project(make_project(4), self.real)
        self.partial.unlink()
        self.assertTrue(self.editor.load_after_processing(str(self.out)))
        self.assertAlmostEqual(self.editor.project.source_volume, 0.6)
        saved = load_project(self.real, backup_v1=False)[0]
        self.assertAlmostEqual(saved.source_volume, 0.6)
        self.assertFalse((self.out / EDITS_FILENAME).exists())

    def test_returning_the_slider_to_its_start_value_drops_the_edit_file(self):
        self.editor.a1_vol.setValue(60)
        self.assertTrue((self.out / EDITS_FILENAME).exists())
        self.editor.a1_vol.setValue(0)
        self.assertFalse((self.out / EDITS_FILENAME).exists())

    def test_finished_run_keeps_edits_and_consumes_the_edit_file(self):
        self.editor._commit_move([1], 300)
        save_project(make_project(4), self.real)  # kể cả khi sửa sau lúc bản thật đã ghi
        self.partial.unlink()
        self.assertTrue(self.editor.load_after_processing(str(self.out)))
        self.assertEqual(self.clip(1).start_ms, 2300)
        self.assertEqual(load_project(self.real, backup_v1=False)[0].dub_track.clip_by_id(1).start_ms, 2300)
        self.assertFalse((self.out / EDITS_FILENAME).exists())
        self.assertTrue(self.editor.export_btn.isEnabled())
        self.assertTrue(self.editor.a1_vol.isEnabled())

    def test_old_real_timeline_does_not_consume_edits_while_a_run_is_unfinished(self):
        self.editor._commit_move([1], 300)
        save_project(make_project(4), self.real)
        self.editor.load_path(self.real)  # bản thật CŨ, bản dở vẫn còn
        self.assertTrue((self.out / EDITS_FILENAME).exists())
        self.assertEqual(self.clip(1).start_ms, 2000)


if __name__ == "__main__":
    unittest.main()
