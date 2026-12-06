"""_run_ff phải đóng pipe stderr của ffmpeg (Windows báo ResourceWarning: unclosed file)."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from src.modules.video_processing import video_encoder


class RunFfPipeTests(unittest.TestCase):
    def _run(self, code):
        created = []
        real = subprocess.Popen

        def spy(*args, **kwargs):
            created.append(real(*args, **kwargs))
            return created[-1]

        with patch.object(video_encoder.subprocess, "Popen", spy):
            try:
                video_encoder._run_ff([sys.executable, "-c", code])
            finally:
                self.proc = created[0]

    def test_pipe_closed_on_success(self):
        self._run("pass")
        self.assertTrue(self.proc.stderr.closed)

    def test_pipe_closed_on_failure(self):
        with self.assertRaises(RuntimeError):
            self._run("import sys; sys.exit(3)")
        self.assertTrue(self.proc.stderr.closed)

    def test_pipe_closed_when_log_callback_raises(self):
        created = []
        real = subprocess.Popen

        def spy(*args, **kwargs):
            created.append(real(*args, **kwargs))
            return created[-1]

        def boom(_message):
            raise KeyboardInterrupt

        code = "import sys; sys.stderr.write('Duration: 00:00:10.00\\ntime=00:00:01.00\\n')"
        with patch.object(video_encoder.subprocess, "Popen", spy), self.assertRaises(KeyboardInterrupt):
            video_encoder._run_ff([sys.executable, "-c", code], boom)
        self.assertTrue(created[0].stderr.closed)


if __name__ == "__main__":
    unittest.main()
