"""ProPainter chạy với cwd = thư mục ProPainter, nên mọi đường dẫn truyền vào phải tuyệt đối."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.modules.video_processing import propainter_runner as pr


class AbsolutePathTests(unittest.TestCase):
    def test_cli_paths_are_absolute_even_when_inputs_are_relative(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            pp = root / "tools" / "ProPainter"
            pp.mkdir(parents=True)
            (pp / "inference_propainter.py").write_text("")
            work = root / "output" / "job"
            (work / "r0" / "in").mkdir(parents=True)
            (work / "r0" / "in" / "000000.png").write_bytes(b"x")
            (work / "mask.png").write_bytes(b"x")
            seen = {}

            def fake_run(cmd, cwd=None, **kw):
                seen["cmd"], seen["cwd"] = cmd, cwd
                return mock.Mock(returncode=1, stdout="", stderr="stop")

            old = os.getcwd()
            os.chdir(root)
            try:
                runner = pr.ProPainterRunner(Path("tools/ProPainter"), python_exe=Path("py.exe"))
                with mock.patch.object(pr.subprocess, "run", fake_run):
                    with self.assertRaises(RuntimeError):
                        runner(Path("output/job/r0/in"), Path("output/job/mask.png"),
                               Path("output/job/r0/out"), 464, 88)
            finally:
                os.chdir(old)
            cmd = seen["cmd"]
            for flag in ("--video", "--mask", "--output"):
                value = cmd[cmd.index(flag) + 1]
                self.assertTrue(os.path.isabs(value), f"{flag} không tuyệt đối: {value}")
            self.assertTrue(os.path.isabs(cmd[1]))


if __name__ == "__main__":
    unittest.main()
