import json
import tempfile
import unittest
from pathlib import Path

from src.modules.transcription import whisper_chunks as wc


class PlanChunksTests(unittest.TestCase):
    def test_short_audio_is_one_chunk(self):
        self.assertEqual(wc.plan_chunks(700), [(0.0, 700)])
        self.assertEqual(wc.plan_chunks(0), [])

    def test_covers_everything_without_gap_or_overlap(self):
        total = 7860.0  # 2h11
        chunks = wc.plan_chunks(total)
        self.assertEqual(chunks[0][0], 0.0)
        self.assertEqual(chunks[-1][1], total)
        for (a0, a1), (b0, b1) in zip(chunks, chunks[1:]):
            self.assertEqual(a1, b0)
            self.assertLess(a0, a1)
        self.assertGreater(len(chunks), 10)

    def test_cut_prefers_quiet_point_near_boundary(self):
        chunks = wc.plan_chunks(1500, target_sec=600, cut_points=[590.5, 640.0, 1195.0])
        self.assertEqual(chunks[0][1], 590.5)
        self.assertEqual(chunks[-1][1], 1500)

    def test_quiet_point_outside_reach_is_ignored(self):
        chunks = wc.plan_chunks(1500, target_sec=600, cut_points=[100.0])
        self.assertEqual(chunks[0][1], 600.0)

    def test_tiny_tail_is_merged(self):
        chunks = wc.plan_chunks(1230, target_sec=600, min_sec=60)
        self.assertEqual(chunks[-1][1], 1230)
        self.assertTrue(all(b - a >= 60 for a, b in chunks))

    def test_quiet_points(self):
        pts = wc.quiet_points([5, 5, 0.1, 5, 5, 5, 5, 5, 5, 5], 1.0, fraction=0.1)
        self.assertEqual(pts, [2.5])


class MergeTests(unittest.TestCase):
    def test_shift_moves_words_and_does_not_mutate_input(self):
        seg = {"id": 0, "start": 1.0, "end": 2.0, "text": "a",
               "words": [{"word": "a", "start": 1.0, "end": 2.0}]}
        out = wc.shift_segments([seg], 600)
        self.assertEqual(out[0]["start"], 601.0)
        self.assertEqual(out[0]["words"][0]["end"], 602.0)
        self.assertEqual(seg["start"], 1.0)
        self.assertEqual(seg["words"][0]["start"], 1.0)

    def test_merge_orders_by_offset_and_renumbers(self):
        a = [{"id": 0, "start": 1.0, "end": 2.0, "text": "a"}, {"id": 1, "start": 3.0, "end": 4.0, "text": "b"}]
        b = [{"id": 0, "start": 0.5, "end": 1.5, "text": "c"}]
        merged = wc.merge_chunk_results([(600.0, b), (0.0, a)])
        self.assertEqual([s["text"] for s in merged], ["a", "b", "c"])
        self.assertEqual([s["id"] for s in merged], [0, 1, 2])
        self.assertEqual(merged[2]["start"], 600.5)


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.audio = self.dir / "a.wav"
        self.audio.write_bytes(b"x" * 10)
        self.plan = [(0.0, 600.0), (600.0, 1200.0)]
        self.key = wc.make_progress_key(self.audio, "large", "zh", self.plan)
        self.path = self.dir / "p.json"

    def test_roundtrip(self):
        done = {0: [{"start": 1.0, "end": 2.0, "text": "a"}]}
        wc.save_progress(self.path, self.key, done)
        self.assertEqual(wc.load_progress(self.path, self.key), done)
        self.assertFalse(self.path.with_name("p.json.tmp").exists())

    def test_missing_or_corrupt_file_returns_empty(self):
        self.assertEqual(wc.load_progress(self.path, self.key), {})
        self.path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(wc.load_progress(self.path, self.key), {})
        self.path.write_text(json.dumps({"key": self.key, "done": {"0": "bad"}}), encoding="utf-8")
        self.assertEqual(wc.load_progress(self.path, self.key), {})

    def test_changed_model_language_or_plan_invalidates(self):
        wc.save_progress(self.path, self.key, {0: []})
        for other in (
            wc.make_progress_key(self.audio, "base", "zh", self.plan),
            wc.make_progress_key(self.audio, "large", "en", self.plan),
            wc.make_progress_key(self.audio, "large", "zh", [(0.0, 900.0), (900.0, 1200.0)]),
        ):
            self.assertEqual(wc.load_progress(self.path, other), {})

    def test_changed_audio_file_invalidates(self):
        import os
        wc.save_progress(self.path, self.key, {0: []})
        stat = self.audio.stat()
        os.utime(self.audio, (stat.st_atime, stat.st_mtime + 5))  # audio bị thay -> không dùng tiến độ cũ
        self.assertEqual(wc.load_progress(self.path, wc.make_progress_key(self.audio, "large", "zh", self.plan)), {})
        self.audio.write_bytes(b"x" * 99)
        self.assertEqual(wc.load_progress(self.path, wc.make_progress_key(self.audio, "large", "zh", self.plan)), {})

    def test_failed_save_keeps_old_file(self):
        wc.save_progress(self.path, self.key, {0: [{"text": "ok"}]})
        with self.assertRaises(TypeError):
            wc.save_progress(self.path, self.key, {0: [object()]})
        self.assertEqual(wc.load_progress(self.path, self.key), {0: [{"text": "ok"}]})
        self.assertFalse(self.path.with_name("p.json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
