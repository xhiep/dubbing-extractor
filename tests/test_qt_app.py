import unittest
from unittest.mock import patch
from pathlib import Path

from src.qt_app import build_options, configure_ai_translation, format_timecode
from src.helpers.preview_helpers import resolve_latest_srt_output


class QtAppTests(unittest.TestCase):
    def test_build_options_keeps_pipeline_contract(self):
        options = build_options({"source": " https://example.test/video ", "cover_mode": "blur", "whisper_model": "base", "video_speed": 0.75, "burn_sub": True, "enable_dub": True, "voice": "youtube 2", "subtitle_offset_sec": 0.0, "subtitle_timing_scale": 1.0, "srt_max_chars_per_line": 45, "subtitle_font_scale": 1.0, "subtitle_font_size": 0, "subtitle_margin_px": 0, "cover_band_bottom_pct": 5.0, "cover_band_height_pct": 14.0, "blur_power": 4})
        self.assertEqual(options["source_input"], "https://example.test/video")
        self.assertNotIn("whisper_model", options)
        self.assertEqual(options["dub_backend_mode"], "voicestudio")
        self.assertEqual(options["dub_preset_voice"], "youtube 2")
        self.assertEqual(options["dub_mix_mode"], "tat_goc")
        self.assertEqual(options["blur_power"], 4)

    def test_subtitle_at_matches_current_timestamp(self):
        from src.qt_app import subtitle_at
        segments = [{"start": 0, "end": 1.5, "text": "mot"}, {"start": 2, "end": 3, "text": "hai"}]
        self.assertEqual(subtitle_at(segments, 2.5), "hai")
        self.assertEqual(subtitle_at(segments, 1.75), "")

    def test_timecode_keeps_millisecond_precision(self):
        self.assertEqual(format_timecode(62.345), "01:02.345")

    def test_preview_finds_latest_completed_render(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            render = root / "render"
            render.mkdir()
            (render / "file_sub_viet.srt").write_text("1\n", encoding="utf-8")
            self.assertEqual(resolve_latest_srt_output("", root), str(render))

    def test_ai_translation_key_stays_in_process_environment(self):
        with patch.dict("os.environ", {}, clear=True):
            error = configure_ai_translation(True, "http://localhost:20128/v1", "session-key", "model-a")
            self.assertIsNone(error)
            self.assertEqual(__import__("os").environ["AI_TRANSLATION_API_KEY"], "session-key")
            self.assertEqual(__import__("os").environ["AI_TRANSLATION_ENABLED"], "true")

    def test_ai_translation_requires_complete_settings_when_enabled(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(
                configure_ai_translation(True, "http://localhost:20128/v1", "", ""),
                "Bật dịch AI cần Endpoint, API key và Model.",
            )

    def test_open_output_passes_runtime_paths_to_resolver(self):
        from src.qt_app import StudioWindow

        window = StudioWindow.__new__(StudioWindow)
        window.config = {"last_render_dir": "latest-render"}
        with patch("src.qt_app.resolve_output_folder", return_value=Path("C:/temp/output")) as resolve, \
                patch("src.qt_app.os.startfile", create=True) as startfile, \
                patch.object(Path, "mkdir"):
            StudioWindow._open_output(window)

        self.assertEqual(resolve.call_args.args[0], "latest-render")
        self.assertEqual(resolve.call_args.args[1], "output")
        startfile.assert_called_once_with("C:\\temp\\output")

    def test_launch_qt_opens_maximized(self):
        from src import qt_app

        with patch("src.qt_app.QApplication.instance", return_value=qt_app.QApplication.instance() or qt_app.QApplication([])), \
                patch("src.qt_app.StudioWindow") as mock_win_cls, \
                patch("src.qt_app.QApplication.exec", return_value=0):
            qt_app.launch_qt()
            mock_win_cls.return_value.showMaximized.assert_called_once()

    def test_style_combo_popup_enables_translucent_rounded_menu(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QComboBox
        from src.qt_app import style_combo_popup

        QApplication.instance() or QApplication([])
        combo = style_combo_popup(QComboBox())
        popup = combo.view().window()
        self.assertTrue(popup.testAttribute(Qt.WA_TranslucentBackground))
        self.assertTrue(bool(popup.windowFlags() & Qt.FramelessWindowHint))


if __name__ == "__main__":
    unittest.main()
