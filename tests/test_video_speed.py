import unittest

from src.timeline.video_speed import (
    MAX_VIDEO_SPEED,
    MIN_VIDEO_SPEED,
    clamp_video_speed,
    media_ms_to_timeline_ms,
    resolve_video_speed,
    speed_label,
    stem_cache_name,
    timeline_ms_to_media_ms,
)


class ClampTests(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(clamp_video_speed(0.1), MIN_VIDEO_SPEED)
        self.assertEqual(clamp_video_speed(99), MAX_VIDEO_SPEED)
        self.assertEqual(MIN_VIDEO_SPEED, 0.5)
        self.assertEqual(MAX_VIDEO_SPEED, 4.0)

    def test_rounds_to_hundredth(self):
        self.assertEqual(clamp_video_speed(1.2349), 1.23)
        self.assertEqual(clamp_video_speed(1.2351), 1.24)

    def test_garbage_is_one(self):
        for bad in (None, "", "abc", float("nan"), float("inf"), 0, -1):
            self.assertEqual(clamp_video_speed(bad), 1.0, bad)

    def test_numeric_string_is_accepted(self):
        self.assertEqual(clamp_video_speed("1.5"), 1.5)

    def test_boundaries_are_kept(self):
        self.assertEqual(clamp_video_speed(0.5), 0.5)
        self.assertEqual(clamp_video_speed(4.0), 4.0)


class ResolveTests(unittest.TestCase):
    def test_project_override_wins_over_meta(self):
        self.assertEqual(resolve_video_speed(1.5, {"video_speed": 2.0}), 1.5)

    def test_falls_back_to_meta_then_one(self):
        self.assertEqual(resolve_video_speed(None, {"video_speed": 1.2}), 1.2)
        self.assertEqual(resolve_video_speed(None, {}), 1.0)
        self.assertEqual(resolve_video_speed(None, None), 1.0)

    def test_bad_meta_value_is_one(self):
        self.assertEqual(resolve_video_speed(None, {"video_speed": "x"}), 1.0)

    def test_override_one_is_real_not_missing(self):
        # Chọn đúng 1.0 trong tab Biên tập là một lựa chọn, không được rơi về meta (đang 2.0).
        self.assertEqual(resolve_video_speed(1.0, {"video_speed": 2.0}), 1.0)

    def test_only_none_means_missing(self):
        # 0 là giá trị rác đã được chọn: về 1.0, không được lẫn với 'chưa chỉnh' (None).
        self.assertEqual(resolve_video_speed(0, {"video_speed": 2.0}), 1.0)

    def test_override_is_clamped(self):
        self.assertEqual(resolve_video_speed(9, {}), MAX_VIDEO_SPEED)


class TimeMappingTests(unittest.TestCase):
    def test_faster_picture_reaches_media_sooner(self):
        # 2x: sau 1 giây trên timeline đã chạy hết 2 giây media gốc.
        self.assertEqual(timeline_ms_to_media_ms(1000, 2.0), 2000)
        self.assertEqual(media_ms_to_timeline_ms(2000, 2.0), 1000)

    def test_round_trip(self):
        for speed in (0.5, 0.75, 1.0, 1.25, 3.33):
            for ms in (0, 1, 999, 123_456):
                back = media_ms_to_timeline_ms(timeline_ms_to_media_ms(ms, speed), speed)
                self.assertLessEqual(abs(back - ms), 1, (speed, ms))

    def test_negative_clamped_to_zero(self):
        self.assertEqual(timeline_ms_to_media_ms(-5, 2.0), 0)
        self.assertEqual(media_ms_to_timeline_ms(-5, 2.0), 0)

    def test_invalid_speed_means_one(self):
        self.assertEqual(timeline_ms_to_media_ms(1000, 0), 1000)
        self.assertEqual(media_ms_to_timeline_ms(1000, None), 1000)


class NamingTests(unittest.TestCase):
    def test_cache_name_depends_on_speed_and_stem(self):
        a = stem_cache_name("audio_giong_noi.wav", 1.25)
        self.assertNotEqual(a, stem_cache_name("audio_giong_noi.wav", 1.5))
        self.assertNotEqual(a, stem_cache_name("audio_nhac_nen.wav", 1.25))
        self.assertTrue(a.endswith(".wav"))

    def test_cache_name_uses_quantised_speed(self):
        self.assertEqual(stem_cache_name("a.wav", 1.2500001), stem_cache_name("a.wav", 1.25))

    def test_label(self):
        self.assertEqual(speed_label(1.0), "1.00x")
        self.assertEqual(speed_label(1.256), "1.26x")


if __name__ == "__main__":
    unittest.main()
