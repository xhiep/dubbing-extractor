"""Xem vùng che: vẽ khung đỏ quanh ô logo, khung cam quanh dải khi chọn 'xoá bằng ProPainter'."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from src.helpers.preview_helpers import render_local_preview_composite

FF = shutil.which("ffmpeg")
W, H = 320, 180
SCALE = 480 / W  # ảnh xem trước luôn rộng 480


def _render(video, out_dir, cover_mode, **kw):
    path = render_local_preview_composite(
        str(video), 0.0, out_dir, {}, 1.0, 0, 0, "x", cover_mode, 5.0, 20.0, 4, **kw)
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


@unittest.skipUnless(FF, "cần ffmpeg")
class PreviewLogoBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="test_pv_"))
        cls.video = cls.tmp / "v.mp4"
        subprocess.run([FF, "-y", "-f", "lavfi", "-i", f"color=c=0x606060:s={W}x{H}:r=10:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cls.video)],
                       check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_logo_box_outline_is_red_and_inside_untouched(self):
        img = _render(self.video, self.tmp, "none", logo_pct=(70, 5, 25, 20))
        # ô logo: x=224..304, y=9..45 (khung gốc) -> nhân 1.5
        top_edge = img[int(10 * SCALE), int(264 * SCALE)]
        self.assertGreater(top_edge[0], 200)
        self.assertLess(top_edge[1], 90)
        inside = img[int(27 * SCALE), int(264 * SCALE)]
        self.assertLess(abs(int(inside.mean()) - 0x60), 12)

    def test_no_logo_pct_draws_nothing_red(self):
        img = _render(self.video, self.tmp, "none")
        red = (img[..., 0] > 200) & (img[..., 1] < 90) & (img[..., 2] < 90)
        self.assertFalse(red.any())

    def test_propainter_mode_outlines_band_in_orange(self):
        img = _render(self.video, self.tmp, "propainter")
        # dải: cách đáy 5%, cao 20% -> top_y=135 (khung gốc)
        edge = img[int(136 * SCALE), int(100 * SCALE)]
        self.assertGreater(edge[0], 200)
        self.assertGreater(edge[1], 100)
        self.assertLess(edge[2], 80)

    def test_blur_mode_unchanged_has_no_outline(self):
        img = _render(self.video, self.tmp, "blur")
        orange = (img[..., 0] > 200) & (img[..., 1] > 100) & (img[..., 2] < 80)
        self.assertFalse(orange.any())


if __name__ == "__main__":
    unittest.main()
