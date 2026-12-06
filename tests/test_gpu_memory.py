import subprocess
import unittest
from types import SimpleNamespace

from src.utils import gpu_memory as gm


def _run(stdout, code=0):
    return lambda *a, **k: SimpleNamespace(returncode=code, stdout=stdout)


class ReadVramTests(unittest.TestCase):
    def test_reads_first_gpu(self):
        self.assertEqual(gm.read_vram_mb(_run("1200, 8151\n300, 8151\n")), (1200.0, 8151.0))

    def test_fail_soft(self):
        self.assertIsNone(gm.read_vram_mb(_run("", code=1)))
        self.assertIsNone(gm.read_vram_mb(_run("garbage")))
        self.assertIsNone(gm.read_vram_mb(_run("5, 0")))

        def boom(*a, **k):
            raise FileNotFoundError("nvidia-smi")
        self.assertIsNone(gm.read_vram_mb(boom))

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("nvidia-smi", 5)
        self.assertIsNone(gm.read_vram_mb(slow))


class DescribeTests(unittest.TestCase):
    def test_warns_only_when_free_below_need(self):
        line, warn = gm.describe_vram("x", 1000, 8000, need_mb=7700, hint="Dong VoiceStudio.")
        self.assertTrue(warn)
        self.assertIn("7000", line)
        self.assertIn("Dong VoiceStudio.", line)
        _, warn = gm.describe_vram("x", 100, 8000, need_mb=7700)
        self.assertFalse(warn)
        _, warn = gm.describe_vram("x", 7900, 8000)  # không có need -> chỉ ghi số
        self.assertFalse(warn)

    def test_whisper_need(self):
        self.assertEqual(gm.whisper_need_mb("large"), 7700)
        self.assertEqual(gm.whisper_need_mb("large-v3"), 7700)
        self.assertEqual(gm.whisper_need_mb("base"), 1000)
        self.assertIsNone(gm.whisper_need_mb("custom-x"))


class LogVramTests(unittest.TestCase):
    def test_logs_and_returns_free(self):
        out = []
        free = gm.log_vram("buoc 2", out.append, need_mb=7700, run=_run("2000, 8000"))
        self.assertEqual(free, 6000.0)
        self.assertEqual(len(out), 1)
        self.assertIn("!", out[0])

    def test_never_raises_and_logs_nothing_when_unreadable(self):
        out = []
        self.assertIsNone(gm.log_vram("x", out.append, run=_run("", code=1)))
        self.assertEqual(out, [])

        def bad_cb(_):
            raise RuntimeError("cb")
        self.assertIsNone(gm.log_vram("x", bad_cb, run=_run("1, 2")))  # lỗi callback cũng không văng

    def test_release_own_is_called_before_reading(self):
        order = []
        orig = gm.free_own_cuda_cache
        gm.free_own_cuda_cache = lambda: order.append("free")
        try:
            gm.log_vram("x", None, release_own=True,
                        run=lambda *a, **k: (order.append("read"), SimpleNamespace(returncode=0, stdout="1, 2"))[1])
        finally:
            gm.free_own_cuda_cache = orig
        self.assertEqual(order, ["free", "read"])


if __name__ == "__main__":
    unittest.main()
