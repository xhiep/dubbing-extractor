import unittest

from src.timeline.commands import make_edit_clip_command
from src.timeline.model import Clip
from src.timeline.subtitles import subtitle_at


def _clip(cid, start, end, text):
    return Clip(
        id=cid, raw_audio=f"seg_{cid:04d}_raw.wav", start_ms=start, raw_duration_ms=max(1, end - start),
        target_start_ms=start, target_end_ms=end, text=text,
    )


class SubtitleAtTests(unittest.TestCase):
    def test_inside_window_only(self):
        clips = [_clip(1, 1000, 2000, "một"), _clip(2, 3000, 4000, "hai")]
        self.assertEqual(subtitle_at(clips, 999), "")
        self.assertEqual(subtitle_at(clips, 1000), "một")
        self.assertEqual(subtitle_at(clips, 1999), "một")
        self.assertEqual(subtitle_at(clips, 2000), "")
        self.assertEqual(subtitle_at(clips, 3500), "hai")

    def test_overlap_prefers_latest_start(self):
        clips = [_clip(1, 1000, 3000, "cũ"), _clip(2, 2000, 4000, "mới")]
        self.assertEqual(subtitle_at(clips, 1500), "cũ")
        self.assertEqual(subtitle_at(clips, 2500), "mới")

    def test_blank_text_is_hidden(self):
        self.assertEqual(subtitle_at([_clip(1, 0, 1000, "   ")], 500), "")

    def test_edit_command_changes_display_window_and_undo(self):
        clip = _clip(1, 1000, 2000, "x")
        cmd = make_edit_clip_command(clip, target_start_ms=1500, target_end_ms=2600)
        cmd.apply()
        self.assertEqual(subtitle_at([clip], 1200), "")
        self.assertEqual(subtitle_at([clip], 2500), "x")
        cmd.revert()
        self.assertEqual(subtitle_at([clip], 1200), "x")
        self.assertEqual(subtitle_at([clip], 2500), "")


if __name__ == "__main__":
    unittest.main()
