"""yt-dlp wrapper for downloading videos from various platforms."""
import logging
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from typing import Optional, Callable, Tuple

logger = logging.getLogger(__name__)

from .platform_detector import detect_platform
from ..video_processing.ffmpeg_wrapper import LOCAL_FFMPEG

HERE = Path(__file__).parent.parent.parent.parent


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences from yt-dlp/ffmpeg errors."""
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)


def clean_stale_downloads(work_dir: Path, log_cb: Optional[Callable[[str], None]] = None) -> list[str]:
    """Delete leftovers of a previous run before downloading.

    yt-dlp skips a download whose target file already exists, so a stale
    raw_video.mp4 would silently become the video of the new source.
    """
    removed: list[str] = []
    for pattern in ("raw_video*", "audio_raw*"):
        for stale in Path(work_dir).glob(pattern):
            if not stale.is_file():
                continue
            try:
                stale.unlink()
            except OSError as exc:
                raise RuntimeError(
                    f"Khong xoa duoc file tam cu {stale} ({exc}). "
                    "Dong chuong trinh dang mo file nay roi xu ly lai."
                ) from exc
            removed.append(stale.name)
    if removed and log_cb:
        log_cb(f"->  Da don file tam cu truoc khi tai: {', '.join(removed)}")
    return removed


def _make_progress_hook(log_cb: Optional[Callable[[str], None]], label: str):
    """Return a human-readable yt-dlp hook without flooding the GUI log."""
    last_percent = -1.0

    def _hook(data: dict) -> None:
        nonlocal last_percent
        if not log_cb:
            return
        if data.get("status") == "finished":
            percent = 100.0
        elif data.get("status") == "downloading":
            done = data.get("downloaded_bytes", 0)
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            percent = min(done / total * 100, 100) if total else 0.0
        else:
            return

        if percent < 100 and percent - last_percent < 1:
            return
        last_percent = percent
        done_mb = data.get("downloaded_bytes", 0) / 1024 / 1024
        total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
        total_mb = total / 1024 / 1024
        speed_mb = (data.get("speed") or 0) / 1024 / 1024
        log_cb(f"-> {label}: {percent:.1f}% [{done_mb:.1f}/{total_mb:.1f} MB] {speed_mb:.1f} MB/s")

    return _hook


def resolve_short_douyin_url(url: str, log_cb=None) -> str:
    """Resolve Douyin short links; keep non-Douyin URLs unchanged."""
    if "douyin.com" not in url and "iesdouyin.com" not in url:
        return url

    def _log(m): log_cb and log_cb(m)

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
            method="HEAD",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            final_url = resp.geturl()
            if final_url != url:
                _log("->  Da resolve short URL Douyin")
            return final_url
    except (urllib.error.URLError, OSError) as e:
        logger.debug(f"Could not resolve Douyin short URL: {e}")
        return url


_URL_IN_TEXT_RE = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)*(?:bilibili\.com|b23\.tv|bili2233\.cn)/[^\s\u3000\u3010\u3011]*",
    re.IGNORECASE,
)
_BILIBILI_SHORT_HOSTS = ("b23.tv", "bili2233.cn")


def extract_bilibili_url(text: str) -> str:
    """Pull the first Bilibili URL out of pasted text.

    Bilibili's share button copies "【title】 https://...", and users often paste
    links without the scheme. Anything yt-dlp cannot match falls back to its
    Generic extractor, which downloads the HTML page and fails with
    "extracted extension ('html') is unusual".
    """
    text = (text or "").strip()
    if not text or "bilibili.com" not in text.lower() and not any(h in text.lower() for h in _BILIBILI_SHORT_HOSTS):
        return text
    match = _URL_IN_TEXT_RE.search(text)
    if not match:
        return text
    found = match.group(0).rstrip(".,;)]}>\"'")
    if not re.match(r"https?://", found, re.IGNORECASE):
        found = "https://" + found
    return found


def resolve_bilibili_short_url(url: str, log_cb=None) -> str:
    """Follow b23.tv / bili2233.cn short links to the real video URL."""
    host = (urlsplit(url).hostname or "").lower()
    if host not in _BILIBILI_SHORT_HOSTS:
        return url
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as resp:
            final_url = resp.geturl()
        if final_url != url and log_cb:
            log_cb("->  Da resolve short URL Bilibili")
        return final_url
    except (urllib.error.URLError, OSError) as exc:
        logger.warning(f"Could not resolve Bilibili short URL: {exc}")
        return url


def normalize_bilibili_url(url: str) -> str:
    """Remove locale prefixes and tracking query params from Bilibili video URLs.

    yt-dlp sends the input URL as Referer, so only the meaningful params
    (p = part number, t = start time) are kept on /video/ pages.
    """
    url = url.strip()
    if "://" not in url and re.match(r"(?:[\w-]+\.)*bilibili\.com/", url, re.IGNORECASE):
        url = "https://" + url
    # Locale prefixes: /en/, /vi/, /zh-Hans/, /zh-Hant/, /pt-BR/ ... plus the /s/ share path.
    url = re.sub(
        r"(bilibili\.com)/(?:s|[a-z]{2,3}(?:-[a-z0-9]{2,8})?)/video/",
        r"\1/video/", url, flags=re.IGNORECASE,
    )
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in ("bilibili.com", "www.bilibili.com", "m.bilibili.com"):
        return url
    if not parts.path.startswith("/video/"):
        return url
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k in ("p", "t")])
    return urlunsplit(("https", "www.bilibili.com", parts.path, query, ""))


def normalize_douyin_url(url: str) -> str:
    """Normalize common Douyin variants; keep other platforms unchanged."""
    if "douyin.com" not in url and "iesdouyin.com" not in url:
        return url

    modal_match = re.search(r"[?&]modal_id=(\d+)", url)
    if modal_match:
        return f"https://www.douyin.com/video/{modal_match.group(1)}"
    return url

def _build_ydl_headers(platform: str) -> dict:
    if platform == "douyin":
        return {
            "User-Agent": (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"
            ),
            "Referer": "https://www.douyin.com/",
        }
    elif platform == "bilibili":
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
            "Referer":    "https://www.bilibili.com/",
        }
    else:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
        }

def _validate_cookies_file(cookies_file: Path, log_cb=None) -> bool:
    """
    Kiểm tra cookies.txt có chứa domain douyin.com không.
    Trả về False nếu file trống / sai domain.
    """
    def _log(m): log_cb and log_cb(m)
    try:
        content = cookies_file.read_text(encoding="utf-8", errors="ignore")
        lines   = [l for l in content.splitlines() if not l.startswith("#") and l.strip()]
        if not lines:
            _log("⚠  cookies.txt trong — khong co cookie nao!")
            return False
        has_douyin = any("douyin.com" in l or "ttwid" in l or "msToken" in l
                         for l in lines)
        if not has_douyin:
            _log("⚠  cookies.txt khong chua cookie cua douyin.com!")
            _log("   Hay export lai tu tab douyin.com tren Chrome.")
            return False
        _log(f"   cookies.txt hop le ({len(lines)} cookies)")
        return True
    except Exception as e:
        _log(f"⚠  Doc cookies.txt that bai: {e}")
        return False


def _cookies_have_domain(cookies_file: Path, domain_markers: tuple[str, ...]) -> bool:
    """Check whether cookies.txt contains entries for a target domain."""
    try:
        content = cookies_file.read_text(encoding="utf-8", errors="ignore")
    except (OSError, IOError) as e:
        logger.debug(f"Could not read cookies file: {e}")
        return False
    lines = [l for l in content.splitlines() if not l.startswith("#") and l.strip()]
    return any(any(marker in line for marker in domain_markers) for line in lines)


def _is_netscape_cookies_file(cookies_file: Path) -> bool:
    """Return whether yt-dlp can consume this cookie export."""
    try:
        first_line = cookies_file.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except (OSError, IndexError):
        return False
    return "Netscape HTTP Cookie File" in first_line or "HTTP Cookie File" in first_line


def _bilibili_cookiefile(log_cb=None) -> dict:
    """Return Bilibili cookiefile option when cookies.txt contains Bilibili session."""
    def _log(m): log_cb and log_cb(m)

    cookies_file = HERE / "cookies.txt"
    if not cookies_file.exists():
        return {}
    if not _is_netscape_cookies_file(cookies_file):
        _log("⚠  Bo qua cookies.txt: yt-dlp chi nhan Netscape cookie export.")
        return {}
    if _cookies_have_domain(cookies_file, ("SESSDATA", "bili_jct", "DedeUserID")):
        _log("->  Tim thay cookie session Bilibili trong cookies.txt")
        return {"cookiefile": str(cookies_file)}
    if _cookies_have_domain(cookies_file, ("bilibili.com", ".bilibili.com", "buvid3", "b_nut")):
        _log("⚠  cookies.txt co cookie tracking Bilibili nhung thieu cookie session.")
        return {}
    _log("⚠  cookies.txt hien tai khong chua cookie Bilibili.")
    return {}


def _raise_bilibili_cookie_error() -> None:
    raise RuntimeError(
        "Bilibili dang chan request (HTTP 412). Can cookies.txt cua Bilibili.\n\n"
        "CACH SUA:\n"
        "  1. Mo bilibili.com tren Chrome va dang nhap neu can\n"
        "  2. Export cookie tab Bilibili ra file Netscape cookies.txt\n"
        "  3. Ghi de file cookies.txt trong thu muc project\n"
        "  4. Chay lai app\n\n"
        "Luu y: cookies.txt hien tai chi co cookie tracking Bilibili, thieu SESSDATA/bili_jct."
    )


def _resolve_douyin_cookies(log_cb=None) -> dict:
    """
    Chrome 127+ dùng App-Bound Encryption → cookiesfrombrowser sẽ fail DPAPI.
    Giải pháp duy nhất ổn định: dùng cookies.txt export từ browser extension.
    """
    def _log(m): log_cb and log_cb(m)

    cookies_file = HERE / "cookies.txt"
    if cookies_file.exists():
        _log("✓  Tim thay cookies.txt — su dung de tai Douyin")
        _validate_cookies_file(cookies_file, log_cb)   # cảnh báo nếu sai
        return {"cookiefile": str(cookies_file)}

    # Không có cookies.txt → báo rõ hướng dẫn, không thử DPAPI (sẽ fail)
    _log("⚠  Chua co cookies.txt — Douyin can cookies de tai video.")
    _log("   HUONG DAN lay cookies (1 lan duy nhat):")
    _log("   1. Cai extension tren Chrome:")
    _log("      https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc")
    _log("   2. Mo douyin.com tren Chrome (dang nhap hoac khong deu duoc)")
    _log("   3. Click extension → Export → luu file la 'cookies.txt'")
    _log("   4. Dan file cookies.txt vao cung thu muc voi main.py")
    _log("   5. Chay lai app nay")
    raise RuntimeError(
        "Douyin yeu cau cookies.txt.\n"
        "Xem huong dan trong LOG de biet cach tao file nay."
    )

def _auto_update_ytdlp(log_cb=None):
    """
    Tự động update yt-dlp lên version mới nhất.
    Douyin extractor thay đổi thường xuyên — version cũ dễ bị block.
    """
    def _log(m): log_cb and log_cb(m)
    try:
        _log("->  Cap nhat yt-dlp len version moi nhat...")
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp", "-q"],
            capture_output=True, text=True, timeout=90,
        )
        if result.returncode == 0:
            # Lấy version sau update
            import yt_dlp
            ver = getattr(yt_dlp, "__version__", "?")
            _log(f"✓  yt-dlp {ver} san sang")
        else:
            _log(f"⚠  Khong the cap nhat yt-dlp (se thu voi version hien tai)")
    except Exception as e:
        _log(f"⚠  Loi khi cap nhat yt-dlp: {e}")


_FRESH_COOKIES_MSGS = (
    "fresh cookies",
    "Fresh cookies",
    "cookies (not necessarily logged in) are needed",
)

def _is_fresh_cookies_error(err_str: str) -> bool:
    return any(m in err_str for m in _FRESH_COOKIES_MSGS)


def _is_bilibili_412_error(err_str: str) -> bool:
    return "BiliBili" in err_str and "HTTP Error 412" in err_str

def _assert_not_generic_fallback(meta: dict, platform: str, url: str) -> None:
    """Fail fast when a known platform URL was handled by yt-dlp's Generic extractor.

    Generic only scrapes the HTML page (no duration, no views), so the later
    download would fetch an .html file and abort with an "unusual extension" error.
    """
    if platform not in ("bilibili", "douyin"):
        return
    key = str(meta.get("extractor_key") or meta.get("extractor") or "").lower()
    if key != "generic":
        return
    raise RuntimeError(
        f"yt-dlp khong nhan ra URL {platform.capitalize()} nay nen roi vao trinh doc HTML chung.\n"
        f"URL: {url}\n\n"
        "CACH SUA: dung link dang https://www.bilibili.com/video/BVxxxxxxxxxx "
        "(khong dung link thieu https://, link /s/video/, hoac link trang danh sach/bai viet)."
    )


def _build_extra_ydl_opts(platform: str, log_cb=None) -> dict:
    if platform == "douyin":
        opts = {
            "extractor_args": {"douyin": {"download_video_params": ["pq=0&dr=0"]}},
            "nocheckcertificate": True,
        }
        opts.update(_resolve_douyin_cookies(log_cb))
        return opts
    if platform == "bilibili":
        opts = _bilibili_cookiefile(log_cb)
        # Mirror Bilibili (akamai/upos) tra 403 neu xin ca file mot lan khong co Range.
        # Tai theo tung khuc 10MiB (gui Range) thi 206 binh thuong.
        opts["http_chunk_size"] = 10 * 1024 * 1024
        opts["concurrent_fragment_downloads"] = 1
        return opts
    return {}

# ─── FFMPEG HELPERS ───────────────────────────────────────────────────────────

def download(url: str, work_dir: Path, log_cb: Optional[Callable[[str], None]] = None) -> Tuple[Path, Path, str]:
    """Download video and audio from URL using yt-dlp.

    Supports multiple platforms (YouTube, Bilibili, Douyin) with platform-specific
    optimizations. Automatically handles cookies, headers, and format selection.

    Args:
        url: Video URL (YouTube, Bilibili, Douyin, etc.)
        work_dir: Working directory for downloaded files
        log_cb: Optional callback function for logging progress

    Returns:
        Tuple containing:
            - video_path: Path to downloaded video file (MP4)
            - audio_path: Path to extracted audio file (MP3)
            - title: Video title

    Raises:
        RuntimeError: If download fails or requires cookies
        FileNotFoundError: If downloaded files are missing
    """
    import yt_dlp

    def _log(m): log_cb and log_cb(m)

    orig_url   = url
    url        = extract_bilibili_url(url)
    url        = resolve_bilibili_short_url(url, log_cb)
    # Bước 1: resolve short link (v.douyin.com → URL thực, có thể là lesdouyin.com)
    url        = resolve_short_douyin_url(url, log_cb)
    # Bước 2: normalize URL (lesdouyin.com / modal_id → douyin.com/video/<id>)
    url        = normalize_douyin_url(url)
    url        = normalize_bilibili_url(url)
    if url != orig_url:
        _log(f"-> Chuyen ve URL video chuan")
        _log(f"   {url}")
    platform   = detect_platform(url)
    headers    = _build_ydl_headers(platform)
    extra_opts = _build_extra_ydl_opts(platform, log_cb)
    ff_loc     = str(LOCAL_FFMPEG.parent) if LOCAL_FFMPEG.exists() else None

    platform_label = {"douyin": "Douyin", "bilibili": "Bilibili",
                      "youtube": "YouTube"}.get(platform, "")
    if platform_label:
        _log(f"-> Phat hien {platform_label}...")

    # Douyin extractor thay đổi liên tục → auto-update yt-dlp trước
    if platform == "douyin":
        _auto_update_ytdlp(log_cb)
        import importlib
        import yt_dlp as _ydl_reload
        importlib.reload(_ydl_reload)
        import yt_dlp

    _log("->  Dang lay thong tin video...")
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True,
                                "http_headers": headers, **extra_opts}) as ydl:
            meta  = ydl.extract_info(url, download=False)
            _assert_not_generic_fallback(meta, platform, url)
            title = meta.get("title") or "video"
            dur   = meta.get("duration") or 0
            _log(f"   {title[:60]}")
            _log(f"   {int(dur//60)}:{int(dur%60):02d}  |  {meta.get('view_count') or 0:,} luot xem")
    except RuntimeError:
        raise
    except Exception as exc:
        clean = strip_ansi(str(exc))
        if platform == "bilibili" and _is_bilibili_412_error(clean):
            _raise_bilibili_cookie_error()
        if _is_fresh_cookies_error(clean):
            raise RuntimeError(
                "Douyin bao loi: cookies.txt bi het han hoac khong hop le!\n\n"
                "CACH SUA:\n"
                "  1. Mo Chrome → vao douyin.com → doi trang tai xong hoan toan\n"
                "  2. Click extension 'Get cookies.txt LOCALLY' → Export\n"
                "     Luu de ghi de len file cookies.txt cu (cung thu muc main.py)\n"
                "  3. Chay lai app\n\n"
                "Neu van loi: xoa cookies.txt → export lai tu dau."
            ) from None
        raise RuntimeError(clean) from None

    clean_stale_downloads(work_dir, log_cb)

    video_path = work_dir / "raw_video.mp4"
    _log("->  Tai VIDEO chat luong cao nhat...")

    video_hook = _make_progress_hook(log_cb, "Tai video")
    audio_hook = _make_progress_hook(log_cb, "Tai audio")

    try:
        with yt_dlp.YoutubeDL({
            "format": (
                "bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
                if platform == "bilibili" else
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
            ),
            "outtmpl": str(video_path),
            "merge_output_format": "mp4",
            "progress_hooks": [video_hook],
            "quiet": True, "no_warnings": True,
            "http_headers": headers,
            "retries": 5,
            "ffmpeg_location": ff_loc,
            **extra_opts,
        }) as ydl:
            ydl.download([url])
    except Exception as exc:
        clean = strip_ansi(str(exc))
        if platform == "bilibili" and _is_bilibili_412_error(clean):
            _raise_bilibili_cookie_error()
        if _is_fresh_cookies_error(clean):
            raise RuntimeError(
                "Douyin bao loi: cookies.txt bi het han hoac khong hop le!\n\n"
                "CACH SUA:\n"
                "  1. Mo Chrome → vao douyin.com → doi trang tai xong hoan toan\n"
                "  2. Click extension 'Get cookies.txt LOCALLY' → Export\n"
                "     Luu de ghi de len file cookies.txt cu (cung thu muc main.py)\n"
                "  3. Chay lai app\n\n"
                "Neu van loi: xoa cookies.txt → export lai tu dau."
            ) from None
        raise RuntimeError(clean) from None

    if not video_path.exists():
        candidates = sorted(work_dir.glob("raw_video*"))
        if candidates:
            video_path = candidates[0]
        else:
            raise FileNotFoundError("Khong tim thay file video sau khi tai!")
    _log(f"✓  Video: {video_path.stat().st_size/1024/1024:.1f} MB")

    _log("->  Xuat AUDIO goc (mp3)...")
    with yt_dlp.YoutubeDL({
        "format": "bestaudio/best",
        "outtmpl": str(work_dir / "audio_raw.%(ext)s"),
        "postprocessors": [{"key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3", "preferredquality": "192"}],
        "progress_hooks": [audio_hook],
        "quiet": True, "no_warnings": True,
        "http_headers": headers,
        "retries": 5,
        "ffmpeg_location": ff_loc,
        **extra_opts,
    }) as ydl:
        ydl.download([url])

    audio_path = work_dir / "audio_goc.mp3"
    for f in work_dir.glob("audio_raw*"):
        f.replace(audio_path)
        break

    _log(f"✓  Audio: {audio_path.stat().st_size/1024/1024:.1f} MB")
    return video_path, audio_path, title

# ─── CORE: CHE PHỤ ĐỀ GỐC ────────────────────────────────────────────────────

