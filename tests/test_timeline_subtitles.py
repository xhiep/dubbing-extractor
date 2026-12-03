import unittest

from src.timeline.commands import (
    CommandStack,
    make_delete_subtitles_command,
    make_edit_subtitle_command,
    make_move_subtitles_command,
    make_split_subtitle_command,
    make_trim_subtitle_command,
)
from src.timeline.model import Clip, Project, SubtitleItem, Track
from src.timeline.snapping import collect_snap_points, snap_clip_move
from src.timeline.subtitles import find_overlapping_subtitle_ids, subtitle_at


def _sub(sid, start, end, text, clip_id=None):
    return SubtitleItem(id=sid, start_ms=start, end_ms=end, text=text, clip_id=clip_id)


class SubtitleAtTests(unittest.TestCase):
    def test_inside_window_only(self):
        subs = [_sub(1, 1000, 2000, "một"), _sub(2, 3000, 4000, "hai")]
        self.assertEqual(subtitle_at(subs, 999), "")
        self.assertEqual(subtitle_at(subs, 1000), "một")
        self.assertEqual(subtitle_at(subs, 1999), "một")
        self.assertEqual(subtitle_at(subs, 2000), "")
        self.assertEqual(subtitle_at(subs, 3500), "hai")

    def test_overlap_prefers_latest_start(self):
        subs = [_sub(1, 1000, 3000, "cũ"), _sub(2, 2000, 4000, "mới")]
        self.assertEqual(subtitle_at(subs, 1500), "cũ")
        self.assertEqual(subtitle_at(subs, 2500), "mới")
        self.assertEqual(find_overlapping_subtitle_ids(subs), {1, 2})

    def test_blank_text_is_hidden(self):
        self.assertEqual(subtitle_at([_sub(1, 0, 1000, "   ")], 500), "")

    def test_subtitle_commands_move_trim_edit_split_delete_undo_redo(self):
        c1 = Clip(id=1, raw_audio="s1.wav", start_ms=1000, raw_duration_ms=1000, target_start_ms=1000, target_end_ms=2000, text="cũ 1")
        c2 = Clip(id=2, raw_audio="s2.wav", start_ms=3000, raw_duration_ms=1000, target_start_ms=3000, target_end_ms=4000, text="cũ 2")
        s1 = _sub(1, 1000, 2000, "cũ 1", clip_id=1)
        s2 = _sub(2, 3000, 4000, "cũ 2", clip_id=2)
        project = Project(video="v.mp4", tracks=[Track(id="A2", type="dub", clips=[c1, c2])], subtitles=[s1, s2])
        stack = CommandStack()

        # 1. Move + anti-overlap push (moving s1 to 2500..3500 pushes s2 to 3500..4500)
        stack.execute(make_move_subtitles_command(project, [1], 1500, ripple=False))
        self.assertEqual((s1.start_ms, s1.end_ms), (2500, 3500))
        self.assertEqual((s2.start_ms, s2.end_ms), (3500, 4500))
        self.assertEqual((c1.start_ms, c1.target_start_ms, c1.target_end_ms), (1000, 1000, 2000))
        stack.undo()
        self.assertEqual((s1.start_ms, s1.end_ms, s2.start_ms, s2.end_ms), (1000, 2000, 3000, 4000))

        # 2. Multi-select move + ripple
        stack.execute(make_move_subtitles_command(project, [1, 2], 500, ripple=True))
        self.assertEqual((s1.start_ms, s1.end_ms, s2.start_ms, s2.end_ms), (1500, 2500, 3500, 4500))
        stack.undo()

        # 3. Trim left/right respects min 100ms & neighbour clamp
        stack.execute(make_trim_subtitle_command(project, s1, 1950, 2000))
        self.assertEqual((s1.start_ms, s1.end_ms), (1900, 2000))
        stack.undo()
        stack.execute(make_trim_subtitle_command(project, s1, 1000, 3500))
        self.assertEqual((s1.start_ms, s1.end_ms), (1000, 3000))
        stack.undo()

        # 4. Edit text syncs linked Clip.text + undo
        stack.execute(make_edit_subtitle_command(project, s1, start_ms=1200, end_ms=2400, text="mới 1"))
        self.assertEqual((s1.start_ms, s1.end_ms, s1.text), (1200, 2400, "mới 1"))
        self.assertEqual(c1.text, "mới 1")
        self.assertEqual((c1.target_start_ms, c1.target_end_ms), (1000, 2000))
        self.assertEqual(subtitle_at(project.subtitles, 1100), "")
        self.assertEqual(subtitle_at(project.subtitles, 2300), "mới 1")
        stack.undo()
        self.assertEqual((s1.start_ms, s1.end_ms, s1.text, c1.text), (1000, 2000, "cũ 1", "cũ 1"))

        # 5. Split + delete + undo/redo
        split_cmd = make_split_subtitle_command(project, 1, 1500)
        self.assertIsNotNone(split_cmd)
        stack.execute(split_cmd)
        self.assertEqual(len(project.subtitles), 3)
        self.assertEqual((project.subtitles[0].start_ms, project.subtitles[0].end_ms), (1000, 1500))
        self.assertEqual((project.subtitles[1].start_ms, project.subtitles[1].end_ms), (1500, 2000))
        stack.undo()
        self.assertEqual(len(project.subtitles), 2)
        stack.redo()
        self.assertEqual(len(project.subtitles), 3)

        del_cmd = make_delete_subtitles_command(project, [1])
        stack.execute(del_cmd)
        self.assertEqual(len(project.subtitles), 2)
        stack.undo()
        self.assertEqual(len(project.subtitles), 3)

    def test_snapping_collects_subtitle_boundaries(self):
        c1 = Clip(id=1, raw_audio="s1.wav", start_ms=1000, raw_duration_ms=1000, text="a")
        s1 = _sub(1, 1000, 2000, "a", clip_id=1)
        s2 = _sub(2, 4200, 5000, "b", clip_id=None)
        project = Project(video="v.mp4", tracks=[Track(id="A2", type="dub", clips=[c1])], subtitles=[s1, s2])
        pts = collect_snap_points(project, playhead_ms=2750, exclude_subtitle_ids={1})
        self.assertIn(2750, pts)
        self.assertIn(4200, pts)
        self.assertIn(5000, pts)
        snapped, guide = snap_clip_move(4160, 500, pts, threshold_ms=80)
        self.assertEqual((snapped, guide), (4200, 4200))


if __name__ == "__main__":
    unittest.main()
