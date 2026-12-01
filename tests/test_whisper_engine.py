import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.transcription import whisper_engine


class _DummyModel:
    def __init__(self, result):
        self.result = result
        self.moved_to_cpu = False

    def cpu(self):
        self.moved_to_cpu = True

    def transcribe(self, *_args, **_kwargs):
        return self.result


def _patch_cuda(available, name="Fake GPU", capability=(8, 6)):
    """Mock every torch.cuda call the engine makes so tests never touch real hardware."""
    cuda = whisper_engine.torch.cuda
    return (
        patch.object(cuda, "is_available", return_value=available),
        patch.object(cuda, "get_device_name", return_value=name),
        patch.object(cuda, "get_device_capability", return_value=capability),
        patch.object(cuda, "empty_cache", return_value=None),
    )


class WhisperEngineTests(unittest.TestCase):
    def _run(self, available, fake_load_model, **cuda_kwargs):
        p_avail, p_name, p_cap, p_cache = _patch_cuda(available, **cuda_kwargs)
        with patch.object(whisper_engine, "LOCAL_FFMPEG", Path("C:/ffmpeg/ffmpeg.exe")), \
                p_avail, p_name, p_cap, p_cache, \
                patch.object(whisper_engine.whisper, "load_model", side_effect=fake_load_model):
            return whisper_engine.transcribe(Path("audio.mp3"))

    def test_transcribe_releases_model_after_success(self):
        dummy = _DummyModel({"segments": [{"start": 0.0, "end": 1.0, "text": "ok"}], "language": "zh"})

        segments = self._run(False, lambda *_a, **_k: dummy)

        self.assertEqual(len(segments), 1)
        self.assertIsNone(whisper_engine._active_model)
        self.assertTrue(dummy.moved_to_cpu)

    def test_transcribe_falls_back_to_cpu_on_cuda_oom(self):
        calls = []
        models = []

        def fake_load_model(_model_name, device):
            calls.append(device)
            if device == "cuda":
                raise RuntimeError("CUDA out of memory")
            model = _DummyModel({"segments": [{"start": 0.0, "end": 0.5, "text": "cpu"}], "language": "zh"})
            models.append(model)
            return model

        segments = self._run(True, fake_load_model)

        self.assertEqual(calls, ["cuda", "cpu"])
        self.assertEqual(segments[0]["text"], "cpu")
        self.assertIsNone(whisper_engine._active_model)
        self.assertTrue(models[0].moved_to_cpu)

    def test_rtx_50_series_uses_cuda_when_torch_supports_it(self):
        p_avail, p_name, p_cap, p_cache = _patch_cuda(True, name="NVIDIA GeForce RTX 5060", capability=(12, 0))
        with p_avail, p_name, p_cap, p_cache:
            device, use_fp16, reason = whisper_engine._get_device()

        self.assertEqual(device, "cuda")
        self.assertTrue(use_fp16)
        self.assertIsNone(reason)

    def test_is_oom_error_matches_known_messages(self):
        self.assertTrue(whisper_engine._is_oom_error(RuntimeError("CUDA out of memory")))
        self.assertTrue(whisper_engine._is_oom_error(RuntimeError("DefaultCPUAllocator: not enough memory")))
        self.assertFalse(whisper_engine._is_oom_error(RuntimeError("file not found")))

    def test_tighten_segment_timing_trims_silence_with_word_timestamps(self):
        seg = {
            "start": 1.0,
            "end": 5.0,
            "text": "xin chao",
            "words": [
                {"word": "xin", "start": 1.8, "end": 2.1},
                {"word": "chao", "start": 2.2, "end": 2.6},
            ],
        }
        tight = whisper_engine._tighten_segment_timing(seg)
        self.assertAlmostEqual(tight["start"], 1.76, places=2)
        self.assertAlmostEqual(tight["end"], 2.68, places=2)
        no_words = {"start": 1.0, "end": 2.0, "text": "ok"}
        self.assertEqual(whisper_engine._tighten_segment_timing(no_words), no_words)


if __name__ == "__main__":
    unittest.main()
