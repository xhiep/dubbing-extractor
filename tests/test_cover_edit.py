"""U5e: đổi vùng che của video đã xử lý, có hiệu lực lúc Xuất."""
import json
import tempfile
import unittest
from pathlib import Path

from src.timeline.cover_edit import (
    apply_cover_edit, cover_form_state, cover_values_from_form, save_render_meta, update_cover_meta,
)
from tests.test_dub_flow_cover_at_export import BAND, DubFlowTests, gray

META = {
    "cover_at_export": True, "cover_mode": "blur", "blur_power": 4, "video_speed": 1.25,
    "band_bottom_pct": 5.0, "band_height_pct": 20.0, "top_box_pct": None, "top_box_text": "",
    "subtitle_top_y": 270, "subtitle_bottom_y": 341, "srt_max_chars_per_line": 40,
}


class UpdateCoverMetaTests(unittest.TestCase):
    def test_new_band_moves_subtitle_position_and_keeps_other_fields(self):
        new = update_cover_meta(META, {"band_bottom_pct": 50.0, "band_height_pct": 10.0}, (640, 360))
        self.assertEqual((new["subtitle_top_y"], new["subtitle_bottom_y"]), (144, 179))
        self.assertEqual((new["cover_top_y"], new["cover_bottom_y"]), (144, 179))
        self.assertEqual((new["srt_max_chars_per_line"], new["video_speed"], new["cover_mode"]), (40, 1.25, "blur"))
        self.assertIs(new["cover_at_export"], True)
        self.assertEqual(META["band_bottom_pct"], 5.0)  # không sửa dict gốc

    def test_none_mode_clears_subtitle_anchor(self):
        new = update_cover_meta(META, {"cover_mode": "none"}, (640, 360))
        self.assertIsNone(new["subtitle_top_y"])
        self.assertIsNone(new["cover_bottom_y"])

    def test_top_box_is_stored_as_list_and_can_be_removed(self):
        new = update_cover_meta(META, {"top_box_pct": (60.0, 35.0, 12.0), "top_box_text": "LIKE"}, (640, 360))
        self.assertEqual((new["top_box_pct"], new["top_box_text"]), ([60.0, 35.0, 12.0], "LIKE"))
        self.assertIsNone(update_cover_meta(new, {"top_box_pct": None}, (640, 360))["top_box_pct"])

    def test_unknown_keys_cannot_overwrite_meta(self):
        new = update_cover_meta(META, {"cover_at_export": False, "video_speed": 9}, (640, 360))
        self.assertEqual((new["cover_at_export"], new["video_speed"]), (True, 1.25))

    def test_already_covered_output_is_refused(self):
        for meta in ({}, None, {**META, "cover_at_export": False}):
            with self.assertRaises(ValueError):
                update_cover_meta(meta, {"band_height_pct": 10.0}, (640, 360))

    def test_unknown_size_is_refused(self):
        for size in (None, (0, 0)):
            with self.assertRaises(ValueError):
                update_cover_meta(META, {}, size)

    def test_save_replaces_file_without_leftovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = save_render_meta(Path(tmp), {"top_box_text": "chữ"})
            save_render_meta(Path(tmp), {"top_box_text": "mới"})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"top_box_text": "mới"})
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["render_meta.json"])


FORM = dict(
    mode="blackbar", band_bottom_pct=10.0, band_height_pct=12.0,
    top_box_enabled=True, top_box_left_pct=20.0, top_box_width_pct=60.0, top_box_height_pct=9.0, top_box_text="LIKE",
)


class CoverFormTests(unittest.TestCase):
    """U5e-2a: đổi ô nhập <-> thông số che, ghi file; chưa đụng giao diện."""

    def test_values_from_form_maps_every_field(self):
        self.assertEqual(cover_values_from_form(**FORM), {
            "cover_mode": "blackbar", "band_bottom_pct": 10.0, "band_height_pct": 12.0,
            "top_box_pct": (20.0, 60.0, 9.0), "top_box_text": "LIKE",
        })

    def test_disabled_top_box_becomes_none_but_keeps_text(self):
        values = cover_values_from_form(**{**FORM, "top_box_enabled": False})
        self.assertIsNone(values["top_box_pct"])
        self.assertEqual(values["top_box_text"], "LIKE")

    def test_form_never_overwrites_blur_power(self):
        self.assertNotIn("blur_power", cover_values_from_form(**FORM))

    def test_form_state_reads_saved_values(self):
        state = cover_form_state({**META, "top_box_pct": [10.0, 50.0, 7.0], "top_box_text": "HI", "cover_mode": "blackbar"})
        self.assertEqual(state, dict(
            mode="blackbar", band_bottom_pct=5.0, band_height_pct=20.0,
            top_box_enabled=True, top_box_left_pct=10.0, top_box_width_pct=50.0, top_box_height_pct=7.0, top_box_text="HI",
        ))

    def test_form_state_without_top_box_uses_app_defaults_and_is_off(self):
        state = cover_form_state(META)
        self.assertFalse(state["top_box_enabled"])
        self.assertEqual((state["top_box_left_pct"], state["top_box_width_pct"], state["top_box_height_pct"]), (0.0, 100.0, 8.0))

    def test_form_state_survives_broken_meta(self):
        for meta in (None, {}, {"band_height_pct": "abc", "top_box_pct": "x"}):
            state = cover_form_state(meta)
            self.assertIn(state["mode"], ("none", "blur", "blackbar"))
            self.assertGreaterEqual(state["band_height_pct"], 0)

    def test_form_roundtrip_is_stable(self):
        """Mở form rồi bấm Áp dụng khi chưa sửa gì thì thông số không đổi."""
        meta = {**META, "top_box_pct": [10.0, 50.0, 7.0], "top_box_text": "HI"}
        new = update_cover_meta(meta, cover_values_from_form(**cover_form_state(meta)), (640, 360))
        for key in ("cover_mode", "band_bottom_pct", "band_height_pct", "top_box_pct", "top_box_text",
                    "subtitle_top_y", "subtitle_bottom_y"):
            self.assertEqual(new[key], meta.get(key, new[key]), key)

    def test_apply_writes_file_and_returns_new_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            new = apply_cover_edit(Path(tmp), META, cover_values_from_form(**FORM), (640, 360))
            saved = json.loads((Path(tmp) / "render_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, new)
        self.assertEqual((new["cover_mode"], new["top_box_pct"]), ("blackbar", [20.0, 60.0, 9.0]))
        self.assertEqual(META["cover_mode"], "blur")  # không sửa dict gốc

    def test_apply_refused_leaves_old_file_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = save_render_meta(Path(tmp), {"keep": 1})
            with self.assertRaises(ValueError):
                apply_cover_edit(Path(tmp), {**META, "cover_at_export": False}, cover_values_from_form(**FORM), (640, 360))
            self.assertEqual(json.loads(old.read_text(encoding="utf-8")), {"keep": 1})
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["render_meta.json"])


class ChangedBandIsUsedByExportTests(DubFlowTests):
    """Xử lý -> Xuất -> đổi dải che -> Xuất lại (FFmpeg thật)."""

    def test_second_export_uses_the_new_band(self):
        self.process(self.state(), enable_dub=True)
        first = self.export()["dub_video"]
        self.assertLess(float(gray(first)[BAND[0] + 2:BAND[1] - 2].mean()), 20)
        save_render_meta(self.out, update_cover_meta(self.meta(), {"band_bottom_pct": 50.0, "band_height_pct": 10.0}, (640, 360)))
        second = gray(self.export()["dub_video"])
        self.assertLess(float(second[146:178].mean()), 20)                        # dải mới
        self.assertGreater(float(second[BAND[0] + 2:BAND[1] - 2].mean()), 80)     # dải cũ không còn bị che


# Chỉ lấy phần dựng sẵn của DubFlowTests, không chạy lại các test của nó ở đây.
for _name in [n for n in vars(DubFlowTests) if n.startswith("test_")]:
    setattr(ChangedBandIsUsedByExportTests, _name, None)
del DubFlowTests


if __name__ == "__main__":
    unittest.main()
