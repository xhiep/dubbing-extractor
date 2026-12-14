import tempfile
import unittest
from pathlib import Path

from src.modules.transcription.combined import recognize
from src.modules.transcription.merge_sources import merge_segments
from src.modules.transcription.subtitle_ocr import build_segments, lines_from_result, pick_subtitle_rows, region_pixels


def seg(start, end, text, **extra):
    return {"start": start, "end": end, "text": text, **extra}


class MergeTests(unittest.TestCase):
    def test_hardsub_replaces_misheard_whisper(self):
        ocr = [seg(1.0, 2.0, "连买个不漏油的", score=0.98), seg(2.0, 3.6, "液压泵的800信用点都凑不齐", score=0.97)]
        whisper = [seg(1.0, 1.8, "连麦克布楼"), seg(1.8, 2.4, "有的野鸭绑的"), seg(2.4, 3.6, "八倍信用元都凑不清")]
        merged, review = merge_segments(ocr, whisper)
        self.assertEqual([s["text"] for s in merged], [s["text"] for s in ocr])
        self.assertTrue(review)

    def test_keeps_speech_without_caption_and_drops_junk(self):
        ocr = [seg(0, 2, "我们即将进入检测区", score=0.99)]
        whisper = [seg(0, 2, "我们即将进入检测区"), seg(5, 6, "大家快跑"), seg(8, 9, "中文字幕——YK")]
        merged, review = merge_segments(ocr, whisper)
        self.assertEqual([s["text"] for s in merged], ["我们即将进入检测区", "大家快跑"])
        self.assertEqual([s["id"] for s in merged], [0, 1])
        self.assertEqual(len(review), 1)

    def test_joins_repeated_shout_and_drops_noise(self):
        ocr = [seg(15.5, 16.0, "阴阳归元！"), seg(16.0, 16.25, "阴阳，"), seg(16.5, 16.75, "阴阳，归元！")]
        whisper = [seg(0, 3.2, "我空心已流太久了"), seg(3.2, 15.5, "金陽龜的時候"),
                   seg(19.9, 20.7, "ulen"), seg(22.1, 23.0, "輝。")]
        merged, review = merge_segments(ocr, whisper)
        self.assertEqual([s["text"] for s in merged], ["我空心已流太久了", "阴阳归元！"])
        self.assertEqual((merged[1]["start"], merged[1]["end"]), (15.5, 16.75))
        self.assertEqual(sum(r["reason"].startswith("Đã bỏ") for r in review), 3)

    def test_low_confidence_uses_whisper(self):
        merged, _ = merge_segments([seg(0, 2, "乱码字", score=0.52)], [seg(0, 2, "正确的话")])
        self.assertEqual([s["text"] for s in merged], ["正确的话"])


class OcrHelperTests(unittest.TestCase):
    def test_groups_same_caption_and_removes_static_text(self):
        line = [("简直离谱", 0.9)]
        groups = build_segments([(0.0, line), (0.25, line), (0.5, []), (0.75, [("下一句话", 0.9)])], 0.25)
        self.assertEqual([(g["start"], g["end"], g["text"]) for g in groups],
                         [(0.0, 0.5, "简直离谱"), (0.75, 1.0, "下一句话")])
        watermark = [(i * 0.25, [("某某频道", 0.9)]) for i in range(400)]
        self.assertEqual(build_segments(watermark, 0.25), [])

    def test_line_filter_and_region(self):
        box = lambda x0, x1: [[x0, 0], [x1, 0], [x1, 10], [x0, 10]]
        result = [[box(300, 700), "中间字幕", 0.9], [box(0, 100), "角落水印", 0.9], [box(300, 700), "ABC", 0.9]]
        self.assertEqual(lines_from_result(result, 1000), [("中间字幕", 0.9)])
        y, h = region_pixels(1080, 5.0, 14.0)
        self.assertTrue(0 < y and y + h <= 1080)


class SubtitleRowTests(unittest.TestCase):
    def test_picks_repeated_row_and_ignores_scene_text(self):
        hits = [(990, 1030)] * 60 + [(940, 980)] * 8 + [(700, 760), (820, 900)]  # 2 dòng + chữ trong cảnh
        top, bottom = pick_subtitle_rows(hits, 120)
        self.assertLessEqual(top, 940)
        self.assertGreaterEqual(bottom, 1030)
        self.assertGreater(top, 900)

    def test_too_few_hits_returns_none(self):
        self.assertIsNone(pick_subtitle_rows([(990, 1030)] * 3, 120))


class RecognizeTests(unittest.TestCase):
    def run_case(self, source, ocr, whisper):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "v.mp4"
            video.write_bytes(b"x")
            return recognize(source, whisper, str(video), 5, 14, tmp, lambda _m: None, read_ocr=ocr)

    def test_ocr_failure_falls_back_to_whisper(self):
        def boom(*_a, **_k):
            raise ImportError("rapidocr")

        for source in ("ocr", "both"):
            self.assertEqual(self.run_case(source, boom, lambda: [seg(0, 1, "话")]), [seg(0, 1, "话")])

    def test_whisper_failure_keeps_ocr(self):
        def fail():
            raise RuntimeError("cuda")

        got = self.run_case("both", lambda *a, **k: [seg(0, 1, "字幕", score=0.9)], fail)
        self.assertEqual([s["text"] for s in got], ["字幕"])


if __name__ == "__main__":
    unittest.main()
