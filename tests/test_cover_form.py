import unittest

from src.timeline.cover_form import DEFAULT_TOP_BOX_FORM, form_from_meta, values_from_form
from src.utils.cover_band import cover_settings_from_meta


class CoverFormTests(unittest.TestCase):
    def test_meta_without_box_gives_disabled_box_with_defaults(self):
        form = form_from_meta({"cover_mode": "blur", "band_bottom_pct": 6, "band_height_pct": 12})
        self.assertFalse(form["top_box_enabled"])
        self.assertEqual((form["top_box_left_pct"], form["top_box_width_pct"], form["top_box_height_pct"]), DEFAULT_TOP_BOX_FORM)
        self.assertEqual((form["band_bottom_pct"], form["band_height_pct"]), (6, 12))

    def test_meta_with_box_and_text(self):
        form = form_from_meta({"top_box_pct": [70, 25, 9], "top_box_text": "LIKE"})
        self.assertTrue(form["top_box_enabled"])
        self.assertEqual((form["top_box_left_pct"], form["top_box_width_pct"], form["top_box_height_pct"]), (70, 25, 9))
        self.assertEqual(form["top_box_text"], "LIKE")

    def test_broken_meta_falls_back_to_defaults(self):
        for meta in (None, [], {"cover_mode": "x", "band_bottom_pct": "abc", "top_box_pct": "no"}):
            form = form_from_meta(meta)
            self.assertEqual(form["cover_mode"], "blur")
            self.assertEqual((form["band_bottom_pct"], form["band_height_pct"]), (5.0, 14.0))
            self.assertFalse(form["top_box_enabled"])

    def test_disabled_box_gives_none(self):
        form = form_from_meta({"top_box_pct": [70, 25, 9]})
        form["top_box_enabled"] = False
        self.assertIsNone(values_from_form(form)["top_box_pct"])

    def test_enabled_box_gives_tuple_and_clamps(self):
        form = form_from_meta({})
        form.update(top_box_enabled=True, top_box_left_pct=-5, top_box_width_pct=250, top_box_height_pct=float("nan"))
        self.assertEqual(values_from_form(form)["top_box_pct"], (0.0, 100.0, DEFAULT_TOP_BOX_FORM[2]))

    def test_round_trip_through_export_reader(self):
        meta = {"cover_mode": "blackbar", "band_bottom_pct": 7, "band_height_pct": 11,
                "top_box_pct": [60, 30, 10], "top_box_text": "HI"}
        values = values_from_form(form_from_meta(meta))
        settings = cover_settings_from_meta({**meta, **values})
        self.assertEqual(settings["cover_mode"], "blackbar")
        self.assertEqual((settings["band_bottom_pct"], settings["band_height_pct"]), (7, 11))
        self.assertEqual(settings["top_box_pct"], (60, 30, 10))
        self.assertEqual(settings["top_box_text"], "HI")

    def test_text_not_string_becomes_empty(self):
        form = form_from_meta({})
        form["top_box_text"] = 5
        self.assertEqual(values_from_form(form)["top_box_text"], "")


if __name__ == "__main__":
    unittest.main()
