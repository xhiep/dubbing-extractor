"""OpenCV trên Windows không đọc được ảnh nằm trong đường dẫn có ký tự không-ASCII
(vd tên thư mục output tiếng Trung) -> ProPainter phải chạy trên thư mục tạm ASCII."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.modules.video_processing import propainter_runner as pr


class AsciiStageTests(unittest.TestCase):
    def test_command_uses_ascii_paths_and_results_come_back(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            pp = root / "tools" / "ProPainter"
            pp.mkdir(parents=True)
            (pp / "inference_propainter.py").write_text("")
            job = root / "output" / "《我的两只猫》_1617" / "inpaint_x" / "r0_t0"
            (job / "in").mkdir(parents=True)
            for i in range(3):
                (job / "in" / f"{i:06d}.png").write_bytes(b"a%d" % i)
            mask = job.parent / "mask_r0_t0.png"
            mask.write_bytes(b"m")
            seen = {}

            def fake_run(cmd, cwd=None, **kw):
                seen["cmd"] = cmd
                v = Path(cmd[cmd.index("--video") + 1])
                m = Path(cmd[cmd.index("--mask") + 1])
                o = Path(cmd[cmd.index("--output") + 1])
                seen["inputs_exist"] = (len(list(v.glob("*.png"))), m.is_file())
                frames = o / "in" / "frames"
                frames.mkdir(parents=True)
                for p in sorted(v.glob("*.png")):
                    (frames / p.name).write_bytes(b"out-" + p.read_bytes())
                return mock.Mock(returncode=0, stdout="", stderr="")

            runner = pr.ProPainterRunner(pp, python_exe=Path("py.exe"))
            out = job / "out"
            with mock.patch.object(pr.subprocess, "run", fake_run):
                runner(job / "in", mask, out, 464, 88)
            for flag in ("--video", "--mask", "--output"):
                value = seen["cmd"][seen["cmd"].index(flag) + 1]
                self.assertTrue(value.isascii(), f"{flag} có ký tự không-ASCII: {value}")
            self.assertEqual(seen["inputs_exist"], (3, True))
            self.assertEqual(sorted(p.name for p in out.glob("*.png")),
                             ["000000.png", "000001.png", "000002.png"])
            self.assertEqual((out / "000001.png").read_bytes(), b"out-a1")


if __name__ == "__main__":
    unittest.main()
