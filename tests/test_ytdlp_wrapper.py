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


class BilibiliGenericFallbackTests(unittest.TestCase):
    """Regression: URLs yt-dlp's Bilibili extractor rejects fall to Generic -> html download error."""

    def test_extracts_url_from_bilibili_share_text(self):
        text = "【19小时一口气看完版】 https://www.bilibili.com/video/BV1Z9xS6zEN5/?share_source=copy_web"
        self.assertEqual(
            ytdlp_wrapper.extract_bilibili_url(text),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5/?share_source=copy_web",
        )

    def test_adds_scheme_to_schemeless_url(self):
        url = ytdlp_wrapper.extract_bilibili_url("www.bilibili.com/video/BV1Z9xS6zEN5")
        self.assertEqual(url, "https://www.bilibili.com/video/BV1Z9xS6zEN5")
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url("www.bilibili.com/video/BV1Z9xS6zEN5?vd_source=x"),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5",
        )

    def test_share_path_s_video_is_rewritten(self):
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url("https://www.bilibili.com/s/video/BV1Z9xS6zEN5?p=2"),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5?p=2",
        )

    def test_non_bilibili_text_is_untouched(self):
        self.assertEqual(ytdlp_wrapper.extract_bilibili_url("https://youtu.be/abc"), "https://youtu.be/abc")

    def test_short_link_is_only_resolved_for_short_hosts(self):
        self.assertEqual(
            ytdlp_wrapper.resolve_bilibili_short_url("https://www.bilibili.com/video/BV1Z9xS6zEN5"),
            "https://www.bilibili.com/video/BV1Z9xS6zEN5",
        )

    def test_generic_extractor_is_rejected_for_bilibili(self):
        with self.assertRaises(RuntimeError) as ctx:
            ytdlp_wrapper._assert_not_generic_fallback(
                {"extractor_key": "Generic", "title": "x_哔哩哔哩_bilibili"}, "bilibili", "https://b23.tv/x"
            )
        self.assertIn("khong nhan ra URL", str(ctx.exception))
        # proper extractor and non-guarded platforms pass
        ytdlp_wrapper._assert_not_generic_fallback({"extractor_key": "BiliBili"}, "bilibili", "u")
        ytdlp_wrapper._assert_not_generic_fallback({"extractor_key": "Generic"}, "other", "u")

    def test_zh_hans_locale_url_from_related_videos(self):
        url = ("https://www.bilibili.com/zh-Hans/video/BV1cAsE6nEA5/?spm_id_from=333.788.recommend_more_video.-1"
               "&trackid=web_related_0.router-related-2479604-qrth5.1796915558307.890&vd_source=2af2e453326163b8262e7fa35d622b32")
        self.assertEqual(
            ytdlp_wrapper.normalize_bilibili_url(ytdlp_wrapper.extract_bilibili_url(url)),
            "https://www.bilibili.com/video/BV1cAsE6nEA5/",
        )
        for loc in ("zh-Hant", "en", "vi", "pt-BR", "ja"):
            self.assertEqual(
                ytdlp_wrapper.normalize_bilibili_url(f"https://www.bilibili.com/{loc}/video/BV1cAsE6nEA5/?p=2"),
                "https://www.bilibili.com/video/BV1cAsE6nEA5/?p=2", loc,
            )

    def test_real_yt_dlp_matches_normalized_urls(self):
        try:
            from yt_dlp.extractor import gen_extractor_classes
        except ImportError:
            self.skipTest("yt-dlp not installed")
        raw = [
            "www.bilibili.com/video/BV1Z9xS6zEN5",
            "https://www.bilibili.com/s/video/BV1Z9xS6zEN5",
            "https://www.bilibili.com/zh-Hans/video/BV1cAsE6nEA5/?spm_id_from=333.788&vd_source=2af2",
            "https://m.bilibili.com/video/BV1Z9xS6zEN5?share_source=copy_web",
            "【tieu de】 https://www.bilibili.com/video/BV1Z9xS6zEN5/?spm_id_from=333",
        ]
        for item in raw:
            url = ytdlp_wrapper.normalize_bilibili_url(ytdlp_wrapper.extract_bilibili_url(item))
            names = [ie.IE_NAME for ie in gen_extractor_classes() if ie.suitable(url) and ie.IE_NAME != "generic"]
            self.assertIn("BiliBili", names, f"{item!r} -> {url!r} van roi vao Generic")


if __name__ == "__main__":
    unittest.main()
