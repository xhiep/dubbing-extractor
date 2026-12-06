import os
import tempfile
import unittest
from pathlib import Path

from src.utils.timeline_locator import (
    MISSING_TIMELINE_MESSAGE,
    MISSING_TIMELINE_SHORT,
    NO_OUTPUT_MESSAGE,
    NO_OUTPUT_SHORT,
    PARTIAL_FILENAME,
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


class LocatePartialTimelineTests(unittest.TestCase):
    """U6c: tab Biên tập mở được bản dở (dub_timeline.partial.json) khi chưa có bản thật."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.run = self.root / "run1"
        self.run.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_partial_filename_is_separate_from_real_one(self):
        self.assertEqual(PARTIAL_FILENAME, "dub_timeline.partial.json")
        self.assertNotEqual(PARTIAL_FILENAME, TIMELINE_FILENAME)

    def test_only_partial_is_found_and_flagged(self):
        (self.run / PARTIAL_FILENAME).write_text("{}", encoding="utf-8")
        result = locate_dub_timeline(str(self.run), self.root)
        self.assertTrue(result.found)
        self.assertEqual(result.path, self.run / PARTIAL_FILENAME)
        self.assertTrue(result.is_partial)
        self.assertEqual(result.message, "")

    def test_real_timeline_wins_over_partial(self):
        (self.run / PARTIAL_FILENAME).write_text("{}", encoding="utf-8")
        (self.run / TIMELINE_FILENAME).write_text("{}", encoding="utf-8")
        result = locate_dub_timeline(str(self.run), self.root)
        self.assertEqual(result.path, self.run / TIMELINE_FILENAME)
        self.assertFalse(result.is_partial)

    def test_real_timeline_is_not_flagged_partial(self):
        (self.run / TIMELINE_FILENAME).write_text("{}", encoding="utf-8")
        result = locate_dub_timeline(str(self.run), self.root)
        self.assertFalse(result.is_partial)

    def test_neither_file_keeps_old_message(self):
        result = locate_dub_timeline(str(self.run), self.root)
        self.assertFalse(result.found)
        self.assertFalse(result.is_partial)
        self.assertIn(MISSING_TIMELINE_MESSAGE, result.message)
        self.assertIn(str(self.run / TIMELINE_FILENAME), result.message)

    def test_partial_in_other_run_is_not_used(self):
        other = self.root / "other"
        other.mkdir()
        (other / PARTIAL_FILENAME).write_text("{}", encoding="utf-8")
        result = locate_dub_timeline(str(self.run), self.root)
        self.assertFalse(result.found)

    def test_audio_dubber_writes_the_name_the_locator_reads(self):
        from src.modules.tts.audio_dubber import PARTIAL_TIMELINE_NAME
        self.assertEqual(PARTIAL_TIMELINE_NAME, PARTIAL_FILENAME)


if __name__ == "__main__":
    unittest.main()
