import unittest

from src.utils.review_table import ReviewRow, parse_time, rows_to_segments, segments_to_rows

SEGS = [
    {"start": 0.0, "end": 1.2345, "text": "Xin chào.", "original": "你好", "timing_source": "word_map"},
    {"start": 1.5, "end": 3.0, "text": "Tạm biệt.", "original": "再见", "timing_source": "ratio_fallback"},
    {"start": 3.0, "end": 4.0, "text": "Google dịch.", "original": "谷歌"},
]


class SegmentsToRowsTests(unittest.TestCase):
    def test_flags_only_ratio_fallback(self):
        rows = segments_to_rows(SEGS)
        self.assertEqual([row.is_risky for row in rows], [False, True, False])
        self.assertEqual(rows[0], ReviewRow(0.0, 1.2345, "Xin chào.", False))

    def test_no_timing_source_means_no_risky_rows(self):
        rows = segments_to_rows([{"start": 0, "end": 1, "text": "a"}])
        self.assertFalse(rows[0].is_risky)

    def test_empty(self):
        self.assertEqual(segments_to_rows([]), [])


class ParseTimeTests(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_time(2), 2.0)
        self.assertEqual(parse_time("12.5"), 12.5)
        self.assertEqual(parse_time(" 12,5 "), 12.5)
        self.assertAlmostEqual(parse_time("01:02.345"), 62.345)
        self.assertAlmostEqual(parse_time("1:01:02.5"), 3662.5)

    def test_invalid(self):
        for bad in ("", "  ", "abc", "-1", "1:2:3:4", "nan", "inf", True, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_time(bad)


class RowsToSegmentsTests(unittest.TestCase):
    def _rows(self):
        return [[r.start, r.end, r.text] for r in segments_to_rows(SEGS)]

    def test_unchanged_rows_roundtrip_exactly_and_keep_extra_fields(self):
        self.assertEqual(rows_to_segments(self._rows(), SEGS), SEGS)

    def test_millisecond_display_does_not_shift_original_time(self):
        rows = self._rows()
        rows[0][1] = "00:01.235"  # what a ms-formatted cell would show for 1.2345
        self.assertEqual(rows_to_segments(rows, SEGS)[0]["end"], 1.2345)

    def test_edit_text_and_time(self):
        rows = self._rows()
        rows[1] = ["1.6", "3,2", "  Hẹn gặp lại.  "]
        seg = rows_to_segments(rows, SEGS)[1]
        self.assertEqual((seg["start"], seg["end"], seg["text"]), (1.6, 3.2, "Hẹn gặp lại."))
        self.assertEqual(seg["timing_source"], "ratio_fallback")
        self.assertEqual(seg["original"], "再见")

    def test_every_reviewed_text_ends_with_sentence_punctuation(self):
        rows = self._rows()
        rows[0][2] = "Xin chào"
        rows[1][2] = "Bạn khỏe không?"
        rows[2][2] = "Rồi nhé,"
        texts = [seg["text"] for seg in rows_to_segments(rows, SEGS)]
        self.assertEqual(texts, ["Xin chào.", "Bạn khỏe không?", "Rồi nhé."])

    def test_punctuation_only_comma_counts_as_empty(self):
        rows = self._rows()
        rows[0][2] = " , "
        with self.assertRaises(ValueError):
            rows_to_segments(rows, SEGS)

    def test_does_not_mutate_originals(self):
        rows = self._rows()
        rows[0][2] = "Đổi"
        rows_to_segments(rows, SEGS)
        self.assertEqual(SEGS[0]["text"], "Xin chào.")

    def test_validation_errors_name_the_row(self):
        cases = {
            2: (["2.0", "2.0", "x"], "Dòng 2"),
            3: (["1", "2", "   "], "Dòng 3"),
            1: (["abc", "2", "x"], "Dòng 1"),
        }
        for index, (row, prefix) in cases.items():
            rows = self._rows()
            rows[index - 1] = row
            with self.subTest(index=index), self.assertRaises(ValueError) as ctx:
                rows_to_segments(rows, SEGS)
            self.assertIn(prefix, str(ctx.exception))

    def test_row_count_mismatch_and_short_row(self):
        with self.assertRaises(ValueError):
            rows_to_segments(self._rows()[:2], SEGS)
        rows = self._rows()
        rows[0] = [0.0, 1.0]
        with self.assertRaises(ValueError):
            rows_to_segments(rows, SEGS)


if __name__ == "__main__":
    unittest.main()
