"""Co giãn Giọng gốc / Nhạc nền theo tốc độ video chỉnh ở tab Biên tập (Z3).

Các stem (``audio_giong_noi.wav``, ``audio_nhac_nen.wav``) ở tốc độ gốc; khi hình chạy ``s`` lần thì âm thanh gốc
phải co giãn ``s`` lần (atempo giữ cao độ) để khớp hình. Clip giọng lồng tiếng KHÔNG đi qua đây.
Khác ``mixer.prepare_atempo_clip``: ghi file tạm rồi đổi tên (file dở không bao giờ được coi là cache),
và LỖI THÌ NÉM, không âm thầm trả bản chưa co giãn (sẽ lệch hình mà không ai biết).
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .video_speed import atempo_chain, clamp_video_speed, stem_cache_name


def _cache_key(path: Path, speed: float) -> str:
    stat = path.stat()
    raw = f"{path.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:stem_x{speed:.2f}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def prepare_stretched_stem(
    src: Path,
    cache_dir: Path,
    speed: Any,
    ffmpeg: Optional[str] = None,
    run: Callable[..., Any] = subprocess.run,
) -> Path:
    """Trả file WAV 48 kHz stereo đã co giãn ``speed`` lần (có cache); tốc độ ~1.0 trả nguyên ``src``.

    Raises:
        FileNotFoundError: ``src`` không tồn tại.
        RuntimeError: FFmpeg lỗi (không để lại file dở).
    """
    src = Path(src)
    if not src.exists():
        raise FileNotFoundError(str(src))
    speed = clamp_video_speed(speed)
    if abs(speed - 1.0) < 0.005:
        return src

    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    stem = stem_cache_name(src.name, speed)[: -len(".wav")]
    out = cache_dir / f"{stem}_{_cache_key(src, speed)}.wav"
    if out.exists() and out.stat().st_size > 44:
        return out

    if ffmpeg is None:
        from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd  # nạp muộn: kéo theo cả gói modules

        ffmpeg = ffmpeg_cmd()
    tmp = out.with_name(out.name + ".part.wav")
    cmd = [
        ffmpeg, "-y", "-i", str(src), "-vn",
        "-filter:a", atempo_chain(speed),
        "-ar", "48000", "-ac", "2",
        str(tmp),
    ]
    try:
        proc = run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size <= 44:
            tail = (getattr(proc, "stderr", "") or "")[-300:]
            raise RuntimeError(f"FFmpeg co giãn {src.name} {speed:.2f}x lỗi: {tail}")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


@dataclass
class StretchedSources:
    a1: Optional[Path]
    music: Optional[Path]
    warnings: list[str] = field(default_factory=list)


def stretched_sources(
    a1: Optional[Path],
    music: Optional[Path],
    cache_dir: Path,
    speed: Optional[float],
    stretch: Callable[[Path, Path, float], Path] = prepare_stretched_stem,
) -> StretchedSources:
    """Chọn nguồn Giọng gốc/Nhạc nền cho tốc độ ``speed`` (``None``/~1.0 = giữ nguyên đầu vào).

    Stem nào co giãn lỗi thì BỎ stem đó (``None``) kèm cảnh báo, thay vì dùng bản chưa co giãn.
    """
    if speed is None or abs(clamp_video_speed(speed) - 1.0) < 0.005:
        return StretchedSources(a1, music, [])
    speed = clamp_video_speed(speed)

    def run(source: Optional[Path]) -> tuple[Optional[Path], Optional[str]]:
        if source is None:
            return None, None
        try:
            return stretch(source, cache_dir, speed), None
        except (OSError, RuntimeError) as exc:
            return None, f"Không co giãn được {Path(source).name} theo tốc độ {speed:.2f}x, tắt nguồn này: {exc}"

    # hai lần ffmpeg độc lập (Giọng gốc, Nhạc nền): chạy song song
    with ThreadPoolExecutor(max_workers=2) as pool:
        (a1_out, a1_warn), (music_out, music_warn) = pool.map(run, (a1, music))
    return StretchedSources(a1_out, music_out, [w for w in (a1_warn, music_warn) if w])
