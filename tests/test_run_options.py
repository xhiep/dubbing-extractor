import os
import unittest
from unittest.mock import patch

from src.utils.run_options import RENDER_DEFAULTS, build_options, configure_ai_translation, render_settings, subtitle_at


class RunOptionsTests(unittest.TestCase):
    def test_build_options_accepts_minimal_ui_params(self):
        """Regression: UI Tauri không gửi các thông số phụ đề -> trước đây KeyError làm hỏng cả tác vụ."""
        opts = build_options({"source": " x.mp4 ", "cover_mode": "blur", "video_speed": 1.0, "burn_sub": False,
                              "enable_dub": False, "voice": ""})
        self.assertEqual(opts["source_input"], "x.mp4")
        for key, default in RENDER_DEFAULTS.items():
            self.assertEqual(opts[key], default, key)
        self.assertEqual(opts["dub_backend_mode"], "voicestudio")

    def test_render_settings_overrides_and_coerces(self):
        got = render_settings({"subtitle_font_scale": "1.5", "blur_power": "7.0", "subtitle_margin_px": -20,
                               "subtitle_offset_sec": "abc", "cover_offset_px": None})
        self.assertEqual(got["subtitle_font_scale"], 1.5)
        self.assertEqual(got["blur_power"], 7)
        self.assertIsInstance(got["blur_power"], int)
        self.assertEqual(got["subtitle_margin_px"], -20)
        self.assertEqual(got["subtitle_offset_sec"], 0.0, "giá trị sai kiểu -> mặc định")
        self.assertEqual(got["cover_offset_px"], 0)

    def test_build_options_passes_render_values_through(self):
        opts = build_options({"source": "a", "subtitle_offset_sec": 0.5, "subtitle_timing_scale": 1.1,
                              "srt_max_chars_per_line": 40, "enable_dub": True, "voice": "Bích"})
        self.assertEqual(opts["subtitle_offset_sec"], 0.5)
        self.assertEqual(opts["subtitle_timing_scale"], 1.1)
        self.assertEqual(opts["srt_max_chars_per_line"], 40)
        self.assertTrue(opts["enable_dub"])
        self.assertEqual(opts["dub_preset_voice"], "Bích")

    def test_configure_ai_translation(self):
        with patch.dict(os.environ, {}, clear=False):
            self.assertIsNone(configure_ai_translation(False, "", "", ""))
            self.assertEqual(os.environ["AI_TRANSLATION_ENABLED"], "false")
            self.assertIn("Endpoint", configure_ai_translation(True, "", "", "") or "")
            self.assertIsNone(configure_ai_translation(True, "http://h/v1", "k", "m"))
            self.assertEqual(os.environ["AI_TRANSLATION_MODEL"], "m")

    def test_subtitle_at(self):
        segs = [{"start": 1, "end": 2, "text": "a"}, {"start": 3, "end": 4, "text": "b"}]
        self.assertEqual(subtitle_at(segs, 1.5), "a")
        self.assertEqual(subtitle_at(segs, 2.5), "")


if __name__ == "__main__":
    unittest.main()
