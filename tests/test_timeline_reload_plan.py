"""U5d-3: xử lý xong thì tab Biên tập phải nạp timeline mới (không để người dùng xuất nhầm bản cũ)."""
import tempfile
import unittest
from pathlib import Path

from src.utils.timeline_locator import plan_timeline_reload


class PlanTimelineReloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def folder(self, name, timeline=True):
        folder = self.root / name
        folder.mkdir()
        if timeline:
            (folder / "dub_timeline.json").write_text("{}", encoding="utf-8")
        return folder

    def test_no_output_or_no_timeline_does_nothing(self):
        for output in ("", None, str(self.folder("khong_long_tieng", timeline=False))):
            self.assertEqual(plan_timeline_reload(output, None), (None, False), output)

    def test_nothing_open_loads_new_timeline(self):
        new = self.folder("moi")
        self.assertEqual(plan_timeline_reload(str(new), None), (new / "dub_timeline.json", False))

    def test_other_project_open_is_saved_before_switching(self):
        old, new = self.folder("cu"), self.folder("moi")
        self.assertEqual(plan_timeline_reload(str(new), old / "dub_timeline.json"), (new / "dub_timeline.json", True))

    def test_same_file_rewritten_must_not_be_overwritten_by_the_stale_editor(self):
        same = self.folder("cung")
        self.assertEqual(plan_timeline_reload(str(same), same / "dub_timeline.json"), (same / "dub_timeline.json", False))


if __name__ == "__main__":
    unittest.main()
