import unittest

from src.qt_app import build_options
from src.helpers.preview_helpers import resolve_latest_srt_output


class QtAppTests(unittest.TestCase):
    def test_build_options_keeps_pipeline_contract(self):
        options = build_options({"source": " https://example.test/video ", "cover_mode": "blur", "whisper_model": "base", "video_speed": 0.75, "burn_sub": True, "enable_dub": True, "voice": "youtube 2", "subtitle_offset_sec": 0.0, "subtitle_timing_scale": 1.0, "srt_max_chars_per_line": 45, "subtitle_font_scale": 1.0, "subtitle_font_size": 0, "subtitle_margin_px": 0, "blur_padding_px": 12, "cover_offset_px": 0, "blur_power": 4})
        self.assertEqual(options["source_input"], "https://example.test/video")
        self.assertNotIn("whisper_model", options)
        self.assertEqual(options["dub_backend_mode"], "voicestudio")
        self.assertEqual(options["dub_preset_voice"], "youtube 2")
        self.assertEqual(options["blur_power"], 4)

    def test_subtitle_at_matches_current_timestamp(self):
        from src.qt_app import subtitle_at
        segments = [{"start": 0, "end": 1.5, "text": "mot"}, {"start": 2, "end": 3, "text": "hai"}]
        self.assertEqual(subtitle_at(segments, 2.5), "hai")
        self.assertEqual(subtitle_at(segments, 1.75), "")

    def test_preview_finds_latest_completed_render(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            render = root / "render"
            render.mkdir()
            (render / "file_sub_viet.srt").write_text("1\n", encoding="utf-8")
            self.assertEqual(resolve_latest_srt_output("", root), str(render))


if __name__ == "__main__":
    unittest.main()
