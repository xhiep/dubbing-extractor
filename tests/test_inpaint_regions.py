import unittest

from src.utils.inpaint_regions import (
    Box,
    box_from_percent,
    box_from_points,
    box_to_percent,
    clamp_box,
    edge_ramp,
    plan_tiles,
    region_mask,
)

FRAMES = [(1920, 1080), (1280, 720), (1080, 1920), (1918, 1078), (854, 480)]


def _covered(tiles, region):
    """Mọi pixel của region phải nằm trong ít nhất 1 ô (đếm theo từng cột/hàng đủ chặt)."""
    for y in range(region.y, region.bottom):
        for x in range(region.x, region.right):
            if not any(t.x <= x < t.right and t.y <= y < t.bottom for t in tiles):
                return False, (x, y)
    return True, None


class PlanTilesTests(unittest.TestCase):
    def _check(self, fw, fh, region, **kw):
        tiles = plan_tiles(fw, fh, region, **kw)
        max_px = kw.get("max_pixels", 512 * 256)
        region = clamp_box(region, fw, fh)
        for t in tiles:
            self.assertEqual(t.w % 8, 0, t)
            self.assertEqual(t.h % 8, 0, t)
            self.assertGreaterEqual(t.x, 0)
            self.assertGreaterEqual(t.y, 0)
            self.assertLessEqual(t.right, fw, t)
            self.assertLessEqual(t.bottom, fh, t)
            self.assertLessEqual(t.w * t.h, max_px, t)
        ok, where = _covered(tiles, region)
        self.assertTrue(ok, f"pixel {where} không được phủ: {tiles}")
        return tiles

    def test_sub_band_is_cut_horizontally_with_full_height(self):
        for fw, fh in FRAMES:
            band_h = round(fh * 0.14)
            region = Box(0, fh - 1 - round(fh * 0.05) - band_h + 1, fw, band_h)
            tiles = self._check(fw, fh, region)
            if fw * band_h > 512 * 256:
                self.assertGreater(len(tiles), 1)
                # dải mỏng: mọi ô cùng hàng (cùng y, cùng cao), chỉ khác x
                self.assertEqual(len({(t.y, t.h) for t in tiles}), 1)

    def test_adjacent_tiles_overlap_at_least_overlap(self):
        tiles = plan_tiles(1920, 1080, Box(0, 800, 1920, 150), overlap=32)
        tiles = sorted(tiles, key=lambda t: t.x)
        self.assertGreater(len(tiles), 1)
        for a, b in zip(tiles, tiles[1:]):
            self.assertGreaterEqual(a.right - b.x, 32, (a, b))

    def test_small_logo_is_single_tile_and_contains_region(self):
        region = Box(1700, 30, 180, 90)
        tiles = self._check(1920, 1080, region)
        self.assertEqual(len(tiles), 1)
        t = tiles[0]
        self.assertTrue(t.x <= region.x and t.right >= region.right)
        self.assertTrue(t.y <= region.y and t.bottom >= region.bottom)

    def test_logo_at_each_corner_of_odd_sized_frame(self):
        fw, fh = 1918, 1078
        for region in (
            Box(0, 0, 150, 70),
            Box(fw - 150, 0, 150, 70),
            Box(0, fh - 70, 150, 70),
            Box(fw - 150, fh - 70, 150, 70),
        ):
            self._check(fw, fh, region)

    def test_big_region_is_split_in_both_axes_within_budget(self):
        tiles = self._check(1920, 1080, Box(100, 100, 1500, 800), max_pixels=200 * 200)
        self.assertGreater(len(tiles), 4)

    def test_smaller_budget_gives_more_tiles(self):
        region = Box(0, 800, 1920, 150)
        few = plan_tiles(1920, 1080, region, max_pixels=512 * 256)
        many = plan_tiles(1920, 1080, region, max_pixels=256 * 160)
        self.assertGreater(len(many), len(few))

    def test_region_outside_frame_is_clamped_not_crashing(self):
        self._check(1280, 720, Box(1200, 700, 500, 500))

    def test_tiny_budget_rejected(self):
        with self.assertRaises(ValueError):
            plan_tiles(1920, 1080, Box(0, 0, 100, 100), max_pixels=100)


class BoxHelpersTests(unittest.TestCase):
    def test_points_any_direction(self):
        a = box_from_points((300, 200), (100, 50), 1920, 1080)
        b = box_from_points((100, 50), (300, 200), 1920, 1080)
        self.assertEqual(a, b)
        self.assertEqual(a, Box(100, 50, 200, 150))

    def test_points_clamped_to_frame(self):
        b = box_from_points((-50, -50), (5000, 5000), 640, 360)
        self.assertEqual(b, Box(0, 0, 640, 360))

    def test_percent_round_trip_across_resolutions(self):
        box = Box(1500, 40, 300, 100)
        pct = box_to_percent(box, 1920, 1080)
        again = box_from_percent(1920, 1080, *pct)
        self.assertEqual(again, box)
        scaled = box_from_percent(1280, 720, *pct)
        self.assertAlmostEqual(scaled.x, 1000, delta=1)
        self.assertAlmostEqual(scaled.w, 200, delta=1)

    def test_min_size_enforced(self):
        b = box_from_points((10, 10), (11, 11), 1920, 1080)
        self.assertGreaterEqual(b.w, 16)
        self.assertGreaterEqual(b.h, 16)


class RampTests(unittest.TestCase):
    def test_ramp_shape(self):
        r = edge_ramp(100, 10)
        self.assertEqual(len(r), 100)
        self.assertAlmostEqual(r[0], 0.1)
        self.assertAlmostEqual(r[9], 1.0)
        self.assertEqual(r[50], 1.0)
        self.assertAlmostEqual(r[99], 0.1)
        self.assertTrue(all(v > 0 for v in r))

    def test_ramp_short_tile_still_positive(self):
        self.assertTrue(all(v > 0 for v in edge_ramp(4, 32)))
        self.assertEqual(edge_ramp(0, 5), [])


class MaskTests(unittest.TestCase):
    def test_rect_mask_exact(self):
        tile = Box(100, 100, 64, 32)
        region = Box(110, 105, 20, 10)
        m = region_mask(tile, region)
        self.assertEqual(len(m), 64 * 32)
        on = {(i % 64, i // 64) for i, v in enumerate(m) if v}
        want = {(x, y) for x in range(10, 30) for y in range(5, 15)}
        self.assertEqual(on, want)

    def test_dilate_grows_each_edge(self):
        tile = Box(0, 0, 64, 64)
        region = Box(20, 20, 10, 10)
        n0 = sum(1 for v in region_mask(tile, region) if v)
        n3 = sum(1 for v in region_mask(tile, region, dilate=3) if v)
        self.assertEqual(n0, 100)
        self.assertEqual(n3, 16 * 16)

    def test_mask_clipped_by_tile_edge(self):
        tile = Box(0, 0, 32, 32)
        m = region_mask(tile, Box(24, 24, 40, 40))
        self.assertEqual(sum(1 for v in m if v), 8 * 8)

    def test_ellipse_center_on_corner_off(self):
        tile = Box(0, 0, 64, 64)
        region = Box(0, 0, 64, 64)
        m = region_mask(tile, region, shape="ellipse")
        self.assertEqual(m[32 * 64 + 32], 255)
        self.assertEqual(m[0], 0)
        self.assertEqual(m[63], 0)
        rect = sum(1 for v in region_mask(tile, region) if v)
        ell = sum(1 for v in m if v)
        self.assertLess(ell, rect)
        self.assertAlmostEqual(ell / rect, 3.14159 / 4, delta=0.03)

    def test_bad_shape_rejected(self):
        with self.assertRaises(ValueError):
            region_mask(Box(0, 0, 8, 8), Box(0, 0, 8, 8), shape="star")


if __name__ == "__main__":
    unittest.main()
