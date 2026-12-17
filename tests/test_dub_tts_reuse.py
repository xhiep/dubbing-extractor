"""Bấm Xử lý lại sau khi lỗi không được đọc TTS lại cả nghìn cụm đã có."""
import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.tts.audio_dubber import render_dubbed_outputs

SEGMENTS = [
    {"start": 0.0, "end": 1.0, "text": "Câu một."},
    {"start": 1.5, "end": 2.5, "text": "Câu hai."},
    {"start": 3.0, "end": 4.0, "text": "Câu ba."},
    {"start": 4.5, "end": 5.5, "text": "Câu bốn."},
]


class TtsReuseTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self.video = self.out / "video_ready.mp4"
        self.video.write_bytes(b"mp4")

    def tearDown(self):
        self._tmp.cleanup()

    def _raw_files(self, result):
        clips = json.loads(result["timeline"].read_text(encoding="utf-8"))["tracks"][0]["clips"]
        return [self.out / "dub_segments" / c["raw_audio"] for c in clips]

    def _run(self, segments=SEGMENTS, voice="v1", boom_on=None, hard_kill=False, kill_before_key=False,
             parallel=1, busy_once=()):
        spoken = []
        busy = set(busy_once)

        def fake_synth(text, out_path, **_kw):
            if boom_on is not None and len(spoken) == boom_on:
                if hard_kill:  # file ghi dở rồi tiến trình bị giết
                    out_path.write_bytes(b"RIFF" + b"x" * 120)
                raise RuntimeError("TTS sập")
            if text in busy:  # VoiceStudio hết worker: 429, chưa chạy gì
                busy.discard(text)
                raise RuntimeError("VoiceStudio HTTP 429: busy")
            spoken.append(text)
            out_path.write_bytes(b"RIFF" + b"x" * 200)
            return out_path

        logs = []
        # kill_before_key: tiến trình bị giết sau khi đọc xong nhưng trước khi kịp ghi dấu .key
        no_key = patch("src.modules.tts.audio_dubber._write_tts_key", lambda *a, **k: None) if kill_before_key else contextlib.nullcontext()
        with no_key, patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}), \
                patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                patch("src.modules.tts.audio_dubber.probe_duration", return_value=1.0), \
                patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9.0), \
                patch("src.modules.tts.audio_dubber._build_dub_track"), \
                patch("src.modules.tts.audio_dubber._mux_dubbed_video"), \
                patch("src.modules.tts.audio_dubber._TTS_PARALLEL", parallel), \
                patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
            try:
                res = render_dubbed_outputs(
                    self.video, [dict(s) for s in segments], self.out, mode="preset", engine_mode="voicestudio",
                    remote_api_base="http://127.0.0.1:3900", preset_voice=voice,
                    ref_audio="", ref_text="", log_cb=logs.append,
                    allow_speedup=False)  # file WAV giả, test chỉ về dùng lại giọng
            except RuntimeError:
                if boom_on is None:
                    raise
                res = None
        return spoken, logs, res

    def test_second_run_reuses_every_clip(self):
        first, _l, res1 = self._run()
        second, logs, res2 = self._run()
        self.assertEqual(first, ["Câu một.", "Câu hai.", "Câu ba.", "Câu bốn."])
        self.assertEqual(second, [])
        self.assertTrue(any("dung lai" in line for line in logs))
        clips = lambda r: json.loads(r["timeline"].read_text(encoding="utf-8"))["tracks"][0]["clips"]
        self.assertEqual([c["start_ms"] for c in clips(res1)], [c["start_ms"] for c in clips(res2)])

    def test_render_video_false_builds_timeline_without_muxing(self):
        with patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                patch("src.modules.tts.audio_dubber.probe_duration", return_value=1.0), \
                patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9.0), \
                patch("src.modules.tts.audio_dubber._build_dub_track") as track, \
                patch("src.modules.tts.audio_dubber._mux_dubbed_video") as mux, \
                patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech",
                      side_effect=lambda text, out_path, **_kw: out_path.write_bytes(b"RIFF" + b"x" * 200)):
            res = render_dubbed_outputs(
                self.video, [dict(s) for s in SEGMENTS], self.out, mode="preset", engine_mode="voicestudio",
                remote_api_base="http://127.0.0.1:3900", preset_voice="v1", ref_audio="", ref_text="",
                render_video=False)
        mux.assert_not_called()
        track.assert_called_once()
        self.assertNotIn("dub_video", res)
        self.assertEqual(json.loads(res["timeline"].read_text(encoding="utf-8"))["video"], "video_ready.mp4")
        self.assertTrue(res["dub_srt"].exists())

    def test_timeline_records_the_spoken_text(self):
        _s, _l, res = self._run()
        clips = json.loads(res["timeline"].read_text(encoding="utf-8"))["tracks"][0]["clips"]
        self.assertEqual([c["voice_text"] for c in clips], [s["text"] for s in SEGMENTS])

    def test_only_edited_line_is_spoken_again(self):
        self._run()
        edited = [dict(s) for s in SEGMENTS]
        edited[2]["text"] = "Câu ba đã sửa."
        spoken, _l, _r = self._run(edited)
        self.assertEqual(spoken, ["Câu ba đã sửa."])

    def test_changing_voice_redoes_everything(self):
        self._run(voice="v1")
        spoken, _l, _r = self._run(voice="v2")
        self.assertEqual(len(spoken), 4)

    def test_parallel_tts_retries_busy_server(self):
        # 3 câu gửi cùng lúc; "Câu hai." bị 429 một lần thì gửi lại, không bỏ câu nào
        spoken, logs, res = self._run(parallel=3, busy_once=["Câu hai."])
        self.assertEqual(sorted(spoken), sorted(["Câu một.", "Câu hai.", "Câu ba.", "Câu bốn."]))
        self.assertIsNotNone(res)
        self.assertFalse(any("dừng giữa chừng" in line for line in logs))

    def test_missing_or_empty_file_is_spoken_again(self):
        _s, _l, res = self._run()
        files = self._raw_files(res)
        files[1].unlink()
        files[3].write_bytes(b"")
        spoken, _l, _r = self._run()
        self.assertEqual(spoken, ["Câu hai.", "Câu bốn."])

    def test_progress_survives_a_crash_midway(self):
        spoken1, _l, res = self._run(boom_on=2)
        self.assertIsNone(res)
        self.assertEqual(spoken1, ["Câu một.", "Câu hai."])
        spoken2, _l, res2 = self._run()
        self.assertEqual(spoken2, ["Câu ba.", "Câu bốn."])
        self.assertIsNotNone(res2)

    def test_file_left_half_written_by_a_killed_run_is_never_trusted(self):
        # lần 1 xong cụm 3 với chữ A; lần 2 sửa thành B, ghi dở file rồi bị giết; lần 3 vẫn chữ B.
        a = [dict(s) for s in SEGMENTS]
        b = [dict(s) for s in SEGMENTS]
        b[2]["text"] = "Câu ba khác."
        self._run(a)
        spoken, _l, _r = self._run(b, boom_on=0, hard_kill=True)
        self.assertEqual(spoken, [])
        spoken2, _l, _r = self._run(b)
        self.assertEqual(spoken2, ["Câu ba khác."], "file dở của lần bị giết bị tin nhầm")
        spoken3, _l, _r = self._run(a)
        self.assertEqual(spoken3, [], "giọng của chữ A phải còn nguyên")

    def test_finished_file_without_key_is_not_mixed_up_with_old_text(self):
        # lần 2 đọc xong cụm 3 (chữ B) nhưng bị giết trước khi ghi .key: B phải đọc lại,
        # còn giọng của A nằm ở file khác nên dùng lại được.
        a = [dict(s) for s in SEGMENTS]
        b = [dict(s) for s in SEGMENTS]
        b[2]["text"] = "Câu ba khác."
        self._run(a)
        self._run(b, kill_before_key=True)
        spoken, _l, _r = self._run(a)
        self.assertEqual(spoken, [])
        spoken_b, _l, _r = self._run(b)
        self.assertEqual(spoken_b, ["Câu ba khác."])

    def test_progress_is_kept_when_run_stops_midway(self):
        first, _l, res = self._run(boom_on=2)
        self.assertIsNone(res)
        self.assertEqual(first, ["Câu một.", "Câu hai."])
        keys = sorted(p.name for p in (self.out / "dub_segments").glob("*.key"))
        self.assertEqual(len(keys), 2)

    def test_inserting_a_line_only_speaks_the_new_one(self):
        self._run()
        inserted = [dict(s) for s in SEGMENTS]
        inserted.insert(1, {"start": 1.1, "end": 1.4, "text": "Câu chen."})
        spoken, _l, _r = self._run(inserted)
        self.assertEqual(spoken, ["Câu chen."])

    def test_deleting_a_line_speaks_nothing(self):
        self._run()
        spoken, _l, res = self._run(SEGMENTS[1:])
        self.assertEqual(spoken, [])
        self.assertEqual(len(self._raw_files(res)), 3)

    def test_old_numbered_files_are_reused_and_left_in_place(self):
        _s, _l, res = self._run()
        old = []
        for number, path in enumerate(self._raw_files(res), start=1):
            target = path.with_name(f"seg_{number:04d}_raw.wav")
            path.rename(target)
            path.with_suffix(".key").rename(target.with_suffix(".key"))
            old.append(target)
        spoken, _l, res2 = self._run(SEGMENTS[1:])
        self.assertEqual(spoken, [])
        self.assertTrue(all(p.exists() for p in old), "timeline cũ vẫn cần file cũ")
        self.assertTrue(all(p.name.startswith("tts_") and p.exists() for p in self._raw_files(res2)))

if __name__ == "__main__":
    unittest.main()
