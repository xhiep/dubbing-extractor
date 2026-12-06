"""Z4: hàm thuần chọn nguồn hình + bám tốc độ phát (không cần Qt/FFmpeg)."""
import tempfile
import unittest
from pathlib import Path

from src.timeline import video_speed as vs


class PlanVideoSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.nen = self.dir / "video_nen.mp4"
        self.nen.write_bytes(b"x")

    def tearDown(self):
        self.tmp.cleanup()

    def test_none_keeps_project_video_even_if_original_exists(self):
        (self.dir / "video_goc.mp4").write_bytes(b"x")
        plan = vs.plan_video_source(self.dir, self.nen, None)
        self.assertEqual((plan.path, plan.speed, plan.overridden, plan.reason), (self.nen, 1.0, False, ""))

    def test_override_uses_original_at_speed(self):
        goc = self.dir / "video_goc.mkv"
        goc.write_bytes(b"x")
        plan = vs.plan_video_source(self.dir, self.nen, 1.5)
        self.assertEqual((plan.path, plan.speed, plan.overridden), (goc, 1.5, True))

    def test_override_one_is_still_override(self):
        goc = self.dir / "video_goc.mp4"
        goc.write_bytes(b"x")
        plan = vs.plan_video_source(self.dir, self.nen, 1.0)
        self.assertTrue(plan.overridden)
        self.assertEqual(plan.path, goc)

    def test_override_clamped(self):
        (self.dir / "video_goc.mp4").write_bytes(b"x")
        self.assertEqual(vs.plan_video_source(self.dir, self.nen, 99).speed, 4.0)
        self.assertEqual(vs.plan_video_source(self.dir, self.nen, 0.01).speed, 0.5)

    def test_missing_original_falls_back_with_reason(self):
        plan = vs.plan_video_source(self.dir, self.nen, 2.0)
        self.assertEqual((plan.path, plan.speed, plan.overridden, plan.reason), (self.nen, 1.0, False, "missing_original"))

    def test_no_dir_is_safe(self):
        self.assertIsNone(vs.find_original_video(None))
        self.assertIsNone(vs.find_original_video(self.dir / "khong_co"))

    def test_directory_named_like_original_is_ignored(self):
        (self.dir / "video_goc.d").mkdir()
        self.assertIsNone(vs.find_original_video(self.dir))


class DurationAndCutsTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(vs.timeline_duration_ms(60000, 2.0), 30000)
        self.assertEqual(vs.timeline_duration_ms(60000, 0.5), 120000)
        self.assertEqual(vs.timeline_duration_ms(60000, 1.0), 60000)

    def test_cuts(self):
        self.assertEqual(vs.cuts_to_timeline([1000, 4000], 2.0), [500, 2000])
        self.assertEqual(vs.cuts_to_timeline(None, 2.0), [])


class NextRateTests(unittest.TestCase):
    def test_video_behind_speeds_up_relative_to_speed(self):
        self.assertAlmostEqual(vs.next_playback_rate(2.0, -30, 2.0), 2.04)

    def test_video_ahead_slows_down_relative_to_speed(self):
        self.assertAlmostEqual(vs.next_playback_rate(2.0, 30, 2.0), 1.96)

    def test_settled_returns_to_exact_speed(self):
        self.assertEqual(vs.next_playback_rate(1.5, 3, 1.53), 1.5)

    def test_dead_band_keeps_current(self):
        self.assertEqual(vs.next_playback_rate(1.5, 12, 1.53), 1.53)
        self.assertEqual(vs.next_playback_rate(1.5, -12, 1.47), 1.47)

    def test_speed_one_matches_old_behaviour(self):
        self.assertAlmostEqual(vs.next_playback_rate(1.0, -30, 1.0), 1.02)
        self.assertAlmostEqual(vs.next_playback_rate(1.0, 30, 1.0), 0.98)
        self.assertEqual(vs.next_playback_rate(1.0, 0, 1.02), 1.0)


if __name__ == "__main__":
    unittest.main()
