"""Chạy song song (OCR nhiều engine, HDemucs nhiều đoạn/lần) phải ra đúng kết quả như chạy tuần tự."""
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.modules.transcription import subtitle_ocr

try:
    import torch
except ImportError:  # pragma: no cover
    torch = None


class _FakeOcr:
    """Engine giả: chữ phụ thuộc nội dung khung, ghi lại luồng gọi để bắt lỗi dùng chung engine."""

    def __init__(self, calls: list):
        self.calls = calls
        self.threads = set()

    def __call__(self, frame):
        self.threads.add(threading.get_ident())
        self.calls.append(1)
        time.sleep(random.uniform(0, 0.004))  # xáo thứ tự hoàn thành giữa các luồng
        h, w = frame.shape[:2]
        text = chr(0x4E00 + int(frame.mean()) % 40)
        box = [[w * 0.4, h * 0.6], [w * 0.6, h * 0.6], [w * 0.6, h * 0.9], [w * 0.4, h * 0.9]]
        return [[box, text, 0.9]], 0.0


FF = shutil.which("ffmpeg")


@unittest.skipUnless(FF, "cần ffmpeg")
class OcrParallelTests(unittest.TestCase):
    def test_parallel_engines_match_single_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "v.mp4"
            subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i",
                            "testsrc=duration=40:size=320x240:rate=10", "-pix_fmt", "yuv420p", str(video)],
                           check=True)
            seq_calls: list = []
            single = _FakeOcr(seq_calls)
            expected = subtitle_ocr.read_hardsubs(video, 5, 14, engine=single)

            par_calls: list = []
            engines: list = []

            def make(_threads):
                engines.append(_FakeOcr(par_calls))
                return engines[-1]

            with patch.object(subtitle_ocr, "_default_engine", side_effect=make):
                got = subtitle_ocr.read_hardsubs(video, 5, 14)

        self.assertTrue(expected)
        self.assertEqual(got, expected)
        self.assertEqual(len(par_calls), len(seq_calls))
        self.assertGreater(len(engines), 1)
        self.assertTrue(all(len(e.threads) == 1 for e in engines), "engine bị dùng chung giữa các luồng")


@unittest.skipUnless(torch is not None, "cần torch")
class HdemucsBatchTests(unittest.TestCase):
    def _separate(self, wave, batch, model_cls):
        from src.modules.transcription import vocal_isolator

        bundle = types.SimpleNamespace(sample_rate=1000, get_model=model_cls)
        fake = types.SimpleNamespace(pipelines=types.SimpleNamespace(HDEMUCS_HIGH_MUSDB_PLUS=bundle))
        with patch.dict(sys.modules, {"torchaudio": fake}), \
                patch.object(torch.cuda, "is_available", return_value=False), \
                patch.object(vocal_isolator, "_BATCH_CHUNKS", batch):
            return vocal_isolator._separate_with_hdemucs(wave.copy())

    def test_batched_chunks_match_one_by_one_and_survive_oom(self):
        seen = []

        class Model(torch.nn.Module):
            sources = ["drums", "bass", "other", "vocals"]

            def forward(self, x):  # mỗi mẫu trong batch độc lập
                seen.append(x.shape[0])
                return torch.stack([x * 0.5, torch.tanh(x), x * x, x.flip(-1)], dim=1)

        class OomModel(Model):
            def forward(self, x):
                if x.shape[0] > 1:
                    raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
                return super().forward(x)

        rng = np.random.default_rng(0)
        total = 47_300  # 6 đoạn 10 s (sample_rate giả 1000), đoạn cuối ngắn hơn
        envelope = np.linspace(0.1, 2.0, total, dtype=np.float32)
        wave = (rng.normal(0, 0.3, (2, total)) * envelope).astype(np.float32)

        ref_v, ref_m = self._separate(wave, 1, Model)
        self.assertEqual(set(seen), {1})
        seen.clear()
        v, m = self._separate(wave, 4, Model)
        self.assertIn(4, seen)
        np.testing.assert_allclose(v, ref_v, rtol=1e-5, atol=1e-6)
        np.testing.assert_allclose(m, ref_m, rtol=1e-5, atol=1e-6)

        v2, m2 = self._separate(wave, 4, OomModel)
        np.testing.assert_allclose(v2, ref_v, rtol=1e-5, atol=1e-6)
        np.testing.assert_allclose(m2, ref_m, rtol=1e-5, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
