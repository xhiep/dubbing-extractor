import unittest

from src.utils.segment_filter import drop_junk_segments, has_words


def seg(text, start=0.0, end=1.0, **extra):
    return {"start": start, "end": end, "text": text, **extra}


class HasWordsTests(unittest.TestCase):
    def test_letters_digits_and_any_script_count_as_words(self):
        for text in ("Xin chào.", "TÔI", "你好", "2024", "a", "ありがとう", "Привет"):
            with self.subTest(text=text):
                self.assertTrue(has_words(text))

    def test_blank_or_symbol_only_text_has_no_words(self):
        for text in ("", " ", "\n\t ", "...", "…", "♪", "♪ ♪", "。", "-- !?", "😀"):
            with self.subTest(text=text):
                self.assertFalse(has_words(text))

    def test_non_text_values_have_no_words(self):
        for value in (None, 0, 12, [], {}):
            with self.subTest(value=value):
                self.assertFalse(has_words(value))


class DropJunkSegmentsTests(unittest.TestCase):
    def test_drops_blank_zero_length_segments_like_the_ones_whisper_leaves_at_the_end(self):
        segments = [
            seg("Xin chào.", 0.0, 2.0),
            seg("", 130 * 60 + 37.26, 130 * 60 + 37.26),
            seg("", 130 * 60 + 38.22, 130 * 60 + 38.22),
            seg("  ", 130 * 60 + 38.24, 130 * 60 + 38.24),
            seg("Tạm biệt.", 130 * 60 + 40.0, 130 * 60 + 41.0),
        ]
        kept, dropped = drop_junk_segments(segments)
        self.assertEqual([item["text"] for item in kept], ["Xin chào.", "Tạm biệt."])
        self.assertEqual(dropped, 3)

    def test_keeps_order_and_returns_the_same_objects_with_every_field(self):
        first = seg("Một.", 0, 1, original="一", timing_source="word_map", words=[{"word": "一"}])
        second = seg("Hai.", 1, 2, original="二")
        kept, dropped = drop_junk_segments([first, seg(""), second])
        self.assertIs(kept[0], first)
        self.assertIs(kept[1], second)
        self.assertEqual(first["timing_source"], "word_map")
        self.assertEqual(dropped, 1)

    def test_symbol_only_segments_are_dropped_but_digits_are_kept(self):
        kept, dropped = drop_junk_segments([seg("♪"), seg("..."), seg("2024"), seg("OK?")])
        self.assertEqual([item["text"] for item in kept], ["2024", "OK?"])
        self.assertEqual(dropped, 2)

    def test_missing_text_key_is_dropped(self):
        kept, dropped = drop_junk_segments([{"start": 0, "end": 1}, seg("Có chữ.")])
        self.assertEqual([item["text"] for item in kept], ["Có chữ."])
        self.assertEqual(dropped, 1)

    def test_does_not_modify_the_input_list(self):
        segments = [seg("a"), seg(""), seg("b")]
        snapshot = list(segments)
        drop_junk_segments(segments)
        self.assertEqual(segments, snapshot)

    def test_empty_input(self):
        self.assertEqual(drop_junk_segments([]), ([], 0))

    def test_all_blank_input_gives_empty_list(self):
        self.assertEqual(drop_junk_segments([seg(""), seg(" ")]), ([], 2))

    def test_entries_that_are_not_dicts_are_kept_for_later_validation(self):
        kept, dropped = drop_junk_segments(["lạ", None, seg("")])
        self.assertEqual(kept, ["lạ", None])
        self.assertEqual(dropped, 1)


if __name__ == "__main__":
    unittest.main()
