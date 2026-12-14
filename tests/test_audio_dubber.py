"""Regression tests for FFmpeg dubbing command construction."""
from __future__ import annotations

import tempfile
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from src.modules.tts.audio_dubber import (
    _build_dub_track, _fit_segment_duration, _group_dub_segments, _group_dub_segments_with_ai,
    _keep_natural_segment, _natural_read_duration, _remove_overlapping_duplicate_segments,
    _scene_speech_slot, _validated_breaks, ffmpeg_cmd, render_timeline_outputs,
)


class AudioDubberTests(unittest.TestCase):
    def test_timeline_export_rebuilds_without_calling_tts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dub_dir = root / "dub_segments"
            dub_dir.mkdir()
            raw = dub_dir / "seg_0001_raw.wav"
            raw.write_bytes(b"wav")
            timeline = {"entries": [{
                "id": 1, "start": 1.0, "end": 2.0, "raw_audio": raw.name,
            }]}
            with patch("src.modules.tts.audio_dubber.probe_duration", return_value=10.0), \
                    patch("src.modules.tts.audio_dubber._fit_segment_duration") as fit, \
                    patch("src.modules.tts.audio_dubber._build_dub_track") as build, \
                    patch("src.modules.tts.audio_dubber._mux_dubbed_video") as mux:
                result = render_timeline_outputs(root / "video.mp4", root, timeline)

            self.assertEqual(fit.call_count, 1)
            build.assert_called_once()
            mux.assert_called_once()
            self.assertEqual(result["dub_video"].name, "video_long_tieng_chinh_sua.mp4")

    def test_timeline_entry_has_editable_timing_contract(self):
        entry = {"id": 1, "start": 1.2, "end": 2.5, "text": "Xin chao", "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav", "raw_duration": 1.4, "duration": 1.3}
        self.assertEqual(set(entry), {"id", "start", "end", "text", "audio", "raw_audio", "raw_duration", "duration"})
        self.assertGreater(entry["end"], entry["start"])
    def test_long_speech_is_never_trimmed_to_fit_a_short_slot(self):
        observed = {}

        def fake_run(command, *_args, **_kwargs):
            observed["filters"] = command[command.index("-filter:a") + 1]

        with patch("src.modules.tts.audio_dubber.probe_duration", return_value=2.0), \
                patch("src.modules.tts.audio_dubber._run", side_effect=fake_run):
            _fit_segment_duration(Path("raw.wav"), Path("fit.wav"), 0.5)

        self.assertNotIn("atrim", observed["filters"])
        self.assertIn("atempo=1.12000", observed["filters"])

    def test_natural_segment_is_copied_without_tempo_change(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "raw.wav"
            target = Path(temp) / "fit.wav"
            source.write_bytes(b"native-speed")

            _keep_natural_segment(source, target)

            self.assertEqual(target.read_bytes(), b"native-speed")

    def test_fit_copies_when_no_audio_filter_is_needed(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "raw.wav"
            target = Path(temp) / "fit.wav"
            source.write_bytes(b"native-speed")
            with patch("src.modules.tts.audio_dubber.probe_duration", return_value=2.0), \
                    patch("src.modules.tts.audio_dubber._run") as run:
                _fit_segment_duration(source, target, 2.0)

            run.assert_not_called()
            self.assertEqual(target.read_bytes(), b"native-speed")

    def test_removes_only_overlapping_duplicate_whisper_segments(self):
        segments = [
            {"start": 0.0, "end": 1.0, "text": "Xin chao"},
            {"start": 0.9, "end": 1.8, "text": " xin  chao "},
            {"start": 4.0, "end": 5.0, "text": "Xin chao"},
        ]

        result = _remove_overlapping_duplicate_segments(segments)

        self.assertEqual([segment["start"] for segment in result], [0.0, 4.0])

    def test_scene_slot_extends_speech_without_crossing_visual_cut(self):
        preferred, hard_stop = _scene_speech_slot("mot hai", 0.0, 0.5, 1.6, 1.88)

        self.assertEqual(hard_stop, 1.88)
        self.assertAlmostEqual(preferred, 1.6 / 1.12)
        self.assertEqual(_natural_read_duration("mot hai"), 0.8)
    def test_ai_grouping_uses_indexes_without_changing_subtitles(self):
        response = unittest.mock.Mock()
        response.json.return_value = {"choices": [{"message": {"content": '{"break_after":[1,2]}'}}]}
        segments = [
            {"start": 0, "end": 1, "text": "Xin chao"},
            {"start": 1.2, "end": 2, "text": "ban nhe"},
            {"start": 2.1, "end": 3, "text": "Tam biet"},
        ]
        with patch.dict("os.environ", {
            "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
            "AI_TRANSLATION_API_KEY": "test-key",
            "AI_TRANSLATION_MODEL": "test-model",
        }, clear=False), patch("src.modules.tts.audio_dubber.requests.post", return_value=response):
            clusters = _group_dub_segments_with_ai(segments)

        self.assertEqual([cluster["text"] for cluster in clusters], ["Xin chao ban nhe", "Tam biet"])

    def test_ai_grouping_falls_back_when_indexes_are_invalid(self):
        response = unittest.mock.Mock()
        response.json.return_value = {"choices": [{"message": {"content": '{"break_after":[0]}'}}]}
        segments = [{"start": 0, "end": 1, "text": "one"}, {"start": 1.1, "end": 2, "text": "two"}]
        with patch.dict("os.environ", {
            "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
            "AI_TRANSLATION_API_KEY": "test-key",
            "AI_TRANSLATION_MODEL": "test-model",
        }, clear=False), patch("src.modules.tts.audio_dubber.requests.post", return_value=response):
            clusters = _group_dub_segments_with_ai(segments)

        self.assertEqual([cluster["text"] for cluster in clusters], ["one two"])

    def test_rejects_missing_final_ai_boundary(self):
        with self.assertRaises(ValueError):
            _validated_breaks('{"break_after":[0]}', 2)

    def test_groups_adjacent_subtitles_into_natural_phrases(self):
        clusters = _group_dub_segments([
            {"start": 0.0, "end": 1.0, "text": "Xin chao"},
            {"start": 1.2, "end": 2.0, "text": "ban nhe"},
            {"start": 3.0, "end": 4.0, "text": "Cau moi"},
        ])

        self.assertEqual(clusters, [
            {"start": 0.0, "end": 2.0, "text": "Xin chao ban nhe"},
            {"start": 3.0, "end": 4.0, "text": "Cau moi"},
        ])

    def test_keeps_cluster_under_duration_and_text_limits(self):
        long_text = "a" * 420
        clusters = _group_dub_segments([
            {"start": 0.0, "end": 1.0, "text": long_text},
            {"start": 1.1, "end": 2.0, "text": "next"},
            {"start": 2.1, "end": 20.0, "text": "late"},
        ])

        self.assertEqual(len(clusters), 3)
        self.assertEqual(clusters[1]["text"], "next")
    def test_large_dub_uses_short_paths_and_filter_script(self):
        with tempfile.TemporaryDirectory() as temp:
            dub_dir = Path(temp) / "dub_segments"
            dub_dir.mkdir()
            placements = [(dub_dir / f"seg_{index:04d}.wav", index * 1.25) for index in range(354)]
            out_path = Path(temp) / "audio_long_tieng.wav"
            observed = {}

            def fake_run(command, log_cb=None, cwd=None):
                script = Path(cwd) / command[command.index("-/filter_complex") + 1]
                observed["command"] = command
                observed["cwd"] = cwd
                observed["script"] = script
                observed["graph"] = script.read_text(encoding="utf-8")

            with patch("src.modules.tts.audio_dubber._run", side_effect=fake_run):
                _build_dub_track(placements, 500.0, out_path)

            command = observed["command"]
            self.assertEqual(observed["cwd"], dub_dir)
            self.assertIn("-/filter_complex", command)
            self.assertNotIn("-filter_complex", command)
            self.assertLess(len(" ".join(command)), 10_000)
            self.assertIn("[354:a]adelay=441250|441250[seg354]", observed["graph"])
            self.assertFalse(observed["script"].exists())

    def test_grouping_does_not_merge_completed_sentences_across_pause(self):
        clusters = _group_dub_segments([
            {"start": 0.0, "end": 1.0, "text": "Anh đi đâu vậy?"},
            {"start": 1.25, "end": 2.0, "text": "Tôi về nhà."},
        ])
        self.assertEqual([c["text"] for c in clusters], ["Anh đi đâu vậy?", "Tôi về nhà."])

    def test_fit_dub_segment_sync_applies_mild_atempo_without_trim(self):
        from src.modules.tts.audio_dubber import _fit_dub_segment_sync
        observed = {}

        def fake_run(cmd, *_a, **_kw):
            observed["filters"] = cmd[cmd.index("-filter:a") + 1]

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.wav"
            dst = Path(tmp) / "fit.wav"
            raw.write_bytes(b"wav")
            with patch("src.modules.tts.audio_dubber._run", side_effect=fake_run):
                _, speed = _fit_dub_segment_sync(raw, dst, raw_duration=2.4, target_slot=2.0, allow_speedup=True)

        self.assertAlmostEqual(speed, 1.2, places=2)
        self.assertIn("atempo=1.2", observed["filters"])
        self.assertNotIn("atrim", observed["filters"])

    def test_fit_dub_segment_sync_keeps_native_speed_by_default(self):
        from src.modules.tts.audio_dubber import _fit_dub_segment_sync

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.wav"
            dst = Path(tmp) / "fit.wav"
            subprocess.run(
                [ffmpeg_cmd(), "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(raw)],
                check=True, capture_output=True,
            )
            with patch("src.modules.tts.audio_dubber._run") as run:
                _, speed = _fit_dub_segment_sync(raw, dst, raw_duration=3.0, target_slot=2.0)

            run.assert_not_called()
            self.assertEqual(speed, 1.0)
            self.assertEqual(dst.read_bytes(), raw.read_bytes())

    def test_render_does_not_speed_up_overflowing_clips_and_pushes_the_next_one(self):
        self._render_overflow(allow_speedup=False, expect_speeds=[1.0, 1.0])

    def test_render_speeds_up_overflowing_clips_by_default_up_to_1_30(self):
        # câu 2 bị đẩy trễ quá cửa sổ: vẫn tua 1.30x để đuổi kịp, không để độ trễ cộng dồn
        self._render_overflow(allow_speedup=None, expect_speeds=[1.3, 1.3])

    def _render_overflow(self, allow_speedup, expect_speeds):
        from src.modules.tts.audio_dubber import render_dubbed_outputs
        extra = {} if allow_speedup is None else {"allow_speedup": allow_speedup}

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            video = out_dir / "video_ready.mp4"
            video.write_bytes(b"mp4")

            def fake_synth(text, out_path, **_kw):
                out_path.write_bytes(b"wav")
                return out_path

            def fake_duration(path):
                return 10.0 if Path(path).suffix == ".mp4" else 3.0

            logs = []
            with patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                    patch("src.modules.tts.audio_dubber.probe_duration", side_effect=fake_duration), \
                    patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=2.0), \
                    patch("src.modules.tts.audio_dubber._run") as run, \
                    patch("src.modules.tts.audio_dubber._build_dub_track"), \
                    patch("src.modules.tts.audio_dubber._mux_dubbed_video"), \
                    patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
                res = render_dubbed_outputs(
                    video, [{"start": 0.0, "end": 1.0, "text": "Câu một."}, {"start": 1.5, "end": 2.0, "text": "Câu hai."}],
                    out_dir, mode="preset", engine_mode="voicestudio",
                    remote_api_base="http://127.0.0.1:3900", preset_voice="v1",
                    ref_audio="", ref_text="", log_cb=logs.append, **extra,
                )

            clips = json.loads(res["timeline"].read_text(encoding="utf-8"))["tracks"][0]["clips"]
            self.assertEqual([clip["speed"] for clip in clips], expect_speeds)
            if expect_speeds == [1.0, 1.0]:
                run.assert_not_called()
            else:
                self.assertTrue(any("atempo" in " ".join(map(str, c.args[0])) for c in run.call_args_list))
            self.assertGreaterEqual(clips[1]["start_ms"], 3000)  # probe giả trả 3s nên vẫn đẩy câu sau
            self.assertTrue(any("Timeline" in line for line in logs))

    def _render_texts(self, **kwargs):
        from src.modules.tts.audio_dubber import render_dubbed_outputs

        segments = [
            {"start": 0.0, "end": 1.0, "text": "Xin chao"},
            {"start": 1.1, "end": 3.0, "text": "ban nhe."},
            {"start": 3.05, "end": 3.5, "text": "  "},
        ]
        spoken = []

        def fake_synth(text, out_path, **_kw):
            spoken.append(text)
            out_path.write_bytes(b"RIFF" + b"x" * 200)  # đủ lớn để được dùng lại
            return out_path

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            video = out_dir / "video_ready.mp4"
            video.write_bytes(b"mp4")
            with patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}), \
                    patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                    patch("src.modules.tts.audio_dubber.probe_duration", return_value=1.0), \
                    patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=5.0), \
                    patch("src.modules.tts.audio_dubber._build_dub_track"), \
                    patch("src.modules.tts.audio_dubber._mux_dubbed_video"), \
                    patch("src.modules.tts.audio_dubber.requests.post") as post, \
                    patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
                res = render_dubbed_outputs(
                    video, segments, out_dir, mode="preset", engine_mode="voicestudio",
                    remote_api_base="http://127.0.0.1:3900", preset_voice="v1",
                    ref_audio="", ref_text="", **kwargs,
                )
            post.assert_not_called()
            clips = json.loads(res["timeline"].read_text(encoding="utf-8"))["tracks"][0]["clips"]
        return spoken, clips

    def test_render_keeps_one_clip_per_sentence_by_default(self):
        spoken, clips = self._render_texts()
        self.assertEqual(spoken, ["Xin chao", "ban nhe."])
        self.assertEqual([clip["target"]["start_ms"] for clip in clips], [0, 1100])

    def test_render_merges_lines_only_when_requested(self):
        spoken, clips = self._render_texts(merge_clusters=True)
        self.assertEqual(spoken, ["Xin chao ban nhe."])
        self.assertEqual(len(clips), 1)

    def test_render_dubbed_outputs_writes_v2_timeline_and_workflow_avoids_inplace_burn(self):
        from src.modules.tts.audio_dubber import render_dubbed_outputs

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            video = out_dir / "video_ready.mp4"
            video.write_bytes(b"mp4")

            def fake_synth(text, out_path, **_kw):
                out_path.write_bytes(b"wav")
                return out_path

            with patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                    patch("src.modules.tts.audio_dubber.probe_duration", side_effect=[10.0, 1.4, 1.2, 1.2]), \
                    patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=5.0), \
                    patch("src.modules.tts.audio_dubber._fit_dub_segment_sync", return_value=(out_dir / "x.wav", 1.17)), \
                    patch("src.modules.tts.audio_dubber._build_dub_track"), \
                    patch("src.modules.tts.audio_dubber._mux_dubbed_video"):
                with patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
                    res = render_dubbed_outputs(
                        video, [{"start": 0.5, "end": 1.7, "text": "Xin chào, bạn nhé."}],
                        out_dir, mode="preset", engine_mode="voicestudio",
                        remote_api_base="http://127.0.0.1:3900", preset_voice="v1",
                        ref_audio="", ref_text="",
                    )

            data = json.loads(res["timeline"].read_text(encoding="utf-8"))
            self.assertEqual(data["version"], 2)
            clip = data["tracks"][0]["clips"][0]
            self.assertEqual(clip["target"], {"start_ms": 500, "end_ms": 1700})
            self.assertAlmostEqual(clip["speed"], 1.17, places=2)


if __name__ == "__main__":
    unittest.main()
