"""Luật kênh đưa vào app: che logo, sub giữa dải mờ, cấm Google Dịch, rà bản dịch."""
import os
import unittest
from unittest.mock import patch

import numpy as np

from src.config import migrate_app_config
from src.modules.transcription import translator
from src.modules.transcription.translation_review import review_segments, syllable_budget
from src.modules.video_processing import subtitle_burner as burner
from src.modules.video_processing.logo_detector import boxes_from_mask, logo_boxes_to_pixels, static_edge_mask
from src.modules.video_processing.video_encoder import build_cover_chains
from src.timeline.check_frames import pick_check_times
from src.utils.cover_band import cover_settings_from_meta


class LogoDetectorTests(unittest.TestCase):
    def _frames(self, with_logo: bool) -> np.ndarray:
        rng = np.random.default_rng(0)
        frames = rng.integers(0, 255, size=(20, 180, 320)).astype(np.uint8)  # nội dung đổi liên tục
        if with_logo:
            frames[:, 10:30, 20:80] = 0
            frames[:, 14:26, 26:74] = 255  # chữ trắng viền đen, đứng yên mọi khung
        return frames

    def test_static_logo_in_corner_is_found(self):
        boxes = boxes_from_mask(static_edge_mask(self._frames(True)))
        self.assertEqual(len(boxes), 1)
        x, y, w, h = boxes[0]
        self.assertLess(x, 20 / 320)
        self.assertLess(y, 10 / 180)
        self.assertGreater(x + w, 80 / 320)
        self.assertGreater(y + h, 30 / 180)
        self.assertTrue(all(isinstance(v, float) for v in boxes[0]))  # ghi được vào JSON

    def test_changing_content_has_no_logo(self):
        self.assertEqual(boxes_from_mask(static_edge_mask(self._frames(False))), [])

    def test_excluded_band_is_ignored(self):
        frames = self._frames(False)
        frames[:, 150:170, 10:90] = 0
        frames[:, 154:166, 16:84] = 255
        mask = static_edge_mask(frames)
        self.assertEqual(len(boxes_from_mask(mask)), 1)
        self.assertEqual(boxes_from_mask(mask, exclude_rows=(140 / 180, 175 / 180)), [])

    def test_pixel_boxes_never_touch_frame_edges(self):
        (x, y, w, h), = logo_boxes_to_pixels([(0.0, 0.0, 0.2, 0.1)], 1280, 720)
        self.assertGreaterEqual(x, 1)
        self.assertGreaterEqual(y, 1)
        self.assertLessEqual(x + w, 1278)
        self.assertEqual(logo_boxes_to_pixels([("bad", 0, 0, 0)], 1280, 720), [])

    def test_cover_chain_applies_delogo(self):
        chains, label = build_cover_chains("blur", (600, 660), 4, None, False, logo_boxes=[(10, 12, 200, 50)])
        self.assertTrue(chains[0].startswith("[0:v]delogo=x=10:y=12:w=200:h=50"))
        self.assertTrue(chains[1].startswith("[vlogo0]"))  # dải che sub luôn là lớp cuối
        self.assertEqual(label, "[vcov]")

    def test_render_meta_logo_boxes_are_validated(self):
        settings = cover_settings_from_meta({"logo_boxes": [[0.1, 0.02, 0.2, 0.08], [2, 0, 0.1, 0.1], "x"]})
        self.assertEqual(settings["logo_boxes"], [(0.1, 0.02, 0.2, 0.08)])
        self.assertEqual(cover_settings_from_meta({})["logo_boxes"], [])


class SubtitleCenteredInBandTests(unittest.TestCase):
    def test_single_line_centre_matches_band_centre(self):
        for height, top, bottom in ((1080, 902, 1009), (720, 544, 615), (1920, 1600, 1700)):
            with self.subTest(height=height):
                layout = burner.compute_subtitle_layout(height, top, bottom, font_size_override=15)
                px = burner.project_layout_to_frame(layout, height * 16 / 9, height)
                text_centre = height - px["margin_bottom_px"] - px["font_cell_px"] / 2
                self.assertAlmostEqual(text_centre, (top + bottom) / 2, delta=height / 288)

    def test_user_offset_still_applies(self):
        base = burner.compute_subtitle_layout(1080, 902, 1009, font_size_override=15)
        moved = burner.compute_subtitle_layout(1080, 902, 1009, font_size_override=15, margin_offset=5)
        self.assertEqual(moved["margin_v"], base["margin_v"] + 5)

    def test_old_margin_compensation_is_reset_once(self):
        self.assertEqual(migrate_app_config({"subtitle_margin_px": -44}, {"subtitle_margin_px": -44})["subtitle_margin_px"], 0)
        kept = migrate_app_config({"subtitle_margin_px": 6, "subtitle_layout_version": 2}, {"subtitle_margin_px": 6})
        self.assertEqual(kept["subtitle_margin_px"], 6)


class NoGoogleTranslateTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, {"TRANSLATION_ALLOW_GOOGLE": "false"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.google = patch.object(translator.requests, "get", side_effect=AssertionError("Google must not be used"))
        self.google.start()
        self.addCleanup(self.google.stop)

    def test_no_ai_configured_refuses_instead_of_google(self):
        with patch.object(translator, "_ai_settings", return_value=None):
            with self.assertRaises(translator.GoogleNotAllowedError):
                translator.translate([{"text": "你好", "start": 0, "end": 1}])

    def test_ai_outage_retries_then_stops_without_google(self):
        waits = []
        with patch.object(translator, "_ai_settings", return_value=("http://ai", "k", "m")), \
                patch.object(translator, "_extract_global_context", return_value=""), \
                patch.object(translator, "_translate_group_adaptive", side_effect=ValueError("503")) as ai, \
                patch.object(translator, "_sleep", side_effect=waits.append):
            with self.assertRaises(RuntimeError):
                translator.translate([{"text": "你好", "start": 0, "end": 1}])
        self.assertEqual(waits, list(translator._AI_OUTAGE_WAITS_SECONDS))
        self.assertEqual(ai.call_count, len(translator._AI_OUTAGE_WAITS_SECONDS) + 1)

    def test_ai_recovers_after_a_retry(self):
        reply = [[{"text": "Xin chào.", "word_start": 0, "word_end": 0}]]
        with patch.object(translator, "_ai_settings", return_value=("http://ai", "k", "m")), \
                patch.object(translator, "_extract_global_context", return_value=""), \
                patch.object(translator, "_translate_group_adaptive", side_effect=[ValueError("503"), reply]), \
                patch.object(translator, "_sleep"):
            out = translator.translate([{"text": "你好", "start": 0, "end": 1}])
        self.assertEqual(out[0]["text"], "Xin chào.")

    def test_skipped_segment_is_not_sent_to_google(self):
        with patch.object(translator, "_translate_with_ai", return_value='{"segments": []}'), \
                patch.object(translator, "_parse_ai_sentences", return_value={0: [{"text": "Một."}]}):
            with self.assertRaises(translator._UnusableAIReply):
                translator._translate_batch_with_ai(
                    [{"text": "一"}, {"text": "二"}], "vi", ("http://ai", "k", "m"), [])


class TranslationReviewTests(unittest.TestCase):
    def test_flags_machine_detectable_problems(self):
        segs = [
            {"start": 0, "end": 2, "text": "Chào nàng.", "original": "你好"},
            {"start": 2, "end": 3, "text": "你好", "original": "你好"},
            {"start": 3, "end": 4, "text": "Ta còn chữ 仙 đây.", "original": "仙"},
            {"start": 4, "end": 5, "text": "Để ta nghĩ...", "original": "让我想想"},
            {"start": 5, "end": 6, "text": " ".join(["một"] * 12) + ".", "original": "长"},
            {"start": 6, "end": 7, "text": "", "original": "空"},
        ]
        kinds = {(issue.index, issue.kind) for issue in review_segments(segs)}
        self.assertEqual(kinds, {(2, "untranslated"), (3, "cjk"), (4, "ellipsis"), (5, "too_long"), (6, "empty")})

    def test_budget_matches_dub_rate(self):
        self.assertEqual(syllable_budget(2.0), 12)
        self.assertEqual(syllable_budget(0.2), 5)


class CheckSheetTests(unittest.TestCase):
    def test_picks_spread_subtitle_midpoints(self):
        segs = [{"start": i * 10, "end": i * 10 + 2} for i in range(50)]
        times = pick_check_times(segs, 6)
        self.assertEqual(len(times), 6)
        self.assertEqual(times[0], 1.0)
        self.assertEqual(times[-1], 491.0)
        self.assertEqual(pick_check_times([{"start": 1, "end": 1}]), [])


if __name__ == "__main__":
    unittest.main()
