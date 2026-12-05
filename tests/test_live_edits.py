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


if __name__ == "__main__":
    unittest.main()
