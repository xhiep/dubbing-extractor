"""[O] Bước 2 phải hiện tiến độ trong Nhật ký (tách nhạc nền + Whisper)."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.modules.transcription import whisper_engine
from src.utils.progress import ProgressReporter, format_clock


def _is_real(name: str) -> bool:
    module = sys.modules.get(name)
    if module is None:
        try:
            module = importlib.import_module(name)
        except ImportError:
            return False
    return isinstance(module, types.ModuleType)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class ProgressReporterTests(unittest.TestCase):
    def setUp(self):
        self.lines, self.clock = [], FakeClock()

    def _reporter(self, total=200):
        return ProgressReporter("Nhan dang", total, self.lines.append, clock=self.clock)

    def test_line_has_percent_position_elapsed_and_remaining(self):
        reporter = self._reporter()
        self.clock.now = 30
        reporter.update(50)
        self.assertEqual(self.lines, [
            "->  Nhan dang: 0% (00:00 / 03:20)",
            "->  Nhan dang: 25% (00:50 / 03:20) | da chay 00:30 | con khoang 01:30",
        ])

    def test_small_steps_are_throttled_until_silence_gets_long(self):
        reporter = self._reporter(1000)
        for done in (10, 20, 30):
            reporter.update(done)
        self.assertEqual(len(self.lines), 1)
        self.clock.now = 11
        reporter.update(40)
        self.assertEqual(len(self.lines), 2)

    def test_finishes_at_100_exactly_once(self):
        reporter = self._reporter()
        reporter.update(199)
        reporter.update(500)
        reporter.update(500)
        self.assertEqual(sum("100%" in line for line in self.lines), 1)
        self.assertNotIn("con khoang", self.lines[-1])

    def test_unknown_length_or_no_logger_is_silent(self):
        self._reporter(0).update(5)
        ProgressReporter("x", 10, None).update(5)
        self.assertEqual(self.lines, [])

    def test_clock_format(self):
        self.assertEqual((format_clock(65), format_clock(3725)), ("01:05", "1:02:05"))


class WhisperHookTests(unittest.TestCase):
    def test_hook_forwards_whisper_bar_and_restores_it(self):
        original = object()
        fake = types.SimpleNamespace(tqdm=original)
        lines = []
        with patch.object(whisper_engine.importlib, "import_module", return_value=fake):
            with whisper_engine._whisper_progress(lines.append):
                # đúng cách whisper/transcribe.py gọi; frame = 10ms
                with fake.tqdm.tqdm(total=9000, unit="frames", disable=True) as bar:
                    bar.update(3000)
                    bar.update(6000)
            self.assertIs(fake.tqdm, original)
        self.assertIn("00:00 / 01:30", lines[0])
        self.assertIn("33% (00:30 / 01:30)", lines[1])
        self.assertIn("100%", lines[2])

    def test_missing_whisper_internals_do_not_break_transcription(self):
        with patch.object(whisper_engine.importlib, "import_module", side_effect=ImportError):
            with whisper_engine._whisper_progress(print):
                pass


@unittest.skipUnless(_is_real("whisper") and _is_real("torch"), "cần torch + whisper thật")
class RealWhisperTests(unittest.TestCase):
    def test_real_transcribe_loop_reports_progress(self):
        import torch
        import whisper
        from whisper.model import ModelDimensions, Whisper

        torch.manual_seed(0)
        model = Whisper(ModelDimensions(80, 1500, 64, 2, 1, 51865, 448, 64, 2, 1))
        audio = np.random.default_rng(0).normal(0, 0.05, 16000 * 95).astype(np.float32)
        lines = []
        with whisper_engine._whisper_progress(lines.append):
            whisper.transcribe(model, audio, verbose=False, language="en", fp16=False,
                               temperature=0.0, sample_len=8, condition_on_previous_text=False)
        self.assertIn("0% (00:00 / 01:35)", lines[0])
        self.assertIn("100% (01:35 / 01:35)", lines[-1])
        self.assertGreaterEqual(len(lines), 3)
        self.assertEqual(type(importlib.import_module("whisper.transcribe").tqdm).__name__, "module")


@unittest.skipUnless(_is_real("torch"), "cần torch thật")
class SeparationProgressTests(unittest.TestCase):
    def test_chunked_separation_reports_progress(self):
        import torch
        from src.modules.transcription import vocal_isolator

        class Model(torch.nn.Module):
            sources = ["drums", "bass", "other", "vocals"]

            def forward(self, x):
                return x.unsqueeze(1).repeat(1, 4, 1, 1)

        bundle = types.SimpleNamespace(sample_rate=1000, get_model=Model)
        fake = types.SimpleNamespace(pipelines=types.SimpleNamespace(HDEMUCS_HIGH_MUSDB_PLUS=bundle))
        lines = []
        with patch.dict(sys.modules, {"torchaudio": fake}), \
                patch.object(torch.cuda, "is_available", return_value=False):
            vocals, music = vocal_isolator._separate_with_hdemucs(
                np.ones((2, 60_000), dtype=np.float32), log_cb=lines.append)
        self.assertEqual(vocals.shape, (2, 60_000))
        progress = [line for line in lines if "Tach nhac nen:" in line]
        self.assertGreaterEqual(len(progress), 4)
        self.assertIn("100% (01:00 / 01:00)", progress[-1])


if __name__ == "__main__":
    unittest.main()
