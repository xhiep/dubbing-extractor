import unittest

from src.qt_app import build_options


class QtAppTests(unittest.TestCase):
    def test_build_options_keeps_pipeline_contract(self):
        options = build_options({"source": " https://example.test/video ", "cover_mode": "blur", "whisper_model": "base", "video_speed": 0.75, "burn_sub": True, "enable_dub": True, "voice": "youtube 2"})
        self.assertEqual(options["source_input"], "https://example.test/video")
        self.assertNotIn("whisper_model", options)
        self.assertEqual(options["dub_backend_mode"], "voicestudio")
        self.assertEqual(options["dub_preset_voice"], "youtube 2")


if __name__ == "__main__":
    unittest.main()
