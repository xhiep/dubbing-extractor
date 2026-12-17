"""Preview proxy generation (480p short-GOP) and scene-cut detection."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Callable, Optional

from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd

_PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


def _file_key(video_path: Path, tag: str) -> str:
    stat = video_path.stat()
    raw = f"{video_path.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{tag}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def get_cached_proxy_path(video_path: Path | None, cache_dir: Path) -> Path | None:
    """Return cached 480p proxy path in O(1) if it already exists."""
    if not video_path or not video_path.exists():
        return None
    key = _file_key(video_path, "proxy480_g15")
    proxy_path = cache_dir / f"proxy_480p_{key}.mp4"
    if proxy_path.exists() and proxy_path.stat().st_size > 1024:
        return proxy_path
    return None


def get_cached_scene_cuts(video_path: Path | None, cache_dir: Path, threshold: float = 0.35) -> list[int] | None:
    """Return cached scene cuts if already computed, else None."""
    if not video_path or not video_path.exists():
        return []
    key = _file_key(video_path, f"scenes_{threshold:.2f}")
    json_path = cache_dir / f"scenes_{key}.json"
    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [max(0, int(x)) for x in data]
        except Exception:
            pass
    return None


def ensure_preview_proxy(
    video_path: Path,
    cache_dir: Path,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Build or reuse a cached 480p short-GOP proxy (GOP=15) for smooth scrubbing."""
    if not video_path.exists():
        return video_path
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = _file_key(video_path, "proxy480_g15")
    proxy_path = cache_dir / f"proxy_480p_{key}.mp4"
    if proxy_path.exists() and proxy_path.stat().st_size > 1024:
        return proxy_path

    ff = ffmpeg_cmd()
    base_args = [
        "-i", str(video_path),
        "-vf", "scale=-2:480",
        "-g", "15",
        "-keyint_min", "15",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
    ]
    nvenc_args = ["-c:v", "h264_nvenc", "-preset", "p1", str(proxy_path)]
    # giải mã bằng GPU (không hwaccel_output_format: khung về RAM nên filter CPU vẫn chạy); lỗi thì thử lại như cũ
    attempts = [
        [ff, "-y", "-hwaccel", "cuda", *base_args, *nvenc_args],
        [ff, "-y", *base_args, *nvenc_args],
        [ff, "-y", *base_args, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", str(proxy_path)],
    ]
    if log_cb:
        log_cb("Đang tạo video proxy 480p GOP ngắn để tua mượt…")
    last_err = ""
    for cmd in attempts:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0 and proxy_path.exists() and proxy_path.stat().st_size > 0:
            return proxy_path
        last_err = (proc.stderr or "")[-400:]
        proxy_path.unlink(missing_ok=True)

    if log_cb:
        log_cb(f"Không tạo được proxy ({last_err}); dùng video gốc.")
    return video_path


def detect_scene_cuts(
    video_path: Path,
    cache_dir: Path,
    threshold: float = 0.35,
    source_for_decode: Path | None = None,
) -> list[int]:
    """Detect visual scene cuts in integer milliseconds, cached as JSON."""
    if not video_path.exists():
        return []
    cached = get_cached_scene_cuts(video_path, cache_dir, threshold)
    if cached is not None:
        return cached
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = _file_key(video_path, f"scenes_{threshold:.2f}")
    json_path = cache_dir / f"scenes_{key}.json"

    decode_target = source_for_decode if (source_for_decode and source_for_decode.exists()) else video_path
    cmd = [
        ffmpeg_cmd(),
        "-i", str(decode_target),
        "-vf", f"select='gt(scene,{threshold:.2f})',showinfo",
        "-vsync", "vfr",
        "-f", "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    cuts = sorted({
        max(0, int(round(float(match.group(1)) * 1000.0)))
        for match in _PTS_TIME_RE.finditer(proc.stderr or "")
    })
    json_path.write_text(json.dumps(cuts), encoding="utf-8")
    return cuts
