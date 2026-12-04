import os
import tempfile
import unittest
from pathlib import Path

from src.utils.timeline_locator import (
    MISSING_TIMELINE_MESSAGE,
    MISSING_TIMELINE_SHORT,
    NO_OUTPUT_MESSAGE,
    NO_OUTPUT_SHORT,
    TIMELINE_FILENAME,
    locate_dub_timeline,
)


class LocateDubTimelineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_run(self, name: str, *, timeline: bool, mtime: int = 0) -> Path:
        run = self.root / name
        run.mkdir()
        (run / "file_sub_viet.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
        if timeline:
            (run / TIMELINE_FILENAME).write_text("{}", encoding="utf-8")
        if mtime:
            os.utime(run, (mtime, mtime))
        return run

    def test_no_output_dir(self):
        result = locate_dub_timeline("", self.root)
        self.assertFalse(result.found)
        self.assertEqual(result.message, NO_OUTPUT_MESSAGE)
        self.assertEqual(result.short, NO_OUTPUT_SHORT)
        self.assertIsNone(result.searched)

    def test_timeline_exists(self):
        run = self._make_run("run1", timeline=True)
        result = locate_dub_timeline(str(run), self.root)
        self.assertTrue(result.found)
        self.assertEqual(result.path, run / TIMELINE_FILENAME)

    def test_missing_timeline_explains_enable_dub_and_path(self):
        run = self._make_run("run1", timeline=False)
        result = locate_dub_timeline(str(run), self.root)
        self.assertFalse(result.found)
        self.assertIn(MISSING_TIMELINE_MESSAGE, result.message)
        self.assertIn(str(run / TIMELINE_FILENAME), result.message)
        self.assertIsNone(result.other_with_timeline)
        self.assertEqual(result.short, MISSING_TIMELINE_SHORT)
        self.assertLess(len(result.short), 40)

    def test_missing_timeline_mentions_other_run_that_has_one(self):
        older = self._make_run("older", timeline=True, mtime=1_000_000)
        newest = self._make_run("newest", timeline=False, mtime=2_000_000)
        result = locate_dub_timeline(str(newest), self.root)
        self.assertFalse(result.found)
        self.assertEqual(result.other_with_timeline, older)
        self.assertIn(str(older), result.message)

    def test_does_not_silently_switch_to_other_run(self):
        self._make_run("older", timeline=True, mtime=1_000_000)
        newest = self._make_run("newest", timeline=False, mtime=2_000_000)
        result = locate_dub_timeline(str(newest), self.root)
        self.assertIsNone(result.path)

    def test_output_root_missing_does_not_crash(self):
        run = self._make_run("run1", timeline=False)
        result = locate_dub_timeline(str(run), self.root / "does-not-exist")
        self.assertFalse(result.found)
        self.assertIn(MISSING_TIMELINE_MESSAGE, result.message)


if __name__ == "__main__":
    unittest.main()
