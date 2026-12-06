import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.qt_app import STYLESHEET, StudioWindow, build_options, should_stop_for_review
from pathlib import Path

_VALUES = {
    "source": " https://example.test/video ", "cover_mode": "blur", "whisper_model": "base",
    "video_speed": 1.0, "burn_sub": False, "enable_dub": True, "voice": "v",
    "subtitle_offset_sec": 0.0, "subtitle_timing_scale": 1.0, "srt_max_chars_per_line": 45,
    "subtitle_font_scale": 1.0, "subtitle_font_size": 0, "subtitle_margin_px": 0,
    "cover_band_bottom_pct": 5.0, "cover_band_height_pct": 14.0, "blur_power": 4,
}


class ShouldStopForReviewTests(unittest.TestCase):
    def test_only_stops_when_dub_and_review_are_both_on(self):
        self.assertTrue(should_stop_for_review(True, True))
        self.assertFalse(should_stop_for_review(True, False))
        self.assertFalse(should_stop_for_review(False, True))
        self.assertFalse(should_stop_for_review(False, False))

    def test_build_options_carries_the_flag(self):
        self.assertTrue(build_options({**_VALUES, "review_before_dub": True})["stop_after_translate"])
        self.assertFalse(build_options({**_VALUES, "review_before_dub": False})["stop_after_translate"])
        self.assertFalse(build_options({**_VALUES, "enable_dub": False, "review_before_dub": True})["stop_after_translate"])
        self.assertFalse(build_options(_VALUES)["stop_after_translate"])


class ReviewFlowWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        icon_dir = Path("src/assets/icons").resolve().as_posix()
        cls.app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", icon_dir))

    def _make_window(self, cfg=None):
        with patch("src.qt_app.load_app_config", return_value=dict(cfg or {})), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            win = StudioWindow()
        win.timer.stop()
        return win

    def _start(self, win):
        win.source.setText("https://example.test/video")
        win.voice.setCurrentText("voice-a")
        with patch("src.qt_app.save_app_config"), patch("src.qt_app.configure_ai_translation", return_value=None), \
                patch.object(win, "_run_worker") as run_worker:
            win._start()
        return run_worker

    def test_checkbox_defaults_on_and_follows_dub_checkbox(self):
        win = self._make_window({"enable_dub": False})
        self.assertTrue(win.review_before_dub.isChecked())
        self.assertFalse(win.review_before_dub.isEnabled())
        win.dub.setChecked(True)
        self.assertTrue(win.review_before_dub.isEnabled())

    def test_checkbox_respects_saved_config(self):
        win = self._make_window({"enable_dub": True, "review_before_dub": False})
        self.assertFalse(win.review_before_dub.isChecked())

    def test_review_on_pauses_then_continue_resumes_without_stop(self):
        win = self._make_window({"enable_dub": True, "review_before_dub": True})
        run_worker = self._start(win)
        first = run_worker.call_args.args[0]
        self.assertTrue(first["stop_after_translate"])

        with patch("src.qt_app.load_pending_segments", return_value=[{"start": 0, "end": 1, "text": "a"}]):
            win._complete("/out")
        self.assertTrue(win.continue_button.isVisibleTo(win))
        self.assertIn("Đã dịch xong", win.status.text())
        self.assertNotIn("Hoàn tất", win.status.text())
        self.assertTrue(win.start_button.isEnabled())

        with patch.object(win, "_run_worker") as resume, patch("src.qt_app.save_reviewed_segments"):
            win._continue_after_review()
        second = resume.call_args.args[0]
        self.assertFalse(second["stop_after_translate"])
        self.assertEqual(second["source_input"], first["source_input"])
        self.assertFalse(win.continue_button.isVisibleTo(win))
        self.assertIsNone(win._pending_options)

    def test_review_off_runs_straight_through(self):
        win = self._make_window({"enable_dub": True, "review_before_dub": False})
        run_worker = self._start(win)
        self.assertFalse(run_worker.call_args.args[0]["stop_after_translate"])
        win._complete("/out")
        self.assertIn("Hoàn tất", win.status.text())
        self.assertFalse(win.continue_button.isVisibleTo(win))

    def test_dub_off_never_pauses_even_if_review_checked(self):
        win = self._make_window({"enable_dub": False, "review_before_dub": True})
        run_worker = self._start(win)
        self.assertFalse(run_worker.call_args.args[0]["stop_after_translate"])

    def test_review_on_but_checkpoint_already_past_step_3_completes_normally(self):
        win = self._make_window({"enable_dub": True, "review_before_dub": True})
        self._start(win)
        with patch("src.qt_app.load_pending_segments", return_value=None):
            win._complete("/out")
        self.assertIn("Hoàn tất", win.status.text())
        self.assertFalse(win.continue_button.isVisibleTo(win))

    def test_failure_clears_pending_review(self):
        win = self._make_window({"enable_dub": True, "review_before_dub": True})
        self._start(win)
        win._failed("boom")
        self.assertIsNone(win._pending_options)
        self.assertFalse(win.continue_button.isVisibleTo(win))


if __name__ == "__main__":
    unittest.main()
