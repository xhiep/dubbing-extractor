"""[J0b] Test fixture video gia (khong chay detector): thoi gian cue + dai chu do duoc."""
import tempfile
import unittest
from pathlib import Path

from tests.sub_detection_fixtures import (CASE_SPECS, CUES, build_case, measure_text_band,
                                          _render)


class SubVideoFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
            ffmpeg_cmd()
        except RuntimeError as exc:
            raise unittest.SkipTest(f"thieu ffmpeg: {exc}")
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.dir = Path(cls._tmp.name)
        cls.bottom = build_case("bottom_1line_dark", cls.dir)
        cls.top = build_case("top_1line_dark", cls.dir)

    def test_truth_matches_cues_and_position(self):
        for case in (self.bottom, self.top):
            with self.subTest(case=case.name):
                self.assertEqual([(t["start"], t["end"]) for t in case.truth], CUES)
                band = case.truth[0]
                if case.position == "bottom":
                    self.assertGreater(band["top_y"], case.h / 2)
                else:
                    self.assertLess(band["bottom_y"], case.h / 2)
                self.assertGreater(band["bottom_y"], band["top_y"])

    def test_text_only_visible_inside_cue_window(self):
        spec = CASE_SPECS[self.bottom.name]
        clean = self.dir / f"{self.bottom.name}_clean.mp4"
        w, h = spec["w"], spec["h"]
        for t, expect_text in ((1.8, False), (2.3, True), (3.7, True), (4.3, False), (5.5, False), (7.3, True)):
            with self.subTest(t=t):
                band = measure_text_band(self.bottom.path, clean, t, w, h)
                self.assertEqual(band is not None, expect_text)

    def test_two_lines_band_taller_than_one_line(self):
        two = build_case("bottom_2lines_dark", self.dir)
        one_h = self.bottom.truth[0]["bottom_y"] - self.bottom.truth[0]["top_y"]
        two_h = two.truth[0]["bottom_y"] - two.truth[0]["top_y"]
        self.assertGreater(two_h, one_h * 1.5)

    def test_all_cases_build_with_expected_size(self):
        for name in ("portrait_bottom_dark", "bottom_1line_bright"):
            with self.subTest(case=name):
                case = build_case(name, self.dir)
                self.assertEqual((case.w, case.h), (CASE_SPECS[name]["w"], CASE_SPECS[name]["h"]))
                self.assertTrue(case.path.exists())

    def test_render_failure_is_reported(self):
        bad = dict(CASE_SPECS["bottom_1line_dark"], bg=("not-a-colour", "0x000000"))
        with self.assertRaises(RuntimeError):
            _render(self.dir, "bad_case", bad, False)


if __name__ == "__main__":
    unittest.main()
