import unittest

from src.utils.subtitle_overlay import (
    OUTLINE_SLACK_PX,
    WRAP_SAFETY_PX,
    fitted_overlay_width,
    overlay_edge_padding,
)


class OverlayEdgePaddingTests(unittest.TestCase):
    def test_padding_is_outline_plus_slack(self):
        self.assertEqual(overlay_edge_padding(2), 2 + OUTLINE_SLACK_PX)

    def test_negative_outline_is_treated_as_zero(self):
        self.assertEqual(overlay_edge_padding(-5), OUTLINE_SLACK_PX)


class FittedOverlayWidthTests(unittest.TestCase):
    def test_short_text_hugs_the_text_not_the_cap(self):
        # Ca đã đo hỏng: chữ 222px, trần 563px -> label phải ôm chữ, không phải 124px.
        pad = overlay_edge_padding(2)
        width = fitted_overlay_width(222, 563, pad)
        self.assertEqual(width, 222 + WRAP_SAFETY_PX + 2 * pad)
        self.assertGreaterEqual(width, 222)

    def test_text_that_fits_the_cap_never_needs_wrapping(self):
        pad = overlay_edge_padding(3)
        for widest in (50, 200, 400, 563 - 2 * pad - WRAP_SAFETY_PX):
            with self.subTest(widest=widest):
                self.assertGreaterEqual(fitted_overlay_width(widest, 563, pad) - 2 * pad, widest + WRAP_SAFETY_PX)

    def test_long_text_is_capped_at_max_width(self):
        pad = overlay_edge_padding(2)
        self.assertEqual(fitted_overlay_width(736, 563, pad), 563)

    def test_exactly_at_the_cap_boundary(self):
        pad = overlay_edge_padding(2)
        edge = 563 - 2 * pad - WRAP_SAFETY_PX
        self.assertEqual(fitted_overlay_width(edge, 563, pad), 563)
        self.assertEqual(fitted_overlay_width(edge + 1, 563, pad), 563)
        self.assertEqual(fitted_overlay_width(edge - 1, 563, pad), 562)

    def test_empty_text_still_returns_positive_width(self):
        self.assertGreaterEqual(fitted_overlay_width(0, 563, 4), 1)

    def test_degenerate_cap_is_at_least_one(self):
        self.assertEqual(fitted_overlay_width(100, 0, 4), 1)
        self.assertEqual(fitted_overlay_width(100, -10, 4), 1)


if __name__ == "__main__":
    unittest.main()
