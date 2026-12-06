"""Y3a: 'Nhận diện lại' phải dùng đúng AI/model + Whisper đang chọn trên giao diện, không phải biến môi trường cũ."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.modules.transcription.translator import _ai_settings
from src.qt_app import StudioWindow, apply_recognition_settings, config

URL = "http://localhost:20128/v1"


class RecognitionSettingsTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(config, "_config", {"whisper_model": "base"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ticked_ai_is_used_even_if_run_was_never_pressed(self):
        # Mở app, vào tab Biên tập: biến môi trường trống -> trước đây dịch rơi sang Google.
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(_ai_settings())
            error, label = apply_recognition_settings(True, URL, "key-1", "gemini-x", "medium")
            self.assertIsNone(error)
            self.assertEqual(_ai_settings(), (URL, "key-1", "gemini-x"))
            self.assertEqual(config["whisper_model"], "medium")
            self.assertEqual(label, "AI gemini-x · Whisper medium")

    def test_changed_model_replaces_the_one_from_the_last_run(self):
        env = {"AI_TRANSLATION_ENABLED": "true", "AI_TRANSLATION_BASE_URL": URL,
               "AI_TRANSLATION_API_KEY": "old-key", "AI_TRANSLATION_MODEL": "model-old"}
        with patch.dict("os.environ", env, clear=True):
            apply_recognition_settings(True, URL, "new-key", "model-new", "base")
            self.assertEqual(_ai_settings(), (URL, "new-key", "model-new"))

    def test_unticked_ai_stops_using_ai_left_over_from_the_last_run(self):
        env = {"AI_TRANSLATION_ENABLED": "true", "AI_TRANSLATION_BASE_URL": URL,
               "AI_TRANSLATION_API_KEY": "k", "AI_TRANSLATION_MODEL": "m"}
        with patch.dict("os.environ", env, clear=True):
            self.assertIsNotNone(_ai_settings())
            error, label = apply_recognition_settings(False, URL, "k", "m", "small")
            self.assertIsNone(error)
            self.assertIsNone(_ai_settings())
            self.assertEqual(label, "Google Translate · Whisper small")

    def test_ticked_ai_with_missing_fields_is_an_error_not_a_silent_google(self):
        with patch.dict("os.environ", {}, clear=True):
            error, label = apply_recognition_settings(True, URL, "", "", "large")
            self.assertEqual(error, "Bật dịch AI cần Endpoint, API key và Model.")
            self.assertEqual(label, "")
            self.assertEqual(config["whisper_model"], "base")  # lỗi thì không đổi gì

    def test_studio_window_reads_the_widgets_it_shows(self):
        window = StudioWindow.__new__(StudioWindow)
        window.ai_enabled = SimpleNamespace(isChecked=lambda: True)
        window.ai_base_url = SimpleNamespace(text=lambda: URL)
        window.ai_api_key = SimpleNamespace(text=lambda: "k2")
        window.ai_model = SimpleNamespace(text=lambda: "m2")
        window.model = SimpleNamespace(currentText=lambda: "small")
        with patch.dict("os.environ", {}, clear=True):
            error, label = StudioWindow._recognition_settings(window)
            self.assertIsNone(error)
            self.assertEqual(label, "AI m2 · Whisper small")
            self.assertEqual(_ai_settings(), (URL, "k2", "m2"))


class RedetectLogWiringTests(unittest.TestCase):
    """Y3c: dòng log của tab Biên tập phải xuất hiện trong Nhật ký của cửa sổ chính."""

    def test_editor_log_lands_in_the_main_window_log(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            win = StudioWindow()
        win.timer.stop()
        self.addCleanup(win.deleteLater)
        win.timeline_editor._log_redetect("bắt đầu thử · AI m · Whisper base")
        self.assertIn("[INFO] Nhận diện lại: bắt đầu thử · AI m · Whisper base", win.log.toPlainText())


if __name__ == "__main__":
    unittest.main()
