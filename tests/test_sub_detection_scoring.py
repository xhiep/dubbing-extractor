"""[J0a] Test ham cham diem detect sub (du lieu tay, khong can ffmpeg)."""
import unittest

from tests.sub_detection_scoring import band_iou, score_detection


def ev(start, end, top=300, bottom=340):
    return {"start": start, "end": end, "top_y": top, "bottom_y": bottom}


class ScoreDetectionTests(unittest.TestCase):
    def test_perfect_match(self):
        truth = [ev(2, 4), ev(7, 9)]
        s = score_detection(truth, truth)
        self.assertEqual(s["time_recall"], 1.0)
        self.assertEqual(s["time_precision"], 1.0)
        self.assertEqual(s["band_iou"], 1.0)
        self.assertEqual((s["missed"], s["extra"]), (0, 0))

    def test_partial_time_overlap(self):
        # that 2-4; detect 3-5 -> trung 1s; recall 1/2, precision 1/2
        s = score_detection([ev(3, 5)], [ev(2, 4)])
        self.assertAlmostEqual(s["time_recall"], 0.5)
        self.assertAlmostEqual(s["time_precision"], 0.5)

    def test_event_longer_than_truth_lowers_precision_only(self):
        s = score_detection([ev(0, 10)], [ev(2, 4)])
        self.assertEqual(s["time_recall"], 1.0)
        self.assertAlmostEqual(s["time_precision"], 0.2)

    def test_overlapping_events_not_double_counted(self):
        s = score_detection([ev(2, 3.5), ev(3, 4)], [ev(2, 4)])
        self.assertAlmostEqual(s["time_recall"], 1.0)
        self.assertAlmostEqual(s["time_precision"], 1.0)

    def test_missed_and_extra_counts(self):
        s = score_detection([ev(20, 21)], [ev(2, 4)])
        self.assertEqual(s["missed"], 1)
        self.assertEqual(s["extra"], 1)
        self.assertEqual(s["time_recall"], 0.0)
        self.assertEqual(s["time_precision"], 0.0)
        self.assertEqual(s["band_iou"], 0.0)

    def test_no_events_with_truth(self):
        s = score_detection([], [ev(2, 4)])
        self.assertEqual(s["time_recall"], 0.0)
        self.assertEqual(s["time_precision"], 1.0)
        self.assertEqual(s["missed"], 1)

    def test_no_truth_with_events(self):
        s = score_detection([ev(2, 4)], [])
        self.assertEqual(s["time_recall"], 1.0)
        self.assertEqual(s["time_precision"], 0.0)
        self.assertEqual(s["extra"], 1)

    def test_both_empty(self):
        s = score_detection([], [])
        self.assertEqual((s["time_recall"], s["time_precision"], s["band_iou"]), (1.0, 1.0, 1.0))

    def test_band_iou_values(self):
        self.assertEqual(band_iou(ev(0, 1, 100, 199), ev(0, 1, 100, 199)), 1.0)
        # 100..199 (100 hang) va 150..249 (100 hang): giao 50, hop 150
        self.assertAlmostEqual(band_iou(ev(0, 1, 100, 199), ev(0, 1, 150, 249)), 50 / 150)
        self.assertEqual(band_iou(ev(0, 1, 0, 49), ev(0, 1, 100, 149)), 0.0)

    def test_band_iou_uses_best_time_match(self):
        truth = [ev(2, 4, 300, 339)]
        events = [ev(0, 2.2, 10, 49), ev(2.2, 4, 300, 339)]  # event thu 2 trung nhieu hon
        self.assertEqual(score_detection(events, truth)["band_iou"], 1.0)

    def test_band_iou_averaged_over_truths(self):
        truth = [ev(2, 4, 300, 339), ev(7, 9, 300, 339)]
        events = [ev(2, 4, 300, 339), ev(7, 9, 10, 49)]  # sai vi tri o sub thu 2
        s = score_detection(events, truth)
        self.assertAlmostEqual(s["band_iou"], 0.5)
        self.assertEqual(s["time_recall"], 1.0)


if __name__ == "__main__":
    unittest.main()
