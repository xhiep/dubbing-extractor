"""F1: a stale output/_temp/raw_video.mp4 must never become the video of a new source."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.modules.downloader import ytdlp_wrapper
from src.modules.downloader.ytdlp_wrapper import clean_stale_downloads


class _FakeYoutubeDL:
    """Mimics yt-dlp: a download whose target file already exists is skipped."""

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        return {"title": "video moi", "duration": 10, "view_count": 1}

    def download(self, urls):
        target = self.opts["outtmpl"]
        if "raw_video" in target:
            path = Path(target)
            if not path.exists():
                path.write_text("VIDEO MOI", encoding="utf-8")
        else:
            Path(target.replace("%(ext)s", "mp3")).write_text("AUDIO MOI", encoding="utf-8")


class CleanStaleDownloadsTest(unittest.TestCase):
    def test_removes_old_video_and_audio_leftovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "raw_video.mp4").write_text("VIDEO CU", encoding="utf-8")
            (work / "raw_video.mp4.part").write_text("do dang", encoding="utf-8")
            (work / "audio_raw.m4a").write_text("AUDIO CU", encoding="utf-8")
            (work / "khac.txt").write_text("giu lai", encoding="utf-8")
            logs = []
            removed = clean_stale_downloads(work, logs.append)
            self.assertEqual(sorted(removed), ["audio_raw.m4a", "raw_video.mp4", "raw_video.mp4.part"])
            self.assertEqual(sorted(p.name for p in work.iterdir()), ["khac.txt"])
            self.assertTrue(logs)

    def test_nothing_to_clean_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = []
            self.assertEqual(clean_stale_downloads(Path(tmp), logs.append), [])
            self.assertEqual(logs, [])

    def test_unremovable_file_raises_instead_of_reusing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "raw_video.mp4").write_text("VIDEO CU", encoding="utf-8")
            with mock.patch.object(Path, "unlink", side_effect=PermissionError("dang bi khoa")):
                with self.assertRaises(RuntimeError):
                    clean_stale_downloads(work)


class DownloadUsesFreshVideoTest(unittest.TestCase):
    def test_second_download_returns_new_video_not_the_stale_one(self):
        fake_module = mock.MagicMock()
        fake_module.YoutubeDL = _FakeYoutubeDL
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, {"yt_dlp": fake_module}):
            work = Path(tmp)
            (work / "raw_video.mp4").write_text("VIDEO CU", encoding="utf-8")
            video, audio, title = ytdlp_wrapper.download("https://www.youtube.com/watch?v=abc", work)
            self.assertEqual(video.read_text(encoding="utf-8"), "VIDEO MOI")
            self.assertEqual(audio.read_text(encoding="utf-8"), "AUDIO MOI")


if __name__ == "__main__":
    unittest.main()
