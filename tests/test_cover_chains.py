"""U5c-1: chuỗi filter che dùng chung cho video xuất và 'Khung thật'."""
import unittest

import subprocess
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.modules.video_processing.video_encoder import boxblur_radii, build_cover_chains, clamp_band
from src.timeline.cover_at_export import cover_geometry
from src.utils.cover_band import cover_settings_from_meta


class BuildCoverChainsTests(unittest.TestCase):
    def test_nothing_to_cover(self):
        self.assertEqual(build_cover_chains("none", None, 4, None, False), ([], "[0:v]"))

    def test_none_mode_ignores_band(self):
        self.assertEqual(build_cover_chains("none", (10, 50), 4, None, False), ([], "[0:v]"))

    def test_blackbar_band_height_includes_both_ends(self):
        chains, out = build_cover_chains("blackbar", (300, 340), 4, None, False)
        self.assertEqual(out, "[vcov]")
        self.assertIn("y=300:w=iw:h=41:", chains[0])

    def test_order_is_band_then_box_then_text(self):
        chains, out = build_cover_chains("blur", (300, 340), 6, (400, 0, 200, 40), True)
        self.assertEqual(len(chains), 3)
        self.assertIn("boxblur", chains[0])
        self.assertTrue(chains[1].startswith("[vcov]drawbox=x=400:y=0:w=200:h=40"))
        self.assertEqual(chains[2], "[vtop][1:v]overlay=400:0[vtxt]")
        self.assertEqual(out, "[vtxt]")

    def test_text_image_without_box_is_ignored(self):
        self.assertEqual(build_cover_chains("none", None, 4, None, True), ([], "[0:v]"))

    def test_clamp_band_stays_inside_frame(self):
        self.assertEqual(clamp_band(360, (-5, 9999)), (0, 359))
        self.assertEqual(clamp_band(360, (500, 10)), (358, 359))

    def test_boxblur_radii_valid_for_odd_and_small_heights_in_ffmpeg(self):
        ff = ffmpeg_cmd()
        for band_h in (2, 3, 4, 24, 25):
            luma_r, chroma_r = boxblur_radii(band_h)
            self.assertLess(luma_r, max(1, band_h // 2))
            chains, out = build_cover_chains("blur", (10, 10 + band_h - 1), 4, None, False)
            res = subprocess.run(
                [ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x176:d=0.1",
                 "-filter_complex", ";".join(chains), "-map", out, "-frames:v", "1", "-f", "null", "-"],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, f"band_h={band_h}: {res.stderr}")


class CoverGeometryTests(unittest.TestCase):
    def test_pixels_from_meta(self):
        settings = cover_settings_from_meta(
            {"cover_mode": "blackbar", "band_bottom_pct": 10, "band_height_pct": 20, "top_box_pct": [50, 25, 10]})
        self.assertEqual(cover_geometry(settings, 640, 360), ("blackbar", (252, 323), (320, 0, 160, 36)))

    def test_none_mode_has_no_band(self):
        settings = cover_settings_from_meta({"cover_mode": "none"})
        self.assertEqual(cover_geometry(settings, 640, 360), ("none", None, None))


if __name__ == "__main__":
    unittest.main()
