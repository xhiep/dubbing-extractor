import unittest

from src.timeline.autofit import autofit_clip
from src.timeline.commands import Command, CommandStack
from src.timeline.model import Clip, Project
from src.timeline.snapping import snap_ms


class TimelineDomainTests(unittest.TestCase):
    def test_round_trip_and_autofit(self):
        project = Project.from_dict({"video": "v.mp4", "tracks": [{"id": "A2", "clips": [{"id": 1, "raw_audio": "a.wav", "raw_duration_ms": 2000, "target": {"start_ms": 0, "end_ms": 1000}}]}]})
        clip = project.tracks[0].clips[0]
        self.assertTrue(autofit_clip(clip, 1000, 3500))
        self.assertEqual(Project.from_dict(project.to_dict()).tracks[0].clips[0].start_ms, 1000)
    def test_commands_and_snap(self):
        value = [1]; stack = CommandStack(); stack.execute(Command(lambda: value.__setitem__(0, 2), lambda: value.__setitem__(0, 1))); stack.undo(); self.assertEqual(value[0], 1); stack.redo(); self.assertEqual(value[0], 2); self.assertEqual(snap_ms(1030, [1000]), 1000)


if __name__ == "__main__": unittest.main()
