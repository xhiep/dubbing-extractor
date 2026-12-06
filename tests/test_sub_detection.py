"""[J0c] Do detector sub goc (detect_sub_events) bang video gia co dap an biet truoc.

Chi KHOA nhung gi detector hien tai lam dung (sub o duoi). Ca detector con yeu
(sub o tren) chi IN so do de J3 so sanh, KHONG assert 'dung', de khong khoa hanh vi loi.
Chay: python -m unittest tests.test_sub_detection -v  (xem bang so do o cuoi)
"""
import tempfile
import unittest
from pathlib import Path

from tests.sub_detection_fixtures import CASE_SPECS, CUES, build_case
from tests.sub_detection_scoring import score_detection

# Ca detector hien tai lam dung -> co assert. Ca con lai -> chi bao cao.
ASSERTED = ("bottom_1line_dark", "bottom_2lines_dark", "bottom_1line_bright", "portrait_bottom_dark")


class SubDetectionBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from src.modules.video_processing.subtitle_detector import detect_sub_events
            from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
            ffmpeg_cmd()
        except RuntimeError as exc:
            raise unittest.SkipTest(f"thieu ffmpeg: {exc}")
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.report = []
        cls.cases = {}
        for name in CASE_SPECS:
            case = build_case(name, Path(cls._tmp.name))
            events = detect_sub_events(case.path, case.w, case.h)
            cls.cases[name] = (case, events, score_detection(events, case.truth))
        cls.addClassCleanup(cls._print_report)

    @classmethod
    def _print_report(cls):
        print("\n[J0c] So do MOC cua detect_sub_events (video gia, font may nay)")
        print(f"{'case':<22}{'recall':>8}{'prec':>8}{'iou':>7}{'missed':>8}{'extra':>7}{'events':>8}  truth_band -> event_band")
        for name, (case, events, s) in cls.cases.items():
            tb = (case.truth[0]["top_y"], case.truth[0]["bottom_y"])
            eb = (events[0]["top_y"], events[0]["bottom_y"]) if events else None
            print(f"{name:<22}{s['time_recall']:>8.3f}{s['time_precision']:>8.3f}{s['band_iou']:>7.3f}"
                  f"{s['missed']:>8}{s['extra']:>7}{len(events):>8}  {tb} -> {eb}")

    def test_bottom_subtitles_are_detected_in_time(self):
        for name in ASSERTED:
            with self.subTest(case=name):
                _case, events, s = self.cases[name]
                self.assertEqual(s["missed"], 0)
                self.assertEqual(s["extra"], 0)
                self.assertEqual(len(events), len(CUES))
                self.assertGreaterEqual(s["time_recall"], 0.9)
                self.assertGreaterEqual(s["time_precision"], 0.8)

    def test_bottom_subtitles_band_overlaps_truth(self):
        # IoU < 1 la binh thuong (detector them le top-6/bottom+10); chi can trung phan lon
        for name in ASSERTED:
            with self.subTest(case=name):
                self.assertGreaterEqual(self.cases[name][2]["band_iou"], 0.5)


if __name__ == "__main__":
    unittest.main()
