"""Cookie-format regression tests for the downloader."""
import tempfile
import unittest
from pathlib import Path

from src.modules.downloader import ytdlp_wrapper


class CookieFormatTests(unittest.TestCase):
    def test_only_netscape_exports_are_passed_to_ytdlp(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "cookies.txt"
            path.write_text('[{"name":"SESSDATA"}]', encoding="utf-8")
            self.assertFalse(ytdlp_wrapper._is_netscape_cookies_file(path))
            path.write_text("# Netscape HTTP Cookie File\n.bilibili.com\tTRUE", encoding="utf-8")
            self.assertTrue(ytdlp_wrapper._is_netscape_cookies_file(path))

    def test_normalizes_bilibili_locale_url(self):
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url("https://www.bilibili.com/vi/video/BV1Z9xS6zEN5/?trackid=x"),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5/?trackid=x",
        )


if __name__ == "__main__":
    unittest.main()
