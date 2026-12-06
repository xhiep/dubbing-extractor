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


class WhisperChunkedTests(unittest.TestCase):
    """V5: video dài được nhận dạng theo đoạn, có tiến độ, chạy lại thì bỏ qua đoạn đã xong."""

    SECONDS = 2000  # > 900s nên bị chia đoạn

    def _samples(self):
        import numpy as np
        return np.zeros(whisper_engine.whisper_chunks.SAMPLE_RATE * self.SECONDS, dtype=np.float32)

    def _model(self, fail_on_call=None):
        calls = []

        class _Model(_DummyModel):
            def transcribe(inner, audio, **_kwargs):
                if isinstance(audio, str):
                    raise AssertionError("video dài phải đi đường theo đoạn")
                calls.append(len(audio))
                if fail_on_call is not None and len(calls) == fail_on_call:
                    raise RuntimeError("giả lập app chết")
                return {"segments": [{"id": 0, "start": 1.0, "end": 2.0, "text": f"c{len(calls)}",
                                      "words": [{"word": "x", "start": 1.0, "end": 2.0}]}], "language": "zh"}

        return _Model({}), calls

    def _run(self, model, workdir):
        audio = Path(workdir) / "audio.wav"
        if not audio.exists():  # KHÔNG ghi lại: mtime đổi là khoá tiến độ không khớp (đúng chủ ý), test sẽ chập chờn
            audio.write_bytes(b"x")
        p = _patch_cuda(False)
        with p[0], p[1], p[2], p[3], \
                patch.object(whisper_engine, "LOCAL_FFMPEG", Path("C:/ffmpeg/ffmpeg.exe")), \
                patch.object(whisper_engine.whisper, "load_model", return_value=model), \
                patch.object(whisper_engine.whisper, "load_audio", return_value=self._samples()):
            return whisper_engine.transcribe(audio), audio

    def test_long_audio_is_split_and_timestamps_are_offset(self):
        import tempfile
        model, calls = self._model()
        with tempfile.TemporaryDirectory() as d:
            segs, audio = self._run(model, d)
            self.assertGreater(len(calls), 1)
            self.assertEqual(len(segs), len(calls))
            starts = [s["start"] for s in segs]
            self.assertEqual(starts, sorted(starts))
            self.assertGreater(starts[-1], 1000)  # đoạn cuối đã cộng offset
            self.assertEqual([s["id"] for s in segs], list(range(len(segs))))
            self.assertFalse((audio.parent / "whisper_progress.json").exists())

    def test_resume_skips_finished_chunks_after_crash(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            crashing, calls1 = self._model(fail_on_call=3)
            with self.assertRaises(RuntimeError):
                self._run(crashing, d)
            self.assertEqual(len(calls1), 3)
            self.assertTrue((Path(d) / "whisper_progress.json").exists())
            model, calls2 = self._model()
            segs, _ = self._run(model, d)
            total = len(calls1) - 1 + len(calls2)  # 2 đoạn đã xong + phần còn lại
            self.assertEqual(len(segs), total)
            self.assertEqual(len(calls2), total - 2)  # không nhận dạng lại 2 đoạn đã xong
