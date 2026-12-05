"""Toạ độ lớp phủ 'vùng che' trên khung xem trực tiếp (U5c-3).

Chỉ là xấp xỉ vị trí/kích thước: Qt không vẽ lại được blur của FFmpeg. Khung đúng như video xuất
lấy bằng nút 'Khung thật'. Vị trí tính bằng cùng ``cover_geometry`` với bước Xuất.
"""
from __future__ import annotations

from ..modules.video_processing.video_encoder import clamp_band
from ..utils.cover_band import cover_settings_from_meta
from .cover_at_export import cover_at_export_enabled, cover_geometry

Rect = tuple[int, int, int, int]  # x, y, w, h


def cover_preview_regions(meta, source_size) -> list[tuple[str, Rect]]:
    """``[(loại, (x, y, w, h))]`` theo pixel video nền; loại là "blur", "blackbar" hoặc "top_box".

    Rỗng khi video nền đã che sẵn (không có ``cover_at_export``) hoặc chưa biết cỡ video.
    """
    if not cover_at_export_enabled(meta) or not source_size:
        return []
    width, height = int(source_size[0]), int(source_size[1])
    if width <= 0 or height <= 0:
        return []
    mode, band, top_box = cover_geometry(cover_settings_from_meta(meta), width, height)
    regions: list[tuple[str, Rect]] = []
    if band is not None:
        top_y, bottom_y = clamp_band(height, band)
        regions.append((mode, (0, top_y, width, bottom_y - top_y + 1)))
    if top_box is not None:
        regions.append(("top_box", tuple(top_box)))
    return regions


def map_rect(rect: Rect, source_size, view: Rect) -> Rect:
    """Đổi một ô từ pixel video nền sang pixel của khung video ``view`` đang hiển thị."""
    x, y, w, h = rect
    scale_x, scale_y = view[2] / source_size[0], view[3] / source_size[1]
    left, top = round(x * scale_x), round(y * scale_y)
    # Làm tròn theo hai mép để các ô sát nhau không hở / chồng một pixel.
    return view[0] + left, view[1] + top, round((x + w) * scale_x) - left, round((y + h) * scale_y) - top
