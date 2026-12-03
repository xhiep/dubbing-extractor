"""Downloader regression tests for cookies, URL normalization, and Bilibili options."""
import tempfile
import unittest
from pathlib import Path

from src.modules.downloader import ytdlp_wrapper


class CookieFormatTests(unittest.TestCase):
    def test_progress_hook_formats_and_throttles_gui_log(self):
        messages = []
        hook = ytdlp_wrapper._make_progress_hook(messages.append, "Tai video")
        hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100, "speed": 1024 * 1024})
        hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100, "speed": 1024 * 1024})
        hook({"status": "finished", "downloaded_bytes": 100, "total_bytes": 100})

        self.assertEqual(len(messages), 2)
        self.assertIn("Tai video: 10.0%", messages[0])
        self.assertIn("Tai video: 100.0%", messages[1])
        self.assertNotIn("__PROGRESS__", "\n".join(messages))

    def test_only_netscape_exports_are_passed_to_ytdlp(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "cookies.txt"
            path.write_text('[{"name":"SESSDATA"}]', encoding="utf-8")
            self.assertFalse(ytdlp_wrapper._is_netscape_cookies_file(path))
            path.write_text("# Netscape HTTP Cookie File\n.bilibili.com\tTRUE", encoding="utf-8")
            self.assertTrue(ytdlp_wrapper._is_netscape_cookies_file(path))

    def test_normalizes_bilibili_locale_url_and_strips_tracking(self):
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url(
                "https://www.bilibili.com/vi/video/BV1Z9xS6zEN5/?trackid=x&p=2&t=15&vd_source=abc"
            ),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5/?p=2&t=15",
        )
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url("https://www.bilibili.com/vi/video/BV1Z9xS6zEN5/?trackid=x"),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5/",
        )

    def test_bilibili_url_keeps_part_and_drops_tracking(self):
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url("https://bilibili.com/video/BV1nisA6kEzp?p=2&vd_source=abc"),
            "https://www.bilibili.com/video/BV1nisA6kEzp?p=2",
        )
        self.assertEqual(ytdlp_wrapper.normalize_bilibili_url("https://b23.tv/abc?x=1"), "https://b23.tv/abc?x=1")


if __name__ == "__main__":
    unittest.main()
