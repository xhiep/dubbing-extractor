"""U5b: bước Xuất che sub gốc từ video nền, chỉ khi render_meta có cover_at_export: true."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from src.timeline import export
from src.timeline.cover_at_export import (
    CACHE_NAME,
    COVERED_NAME,
    cover_at_export_enabled,
    ensure_covered_video,
)
from src.utils.cover_band import band_from_percent, top_box_from_percent

W, H = 1280, 720
META = {
    "cover_at_export": True, "cover_mode": "blur", "blur_power": 6,
    "band_bottom_pct": 6.0, "band_height_pct": 12.0,
    "top_box_pct": [70.0, 25.0, 9.0], "top_box_text": "LIKE",
}


class FakeRender:
    """Thay render_clean_video: ghi file nhỏ và nhớ các lần gọi."""

    def __init__(self, fail=False, write=True):
        self.calls, self.fail, self.write = [], fail, write

    def __call__(self, src, dst, mode, band, log_cb=None, **kwargs):
        self.calls.append({"src": src, "dst": dst, "mode": mode, "band": band, **kwargs})
        if self.fail:
            Path(dst).write_bytes(b"nua chung")
            raise RuntimeError("ffmpeg that bai")
        if self.write:
            Path(dst).write_bytes(b"video da che")
        return {}


def cover(video, out_dir, meta, render):
    return ensure_covered_video(video, out_dir, meta, render=render, dims=lambda _p: (W, H))


class EnabledFlag(unittest.TestCase):
    def test_only_true_enables(self):
        self.assertTrue(cover_at_export_enabled({"cover_at_export": True}))
        for value in (False, None, 1, "true", "yes", [], 0):
            self.assertFalse(cover_at_export_enabled({"cover_at_export": value}), value)
        self.assertFalse(cover_at_export_enabled({}))
        self.assertFalse(cover_at_export_enabled(None))


class EnsureCoveredVideo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name)
        self.video = self.out / "nen.mp4"
        self.video.write_bytes(b"video nen")

    def test_nothing_to_cover_returns_source(self):
        render = FakeRender()
        got = cover(self.video, self.out, {"cover_mode": "none"}, render)
        self.assertEqual(got, self.video)
        self.assertEqual(render.calls, [])

    def test_first_call_renders_with_pixels_from_percent(self):
        render = FakeRender()
        got = cover(self.video, self.out, META, render)
        self.assertEqual(got, self.out / COVERED_NAME)
        self.assertTrue(got.exists())
        (call,) = render.calls
        self.assertEqual(call["src"], self.video)
        self.assertEqual(call["mode"], "blur")
        self.assertEqual(call["band"], band_from_percent(H, 6.0, 12.0))
        self.assertEqual(call["top_box"], top_box_from_percent(W, H, 70.0, 25.0, 9.0))
        self.assertEqual(call["top_box_text"], "LIKE")
        self.assertEqual(call["blur_power"], 6)
        self.assertEqual(call["video_speed"], 1.0)
        self.assertTrue((self.out / CACHE_NAME).exists())

    def test_video_speed_in_meta_is_not_applied_again(self):
        render = FakeRender()
        cover(self.video, self.out, {**META, "video_speed": 1.25}, render)
        self.assertEqual(render.calls[0]["video_speed"], 1.0)

    def test_mode_none_with_top_box_still_covers_box_only(self):
        render = FakeRender()
        meta = {**META, "cover_mode": "none"}
        cover(self.video, self.out, meta, render)
        (call,) = render.calls
        self.assertIsNone(call["band"])
        self.assertEqual(call["mode"], "none")
        self.assertIsNotNone(call["top_box"])

    def test_same_settings_reuse_cache(self):
        render = FakeRender()
        first = cover(self.video, self.out, META, render)
        second = cover(self.video, self.out, META, render)
        self.assertEqual(first, second)
        self.assertEqual(len(render.calls), 1)

    def test_changed_settings_render_again(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        for change in ({"band_height_pct": 20.0}, {"band_bottom_pct": 1.0}, {"cover_mode": "blackbar"},
                       {"blur_power": 2}, {"top_box_pct": [0.0, 10.0, 5.0]}, {"top_box_text": "KHAC"}):
            before = len(render.calls)
            cover(self.video, self.out, {**META, **change}, render)
            self.assertEqual(len(render.calls), before + 1, change)
            cover(self.video, self.out, {**META, **change}, render)   # lần 2 dùng cache
            self.assertEqual(len(render.calls), before + 1, change)
            cover(self.video, self.out, META, render)                 # quay lại cũ: cache đã bị ghi đè -> render lại
            self.assertEqual(len(render.calls), before + 2, change)

    def test_changed_source_video_renders_again(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        self.video.write_bytes(b"video nen da thay doi")
        cover(self.video, self.out, META, render)
        self.assertEqual(len(render.calls), 2)

    def test_same_size_but_newer_source_renders_again(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        stat = self.video.stat()
        self.video.write_bytes(b"VIDEO NEN")  # cùng độ dài, nội dung khác
        os.utime(self.video, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        cover(self.video, self.out, META, render)
        self.assertEqual(len(render.calls), 2)

    def test_changed_dimensions_render_again(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        ensure_covered_video(self.video, self.out, META, render=render, dims=lambda _p: (640, 360))
        self.assertEqual(len(render.calls), 2)

    def test_missing_cache_file_renders_again(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        (self.out / CACHE_NAME).unlink()
        cover(self.video, self.out, META, render)
        self.assertEqual(len(render.calls), 2)

    def test_corrupt_cache_file_renders_again(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        (self.out / CACHE_NAME).write_text("{khong phai json", encoding="utf-8")
        cover(self.video, self.out, META, render)
        self.assertEqual(len(render.calls), 2)

    def test_render_failure_raises_and_leaves_no_cache(self):
        with self.assertRaises(RuntimeError):
            cover(self.video, self.out, META, FakeRender(fail=True))
        self.assertFalse((self.out / COVERED_NAME).exists())
        self.assertFalse((self.out / CACHE_NAME).exists())
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["nen.mp4"])  # không để lại file dở

    def test_render_that_writes_nothing_is_an_error(self):
        with self.assertRaises(RuntimeError):
            cover(self.video, self.out, META, FakeRender(write=False))
        self.assertFalse((self.out / CACHE_NAME).exists())

    def test_failure_after_success_does_not_keep_stale_cache(self):
        render = FakeRender()
        cover(self.video, self.out, META, render)
        with self.assertRaises(RuntimeError):
            cover(self.video, self.out, {**META, "band_height_pct": 30.0}, FakeRender(fail=True))
        # cache cũ không được khớp với video nửa chừng: lần sau với thông số cũ phải render lại
        render2 = FakeRender()
        cover(self.video, self.out, META, render2)
        self.assertEqual(len(render2.calls), 1)

    def test_broken_meta_uses_defaults_instead_of_crashing(self):
        render = FakeRender()
        cover(self.video, self.out, {"cover_at_export": True, "band_height_pct": "abc", "top_box_pct": [1]}, render)
        (call,) = render.calls
        self.assertEqual(call["mode"], "blur")
        self.assertIsNone(call["top_box"])
        self.assertEqual(call["band"], band_from_percent(H, 5.0, 14.0))


class ExportUsesCoveredVideo(unittest.TestCase):
    """export_timeline_project: video nền được che trước khi trộn giọng (chỉ khi có cờ)."""

    def run_export(self, cover_meta, plans=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        video, covered = out / "nen.mp4", out / "da_che.mp4"
        project = SimpleNamespace(
            tracks=[], source_volume=0.3, music_volume=1.0, dub_volume=1.0, ducking=False, fps=30.0,
        )
        plan = SimpleNamespace(clip_id=1, speed=1.0, start_sec=0.0)
        patches = {
            "build_export_plans": mock.Mock(return_value=[plan] if plans else []),
            "_render_clip_audio": mock.Mock(return_value=out / "a.wav"),
            "build_subtitle_srt_segments": mock.Mock(return_value=[]),
            "probe_duration": mock.Mock(return_value=10.0),
            "_build_dub_track": mock.Mock(),
            "_has_audio_stream": mock.Mock(return_value=True),
            "_mux_dubbed_video": mock.Mock(),
            "write_srt": mock.Mock(),
            "probe_av_durations": mock.Mock(return_value=(0.0, 0.0)),
            "ensure_covered_video": mock.Mock(return_value=covered),
        }
        with mock.patch.multiple(export, **patches):
            export.export_timeline_project(video, out, project, cover_meta=cover_meta)
        self.video, self.covered, self.out_dir = video, covered, out
        return patches

    def test_no_flag_exports_base_video_untouched(self):
        p = self.run_export({"subtitle_top_y": 600})
        p["ensure_covered_video"].assert_not_called()
        self.assertEqual(p["_mux_dubbed_video"].call_args.args[0], self.video)
        self.assertEqual(p["probe_duration"].call_args.args[0], self.video)

    def test_no_cover_meta_at_all(self):
        p = self.run_export(None)
        p["ensure_covered_video"].assert_not_called()

    def test_truthy_but_not_true_flag_does_not_cover(self):
        p = self.run_export({"cover_at_export": "true"})
        p["ensure_covered_video"].assert_not_called()

    def test_flag_covers_once_and_mux_uses_covered_video(self):
        meta = {"cover_at_export": True}
        p = self.run_export(meta)
        p["ensure_covered_video"].assert_called_once()
        self.assertEqual(p["ensure_covered_video"].call_args.args[:3], (self.video, self.out_dir, meta))
        self.assertEqual(p["_mux_dubbed_video"].call_args.args[0], self.covered)
        self.assertEqual(p["probe_duration"].call_args.args[0], self.covered)

    def test_no_clips_fails_before_expensive_cover(self):
        with self.assertRaises(ValueError):
            self.run_export({"cover_at_export": True}, plans=False)


if __name__ == "__main__":
    unittest.main()
