"""Chọn vùng cần xoá bằng ProPainter (logo + dải sub gốc) — hàm thuần, không ffmpeg/torch."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from .cover_band import band_from_percent
from .inpaint_regions import Box, box_from_percent

DEFAULT_PROPAINTER_DIR = "tools/ProPainter"
# Logo mặc định: góc trên bên phải (x%, y%, rộng%, cao%) — người dùng chỉnh theo video.
DEFAULT_LOGO_PCT = (78.0, 2.0, 20.0, 8.0)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_removal_boxes(
    frame_w: int,
    frame_h: int,
    *,
    logo_pct: Optional[Sequence[float]] = None,
    band_bottom_pct: Optional[float] = None,
    band_height_pct: Optional[float] = None,
) -> list[Box]:
    """Danh sách hộp cần xoá, theo thứ tự: logo (nếu có) rồi dải sub (nếu có).

    ``logo_pct`` = (x%, y%, rộng%, cao%) so với khung. Dải sub là dải ngang full khung, đặt theo
    (cách đáy %, cao %) giống dải che. Truyền ``None`` cho phần nào thì bỏ phần đó.
    """
    boxes: list[Box] = []
    if logo_pct is not None:
        if len(logo_pct) != 4:
            raise ValueError("logo_pct cần đúng 4 số (x, y, rộng, cao) theo %.")
        boxes.append(box_from_percent(frame_w, frame_h, *[float(v) for v in logo_pct]))
    if band_bottom_pct is not None and band_height_pct is not None:
        top, bottom = band_from_percent(frame_h, band_bottom_pct, band_height_pct)
        boxes.append(Box(0, top, frame_w, bottom - top + 1))
    return boxes


def resolve_propainter_dir(value: Optional[str]) -> Path:
    """Đường dẫn tuyệt đối tới thư mục ProPainter; đường tương đối tính từ gốc dự án."""
    path = Path(value or DEFAULT_PROPAINTER_DIR).expanduser()
    return path if path.is_absolute() else _PROJECT_ROOT / path


def resolve_propainter_workers(value, default: int = 2, maximum: int = 4) -> int:
    """Số tiến trình ProPainter chạy cùng lúc: mặc định 2, giới hạn 1..4 (mỗi tiến trình ~1.5–2GB VRAM)."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(maximum, number))
