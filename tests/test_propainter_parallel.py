"""Chạy nhiều tiến trình ProPainter song song để lấp khoảng GPU nghỉ giữa các đoạn."""
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from src.modules.video_processing import propainter_runner as pr
from src.modules.video_processing.propainter_runner import InpaintRegion, inpaint_video_regions
from src.utils.inpaint_regions import Box
from tests.test_propainter_runner import FF, FPS, FRAMES, FakeRunner, H, W, _decode, _run


class TrackingRunner(FakeRunner):
    def __init__(self, delay=0.0):
        super().__init__()
        self.delay, self.lock, self.active, self.peak = delay, threading.Lock(), 0, 0

    def __call__(self, *a):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.delay)
            super().__call__(*a)
        finally:
            with self.lock:
                self.active -= 1


@unittest.skipUnless(FF and shutil.which("ffprobe"), "cần ffmpeg + ffprobe")
class ParallelInpaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="test_pp_par_"))
        cls.src = cls.tmp / "src.mp4"
        _run([FF, "-y",
              "-f", "lavfi", "-i", f"color=c=gray:s={W}x{H}:r={FPS}:d={FRAMES / FPS},geq=lum='mod(N*12,240)':cb=128:cr=128",
              "-f", "lavfi", "-i", f"sine=frequency=440:duration={FRAMES / FPS}",
              "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.src)])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _go(self, name, runner, **kw):
        dst = self.tmp / f"{name}.mp4"
        inpaint_video_regions(self.src, dst, [InpaintRegion(Box(100, 60, 120, 48))], runner,
                              max_tile_pixels=4096, chunk_frames=6, **kw)
        return [np.asarray(Image.open(p).convert("RGB")).astype(int) for p in _decode(dst, self.tmp / f"{name}_png")]

    def test_parallel_result_equals_serial(self):
        serial = self._go("s", FakeRunner(), workers=1)
        parallel = self._go("p", FakeRunner(), workers=3)
        self.assertEqual(len(serial), len(parallel))
        for k, (a, b) in enumerate(zip(serial, parallel)):
            self.assertEqual(int(np.abs(a - b).max()), 0, f"khung {k} khác nhau giữa chạy tuần tự và song song")

    def test_workers_really_overlap_and_are_capped(self):
        r3 = TrackingRunner(delay=0.15)
        self._go("o3", r3, workers=3)
        self.assertGreaterEqual(r3.peak, 2, "không chạy chồng nhau")
        self.assertLessEqual(r3.peak, 3, "vượt số luồng cho phép")
        r1 = TrackingRunner(delay=0.02)
        self._go("o1", r1, workers=1)
        self.assertEqual(r1.peak, 1)

    def test_out_of_memory_is_retried_then_succeeds(self):
        failed = []

        class Flaky(FakeRunner):
            def __call__(self, *a):
                if not failed:
                    failed.append(1)
                    raise RuntimeError("ProPainter lỗi (code 1):\ntorch.OutOfMemoryError: CUDA out of memory.")
                super().__call__(*a)

        with mock.patch.object(pr, "_OOM_RETRY_DELAY", 0.0):
            out = self._go("oom", Flaky(), workers=2)
        self.assertEqual(len(out), FRAMES)
        self.assertEqual(len(failed), 1)

    def test_other_errors_propagate_and_clean_up(self):
        def boom(*_a):
            raise RuntimeError("hỏng model")

        dst = self.tmp / "err.mp4"
        with self.assertRaisesRegex(RuntimeError, "hỏng model"):
            inpaint_video_regions(self.src, dst, [InpaintRegion(Box(100, 60, 120, 48))], boom,
                                  max_tile_pixels=4096, chunk_frames=6, workers=3)
        self.assertFalse(dst.exists())
        self.assertEqual([p for p in self.tmp.iterdir() if p.name.startswith("inpaint_")], [])


if __name__ == "__main__":
    unittest.main()
