import json
import tempfile
import unittest
from pathlib import Path

from src.timeline.model import Project, load_project, save_project


def _dict(**extra):
    base = {"version": 2, "video": "video_goc.mp4", "tracks": [{"id": "A2", "type": "dub", "clips": []}], "subtitles": []}
    base.update(extra)
    return base


class ProjectVideoSpeedTests(unittest.TestCase):
    def test_old_file_has_no_override(self):
        project = Project.from_dict(_dict())
        self.assertIsNone(project.video_speed)

    def test_old_file_serialises_without_the_key(self):
        # Chưa chỉnh thì không ghi khoá mới: file cũ ghi lại y hệt, bản cũ của app vẫn đọc được.
        self.assertNotIn("video_speed", Project.from_dict(_dict()).to_dict())

    def test_round_trip(self):
        project = Project.from_dict(_dict(video_speed=1.25))
        self.assertEqual(project.video_speed, 1.25)
        self.assertEqual(project.to_dict()["video_speed"], 1.25)
        self.assertEqual(Project.from_dict(project.to_dict()).video_speed, 1.25)

    def test_one_is_kept_as_a_real_choice(self):
        project = Project.from_dict(_dict(video_speed=1.0))
        self.assertEqual(project.video_speed, 1.0)
        self.assertEqual(project.to_dict()["video_speed"], 1.0)

    def test_values_are_clamped_on_load(self):
        self.assertEqual(Project.from_dict(_dict(video_speed=99)).video_speed, 4.0)
        self.assertEqual(Project.from_dict(_dict(video_speed=0.01)).video_speed, 0.5)
        self.assertEqual(Project.from_dict(_dict(video_speed="abc")).video_speed, 1.0)

    def test_value_assigned_in_memory_is_clamped_on_save(self):
        project = Project.from_dict(_dict())
        project.video_speed = 9.0  # ô UI gán thẳng vào project
        self.assertEqual(project.to_dict()["video_speed"], 4.0)

    def test_explicit_null_means_not_set(self):
        project = Project.from_dict(_dict(video_speed=None))
        self.assertIsNone(project.video_speed)
        self.assertNotIn("video_speed", project.to_dict())

    def test_on_disk_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dub_timeline.json"
            save_project(Project.from_dict(_dict(video_speed=0.75)), path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["video_speed"], 0.75)
            loaded, _migrated = load_project(path, backup_v1=False)
            self.assertEqual(loaded.video_speed, 0.75)

    def test_other_fields_untouched(self):
        project = Project.from_dict(_dict(video_speed=1.5, source_volume=0.4, ducking=True))
        out = project.to_dict()
        self.assertEqual((out["source_volume"], out["ducking"], out["video"]), (0.4, True, "video_goc.mp4"))


if __name__ == "__main__":
    unittest.main()
