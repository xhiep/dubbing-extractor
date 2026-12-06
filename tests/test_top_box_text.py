"""[N2] Chữ kêu gọi (Like and Subscribe) trên ô đen mép trên."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication

import src.config as app_config
from src.helpers.preview_helpers import render_local_preview_composite
from src.modules import workflow
from src.modules.video_processing import video_encoder
from src.qt_app import StudioWindow
from src.utils.top_box_text import DEFAULT_TOP_BOX_TEXT, render_top_box_text
from tests.test_cover_band import H, W, make_striped_video, sharpness


def red_mask(rgb: np.ndarray) -> np.ndarray:
    r, g, b = (rgb[..., i].astype(int) for i in range(3))
    return (r > 150) & (g < 90) & (b < 90)


def white_mask(rgb: np.ndarray) -> np.ndarray:
    return (rgb[..., :3] > 200).all(axis=-1)


def read_rgb(path: Path, width: int, height: int, time_sec: float = 0.0) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{time_sec:.3f}", "-i", str(path), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(height, width, 3)


class TextImageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "t.png"

    def _draw(self, text, w, h):
        path = render_top_box_text(text, w, h, self.out)
        return None if path is None else np.array(Image.open(path).convert("RGBA"))

    def test_default_text_has_white_words_and_red_button_on_the_right(self):
        img = self._draw(DEFAULT_TOP_BOX_TEXT, 640, 40)
        self.assertEqual(img.shape[:2], (40, 640))
        visible = img[..., 3] > 200
        red, white = red_mask(img) & visible, white_mask(img) & visible
        self.assertGreater(red.sum(), 300)
        self.assertGreater(white.sum(), 100)
        self.assertGreater(np.nonzero(red)[1].mean(), 320)

    def test_content_is_centred_and_never_touches_the_edges(self):
        for text in (DEFAULT_TOP_BOX_TEXT, "Nhớ bấm thích và đăng ký kênh để xem thêm video mới nhé"):
            for w, h in ((1920, 86), (576, 108), (300, 60)):
                with self.subTest(text=text[:10], size=(w, h)):
                    img = self._draw(text, w, h)
                    if img is None:
                        continue  # ô quá nhỏ cho câu dài
                    ys, xs = np.nonzero(img[..., 3] > 40)
                    self.assertGreater(xs.min(), 0)
                    self.assertLess(xs.max(), w - 1)
                    self.assertGreaterEqual(ys.min(), 0)
                    self.assertLess(ys.max(), h)
                    self.assertAlmostEqual((xs.min() + xs.max()) / 2, w / 2, delta=w * 0.03 + 3)

    def test_blank_text_or_tiny_box_draws_nothing(self):
        self.assertIsNone(self._draw("   ", 640, 40))
        self.assertIsNone(self._draw(DEFAULT_TOP_BOX_TEXT, 40, 6))
        self.assertFalse(self.out.exists())


@unittest.skipUnless(shutil.which("ffmpeg"), "cần ffmpeg")
class TextRenderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / "raw.mp4"
        make_striped_video(self.src, seconds=4.0)

    def _cover(self, mode, speed, text):
        with patch.object(video_encoder, "_has_nvenc", return_value=False):
            return Path(workflow.step4_cover(
                str(self.src), str(self.dir), mode, video_speed=speed, band_bottom_pct=10,
                band_height_pct=20, top_box_pct=(0, 100, 12), top_box_text=text)["final_video"])

    def test_text_stays_for_the_whole_video_in_every_mode(self):
        for mode in ("none", "blur", "blackbar"):
            for speed in (1.0, 1.25):
                with self.subTest(mode=mode, speed=speed):
                    out = self._cover(mode, speed, DEFAULT_TOP_BOX_TEXT)
                    for second in (0.1, 2.9):
                        frame = read_rgb(out, W, H, second)
                        box = frame[:43]
                        self.assertGreater(red_mask(box).sum(), 300)
                        self.assertGreater(white_mask(box).sum(), 100)
                        self.assertLess(float(box[:, :60].mean()), 8.0)  # hai bên chữ vẫn đen
                    self.assertGreater(sharpness(frame[..., 0].astype(float), 50, 90), 40.0)
        self.assertEqual(sorted(p.name for p in self.dir.glob("*.png")), [])  # ảnh tạm được dọn

    def test_blank_text_keeps_a_plain_black_box(self):
        frame = read_rgb(self._cover("none", 1.0, ""), W, H, 1.0)
        self.assertLess(float(frame[2:40].mean()), 8.0)

    def test_preview_shows_the_text(self):
        image = render_local_preview_composite(
            str(self.src), 1.0, self.dir, {}, 1.0, 0, 0, "", "none", 10, 20, 4,
            top_box_pct=(0, 100, 12), top_box_text=DEFAULT_TOP_BOX_TEXT)
        frame = read_rgb(image, 480, 270)
        self.assertGreater(red_mask(frame[:32]).sum(), 150)


class TextUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        patches = [patch.object(app_config, "CONFIG_FILE", Path(tmp.name) / "config.json"),
                   patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"])]
        for p in patches:
            p.start()
        self.windows = []

        def cleanup():
            for win in self.windows:
                win.close()
                win.deleteLater()
            for p in patches:
                p.stop()
            tmp.cleanup()
        self.addCleanup(cleanup)

    def _window(self):
        win = StudioWindow()
        win.timer.stop()
        self.windows.append(win)
        return win

    def test_default_text_is_prefilled_and_follows_the_checkbox(self):
        win = self._window()
        self.assertEqual(win.top_box_text.text(), DEFAULT_TOP_BOX_TEXT)
        self.assertFalse(win.top_box_text.isEnabled())
        win.top_box_check.setChecked(True)
        self.assertTrue(win.top_box_text.isEnabled())

    def test_text_reaches_the_pipeline_and_is_saved(self):
        win = self._window()
        win.source.setText("video.mp4")
        win.dub.setChecked(False)
        win.top_box_check.setChecked(True)
        win._settings_timer.stop()
        win.top_box_text.setText("ĐĂNG KÝ KÊNH")
        self.assertTrue(win._settings_timer.isActive())
        win._save_settings()
        self.assertEqual(self._window().top_box_text.text(), "ĐĂNG KÝ KÊNH")
        with patch.object(win, "_run_worker") as run, patch("src.qt_app.configure_ai_translation", return_value=None):
            win._start()
        self.assertEqual(run.call_args.args[0]["top_box_text"], "ĐĂNG KÝ KÊNH")


if __name__ == "__main__":
    unittest.main()
