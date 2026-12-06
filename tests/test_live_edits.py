"""U6e: chỉnh sửa trong lúc đang tạo giọng được lưu riêng và áp lại lên bản dở mới / bản thật."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.timeline.live_edits import EDITS_FILENAME, apply_edits, diff_edits, load_edits, save_edits


def clip(i, **extra):
    return {"id": i, "raw_audio": f"tts_{i}.wav", "start_ms": i * 1000, "speed": 1.0, **extra}


def sub(i, linked=True, **extra):
    data = {"id": i, "start_ms": i * 1000, "end_ms": i * 1000 + 800, "text": f"câu {i}"}
    if linked:
        data["clip_id"] = i
    return {**data, **extra}


def payload(done, total=4):
    return {
        "version": 2, "video": "v.mp4",
        "tracks": [{"id": "A2", "type": "dub", "clips": [clip(i) for i in range(1, done + 1)]}],
        "subtitles": [sub(i, linked=i <= done) for i in range(1, total + 1)],
    }


def clips(data):
    return {c["id"]: c for c in data["tracks"][0]["clips"]}


def subs(data):
    return {s["id"]: s for s in data["subtitles"]}


class LiveEditsTests(unittest.TestCase):
    def edited(self):
        base = payload(2)
        now = copy.deepcopy(base)
        now["tracks"][0]["clips"][0].update(start_ms=1500, speed=1.2)
        del now["tracks"][0]["clips"][1]
        now["tracks"][0]["clips"].append(clip(1_000_001, raw_audio="tts_1.wav"))
        now["subtitles"][0]["text"] = "sửa"
        return diff_edits(base, now)

    def test_edits_are_replayed_on_a_newer_snapshot(self):
        result = apply_edits(payload(4), self.edited())
        self.assertEqual((clips(result)[1]["start_ms"], clips(result)[1]["speed"]), (1500, 1.2))
        self.assertEqual(sorted(clips(result)), [1, 3, 4, 1_000_001])
        self.assertEqual(subs(result)[1]["text"], "sửa")
        self.assertEqual(subs(result)[3], subs(payload(4))[3])  # câu mới có giọng không bị bản cũ đè

    def test_applying_twice_changes_nothing(self):
        once = apply_edits(payload(4), self.edited())
        self.assertEqual(apply_edits(once, self.edited()), once)

    def test_edit_is_dropped_when_the_sentence_is_a_different_one(self):
        other = payload(4)
        other["tracks"][0]["clips"][0]["raw_audio"] = "tts_khac.wav"
        other["subtitles"][0]["text"] = "câu khác hẳn"
        result = apply_edits(other, self.edited())
        self.assertEqual(clips(result)[1]["start_ms"], 1000)
        self.assertEqual(subs(result)[1]["text"], "câu khác hẳn")

    def test_input_is_not_mutated_and_no_edits_is_identity(self):
        source = payload(2)
        self.assertEqual(apply_edits(source, None), source)
        apply_edits(source, self.edited())
        self.assertEqual(source, payload(2))

    def test_file_round_trip_and_corrupt_or_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertIsNone(load_edits(out))
            save_edits(out, self.edited())
            self.assertEqual(load_edits(out), json.loads(json.dumps(self.edited())))
            save_edits(out, diff_edits(payload(2), payload(2)))  # hoàn tác hết -> không còn file
            self.assertFalse((out / EDITS_FILENAME).exists())
            (out / EDITS_FILENAME).write_text("{hỏng", encoding="utf-8")
            self.assertIsNone(load_edits(out))


class MixEditsTests(unittest.TestCase):
    """U12: âm lượng giọng gốc/nhạc/A2, duck, mute/solo A2 chỉnh được ở bản dở và được giữ lại."""

    @staticmethod
    def mixed(done=2, **top):
        data = payload(done)
        data.update({"source_volume": 0.0, "music_volume": 0.0, "dub_volume": 1.0, "ducking": False})
        data.update(top)
        return data

    def test_changed_original_voice_survives_a_newer_snapshot(self):
        base = self.mixed(2)
        now = copy.deepcopy(base)
        now["source_volume"] = 0.6
        edits = diff_edits(base, now)
        self.assertEqual(edits, {"mix": {"source_volume": 0.6}})  # chỉ ghi thứ người dùng đổi
        result = apply_edits(self.mixed(4), edits)
        self.assertEqual(result["source_volume"], 0.6)
        self.assertEqual(result["music_volume"], 0.0)

    def test_untouched_values_follow_the_newer_snapshot(self):
        base = self.mixed(2)
        now = copy.deepcopy(base)
        now["source_volume"] = 0.6
        result = apply_edits(self.mixed(4, music_volume=0.5, dub_volume=1.35), diff_edits(base, now))
        self.assertEqual((result["music_volume"], result["dub_volume"]), (0.5, 1.35))

    def test_every_mix_control_is_recorded(self):
        base = self.mixed(2)
        now = copy.deepcopy(base)
        now.update(source_volume=0.25, music_volume=0.4, dub_volume=1.8, ducking=True)
        now["tracks"][0].update(mute=True, solo=True)
        edits = diff_edits(base, now)
        self.assertEqual(edits["mix"], {"source_volume": 0.25, "music_volume": 0.4, "dub_volume": 1.8,
                                        "ducking": True, "dub_mute": True, "dub_solo": True})
        result = apply_edits(self.mixed(4), edits)
        self.assertEqual((result["source_volume"], result["music_volume"], result["dub_volume"], result["ducking"]),
                         (0.25, 0.4, 1.8, True))
        self.assertEqual((result["tracks"][0]["mute"], result["tracks"][0]["solo"]), (True, True))

    def test_slider_rounding_is_not_an_edit(self):
        # Thanh trượt chỉ có bước 1%: 0.333 hiện là 33 -> 0.33 không được tính là người dùng đã chỉnh.
        base = self.mixed(2, music_volume=0.333)
        now = copy.deepcopy(base)
        now["music_volume"] = 0.33
        self.assertEqual(diff_edits(base, now), {})

    def test_returning_to_the_original_value_removes_the_edit(self):
        base = self.mixed(2)
        self.assertEqual(diff_edits(base, copy.deepcopy(base)), {})

    def test_payload_without_mix_fields_uses_model_defaults(self):
        # Bản dở từ bước 1 chưa có các khoá này: mặc định giống Project (0, 0, 1, tắt).
        now = copy.deepcopy(payload(2))
        now["source_volume"] = 0.5
        self.assertEqual(diff_edits(payload(2), now), {"mix": {"source_volume": 0.5}})

    def test_apply_is_idempotent_and_does_not_mutate(self):
        edits = {"mix": {"source_volume": 0.7, "dub_mute": True}}
        source = self.mixed(2)
        once = apply_edits(source, edits)
        self.assertEqual(source, self.mixed(2))
        self.assertEqual(apply_edits(once, edits), once)

    def test_mix_and_sentence_edits_live_in_the_same_file(self):
        base = self.mixed(2)
        now = copy.deepcopy(base)
        now["source_volume"] = 0.6
        now["tracks"][0]["clips"][0]["start_ms"] = 1500
        with tempfile.TemporaryDirectory() as tmp:
            save_edits(Path(tmp), diff_edits(base, now))
            result = apply_edits(self.mixed(4), load_edits(Path(tmp)))
        self.assertEqual((result["source_volume"], clips(result)[1]["start_ms"]), (0.6, 1500))

    def test_clearing_subtitle_edits_keeps_the_mix(self):
        from src.timeline.subtitle_edits import clear_subtitle_edits
        base = self.mixed(2)
        now = copy.deepcopy(base)
        now["source_volume"] = 0.6
        now["subtitles"][0]["text"] = "sửa"
        with tempfile.TemporaryDirectory() as tmp:
            save_edits(Path(tmp), diff_edits(base, now))
            clear_subtitle_edits(Path(tmp))
            self.assertEqual(load_edits(Path(tmp)), {"mix": {"source_volume": 0.6}})


if __name__ == "__main__":
    unittest.main()
