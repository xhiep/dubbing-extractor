"""Tests for vocal/music stem separation and Whisper workflow integration."""
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.modules import workflow
from src.modules.transcription import vocal_isolator
from src.qt_app import build_options


def _write_test_wav(path: Path, channels: int = 2, duration_sec: float = 0.6, rate: int = 22050) -> None:
    t = np.linspace(0, duration_sec, int(rate * duration_sec), endpoint=False)
    voice = (np.sin(2 * np.pi * 440.0 * t) * 12000).astype(np.int16)
    if channels == 2:
        # Center-panned voice + side-panned music
        left = np.clip(voice + (np.sin(2 * np.pi * 150.0 * t) * 6000).astype(np.int16), -32768, 32767)
        right = np.clip(voice - (np.sin(2 * np.pi * 150.0 * t) * 6000).astype(np.int16), -32768, 32767)
        pcm = np.column_stack([left, right]).astype(np.int16)
    else:
        pcm = voice
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())


class VocalIsolatorTests(unittest.TestCase):
    def test_ffmpeg_fallback_handles_stereo_and_mono(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            stereo = d / "stereo.wav"
            mono = d / "mono.wav"
            _write_test_wav(stereo, channels=2)
            _write_test_wav(mono, channels=1)

            with patch.object(vocal_isolator, "_separate_with_hdemucs", side_effect=RuntimeError("mock offline")):
                v_st, m_st = vocal_isolator.separate_audio_stems(stereo, d / "v_st.wav", d / "m_st.wav")
                v_mo, m_mo = vocal_isolator.separate_audio_stems(mono, d / "v_mo.wav", d / "m_mo.wav")

            self.assertTrue(v_st.exists() and v_st.stat().st_size > 44)
            self.assertIsNotNone(m_st)
            self.assertTrue(m_st.exists() and m_st.stat().st_size > 44)
            self.assertTrue(v_mo.exists() and v_mo.stat().st_size > 44)
            self.assertIsNone(m_mo)

    def test_separate_audio_stems_uses_hdemucs_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d / "in.wav"
            _write_test_wav(src, channels=2, duration_sec=0.5)
            fake_vocals = np.ones((2, 22050), dtype=np.float32) * 0.2
            fake_music = np.ones((2, 22050), dtype=np.float32) * 0.1

            with patch.object(vocal_isolator, "_separate_with_hdemucs", return_value=(fake_vocals, fake_music)):
                v, m = vocal_isolator.separate_audio_stems(src, d / "audio_giong_noi.wav", d / "audio_nhac_nen.wav")

            self.assertTrue(v.exists() and v.stat().st_size > 44)
            self.assertIsNotNone(m)
            self.assertTrue(m.exists() and m.stat().st_size > 44)

    def test_step2_transcribe_separates_stems_and_feeds_vocals_to_whisper(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            raw_audio = d / "audio_goc.mp3"
            raw_audio.write_bytes(b"fake-mp3")

            def fake_sep(_src, vocals_out, music_out=None, log_cb=None):
                vocals_out.write_bytes(b"RIFF" + b"\x00" * 64)
                if music_out is not None:
                    music_out.write_bytes(b"RIFF" + b"\x00" * 64)
                return vocals_out, music_out

            seen = {}

            def fake_transcribe(audio_path, _log_cb=None):
                seen["path"] = Path(audio_path)
                return [{"start": 0.0, "end": 1.0, "text": "hello"}]

            with patch.object(workflow, "separate_audio_stems", side_effect=fake_sep), \
                    patch.object(workflow, "transcribe", side_effect=fake_transcribe):
                segs = workflow.step2_transcribe(str(raw_audio), isolate_vocals=True)

            self.assertEqual(seen["path"].name, "audio_giong_noi.wav")
            self.assertEqual(len(segs), 1)
            self.assertTrue((d / "audio_nhac_nen.wav").exists())

    def test_build_options_propagates_isolate_vocals(self):
        base = {
            "source": "x.mp4", "cover_mode": "blur", "whisper_model": "base", "video_speed": 1.0,
            "burn_sub": False, "enable_dub": False, "voice": "", "subtitle_offset_sec": 0.0,
            "subtitle_timing_scale": 1.0, "srt_max_chars_per_line": 45, "subtitle_font_scale": 1.0,
            "subtitle_font_size": 0, "subtitle_margin_px": 0, "cover_band_bottom_pct": 5.0,
            "cover_band_height_pct": 14.0, "blur_power": 4, "isolate_vocals": True,
        }
        self.assertTrue(build_options(base)["isolate_vocals"])
        base["isolate_vocals"] = False
        self.assertFalse(build_options(base)["isolate_vocals"])


if __name__ == "__main__":
    unittest.main()
