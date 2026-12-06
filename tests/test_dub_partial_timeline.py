"""U6a: lúc tạo giọng, ghi timeline dở ra FILE RIÊNG để tab Biên tập mở sớm (chỉ xem + nghe thử)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.tts.audio_dubber import PARTIAL_TIMELINE_NAME, render_dubbed_outputs
from src.timeline.live_edits import diff_edits, save_edits
from src.timeline.model import load_project

SEGMENTS = [
    {"start": 0.0, "end": 1.0, "text": "Câu một."},
    {"start": 1.5, "end": 2.5, "text": "Câu hai."},
    {"start": 3.0, "end": 4.0, "text": "Câu ba."},
    {"start": 4.5, "end": 5.5, "text": "Câu bốn."},
]


class PartialTimelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.video = self.out / "video_goc.mp4"
        self.video.write_bytes(b"mp4")
        self.partial_path = self.out / PARTIAL_TIMELINE_NAME

    def run_dub(self, partial_every=2, partial_cb=None, boom_on=None, segments=SEGMENTS):
        spoken = []

        def fake_synth(text, out_path, **_kw):
            if boom_on is not None and len(spoken) == boom_on:
                raise RuntimeError("TTS sập")
            spoken.append(text)
            out_path.write_bytes(b"RIFF" + b"x" * 200)
            return out_path

        with patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}), \
                patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                patch("src.modules.tts.audio_dubber.probe_duration", return_value=1.0), \
                patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9.0), \
                patch("src.modules.tts.audio_dubber._build_dub_track"), \
                patch("src.modules.tts.audio_dubber._mux_dubbed_video"), \
                patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
            return render_dubbed_outputs(
                self.video, [dict(s) for s in segments], self.out, mode="preset", engine_mode="voicestudio",
                remote_api_base="http://127.0.0.1:3900", preset_voice="v1", ref_audio="", ref_text="",
                render_video=False, partial_every=partial_every, partial_cb=partial_cb)

    def read(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def test_snapshots_are_written_at_first_clip_and_every_n_but_not_at_the_end(self):
        seen = []

        def cb(path, done, total):
            data = self.read(path)  # đọc ngay lúc được báo: file phải đã ghi xong
            seen.append((done, total, len(data["tracks"][0]["clips"]), len(data["subtitles"]), data["partial"]))

        self.run_dub(partial_every=2, partial_cb=cb)
        self.assertEqual(seen, [
            (1, 4, 1, 4, {"done": 1, "total": 4}),
            (2, 4, 2, 4, {"done": 2, "total": 4}),
        ])

    def test_snapshot_shows_every_subtitle_but_links_only_finished_clips(self):
        snapshots = {}
        self.run_dub(partial_every=1, partial_cb=lambda p, d, t: snapshots.update({d: self.read(p)}))
        subs = snapshots[2]["subtitles"]
        self.assertEqual([s["text"] for s in subs], ["Câu một.", "Câu hai.", "Câu ba.", "Câu bốn."])
        self.assertEqual([s.get("clip_id") for s in subs], [1, 2, None, None])

    def test_snapshot_loads_with_the_real_model(self):
        loaded = []
        # Nạp ngay lúc được báo: sau khi lượt chạy xong, bản dở đã bị xóa.
        self.run_dub(partial_every=1, partial_cb=lambda p, d, t: loaded.append(load_project(p, backup_v1=False)))
        project, migrated = loaded[0]
        self.assertFalse(migrated)
        self.assertEqual((len(project.dub_track.clips), len(project.subtitles)), (1, 4))
        self.assertEqual(project.video, "video_goc.mp4")

    def test_snapshot_subtitles_match_the_final_ones(self):
        snapshots = {}
        result = self.run_dub(partial_every=1, partial_cb=lambda p, d, t: snapshots.update({d: self.read(p)}))
        final = self.read(result["timeline"])["subtitles"]
        key = lambda s: (s["id"], s["start_ms"], s["end_ms"], s["text"])
        self.assertEqual([key(s) for s in snapshots[2]["subtitles"]], [key(s) for s in final])

    def test_partial_file_is_removed_and_final_has_no_partial_key(self):
        result = self.run_dub(partial_every=1)
        self.assertFalse(self.partial_path.exists())
        self.assertNotIn("partial", self.read(result["timeline"]))
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.endswith(".part")], [])

    def test_real_timeline_is_never_touched_while_running(self):
        """Người dùng đã chỉnh tay dub_timeline.json; lượt chạy sập giữa chừng không được đụng vào nó."""
        real = self.out / "dub_timeline.json"
        real.write_text('{"edited_by_user": true}', encoding="utf-8")
        with self.assertRaises(RuntimeError):
            self.run_dub(partial_every=1, boom_on=2)
        self.assertEqual(real.read_text(encoding="utf-8"), '{"edited_by_user": true}')
        self.assertEqual(self.read(self.partial_path)["partial"], {"done": 2, "total": 4})  # còn lại để mở xem

    def test_callback_failure_does_not_stop_dubbing(self):
        def bad(*_a):
            raise ValueError("giao diện lỗi")

        result = self.run_dub(partial_every=1, partial_cb=bad)
        self.assertEqual(len(self.read(result["timeline"])["tracks"][0]["clips"]), 4)

    def test_user_edits_made_while_running_are_in_the_final_timeline(self):
        """U6e: kéo clip #1 trong lúc đang tạo giọng, xong lượt không được mất."""
        def edit(path, done, total):
            if done != 1:
                return
            base = load_project(path, backup_v1=False)[0].to_dict()
            now = json.loads(json.dumps(base))
            now["tracks"][0]["clips"][0]["start_ms"] = 700
            save_edits(self.out, diff_edits(base, now))

        result = self.run_dub(partial_every=1, partial_cb=edit)
        starts = [c["start_ms"] for c in self.read(result["timeline"])["tracks"][0]["clips"]]
        self.assertEqual(starts[0], 700)
        self.assertEqual(len(starts), 4)

    def test_mix_edits_made_while_running_are_in_the_final_timeline(self):
        """U12: chỉnh Giọng gốc/Nhạc/A2/mute trong lúc đang tạo giọng, xong lượt không được mất."""
        def edit(path, done, total):
            if done != 1:
                return
            base = load_project(path, backup_v1=False)[0].to_dict()
            now = json.loads(json.dumps(base))
            now.update(source_volume=0.6, music_volume=0.3)
            now["tracks"][0]["mute"] = True
            save_edits(self.out, diff_edits(base, now))

        result = self.run_dub(partial_every=1, partial_cb=edit)
        final = self.read(result["timeline"])
        self.assertEqual((final["source_volume"], final["music_volume"]), (0.6, 0.3))
        self.assertTrue(final["tracks"][0]["mute"])
        self.assertEqual(len(final["tracks"][0]["clips"]), 4)

    def test_mix_edit_saved_before_any_voice_exists_is_applied(self):
        """U12: chỉnh ở bản xem trước (chưa có giọng nào), file chỉnh sửa có sẵn trước khi lượt tạo giọng chạy."""
        save_edits(self.out, {"mix": {"source_volume": 0.45}})
        final = self.read(self.run_dub(partial_every=0)["timeline"])
        self.assertEqual(final["source_volume"], 0.45)
        self.assertEqual(final["dub_volume"], 1.35)  # thứ không chỉnh vẫn theo mặc định của app

    def test_zero_disables_snapshots(self):
        calls = []
        self.run_dub(partial_every=0, partial_cb=lambda *a: calls.append(a))
        self.assertEqual(calls, [])
        self.assertFalse(self.partial_path.exists())

    def test_single_line_never_writes_a_snapshot(self):
        calls = []
        self.run_dub(partial_every=1, partial_cb=lambda *a: calls.append(a), segments=SEGMENTS[:1])
        self.assertEqual(calls, [])  # câu đầu cũng là câu cuối: bản thật ra ngay


if __name__ == "__main__":
    unittest.main()
