"""[J2] Xem vùng che trên video GỐC để canh dải cho khít."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.utils.render_preview import keep_original_video, resolve_render_preview, subtitle_time


class PreviewOriginalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.temp_dir = self.root / "_temp"
        self.out = self.root / "job"
        self.temp_dir.mkdir()
        self.out.mkdir()
        self.raw = self.temp_dir / "raw_video.mp4"
        self.raw.write_bytes(b"ORIGINAL")
        (self.out / "file_sub_viet.srt").touch()
        (self.out / "video_ready.mp4").write_bytes(b"COVERED")

    def test_original_survives_removal_of_temp_file_and_is_previewed(self):
        keep_original_video(self.raw, self.out)
        self.raw.unlink()
        video, _ = resolve_render_preview(str(self.out))
        self.assertEqual(video.read_bytes(), b"ORIGINAL")

    def test_new_run_replaces_the_previous_original(self):
        keep_original_video(self.raw, self.out)
        other = self.temp_dir / "other.mkv"
        other.write_bytes(b"SECOND")
        keep_original_video(other, self.out)
        self.assertEqual([p.name for p in self.out.glob("video_goc.*")], ["video_goc.mkv"])
        self.assertEqual(resolve_render_preview(str(self.out))[0].read_bytes(), b"SECOND")

    def test_copies_when_hard_link_is_not_possible(self):
        with patch("src.utils.render_preview.os.link", side_effect=OSError):
            kept = keep_original_video(self.raw, self.out)
        self.assertEqual(kept.read_bytes(), b"ORIGINAL")

    def test_source_that_is_already_the_kept_file_is_not_deleted(self):
        kept = keep_original_video(self.raw, self.out)
        self.assertEqual(keep_original_video(kept, self.out).read_bytes(), b"ORIGINAL")

    def test_old_output_without_original_falls_back_to_covered_video(self):
        self.assertEqual(resolve_render_preview(str(self.out))[0].name, "video_ready.mp4")

    def test_subtitle_time_is_scaled_only_on_the_original(self):
        meta = {"video_speed": 1.25}
        self.assertAlmostEqual(subtitle_time("job/video_goc.mp4", 10.0, meta), 8.0)
        self.assertAlmostEqual(subtitle_time("job/video_ready.mp4", 10.0, meta), 10.0)
        self.assertAlmostEqual(subtitle_time("job/video_goc.mp4", 10.0, {}), 10.0)


if __name__ == "__main__":
    unittest.main()
