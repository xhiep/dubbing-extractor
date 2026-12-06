"""U5c-3: toạ độ lớp phủ vùng che trên khung xem trực tiếp (phần không cần Qt)."""
import unittest

from src.timeline.cover_preview import cover_preview_regions, map_rect

META = {
    "cover_at_export": True, "cover_mode": "blur",
    "band_bottom_pct": 10.0, "band_height_pct": 20.0, "top_box_pct": [50.0, 25.0, 10.0],
}


class CoverPreviewRegionTests(unittest.TestCase):
    def test_band_and_top_box_in_source_pixels(self):
        self.assertEqual(
            cover_preview_regions(META, (640, 360)),
            [("blur", (0, 252, 640, 72)), ("top_box", (320, 0, 160, 36))],
        )

    def test_kind_follows_cover_mode(self):
        regions = cover_preview_regions({**META, "cover_mode": "blackbar", "top_box_pct": None}, (640, 360))
        self.assertEqual([kind for kind, _ in regions], ["blackbar"])

    def test_none_mode_keeps_only_top_box(self):
        regions = cover_preview_regions({**META, "cover_mode": "none"}, (640, 360))
        self.assertEqual([kind for kind, _ in regions], ["top_box"])

    def test_old_output_already_covered_shows_nothing(self):
        for meta in ({**META, "cover_at_export": False}, {"cover_mode": "blur"}, {}, None):
            self.assertEqual(cover_preview_regions(meta, (640, 360)), [], meta)

    def test_unknown_video_size_shows_nothing(self):
        for size in (None, (0, 360), (640, 0)):
            self.assertEqual(cover_preview_regions(META, size), [], size)


class MapRectTests(unittest.TestCase):
    def test_scales_and_offsets_into_letterboxed_view(self):
        self.assertEqual(map_rect((0, 252, 640, 72), (640, 360), (10, 20, 320, 180)), (10, 146, 320, 36))

    def test_touching_rects_stay_touching_after_rounding(self):
        view = (0, 0, 333, 187)
        first = map_rect((0, 0, 100, 101), (640, 360), view)
        second = map_rect((0, 101, 100, 101), (640, 360), view)
        self.assertEqual(first[1] + first[3], second[1])
        both = map_rect((0, 0, 100, 202), (640, 360), view)
        self.assertEqual(second[1] + second[3], both[1] + both[3])


if __name__ == "__main__":
    unittest.main()
