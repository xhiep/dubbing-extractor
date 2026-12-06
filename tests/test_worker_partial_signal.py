"""U6d-1: Worker chuyển bản timeline dở (partial_cb của process_video) thành tín hiệu Qt."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src import qt_app  # noqa: E402


class WorkerPartialSignalTests(unittest.TestCase):
    def _run(self, fake_process):
        worker = qt_app.Worker({"source_input": "x"})
        got = {"partial": [], "done": [], "failed": []}
        worker.partial.connect(lambda p, d, t: got["partial"].append((p, d, t)))
        worker.done.connect(got["done"].append)
        worker.failed.connect(got["failed"].append)
        with patch.object(qt_app, "process_video", side_effect=fake_process):
            worker._run()
        return got

    def test_partial_callback_is_forwarded_as_signal(self):
        def fake(log_cb=None, partial_cb=None, preview_cb=None, **options):
            self.assertIsNotNone(partial_cb, "Worker phải truyền partial_cb vào process_video")
            partial_cb(Path("out") / "dub_timeline.partial.json", 50, 120)
            return "out"

        got = self._run(fake)
        self.assertEqual(got["partial"], [(str(Path("out") / "dub_timeline.partial.json"), 50, 120)])
        self.assertEqual(got["done"], ["out"])
        self.assertEqual(got["failed"], [])

    def test_options_still_reach_process_video(self):
        seen = {}

        def fake(log_cb=None, partial_cb=None, preview_cb=None, **options):
            seen.update(options)
            return "out"

        self._run(fake)
        self.assertEqual(seen, {"source_input": "x"})


if __name__ == "__main__":
    unittest.main()
