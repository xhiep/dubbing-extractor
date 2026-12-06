"""Y2a: nhận diện lại một khoảng — đổi mốc, gợi ý khoảng, lọc câu trùng, thêm hàng loạt có undo."""
import unittest

from src.modules.workflow import _apply_subtitle_timing
from src.timeline.commands import CommandStack, make_add_subtitles_command
from src.timeline.model import Project, SubtitleItem
from src.timeline.redetect import (
    MAX_RANGE_MS, audio_s_to_timeline_ms, rows_from_translated, suggest_range, timeline_ms_to_audio_s,
    timing_params, validate_range,
)


def _sub(i, a, b):
    return SubtitleItem(id=i, start_ms=a, end_ms=b, text=f"s{i}")


class TimingTests(unittest.TestCase):
    def test_params_default_and_garbage(self):
        self.assertEqual(timing_params(None), (1.0, 0.0, 1.0))
        self.assertEqual(timing_params({"subtitle_timing_scale": "x", "video_speed": 0, "subtitle_offset_sec": None}),
                         (1.0, 0.0, 1.0))
        self.assertEqual(timing_params({"subtitle_timing_scale": 1.02, "subtitle_offset_sec": -0.5, "video_speed": 1.25}),
                         (1.02, -0.5, 1.25))

    def test_roundtrip_and_same_formula_as_workflow(self):
        scale, offset, speed = 1.02, 0.7, 1.25
        for sec in (0.0, 3.3, 1234.567):
            ms = audio_s_to_timeline_ms(sec, scale, offset, speed)
            self.assertAlmostEqual(timeline_ms_to_audio_s(ms, scale, offset, speed), sec, delta=0.002)
            wf = _apply_subtitle_timing([{"start": sec, "end": sec + 1}], scale, offset, speed)[0]["start"]
            self.assertAlmostEqual(ms / 1000.0, wf, delta=0.001)


class RangeTests(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(validate_range(-5, 2000), (0, 2000))
        with self.assertRaises(ValueError):
            validate_range(1000, 1300)
        with self.assertRaises(ValueError):
            validate_range(0, MAX_RANGE_MS + 1)

    def test_suggest_uses_gap_between_neighbours(self):
        subs = [_sub(1, 0, 2000), _sub(2, 9000, 10_000)]
        self.assertEqual(suggest_range(subs, 5000), (2000, 9000))

    def test_suggest_falls_back_when_inside_a_sub_or_gap_tiny(self):
        subs = [_sub(1, 0, 6000), _sub(2, 6400, 9000)]
        self.assertEqual(suggest_range(subs, 3000), (3000, 13_000))
        self.assertEqual(suggest_range(subs, 6200), (6200, 16_200))

    def test_suggest_after_last_sub_uses_fallback(self):
        self.assertEqual(suggest_range([_sub(1, 0, 2000)], 5000, fallback_ms=8000), (5000, 13_000))


class RowsTests(unittest.TestCase):
    SEGS = [
        {"start": 10.0, "end": 12.0, "text": " Một ", "original": "一"},
        {"start": 12.5, "end": 14.0, "text": "   ", "original": "二"},
        {"start": 15.0, "end": 19.0, "text": "Ba", "original": "三"},
    ]

    def test_maps_clamps_and_drops_empty(self):
        rows, skipped = rows_from_translated(self.SEGS, 9000, 17_000)
        self.assertEqual([(r["start_ms"], r["end_ms"], r["text"]) for r in rows], [(10_000, 12_000, "Một"), (15_000, 17_000, "Ba")])
        self.assertEqual(rows[0]["original"], "一")
        self.assertEqual(skipped, 1)

    def test_applies_timeline_transform(self):
        rows, _ = rows_from_translated(self.SEGS[:1], 0, 60_000, scale=1.0, offset_s=2.0, speed=2.0)
        self.assertEqual((rows[0]["start_ms"], rows[0]["end_ms"]), (7000, 8000))

    def test_skips_rows_mostly_covered_by_existing_subs_but_keeps_slight_overlap(self):
        existing = [_sub(1, 10_000, 11_500)]  # che 1500/2000 của câu 1
        rows, skipped = rows_from_translated(self.SEGS, 9000, 20_000, existing)
        self.assertEqual([r["text"] for r in rows], ["Ba"])
        self.assertEqual(skipped, 2)
        rows, _ = rows_from_translated(self.SEGS[:1], 9000, 20_000, [_sub(1, 11_100, 13_000)])  # che 900/2000
        self.assertEqual(len(rows), 1)
        rows, _ = rows_from_translated(self.SEGS[:1], 9000, 20_000, [_sub(1, 11_000, 13_000)])  # che đúng 1000/2000
        self.assertEqual(rows, [])  # biên: che >= một nửa thì bỏ

    def test_tiny_after_clamp_is_dropped(self):
        rows, skipped = rows_from_translated([{"start": 10.0, "end": 12.0, "text": "x"}], 11_950, 20_000)
        self.assertEqual((rows, skipped), ([], 1))


class AddSubtitlesCommandTests(unittest.TestCase):
    def test_adds_all_with_consecutive_ids_one_undo(self):
        p = Project(video="v")
        p.subtitles = [_sub(1, 0, 1000), _sub(5, 2000, 3000)]
        out, stack = [], CommandStack()
        rows = [{"start_ms": 4000, "end_ms": 5000, "text": "a"}, {"start_ms": 6000, "end_ms": 7000, "text": "b"}]
        stack.execute(make_add_subtitles_command(p, rows, out=out))
        self.assertEqual([s.id for s in out], [6, 7])
        self.assertTrue(all(s.clip_id is None for s in out))
        self.assertEqual(len(p.subtitles), 4)
        stack.undo()
        self.assertEqual([s.id for s in p.subtitles], [1, 5])
        stack.redo()
        self.assertEqual([s.id for s in p.subtitles], [1, 5, 6, 7])

    def test_no_rows_means_no_command(self):
        self.assertIsNone(make_add_subtitles_command(Project(video="v"), []))


if __name__ == "__main__":
    unittest.main()


class TimecodeParseTests(unittest.TestCase):
    """Y2e-1: người dùng gõ giờ theo phút (như đồng hồ timeline) hoặc giây thuần."""

    def test_minutes_seconds_millis_like_the_timeline_clock(self):
        from src.timeline.redetect import parse_timecode
        self.assertEqual(parse_timecode("08:09.491"), 489_491)
        self.assertEqual(parse_timecode("8:09.491"), 489_491)
        self.assertEqual(parse_timecode("08:09"), 489_000)
        self.assertEqual(parse_timecode("0:00.500"), 500)

    def test_plain_seconds_and_vietnamese_decimal_comma(self):
        from src.timeline.redetect import parse_timecode
        self.assertEqual(parse_timecode("489.491"), 489_491)
        self.assertEqual(parse_timecode("489,491"), 489_491)
        self.assertEqual(parse_timecode("90"), 90_000)
        self.assertEqual(parse_timecode("  12.5  "), 12_500)

    def test_hours_and_fraction_rounding(self):
        from src.timeline.redetect import parse_timecode
        self.assertEqual(parse_timecode("1:02:03"), 3_723_000)
        self.assertEqual(parse_timecode("1:02:03.250"), 3_723_250)
        self.assertEqual(parse_timecode("0:01.9996"), 2_000)  # làm tròn tới mili giây

    def test_bad_input_raises_value_error_with_message(self):
        from src.timeline.redetect import parse_timecode
        for bad in ("", "   ", "abc", "-5", "8:75", "1:75:00", "1:2:3:4", "8:", ":30", "1..2", "08:09.x"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    parse_timecode(bad)
                self.assertTrue(str(ctx.exception))

    def test_boundaries_59_ok_60_rejected(self):
        from src.timeline.redetect import parse_timecode
        self.assertEqual(parse_timecode("8:59"), 539_000)
        self.assertEqual(parse_timecode("1:59:59"), 7_199_000)
        self.assertEqual(parse_timecode("75"), 75_000)  # giây thuần được vượt 59
        for bad in ("8:60", "1:60:00", "1:00:60"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_timecode(bad)

    def test_roundtrip_with_format_ms_timecode(self):
        from src.timeline.model import format_ms_timecode
        from src.timeline.redetect import parse_timecode
        for ms in (0, 999, 60_000, 489_491, 3_599_999):
            self.assertEqual(parse_timecode(format_ms_timecode(ms)), ms)


class RangeTextTests(unittest.TestCase):
    def test_parse_range_text_ok(self):
        from src.timeline.redetect import parse_range_text
        self.assertEqual(parse_range_text("08:09.491", "08:38.580"), (489_491, 518_580))

    def test_parse_range_text_names_the_bad_field(self):
        from src.timeline.redetect import parse_range_text
        with self.assertRaises(ValueError) as a:
            parse_range_text("xx", "08:38")
        self.assertIn("Từ", str(a.exception))
        with self.assertRaises(ValueError) as b:
            parse_range_text("08:09", "yy")
        self.assertIn("Đến", str(b.exception))

    def test_end_must_be_after_start(self):
        from src.timeline.redetect import parse_range_text
        with self.assertRaises(ValueError) as ctx:
            parse_range_text("08:38", "08:09")
        self.assertIn("sau", str(ctx.exception))

    def test_equal_start_and_end_gets_the_order_message(self):
        from src.timeline.redetect import parse_range_text
        with self.assertRaises(ValueError) as ctx:
            parse_range_text("08:09", "08:09")
        self.assertIn("sau", str(ctx.exception))

    def test_reuses_validate_range_limits(self):
        from src.timeline.redetect import parse_range_text
        with self.assertRaises(ValueError):
            parse_range_text("00:10.000", "00:10.200")  # quá ngắn
        with self.assertRaises(ValueError):
            parse_range_text("00:00", "11:00")  # quá dài (> 10 phút)

    def test_summary_text(self):
        from src.timeline.redetect import format_range_summary
        self.assertEqual(format_range_summary(489_491, 518_580), "29,1 giây")
        self.assertEqual(format_range_summary(0, 65_000), "1 phút 05 giây")
        self.assertEqual(format_range_summary(5_000, 5_000), "0 giây")
        self.assertEqual(format_range_summary(9_000, 5_000), "0 giây")


class RangeFromDragTests(unittest.TestCase):
    """Y2e-3: Shift+kéo trên thước -> khoảng (start, end) đã sắp thứ tự, kẹp biên, bám mép."""

    def test_orders_the_two_ends_whichever_way_you_drag(self):
        from src.timeline.redetect import range_from_drag
        self.assertEqual(range_from_drag(2000, 9000, 60_000), (2000, 9000))
        self.assertEqual(range_from_drag(9000, 2000, 60_000), (2000, 9000))

    def test_clamps_to_zero_and_duration(self):
        from src.timeline.redetect import range_from_drag
        self.assertEqual(range_from_drag(-500, 70_000, 60_000), (0, 60_000))

    def test_snaps_each_end_to_nearby_points_only_within_threshold(self):
        from src.timeline.redetect import range_from_drag
        points = [0, 10_000, 20_000]
        self.assertEqual(range_from_drag(9_950, 20_040, 60_000, points, 80), (10_000, 20_000))
        self.assertEqual(range_from_drag(9_800, 20_300, 60_000, points, 80), (9_800, 20_300))

    def test_no_points_or_zero_threshold_means_no_snapping(self):
        from src.timeline.redetect import range_from_drag
        self.assertEqual(range_from_drag(9_950, 20_040, 60_000), (9_950, 20_040))
        self.assertEqual(range_from_drag(9_950, 20_040, 60_000, [10_000, 20_000], 0), (9_950, 20_040))

    def test_unknown_duration_only_clamps_at_zero(self):
        from src.timeline.redetect import range_from_drag
        self.assertEqual(range_from_drag(-5, 90_000, None), (0, 90_000))
