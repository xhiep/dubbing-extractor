import unittest
from pathlib import Path

from src.utils.inpaint_regions import Box
from src.utils.logo_removal import (
    DEFAULT_PROPAINTER_DIR, build_removal_boxes, resolve_propainter_dir,
)


class BuildRemovalBoxesTests(unittest.TestCase):
    def test_nothing_requested_gives_no_boxes(self):
        self.assertEqual(build_removal_boxes(1920, 1080), [])

    def test_logo_only_top_right_landscape(self):
        boxes = build_removal_boxes(1920, 1080, logo_pct=(78, 2, 20, 8))
        self.assertEqual(boxes, [Box(1498, 22, 384, 86)])

    def test_logo_only_portrait_uses_own_frame_size(self):
        boxes = build_removal_boxes(1080, 1920, logo_pct=(78, 2, 20, 8))
        self.assertEqual(boxes, [Box(842, 38, 216, 154)])

    def test_band_only_is_full_width_and_matches_cover_band(self):
        # 1080p, cách đáy 5%, cao 14%: gap 54, cao 151 -> bottom_y 1025, top_y 875
        boxes = build_removal_boxes(1920, 1080, band_bottom_pct=5, band_height_pct=14)
        self.assertEqual(boxes, [Box(0, 875, 1920, 151)])

    def test_logo_comes_before_band(self):
        boxes = build_removal_boxes(1920, 1080, logo_pct=(78, 2, 20, 8), band_bottom_pct=5, band_height_pct=14)
        self.assertEqual([b.y for b in boxes], [22, 875])

    def test_logo_is_clamped_into_frame(self):
        (box,) = build_removal_boxes(640, 360, logo_pct=(95, 95, 20, 20))
        self.assertLessEqual(box.right, 640)
        self.assertLessEqual(box.bottom, 360)

    def test_wrong_logo_tuple_length_raises(self):
        with self.assertRaises(ValueError):
            build_removal_boxes(640, 360, logo_pct=(1, 2, 3))

    def test_band_needs_both_numbers(self):
        self.assertEqual(build_removal_boxes(640, 360, band_bottom_pct=5), [])


class ResolveDirTests(unittest.TestCase):
    def test_relative_default_is_under_project_root(self):
        path = resolve_propainter_dir(None)
        self.assertTrue(path.is_absolute())
        self.assertTrue(str(path).replace("\\", "/").endswith(DEFAULT_PROPAINTER_DIR))

    def test_absolute_path_kept(self):
        absolute = Path.cwd().resolve() / "pp"
        self.assertEqual(resolve_propainter_dir(str(absolute)), absolute)


if __name__ == "__main__":
    unittest.main()
