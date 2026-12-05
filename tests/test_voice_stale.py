"""U4c: nhớ chữ đã dùng để tạo giọng, biết clip nào đang dùng giọng cũ."""
import unittest

from src.timeline.commands import make_edit_clip_command, make_split_clip_command
from src.timeline.model import Clip, Track


def clip(**over):
    base = dict(id=1, raw_audio="a.wav", start_ms=0, raw_duration_ms=4000, text="Xin chào", voice_text="Xin chào")
    base.update(over)
    return Clip(**base)


class VoiceStaleTests(unittest.TestCase):
    def test_edit_marks_stale_and_undo_clears_it(self):
        item = clip()
        command = make_edit_clip_command(item, text="Chào bạn")
        command.apply()
        self.assertTrue(item.voice_stale)
        command.revert()
        self.assertFalse(item.voice_stale)

    def test_whitespace_only_change_is_not_stale(self):
        self.assertFalse(clip(text="  Xin   chào\n").voice_stale)

    def test_old_timeline_without_voice_text_is_not_flagged(self):
        item = Clip.from_dict({"id": 1, "raw_audio": "a.wav", "start_ms": 0, "raw_duration_ms": 100, "text": "A"})
        self.assertFalse(item.voice_stale)
        self.assertNotIn("voice_text", item.to_dict())

    def test_voice_text_survives_save_load_and_clone(self):
        item = clip(text="Chào bạn")
        for copy in (Clip.from_dict(item.to_dict()), item.clone()):
            self.assertEqual(copy.voice_text, "Xin chào")
            self.assertTrue(copy.voice_stale)

    def test_both_halves_of_a_split_remember_the_voice_text(self):
        track = Track(id="A2", type="dub", clips=[clip()])
        make_split_clip_command(track, 1, 2000).apply()
        self.assertEqual([c.voice_text for c in track.clips], ["Xin chào", "Xin chào"])


if __name__ == "__main__":
    unittest.main()
