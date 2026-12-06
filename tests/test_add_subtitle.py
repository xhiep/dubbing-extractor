"""Y1a: lệnh thêm phụ đề tay vào S1 (có undo/redo)."""
import unittest

from src.timeline.commands import CommandStack, make_add_subtitle_command
from src.timeline.model import MIN_SUBTITLE_DURATION_MS, Project, SubtitleItem


def _project():
    p = Project(video="v.mp4")
    p.subtitles = [SubtitleItem(id=1, start_ms=1000, end_ms=2000, text="một"),
                   SubtitleItem(id=7, start_ms=5000, end_ms=6000, text="bảy")]
    return p


class AddSubtitleTests(unittest.TestCase):
    def test_adds_with_fresh_id_and_no_clip(self):
        p, out, stack = _project(), [], CommandStack()
        stack.execute(make_add_subtitle_command(p, 3000, 4500, "mới", out=out))
        self.assertEqual(len(p.subtitles), 3)
        sub = out[0]
        self.assertEqual((sub.id, sub.start_ms, sub.end_ms, sub.text, sub.clip_id), (8, 3000, 4500, "mới", None))
        self.assertIs(p.subtitle_by_id(8), sub)

    def test_undo_removes_and_redo_restores_same_id(self):
        p, out, stack = _project(), [], CommandStack()
        stack.execute(make_add_subtitle_command(p, 3000, 4500, "mới", out=out))
        first = out[0]
        stack.undo()
        self.assertEqual([s.id for s in p.subtitles], [1, 7])
        stack.redo()
        self.assertEqual(len(p.subtitles), 3)
        self.assertIs(p.subtitle_by_id(8), first)

    def test_too_short_end_is_extended_and_negative_start_clamped(self):
        p, out = _project(), []
        make_add_subtitle_command(p, -50, 0, "x", out=out).apply()
        sub = out[0]
        self.assertEqual(sub.start_ms, 0)
        self.assertGreaterEqual(sub.end_ms - sub.start_ms, MIN_SUBTITLE_DURATION_MS)


if __name__ == "__main__":
    unittest.main()
