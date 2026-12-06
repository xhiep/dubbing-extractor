"""Y2b: nhận dạng lại MỘT khoảng của audio (chỗ Whisper bỏ sót câu)."""
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.modules.transcription import whisper_chunks, whisper_engine

RATE = whisper_chunks.SAMPLE_RATE


class _Model:
    def __init__(self, result):
        self.result = result
        self.inputs = []

    def cpu(self):
        pass

    def transcribe(self, audio, **_kwargs):
        self.inputs.append(audio)
        return self.result


def _result():
    return {"language": "zh", "segments": [
        {"id": 0, "start": 0.2, "end": 1.5, "text": "một",
         "words": [{"word": "một", "start": 0.2, "end": 1.5}]},
        {"id": 1, "start": 2.0, "end": 3.0, "text": "hai", "words": []},
    ]}


class TranscribeRangeTests(unittest.TestCase):
    def _call(self, start, end, model=None, samples_seconds=100, device=("cpu", False, None), loader=None):
        model = model or _Model(_result())
        samples = None if samples_seconds is None else np.zeros(int(samples_seconds * RATE), dtype=np.float32)
        with patch.object(whisper_engine, "_load_samples", return_value=samples), \
                patch.object(whisper_engine, "_get_device", return_value=device), \
                patch.object(whisper_engine.whisper, "load_model", side_effect=loader or (lambda *_a, **_k: model)):
            return whisper_engine.transcribe_range(Path("audio.wav"), start, end), model

    def test_times_are_shifted_to_source_audio_and_model_gets_only_the_slice(self):
        segs, model = self._call(40.0, 50.0)
        self.assertEqual(len(model.inputs[0]), 10 * RATE)
        self.assertAlmostEqual(segs[0]["start"], 40.2, places=3)
        self.assertAlmostEqual(segs[0]["end"], 41.5, places=3)
        self.assertAlmostEqual(segs[0]["words"][0]["start"], 40.2, places=3)
        self.assertAlmostEqual(segs[1]["start"], 42.0, places=3)
        self.assertEqual([s["id"] for s in segs], [0, 1])

    def test_end_is_clamped_to_audio_length(self):
        _, model = self._call(95.0, 130.0, samples_seconds=100)
        self.assertEqual(len(model.inputs[0]), 5 * RATE)

    def test_range_that_is_mostly_past_the_end_of_audio_is_rejected(self):
        with self.assertRaises(ValueError):
            self._call(99.8, 130.0, samples_seconds=100)

    def test_too_short_range_is_rejected_before_loading_a_model(self):
        loads = []
        with self.assertRaises(ValueError):
            self._call(10.0, 10.3, loader=lambda *a, **k: loads.append(1))
        self.assertEqual(loads, [])

    def test_unreadable_audio_raises_clear_error(self):
        with self.assertRaises(RuntimeError):
            self._call(0.0, 5.0, samples_seconds=None)

    def test_model_is_released_afterwards(self):
        self._call(0.0, 5.0)
        self.assertIsNone(whisper_engine._active_model)

    def test_cuda_oom_falls_back_to_cpu(self):
        devices, cpu_model = [], _Model(_result())

        def loader(_name, device):
            devices.append(device)
            if device == "cuda":
                raise RuntimeError("CUDA out of memory")
            return cpu_model

        with patch.object(whisper_engine.torch.cuda, "empty_cache", return_value=None):
            segs, _ = self._call(0.0, 5.0, device=("cuda", True, None), loader=loader)
        self.assertEqual(devices, ["cuda", "cpu"])
        self.assertEqual(len(segs), 2)


if __name__ == "__main__":
    unittest.main()
