"""Kích thước video GỐC dùng để tính vị trí sub Việt trong tab Chỉnh lồng tiếng (PROGRESS.md mục K-b/K1).

``subtitle_top_y/bottom_y`` trong render_meta.json là pixel của video gốc, nên chiều cao dùng để
tính lề phải là chiều cao video gốc: không phải khung proxy 480p đang phát, và phải đọc đúng khóa
``video_width/video_height`` mà ``workflow.step5_export`` ghi (trước đây tab đọc ``video_w/video_h``).
"""
import unittest

from src.utils.subtitle_overlay import resolve_source_video_size


class ResolveSourceVideoSizeTests(unittest.TestCase):
    def test_reads_keys_written_by_step5_export(self):
        meta = {"video_width": 1920, "video_height": 1080}
        self.assertEqual(resolve_source_video_size(meta, None), (1920, 1080))

    def test_still_accepts_legacy_short_keys(self):
        meta = {"video_w": 1080, "video_h": 1920}
        self.assertEqual(resolve_source_video_size(meta, None), (1080, 1920))

    def test_meta_wins_over_probed_size(self):
        """Meta ghi kích thước video gốc mà subtitle_*_y đo trên đó; file đang mở có thể khác."""
        meta = {"video_width": 1920, "video_height": 1080}
        self.assertEqual(resolve_source_video_size(meta, (854, 480)), (1920, 1080))

    def test_falls_back_to_probed_size_when_meta_has_none(self):
        self.assertEqual(resolve_source_video_size({}, (1280, 720)), (1280, 720))
        self.assertEqual(resolve_source_video_size(None, (1280, 720)), (1280, 720))

    def test_returns_none_when_nothing_usable(self):
        self.assertIsNone(resolve_source_video_size({}, None))
        self.assertIsNone(resolve_source_video_size(None, None))

    def test_invalid_meta_values_are_skipped_not_crash(self):
        for bad in (
            {"video_width": 0, "video_height": 0},
            {"video_width": -5, "video_height": 1080},
            {"video_width": "abc", "video_height": "xyz"},
            {"video_width": None, "video_height": None},
            {"video_height": 1080},  # thiếu bề ngang
        ):
            with self.subTest(meta=bad):
                self.assertEqual(resolve_source_video_size(bad, (640, 360)), (640, 360))

    def test_numeric_strings_and_floats_are_accepted(self):
        meta = {"video_width": "1280", "video_height": 720.0}
        self.assertEqual(resolve_source_video_size(meta, None), (1280, 720))

    def test_invalid_probed_size_is_ignored(self):
        self.assertIsNone(resolve_source_video_size({}, (0, 0)))
        self.assertIsNone(resolve_source_video_size({}, (-1, 720)))


if __name__ == "__main__":
    unittest.main()
