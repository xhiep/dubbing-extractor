"""Y1b: tạo clip giọng cho phụ đề chưa có giọng (sub thêm tay)."""
import unittest

from src.timeline.commands import CommandStack, make_attach_voice_clip_command
from src.timeline.model import Clip, Project, SubtitleItem, Track


def _project():
    p = Project(video="v.mp4", tracks=[Track(id="A2", type="dub", clips=[
        Clip(id=4, raw_audio="a.wav", start_ms=0, raw_duration_ms=1000, text="cũ")])])
    p.subtitles = [SubtitleItem(id=1, start_ms=0, end_ms=1000, text="cũ", clip_id=4),
                   SubtitleItem(id=2, start_ms=8000, end_ms=10500, text="sub tay")]
    return p


class AttachVoiceClipTests(unittest.TestCase):
    def test_creates_clip_on_sub_window_and_links(self):
        p, out, stack = _project(), [], CommandStack()
        cmd = make_attach_voice_clip_command(p, 2, "seg_new.wav", 1800, "sub tay", out=out)
        stack.execute(cmd)
        clip = out[0]
        self.assertEqual(clip.id, 5)
        self.assertEqual((clip.start_ms, clip.target_start_ms, clip.target_end_ms), (8000, 8000, 10500))
        self.assertEqual((clip.text, clip.voice_text, clip.raw_audio, clip.raw_duration_ms), ("sub tay", "sub tay", "seg_new.wav", 1800))
        self.assertEqual(p.subtitle_by_id(2).clip_id, 5)
        self.assertIs(p.dub_track.clip_by_id(5), clip)
        self.assertEqual(p.subtitle_for_clip(5).id, 2)

    def test_undo_removes_clip_and_unlinks_redo_restores(self):
        p, out, stack = _project(), [], CommandStack()
        stack.execute(make_attach_voice_clip_command(p, 2, "n.wav", 1000, "sub tay", out=out))
        stack.undo()
        self.assertIsNone(p.dub_track.clip_by_id(5))
        self.assertIsNone(p.subtitle_by_id(2).clip_id)
        self.assertEqual(len(p.dub_track.clips), 1)
        stack.redo()
        self.assertIs(p.dub_track.clip_by_id(5), out[0])
        self.assertEqual(p.subtitle_by_id(2).clip_id, 5)

    def test_refuses_when_sub_already_has_live_clip_or_missing(self):
        p = _project()
        self.assertIsNone(make_attach_voice_clip_command(p, 1, "n.wav", 1000))
        self.assertIsNone(make_attach_voice_clip_command(p, 99, "n.wav", 1000))

    def test_dangling_clip_id_is_treated_as_no_clip(self):
        p = _project()
        p.subtitle_by_id(2).clip_id = 77  # clip đã bị xoá
        cmd = make_attach_voice_clip_command(p, 2, "n.wav", 1000, "x")
        self.assertIsNotNone(cmd)
        cmd.apply()
        self.assertNotEqual(p.subtitle_by_id(2).clip_id, 77)
        cmd.revert()
        self.assertEqual(p.subtitle_by_id(2).clip_id, 77)


if __name__ == "__main__":
    unittest.main()
