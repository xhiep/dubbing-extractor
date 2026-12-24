"""Xoá logo bằng AI: ô quanh logo, mặt nạ, làm mượt, dán miếng vá, quay về delogo khi AI lỗi, giữ nhãn AI."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from src.modules.video_processing import logo_inpaint
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.modules.video_processing.logo_detector import grow_boxes, is_disclosure_text
from src.modules.video_processing.logo_inpaint import LogoPatch, crop_around, logo_mask, smooth_calm_frames
from src.modules.video_processing.moving_logo import (
    Sighting, _detail, _track, _track_step, pick_moving_text, track_path)
from src.modules.video_processing.video_encoder import build_cover_chains, render_clean_video
from src.timeline.cover_at_export import CACHE_NAME, ensure_covered_video


class LogoInpaintUnitTests(unittest.TestCase):
    def test_crop_stays_in_frame_and_fits_the_model(self):
        for box, size in (((30, 19, 410, 90), (1920, 1080)), ((1500, 1000, 418, 78), (1920, 1080)), ((1, 1, 638, 40), (640, 358))):
            x, y, w, h = crop_around(box, *size)
            self.assertEqual((x % 2, y % 2, w % 8, h % 8), (0, 0, 0, 0))
            self.assertTrue(0 <= x and x + w <= size[0] and 0 <= y and y + h <= size[1])

    def test_mask_covers_strokes_not_the_whole_box(self):
        frames = np.random.default_rng(0).integers(0, 40, (20, 200, 300)).astype(np.uint8)
        frames[:, 40:44, 60:120] = 250
        mask = logo_mask(frames, (40, 20, 100, 60))
        self.assertTrue(mask[40:44, 60:120].all())
        self.assertLess(mask[20:80, 40:140].mean(), 0.6)
        self.assertEqual(mask[:, 145:].sum(), 0)
        plain = logo_mask(np.full((20, 200, 300), 90, np.uint8), (40, 20, 100, 60))
        self.assertTrue(plain[20:80, 40:140].all())  # không tách được chữ: vẽ lại cả hộp

    def test_flicker_is_removed_only_in_calm_scenes(self):
        mask = np.zeros((8, 8), np.uint8)
        mask[2:4, 2:4] = 1
        calm = np.full((7, 8, 8, 3), 50, np.uint8)
        cleaned = calm.copy()
        cleaned[3, 2:4, 2:4] = 200
        self.assertEqual(smooth_calm_frames(calm, cleaned, mask, 0, 7)[3, 2, 2, 0], 50)
        moving = calm.copy()
        moving[::2] = 90
        self.assertEqual(smooth_calm_frames(moving, cleaned, mask, 0, 7)[3, 2, 2, 0], 200)

    def test_patch_input_follows_the_text_image(self):
        patches = [LogoPatch(Path("a.mp4"), 10, 12, 1 / 60)]
        chains, label = build_cover_chains("blur", (600, 660), 4, (0, 0, 9, 9), True, (), patches)
        self.assertTrue(chains[0].startswith("[2:v]setpts=PTS-0.016667/TB"))
        self.assertIn("overlay=10:12", chains[1])
        self.assertNotIn("delogo", ";".join(chains))
        self.assertEqual(label, "[vtxt]")

    def test_logo_box_grows_over_a_missed_first_letter(self):
        frames = np.random.default_rng(1).integers(0, 120, (20, 270, 480)).astype(np.uint8)
        for x in range(10, 60, 10):
            frames[:, 12:20, x:x + 5] = 250
        (x, _y, w, _h), = grow_boxes([(20 / 480, 0.02, 50 / 480, 0.08)], frames)
        self.assertLessEqual(x * 480, 10)
        self.assertGreaterEqual((x + w) * 480, 70 - 1)

    def test_ai_disclosure_label_is_not_a_logo(self):
        self.assertTrue(is_disclosure_text(["AI虚构剧情", "角色均为成年人"]))
        self.assertTrue(is_disclosure_text(["内容由AI生成"]))
        self.assertFalse(is_disclosure_text(["珊瑚海AIGC_", "bilibili"]))


class MovingLogoTests(unittest.TestCase):
    def test_only_text_seen_in_many_places_counts_as_drifting(self):
        fixed = [Sighting(i, "kenhphim_bili", (30, 40, 300, 40)) for i in range(8)]
        subs = [Sighting(i, f"phu de so {i}{i}{i}", (600 + 40 * i, 900, 500, 50)) for i in range(8)]
        drifting = [Sighting(i, "@kenhphim", (100 + 200 * i, 100 + 90 * i, 200, 40)) for i in range(8)]
        found, still = pick_moving_text(fixed + subs + drifting, 1920, 1080)
        self.assertEqual({s.text for s in found}, {"@kenhphim"})
        self.assertEqual({s.text for s in still}, {"kenhphim_bili"})
        self.assertEqual(pick_moving_text(fixed + subs, 1920, 1080)[0], [])
        self.assertEqual(pick_moving_text([], 1920, 1080), ([], []))

    def test_path_fills_gaps_and_drops_wrong_matches(self):
        truth = lambda i: (10.0 + 5 * i, 50.0)

        def scores(i, near):
            if near is not None:
                return (0.4, *truth(i)) if i == 4 else (0.1, 0.0, 0.0)
            if i == 8:
                return 0.9, 700.0, 400.0  # khớp nhầm ở chỗ xa
            return (0.2, 0.0, 0.0) if i in (4, 5) or i >= 15 else (0.9, *truth(i))

        path = track_path(scores, 40, 0.25)
        for i in range(14 + 16):  # hết dấu ở mốc 14, đi tiếp 4 giây
            self.assertTrue(np.allclose(path[i], truth(i)), (i, path[i]))
        self.assertTrue(np.isnan(path[31:]).all())  # hết phim không còn chữ: không vẽ gì

    def test_track_matches_the_text_in_the_very_frame_being_painted(self):
        rng = np.random.default_rng(1)
        glyphs = cv2.resize(rng.integers(0, 2, (6, 30), np.uint8) * 60, (120, 24), interpolation=cv2.INTER_NEAREST)
        left = lambda n: 100 + 2 * n  # 60 pixel/giây: lệch 0,1 giây là 6 pixel
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "v.mp4"
            frames = np.full((90, 540, 960), 90, np.uint8)
            for n in range(90):
                frames[n, 200:224, left(n):left(n) + 120] += glyphs
            subprocess.run(
                [ffmpeg_cmd(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "960x540", "-r", "30", "-i", "-",
                 "-crf", "12", "-pix_fmt", "yuv420p", str(video)], input=frames.tobytes(), check=True)
            template = _detail(np.pad(glyphs, 20) + np.uint8(90), 15)[20:44, 20:140]
            path = _track(video, template, (960, 540), [], "30/1")
        step, _fps = _track_step("30/1")
        self.assertEqual(len(path), -(-90 // step))
        for k, (x, y) in enumerate(path):
            self.assertLessEqual(max(abs(x - left(k * step)), abs(y - 200)), 1, (k, x, y))


class LogoPatchRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.video = self.dir / "in.mp4"
        subprocess.run([ffmpeg_cmd(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30000/1001:d=6,hue=s=0.2",
                        "-c:v", "libx264", "-crf", "5", "-pix_fmt", "yuv420p", str(self.video)], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _gray(self, video: Path) -> np.ndarray:
        raw = subprocess.run([ffmpeg_cmd(), "-v", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 240, 320).astype(int)

    def test_patch_lines_up_with_the_video_frame_by_frame(self):
        # "AI" giả trả lại nguyên hình: video dán miếng vá phải giống hệt video gốc ở từng khung.
        path, mask = self.dir / "p.mp4", np.zeros((160, 256), np.uint8)
        mask[40:80, 40:200] = 1
        rate = logo_inpaint._frame_rate(self.video)
        with patch.object(logo_inpaint, "_paint", side_effect=lambda _n, _m, frames, _l: frames.copy()), \
                patch.object(logo_inpaint, "_CALM_DIFF", 0):
            logo_inpaint._render_patch(None, self.video, (32, 40, 256, 160), mask, rate, path, 6.0, lambda _m: None)
        with patch("src.modules.video_processing.video_encoder.make_logo_patches",
                   return_value=[LogoPatch(path, 32, 40, 0.5 * 1001 / 30000)]):
            meta = render_clean_video(self.video, self.dir / "out.mp4", "none", None, logo_boxes=[(72, 80, 160, 40)], logo_ai=True)
        self.assertTrue(meta["logo_ai"])
        before, after = self._gray(self.video), self._gray(self.dir / "out.mp4")
        self.assertEqual(len(before), len(after))
        area = (slice(None), slice(60, 180), slice(60, 260))
        same = np.abs(before - after)[area].mean(axis=(1, 2))
        self.assertLess(same.max(), 6.0)  # chỉ còn sai số nén
        self.assertTrue((same[1:] < np.abs(before[:-1] - after[1:])[area].mean(axis=(1, 2))).all())  # không trễ một khung
        self.assertTrue((same[:-1] < np.abs(before[1:] - after[:-1])[area].mean(axis=(1, 2))).all())  # không sớm một khung

    def test_falls_back_to_delogo_and_retries_next_export(self):
        meta = {"cover_at_export": True, "cover_mode": "none", "logo_boxes": [[0.2, 0.2, 0.3, 0.2]], "logo_ai": True}
        with patch.object(logo_inpaint, "MODEL_PATH", self.dir / "khong_co.pt"):
            logs = []
            covered = ensure_covered_video(self.video, self.dir, meta, logs.append)
        self.assertTrue(covered.exists())
        self.assertTrue(any("delogo" in line for line in logs))
        self.assertFalse((self.dir / CACHE_NAME).exists())
        ensure_covered_video(self.video, self.dir, {**meta, "logo_ai": False}, None)
        self.assertNotIn("logo_ai", json.loads((self.dir / CACHE_NAME).read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
