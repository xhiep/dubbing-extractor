"""Hình học phụ đề dùng chung cho video xuất, tab Xem trước và overlay tab Chỉnh lồng tiếng (K2a).

libass đọc SRT qua header ASS do ffmpeg sinh ra: PlayRes 384x288, MarginL/R = 10. Vì vậy
``FontSize``/``MarginV``/``Outline`` nhân ``chiều_cao/288``, lề ngang nhân ``chiều_rộng/384``.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.video_processing import subtitle_burner as burner

# Chuỗi force_style mà video xuất đang dùng trước K2: K0 Phương án 1 = KHÔNG được đổi.
LEGACY_STYLE = (
    "FontName=Arial,FontSize=32,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
    "BackColour=&H60000000,Bold=1,Outline=2,Shadow=1,Alignment=2,MarginV=50"
)


class ForceStyleTests(unittest.TestCase):
    def test_force_style_is_unchanged(self):
        self.assertEqual(burner.build_burn_force_style(32, 50), LEGACY_STYLE)

    def test_burn_subtitle_sends_shared_style_to_ffmpeg(self):
        commands = []

        def fake_run(cmd, _log_cb):
            commands.append(cmd)
            Path(cmd[-1]).write_bytes(b"x")

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(burner, "_check_libass", return_value=True), \
                patch.object(burner, "get_dims", return_value=(1920, 1080)), \
                patch.object(burner, "_has_nvenc", return_value=False), \
                patch.object(burner, "_run_ff", side_effect=fake_run):
            burner.burn_subtitle(Path(tmp) / "in.mp4", Path(tmp) / "a.srt", Path(tmp) / "out.mp4",
                                 None, None, font_size_override=32, margin_offset=13)
        vf = commands[0][commands[0].index("-vf") + 1]
        # margin tự động ở 1080p không có sub gốc = max(28, int(1080*0.035)) = 37; +13 = 50
        self.assertIn(f"force_style='{LEGACY_STYLE}'", vf)


class PreviewStyleTests(unittest.TestCase):
    def test_preview_composite_uses_the_same_style_as_export(self):
        from src.helpers import preview_helpers

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(preview_helpers, "get_dims", return_value=(1920, 1080)), \
                patch.object(preview_helpers.subprocess, "run") as run:
            preview_helpers.render_local_preview_composite(
                "in.mp4", 0.0, Path(tmp), {}, font_scale=1.0, font_size=32, margin=13,
                preview_text="Xin chào.", cover_mode="none", band_bottom_pct=5, band_height_pct=14, blur_power=1)
        cmd = run.call_args[0][0]
        self.assertIn(f"force_style='{LEGACY_STYLE}'", cmd[cmd.index("-filter_complex") + 1])


class FrameProjectionTests(unittest.TestCase):
    def test_landscape_1080p(self):
        out = burner.project_layout_to_frame({"font_size": 32, "margin_v": 50}, 1920, 1080)
        self.assertAlmostEqual(out["font_cell_px"], 120.0)
        self.assertAlmostEqual(out["margin_bottom_px"], 187.5)
        self.assertAlmostEqual(out["wrap_width_px"], 1820.0)
        self.assertAlmostEqual(out["outline_px"], 7.5)

    def test_portrait_scales_font_by_height_and_wrap_by_width(self):
        out = burner.project_layout_to_frame({"font_size": 20, "margin_v": 98}, 1080, 1920)
        self.assertAlmostEqual(out["font_cell_px"], 20 * 1920 / 288)
        self.assertAlmostEqual(out["margin_bottom_px"], 98 * 1920 / 288)
        self.assertAlmostEqual(out["wrap_width_px"], 1080 * 364 / 384)

    def test_projection_onto_a_smaller_view_is_proportional(self):
        layout = {"font_size": 32, "margin_v": 50}
        full = burner.project_layout_to_frame(layout, 1920, 1080)
        view = burner.project_layout_to_frame(layout, 640, 360)
        for key in full:
            self.assertAlmostEqual(view[key] * 3, full[key], msg=key)


if __name__ == "__main__":
    unittest.main()
