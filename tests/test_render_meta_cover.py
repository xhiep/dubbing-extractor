"""U5a: render_meta.json phải lưu đủ thông số che để bước Xuất che lại được về sau."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.modules import workflow
from src.utils.cover_band import (
    DEFAULT_BAND_BOTTOM_PCT,
    DEFAULT_BAND_HEIGHT_PCT,
    cover_settings_from_meta,
)

SEGS = [{"start": 0.0, "end": 1.0, "text": "Xin chào.", "original": "你好"}]
COVER_META = {"subtitle_top_y": 600, "subtitle_bottom_y": 690, "cover_top_y": 590, "cover_bottom_y": 700}


def export_meta(out_dir, **kwargs) -> dict:
    with mock.patch.object(workflow, "get_dims", return_value=(1280, 720)), \
            mock.patch.object(workflow, "write_srt"):
        workflow.step5_export(SEGS, str(out_dir), "tieu de", COVER_META, "video.mp4", **kwargs)
    return json.loads((Path(out_dir) / "render_meta.json").read_text(encoding="utf-8"))


class Step5WritesCoverSettings(unittest.TestCase):
    def test_all_cover_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = export_meta(
                tmp, cover_mode="blackbar", blur_power=6, video_speed=1.25,
                band_bottom_pct=7.5, band_height_pct=12.0,
                top_box_pct=(70.0, 25.0, 9.0), top_box_text="LIKE",
            )
        self.assertEqual(
            cover_settings_from_meta(meta),
            {
                "cover_mode": "blackbar", "blur_power": 6, "video_speed": 1.25,
                "band_bottom_pct": 7.5, "band_height_pct": 12.0,
                "top_box_pct": (70.0, 25.0, 9.0), "top_box_text": "LIKE", "logo_boxes": [], "logo_ai": False, "moving_logo": False,
            },
        )

    def test_defaults_when_caller_gives_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = export_meta(tmp)
        self.assertEqual(meta["band_bottom_pct"], DEFAULT_BAND_BOTTOM_PCT)
        self.assertEqual(meta["band_height_pct"], DEFAULT_BAND_HEIGHT_PCT)
        self.assertIsNone(meta["top_box_pct"])
        self.assertEqual(meta["top_box_text"], "")

    def test_existing_fields_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = export_meta(tmp, subtitle_margin_px=12)
        self.assertEqual(meta["video_width"], 1280)
        self.assertEqual(meta["video_height"], 720)
        self.assertEqual(meta["subtitle_bottom_y"], 690)
        self.assertEqual(meta["cover_top_y"], 590)
        self.assertEqual(meta["subtitle_margin_px"], 12)


class ReadingOldOrBrokenMeta(unittest.TestCase):
    DEFAULTS = {
        "cover_mode": "blur", "blur_power": 4, "video_speed": 1.0,
        "band_bottom_pct": DEFAULT_BAND_BOTTOM_PCT, "band_height_pct": DEFAULT_BAND_HEIGHT_PCT,
        "top_box_pct": None, "top_box_text": "", "logo_boxes": [], "logo_ai": False, "moving_logo": False,
    }

    def test_empty_meta(self):
        self.assertEqual(cover_settings_from_meta({}), self.DEFAULTS)

    def test_meta_written_before_u5a(self):
        old = {"cover_mode": "none", "video_speed": 1.5, "blur_power": 8, "video_width": 640}
        got = cover_settings_from_meta(old)
        self.assertEqual(got["cover_mode"], "none")
        self.assertEqual(got["video_speed"], 1.5)
        self.assertEqual(got["blur_power"], 8)
        self.assertEqual(got["band_bottom_pct"], DEFAULT_BAND_BOTTOM_PCT)
        self.assertIsNone(got["top_box_pct"])

    def test_garbage_values_fall_back(self):
        bad = {
            "cover_mode": "bogus", "blur_power": "x", "video_speed": 0,
            "band_bottom_pct": -3, "band_height_pct": "abc",
            "top_box_pct": [1, 2], "top_box_text": None,
        }
        self.assertEqual(cover_settings_from_meta(bad), self.DEFAULTS)

    def test_not_a_dict(self):
        self.assertEqual(cover_settings_from_meta(None), self.DEFAULTS)

    def test_top_box_with_non_numbers_is_none(self):
        self.assertIsNone(cover_settings_from_meta({"top_box_pct": [1, "a", 3]})["top_box_pct"])


class ProcessVideoPassesCoverSettings(unittest.TestCase):
    def test_step5_receives_the_same_values_as_step4(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "raw.mp4").write_bytes(b"x")
            state = {
                "current_step": 3, "raw_video": str(tmp / "raw.mp4"), "raw_audio": str(tmp / "a.mp3"),
                "title": "t", "out_dir": str(tmp), "temp_dir": None,
                "segs_vi": list(SEGS),
            }
            step5 = mock.Mock(return_value=str(tmp / "file_sub_viet.srt"))
            step4 = mock.Mock(return_value={"final_video": str(tmp / "v.mp4"), "cover_meta": {}})
            with mock.patch.object(workflow, "_load_checkpoint", return_value=state), \
                    mock.patch.object(workflow, "step4_cover", step4), \
                    mock.patch.object(workflow, "step5_export", step5):
                result = workflow.process_video(
                    "src.mp4", cover_mode="blackbar", blur_power=6, video_speed=1.25,
                    band_bottom_pct=7.5, band_height_pct=12.0,
                    top_box_pct=(70.0, 25.0, 9.0), top_box_text="LIKE",
                )
        self.assertIsNotNone(result)
        step5.assert_called_once()
        kwargs = step5.call_args.kwargs
        self.assertEqual(kwargs["band_bottom_pct"], 7.5)
        self.assertEqual(kwargs["band_height_pct"], 12.0)
        self.assertEqual(kwargs["top_box_pct"], (70.0, 25.0, 9.0))
        self.assertEqual(kwargs["top_box_text"], "LIKE")
        # step 4 vẫn nhận đúng các giá trị đó (không đổi hành vi)
        self.assertEqual(step4.call_args.kwargs["band_bottom_pct"], 7.5)


if __name__ == "__main__":
    unittest.main()
