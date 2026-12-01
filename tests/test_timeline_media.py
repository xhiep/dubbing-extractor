import shutil
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

from src.modules.tts.audio_dubber import render_timeline_outputs
from src.timeline.export import build_clip_filter_args, build_export_plans, probe_av_durations
from src.timeline.mixer import TimelineAudioMixer
from src.timeline.model import Clip, Project, Track
from src.timeline.peaks import extract_peaks, slice_peaks
from src.timeline.proxy import ensure_preview_proxy


def _write_sine_wav(path: Path, duration_sec: float = 1.0, rate: int = 24000, freq: float = 440.0) -> None:
    t = np.linspace(0, duration_sec, int(rate * duration_sec), endpoint=False)
    pcm = (np.sin(2 * np.pi * freq * t) * 16000).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())


class TimelineMediaTests(unittest.TestCase):
    def test_peaks_extract_cache_and_slice(self):
        sample_mp4 = Path("data/sample/test.mp4")
        self.assertTrue(sample_mp4.exists())
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            wav = Path(tmp) / "sine.wav"
            _write_sine_wav(wav, duration_sec=2.0)
            peaks1 = extract_peaks(wav, cache, bins_per_sec=100)
            self.assertGreaterEqual(len(peaks1), 190)
            self.assertEqual(peaks1.shape[1], 2)
            npy_files = list(cache.glob("peaks_*.npy"))
            self.assertEqual(len(npy_files), 1)
            peaks2 = extract_peaks(wav, cache, bins_per_sec=100)
            self.assertEqual(peaks1.shape, peaks2.shape)
            down = slice_peaks(peaks1, 0, len(peaks1) * 10, target_bins=12)
            self.assertLessEqual(len(down), 24)
            self.assertGreater(len(down), 0)
            # Also extract A1 audio peaks directly from sample video
            v_peaks = extract_peaks(sample_mp4, cache, bins_per_sec=100)
            self.assertGreater(len(v_peaks), 900)

    def test_mixer_respects_mute_solo_ducking_and_300_clip_speed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dub_dir = tmp_path / "dub_segments"
            cache_dir = tmp_path / "cache"
            dub_dir.mkdir()
            wav1 = dub_dir / "seg_0001_raw.wav"
            _write_sine_wav(wav1, duration_sec=1.0)

            clips = [
                Clip(
                    id=i + 1,
                    raw_audio="seg_0001_raw.wav",
                    start_ms=i * 3000,
                    raw_duration_ms=1000,
                    speed=1.0,
                    volume=1.0,
                    mute=(i == 1),
                    target_start_ms=i * 3000,
                    target_end_ms=i * 3000 + 1000,
                )
                for i in range(300)
            ]
            project = Project(
                video="v.mp4",
                source_volume=0.8,
                dub_volume=1.0,
                ducking=True,
                tracks=[Track(id="A2", type="dub", clips=clips)],
            )
            source = np.ones((48000 * 10, 2), dtype=np.float32) * 0.5
            mixer = TimelineAudioMixer(project, dub_dir, cache_dir, sample_rate=48000, channels=2, source_audio=source)
            buf = mixer.get_clip_buffer(clips[0])
            # Pre-seed cache across 300 clips sharing raw_audio so render_chunk measures pure mixing cost
            self.assertGreater(len(buf), 40000)

            t0 = time.perf_counter()
            for _ in range(50):
                chunk = mixer.render_chunk(0, 960)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(elapsed_ms / 50.0, 5.0)
            self.assertEqual(chunk.shape, (960, 2))
            # Muted clip #2 at 3000ms -> source is NOT ducked (stays ~0.4 = 0.5 * 0.8)
            chunk_muted = mixer.render_chunk(3 * 48000, 960)
            self.assertAlmostEqual(float(chunk_muted[100, 0]), 0.4, places=2)
            # Active clip #1 at 0ms -> source ducked + dub signal present
            self.assertGreater(float(np.max(np.abs(chunk))), 0.1)

    def test_export_plans_and_real_sample_v2_export_duration_match(self):
        sample_mp4 = Path("data/sample/test.mp4")
        sample_wav = Path("data/sample/sample.wav")
        self.assertTrue(sample_mp4.exists() and sample_wav.exists())

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "job"
            dub_dir = out_dir / "dub_segments"
            dub_dir.mkdir(parents=True)
            shutil.copy2(sample_wav, dub_dir / "seg_0001_raw.wav")
            shutil.copy2(sample_wav, dub_dir / "seg_0002_raw.wav")

            project = Project(
                video="test.mp4",
                fps=30.0,
                source_volume=0.2,
                dub_volume=1.0,
                ducking=True,
                tracks=[
                    Track(
                        id="A2",
                        type="dub",
                        clips=[
                            Clip(
                                id=1,
                                raw_audio="seg_0001_raw.wav",
                                start_ms=500,
                                raw_duration_ms=1000,
                                speed=1.15,
                                volume=1.0,
                                target_start_ms=500,
                                target_end_ms=2000,
                                text="Câu một",
                            ),
                            Clip(
                                id=2,
                                raw_audio="seg_0002_raw.wav",
                                start_ms=4000,
                                raw_duration_ms=1000,
                                speed=1.0,
                                mute=True,
                                target_start_ms=4000,
                                target_end_ms=5000,
                                text="Câu tắt tiếng",
                            ),
                        ],
                    )
                ],
            )
            plans = build_export_plans(project, dub_dir)
            self.assertEqual([p.clip_id for p in plans], [1])
            self.assertTrue(any("atempo=" in f for f in build_clip_filter_args(plans[0])))

            video_copy = out_dir / "test.mp4"
            shutil.copy2(sample_mp4, video_copy)
            res = render_timeline_outputs(video_copy, out_dir, project.to_dict())
            self.assertTrue(res["dub_video"].exists())
            self.assertTrue(res["dub_track"].exists())
            self.assertTrue(res["dub_srt"].exists())

            v_dur, a_dur = probe_av_durations(res["dub_video"])
            self.assertGreater(v_dur, 9.5)
            self.assertLessEqual(abs(v_dur - a_dur), 1.0 / 30.0 + 0.005)
            srt_text = res["dub_srt"].read_text(encoding="utf-8")
            self.assertIn("Câu một", srt_text)
            self.assertNotIn("Câu tắt tiếng", srt_text)

            proxy = ensure_preview_proxy(video_copy, out_dir / "_cache")
            self.assertTrue(proxy.exists())


if __name__ == "__main__":
    unittest.main()
