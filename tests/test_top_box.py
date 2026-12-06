"""[N] Ô đen ở mép trên để che logo, chỉnh theo %. Dùng ffmpeg thật."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

import src.config as app_config
from src.helpers.preview_helpers import render_local_preview_composite
from src.modules import workflow
from src.modules.video_processing import video_encoder
from src.qt_app import StudioWindow, top_box_from_values
from src.utils.cover_band import band_from_percent, top_box_from_percent
from tests.test_cover_band import H, W, make_striped_video, read_frame, sharpness


class TopBoxGeometryTests(unittest.TestCase):
    def test_full_width_strip_starts_at_top_edge(self):
        self.assertEqual(top_box_from_percent(1000, 500, 0, 100, 10), (0, 0, 1000, 50))

    def test_partial_box_for_a_corner_logo(self):
        self.assertEqual(top_box_from_percent(1000, 500, 75, 25, 10), (750, 0, 250, 50))

    def test_box_stays_inside_frame_and_never_collapses(self):
        x, y, w, h = top_box_from_percent(640, 360, 100, 100, 0)
        self.assertEqual(y, 0)
        self.assertGreaterEqual(w, 2)
        self.assertGreaterEqual(h, 2)
        self.assertLessEqual(x + w, 640)
        self.assertEqual(top_box_from_percent(640, 360, -10, 500, 500), (0, 0, 640, 360))


@unittest.skipUnless(shutil.which("ffmpeg"), "cần ffmpeg")
class TopBoxRenderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / "raw.mp4"
        make_striped_video(self.src, seconds=4.0)

    def _cover(self, mode, speed=1.0, box=(50, 50, 10)):
        with patch.object(video_encoder, "_has_nvenc", return_value=False):
            return workflow.step4_cover(str(self.src), str(self.dir), mode, video_speed=speed,
                                        band_bottom_pct=10, band_height_pct=20, top_box_pct=box)

    def _assert_box(self, frame):
        # box = nửa phải, cao 10% (36px)
        self.assertLess(float(frame[2:33, W // 2 + 4:W - 4].mean()), 8.0)
        self.assertGreater(sharpness(frame[:, :W // 2 - 4], 2, 33), 40.0)  # nửa trái giữ nguyên
        self.assertGreater(sharpness(frame, 40, 80), 40.0)                 # dưới ô giữ nguyên

    def test_box_with_every_cover_mode_and_speed(self):
        top, bottom = band_from_percent(H, 10, 20)
        for mode in ("none", "blur", "blackbar"):
            for speed in (1.0, 1.25):
                with self.subTest(mode=mode, speed=speed):
                    out = Path(self._cover(mode, speed)["final_video"])
                    for second in (0.2, 2.8):
                        frame = read_frame(out, second)
                        self._assert_box(frame)
                    if mode == "none":
                        self.assertGreater(sharpness(frame, top + 3, bottom - 3), 40.0)
                    else:
                        self.assertLess(sharpness(frame, top + 3, bottom - 3), 20.0)

    def test_no_box_leaves_top_untouched_and_original_is_kept_clean(self):
        out = Path(self._cover("blur", box=None)["final_video"])
        self.assertGreater(sharpness(read_frame(out, 1.0), 2, 33), 40.0)
        self._cover("none")
        self.assertEqual((self.dir / "video_goc.mp4").read_bytes(), self.src.read_bytes())

    def test_preview_draws_the_same_box(self):
        image = render_local_preview_composite(
            str(self.src), 1.0, self.dir, {}, 1.0, 0, 0, "", "none", 10, 20, 4, top_box_pct=(50, 50, 10))
        # ảnh xem trước thu về rộng 480 (tỉ lệ 0.75)
        import subprocess
        import numpy as np
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(image), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        frame = np.frombuffer(raw, np.uint8).reshape(270, 480).astype(float)
        self.assertLess(float(frame[3:23, 245:476].mean()), 8.0)
        self.assertGreater(float(frame[3:23, 4:235].mean()), 60.0)


class TopBoxUiTests(unittest.TestCase):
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

    def test_off_by_default(self):
        win = self._window()
        self.assertFalse(win.top_box_check.isChecked())
        self.assertFalse(win.top_box_height.isEnabled())
        self.assertIsNone(top_box_from_values(win._top_box_values()))

    def test_enabled_values_reach_pipeline_options(self):
        win = self._window()
        win.source.setText("video.mp4")
        win.dub.setChecked(False)
        win.top_box_check.setChecked(True)
        win.top_box_left.setValue(70)
        win.top_box_width.setValue(30)
        win.top_box_height.setValue(9)
        with patch.object(win, "_run_worker") as run, patch("src.qt_app.configure_ai_translation", return_value=None):
            win._start()
        self.assertEqual(run.call_args.args[0]["top_box_pct"], (70.0, 30.0, 9.0))

    def test_each_control_is_autosaved_and_restored(self):
        win = self._window()
        for name, value in (("top_box_check", True), ("top_box_height", 12.5),
                            ("top_box_left", 60.0), ("top_box_width", 35.0)):
            with self.subTest(name=name):
                win._settings_timer.stop()
                widget = getattr(win, name)
                widget.setChecked(value) if name == "top_box_check" else widget.setValue(value)
                self.assertTrue(win._settings_timer.isActive())
        win._save_settings()
        again = self._window()
        self.assertEqual(top_box_from_values(again._top_box_values()), (60.0, 35.0, 12.5))

    def test_options_without_the_keys_mean_no_box(self):
        self.assertIsNone(top_box_from_values({}))


if __name__ == "__main__":
    unittest.main()
