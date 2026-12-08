"""Ảnh kiểm tra sau khi xuất (luật trước khi đăng).

Ghép vài khung hình đang có sub thành một ảnh lưới ``kiem_tra_khung.jpg`` để soi nhanh:
dải làm mờ có che hết sub gốc không, sub Việt có nằm giữa dải mờ không, logo đã được che chưa.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Callable, Optional, Sequence

from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd

logger = logging.getLogger(__name__)

CHECK_SHEET_NAME = "kiem_tra_khung.jpg"
_TILE_WIDTH = 640
_COLUMNS = 2


def pick_check_times(segments: Sequence[dict], count: int = 6) -> list[float]:
    """Mốc giữa của ``count`` câu sub rải đều cả video (giây)."""
    timed = []
    for seg in segments:
        try:
            start, end = float(seg["start"]), float(seg["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if end > start:
            timed.append((start + end) / 2)
    if not timed or count <= 0:
        return []
    if len(timed) <= count:
        return timed
    step = (len(timed) - 1) / (count - 1) if count > 1 else 0
    return [timed[round(i * step)] for i in range(count)]


def write_check_sheet(
    video: Path,
    times: Sequence[float],
    out_path: Path,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Optional[Path]:
    """Ghép các khung tại ``times`` thành lưới 2 cột; trả ``None`` nếu không làm được (không chặn xuất)."""
    times = [t for t in times if t >= 0]
    if len(times) > 1:
        times = times[:len(times) - len(times) % _COLUMNS]  # lưới đủ ô, không cần ô trống
    if not times:
        return None
    rows = (len(times) + _COLUMNS - 1) // _COLUMNS
    cmd = [ffmpeg_cmd(), "-v", "error", "-y"]
    for t in times:
        cmd += ["-ss", f"{t:.2f}", "-i", str(video)]
    chains = [f"[{i}:v]trim=end_frame=1,scale={_TILE_WIDTH}:-2,setsar=1[t{i}]" for i in range(len(times))]
    tiles = "".join(f"[t{i}]" for i in range(len(times)))
    if len(times) == 1:
        chains.append("[t0]null[out]")
    else:
        def offset(axis: str, n: int) -> str:
            return "0" if n == 0 else "+".join([f"{axis}0"] * n)
        layout = "|".join(f"{offset('w', c)}_{offset('h', r)}" for r in range(rows) for c in range(_COLUMNS))
        chains.append(f"{tiles}xstack=inputs={len(times)}:layout={layout}[out]")
    cmd += ["-filter_complex", ";".join(chains), "-map", "[out]", "-frames:v", "1", "-q:v", "3", str(out_path)]
    out_path.unlink(missing_ok=True)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    except (subprocess.SubprocessError, OSError) as exc:
        logger.warning("Check sheet failed: %s", exc)
        return None
    if proc.returncode != 0 or not out_path.exists():
        logger.warning("Check sheet failed: %s", (proc.stderr or "")[-300:])
        return None
    if log_cb:
        log_cb(f"Ảnh kiểm tra trước khi đăng: {out_path.name} (soi dải mờ che sub gốc, sub Việt giữa dải, logo đã che)")
    return out_path
