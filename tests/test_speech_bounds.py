"""Cắt tiếng thở/ồn nhỏ ở hai đầu giọng TTS (speech_trim_ms) và nối vào bước lồng tiếng."""
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src.timeline.speech_bounds import align_starts_to_voice, speech_trim_ms, voice_onsets_ms

RATE = 24000


def _tone(seconds: float, dbfs: float) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return np.sin(2 * np.pi * 220 * t) * (10 ** (dbfs / 20)) * np.sqrt(2)


def _noise(seconds: float, dbfs: float, seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(int(RATE * seconds)) * (10 ** (dbfs / 20))


def _write(path: Path, *parts: np.ndarray) -> Path:
    data = np.clip(np.concatenate(parts), -1, 1)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((data * 32767).astype("<i2").tobytes())
    return path


class SpeechTrimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_breath_before_a_gap_is_cut_but_speech_is_kept(self):
        # Giống clip #434: 0,5s tiếng thở -36 dB, lặng 0,1s, rồi lời -12 dB 0,7s, đuôi lặng 0,3s.
        wav = _write(self.dir / "a.wav", _noise(0.5, -36), _noise(0.1, -70), _tone(0.7, -12), _noise(0.3, -70))
        trim_in, trim_out = speech_trim_ms(wav)
        self.assertGreaterEqual(trim_in, 500)
        self.assertLessEqual(trim_in, 600 - 20)  # còn chừa >= 20ms trước lời
        self.assertGreaterEqual(trim_out, 150)
        self.assertLessEqual(trim_out, 300 - 40)

    def test_soft_consonant_touching_speech_is_kept(self):
        # Phụ âm nhỏ (-34 dB, nhỏ hơn đỉnh 22 dB) dính liền lời: không được cắt mất.
        wav = _write(self.dir / "b.wav", _noise(0.3, -70), _noise(0.12, -34, seed=1), _tone(0.6, -12))
        trim_in, _ = speech_trim_ms(wav)
        self.assertLessEqual(trim_in, 300 - 20)

    def test_leading_blip_before_a_gap_is_cut(self):
        # VoiceStudio: tiếng thừa -20 dB ở mốc 50 ms, im 0,25 s, phụ âm nhỏ rồi lời.
        wav = _write(self.dir / "e.wav", _noise(0.05, -60), _tone(0.08, -20), _noise(0.25, -48),
                     _noise(0.1, -32, seed=1), _tone(0.6, -9))
        trim_in, _ = speech_trim_ms(wav)
        self.assertGreaterEqual(trim_in, 330)
        self.assertLessEqual(trim_in, 380 - 20)  # giữ nguyên phụ âm ở 380 ms

    def test_short_loud_first_word_is_not_a_blip(self):
        wav = _write(self.dir / "f.wav", _noise(0.05, -60), _tone(0.15, -10), _noise(0.1, -60), _tone(0.6, -9))
        self.assertLessEqual(speech_trim_ms(wav)[0], 50)

    def test_clean_file_is_not_touched(self):
        wav = _write(self.dir / "c.wav", _tone(1.0, -12))
        self.assertEqual(speech_trim_ms(wav), (0, 0))

    def test_unreadable_file_means_no_trim(self):
        bad = self.dir / "bad.wav"
        bad.write_bytes(b"RIFF" + b"x" * 200)
        self.assertEqual(speech_trim_ms(bad), (0, 0))
        self.assertEqual(speech_trim_ms(self.dir / "missing.wav"), (0, 0))

    def test_never_leaves_less_than_200ms(self):
        wav = _write(self.dir / "d.wav", _noise(0.4, -40), _noise(0.1, -70), _tone(0.08, -12), _noise(0.4, -70))
        trim_in, trim_out = speech_trim_ms(wav)
        self.assertGreaterEqual(1000 - trim_in - trim_out, 200)


class AlignToVoiceTests(unittest.TestCase):
    def test_line_start_moves_to_nearby_voice_onset_and_subtitle_time_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = _write(Path(tmp) / "v.wav", _noise(0.6, -70), _tone(1.0, -12), _noise(0.5, -70), _tone(1.0, -12))
            onsets = voice_onsets_ms(wav)
            self.assertEqual(voice_onsets_ms(Path(tmp) / "missing.wav"), [])
        self.assertEqual(onsets, [600, 2100])
        lines = [{"start": 0.5, "end": 1.5, "text": "a"}, {"start": 1.75, "end": 3.0, "text": "b"},
                 {"start": 2.25, "end": 3.0, "text": "c"}]
        got = align_starts_to_voice(lines, onsets)
        # Câu giữa cách đầu tiếng nói 0,35 s: quá xa, giữ mốc phụ đề.
        self.assertEqual([c["start"] for c in got], [0.6, 1.75, 2.1])
        self.assertEqual([c["sub_start"] for c in got], [0.5, 1.75, 2.25])

    def test_two_lines_never_share_one_onset(self):
        lines = [{"start": 1.0, "end": 1.3, "text": "a"}, {"start": 1.2, "end": 2.0, "text": "b"}]
        self.assertEqual([c["start"] for c in align_starts_to_voice(lines, [1100])], [1.1, 1.2])


class DubRenderTrimTests(unittest.TestCase):
    def test_render_cuts_quiet_edges_and_records_them_on_the_clip(self):
        from src.modules.tts.audio_dubber import render_dubbed_outputs

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            video = out_dir / "video_ready.mp4"
            video.write_bytes(b"mp4")
            commands = []

            def fake_synth(text, out_path, **_kw):
                out_path.write_bytes(b"wav")
                return out_path

            def fake_run(cmd, *_a, **_kw):
                commands.append(cmd)
                Path(cmd[-1]).write_bytes(b"wav")

            with patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                    patch("src.modules.tts.audio_dubber.probe_duration",
                          side_effect=lambda p: 10.0 if Path(p).suffix == ".mp4" else 1.5), \
                    patch("src.modules.tts.audio_dubber.speech_trim_ms", return_value=(500, 100)), \
                    patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9.0), \
                    patch("src.modules.tts.audio_dubber._run", side_effect=fake_run), \
                    patch("src.modules.tts.audio_dubber._build_dub_track"), \
                    patch("src.modules.tts.audio_dubber._mux_dubbed_video"), \
                    patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
                res = render_dubbed_outputs(
                    video, [{"start": 0.0, "end": 1.0, "text": "Băng sương!"}], out_dir,
                    mode="preset", engine_mode="voicestudio", remote_api_base="http://127.0.0.1:3900",
                    preset_voice="v1", ref_audio="", ref_text="", render_video=False,
                )

            clip = json.loads(res["timeline"].read_text(encoding="utf-8"))["tracks"][0]["clips"][0]
            self.assertEqual((clip["raw_duration_ms"], clip["trim_in_ms"], clip["trim_out_ms"]), (1500, 500, 100))
            self.assertEqual(clip["speed"], 1.0)  # 0,9s lời vừa khung 1s: không cần tua
            filters = [c[c.index("-filter:a") + 1] for c in commands if "-filter:a" in c]
            self.assertIn("atrim=start=0.500:end=1.400,asetpts=PTS-STARTPTS", filters)


if __name__ == "__main__":
    unittest.main()
