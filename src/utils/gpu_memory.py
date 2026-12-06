"""Đọc VRAM trống của TOÀN MÁY và cảnh báo sớm khi không đủ cho bước sắp chạy (V9).

Chỉ ghi log/cảnh báo, không bao giờ ném lỗi hay chặn lượt xử lý.
"""
from __future__ import annotations

import gc
import subprocess
from typing import Any, Callable, Optional

# VRAM Whisper cần (MB). 'large' đo thật trên RTX 5060: 7665 MB (log 2026-12-06);
# các cỡ còn lại theo bảng của openai-whisper (xấp xỉ, chỉ để cảnh báo).
WHISPER_NEED_MB = {"tiny": 1000, "base": 1000, "small": 2000, "medium": 5000, "large": 7700}
# VoiceStudio: chưa đo, ngưỡng thận trọng chỉ để cảnh báo (không chặn).
VOICESTUDIO_WARN_FREE_MB = 3000


def read_vram_mb(run: Callable[..., Any] = subprocess.run) -> Optional[tuple[float, float]]:
    """(đã dùng, tổng) MB của GPU đầu tiên; None nếu không đọc được."""
    try:
        result = run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return None
        used, total = [float(p.strip()) for p in result.stdout.strip().splitlines()[0].split(",")[:2]]
        return (used, total) if total > 0 else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def whisper_need_mb(model_name: str) -> Optional[int]:
    """VRAM ước tính cho tên model (vd 'large-v3' -> large); không biết thì None."""
    name = str(model_name or "").lower()
    for key in ("large", "medium", "small", "base", "tiny"):
        if name.startswith(key):
            return WHISPER_NEED_MB[key]
    return None


def describe_vram(stage: str, used: float, total: float, need_mb: Optional[float] = None,
                  hint: str = "") -> tuple[str, bool]:
    """(dòng log, có phải cảnh báo). Cảnh báo khi VRAM trống < need_mb."""
    free = total - used
    line = f"[VRAM] {stage}: trong {free:.0f} MB / {total:.0f} MB (dang dung {used:.0f} MB, toan may)"
    if need_mb is not None and free < need_mb:
        line += f" | ! Can khoang {need_mb:.0f} MB. {hint}".rstrip()
        return line, True
    return line, False


def free_own_cuda_cache() -> None:
    """Trả lại VRAM mà torch của chính app đang giữ (cache); không có torch/CUDA thì bỏ qua."""
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def log_vram(stage: str, log_cb: Optional[Callable[[str], None]], need_mb: Optional[float] = None,
             hint: str = "", release_own: bool = False,
             run: Callable[..., Any] = subprocess.run) -> Optional[float]:
    """Ghi 1 dòng VRAM trống vào nhật ký; trả về MB trống (None nếu không đọc được)."""
    try:
        if release_own:
            free_own_cuda_cache()
        reading = read_vram_mb(run)
        if reading is None:
            return None
        used, total = reading
        line, _ = describe_vram(stage, used, total, need_mb, hint)
        if log_cb:
            log_cb(line)
        return total - used
    except Exception:
        return None
