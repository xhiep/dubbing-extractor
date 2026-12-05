"""Đổi vùng che của một video đã xử lý (U5e): chỉ sửa ``render_meta.json``, che thật lúc Xuất."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ..modules.video_processing.video_encoder import clamp_band
from ..utils.cover_band import DEFAULT_TOP_BOX_HEIGHT_PCT, cover_settings_from_meta
from .cover_at_export import cover_at_export_enabled, cover_geometry

_KEYS = ("cover_mode", "blur_power", "band_bottom_pct", "band_height_pct", "top_box_pct", "top_box_text")


def update_cover_meta(meta, values: dict, frame_size) -> dict:
    """Trả bản ``render_meta`` mới với thông số che trong ``values``.

    Vị trí sub Việt đi theo dải che (như khi che ở bước 4). Các trường khác giữ nguyên.

    Raises:
        ValueError: Video nền đã che sẵn, hoặc chưa biết cỡ video.
    """
    if not cover_at_export_enabled(meta):
        raise ValueError("Video này đã che sub sẵn trong video nền; muốn đổi vùng che phải xử lý lại.")
    if not frame_size or int(frame_size[0]) <= 0 or int(frame_size[1]) <= 0:
        raise ValueError("Chưa biết kích thước video nền.")
    updated = {**meta, **{key: values[key] for key in _KEYS if key in values}}
    # Chuẩn hoá qua cùng hàm đọc của bước Xuất, để file lưu đúng thứ sẽ được dùng.
    settings = cover_settings_from_meta(updated)
    for key in _KEYS:
        updated[key] = settings[key]
    if updated["top_box_pct"] is not None:
        updated["top_box_pct"] = list(updated["top_box_pct"])

    width, height = int(frame_size[0]), int(frame_size[1])
    _mode, band, _top_box = cover_geometry(settings, width, height)
    top_y, bottom_y = (None, None) if band is None else clamp_band(height, band)
    updated.update(subtitle_top_y=top_y, subtitle_bottom_y=bottom_y, cover_top_y=top_y, cover_bottom_y=bottom_y)
    return updated


def cover_form_state(meta) -> dict:
    """Giá trị ban đầu cho các ô nhập vùng che, đọc từ ``render_meta`` (thiếu/hỏng thì rơi về mặc định).

    Khi video không có ô đen, các ô đen vẫn có số mặc định của app (full ngang, cao 8%) để người dùng bật là dùng được.
    """
    settings = cover_settings_from_meta(meta)
    top_box = settings["top_box_pct"]
    left, width, height = top_box if top_box is not None else (0.0, 100.0, DEFAULT_TOP_BOX_HEIGHT_PCT)
    return {
        "mode": settings["cover_mode"],
        "band_bottom_pct": settings["band_bottom_pct"],
        "band_height_pct": settings["band_height_pct"],
        "top_box_enabled": top_box is not None,
        "top_box_left_pct": left,
        "top_box_width_pct": width,
        "top_box_height_pct": height,
        "top_box_text": settings["top_box_text"],
    }


def cover_values_from_form(
    *, mode: str, band_bottom_pct: float, band_height_pct: float, top_box_enabled: bool,
    top_box_left_pct: float, top_box_width_pct: float, top_box_height_pct: float, top_box_text: str,
) -> dict:
    """Đổi giá trị các ô nhập thành ``values`` cho :func:`update_cover_meta` (không có ``blur_power``: ô này không chỉnh ở đây)."""
    return {
        "cover_mode": mode,
        "band_bottom_pct": float(band_bottom_pct),
        "band_height_pct": float(band_height_pct),
        "top_box_pct": (float(top_box_left_pct), float(top_box_width_pct), float(top_box_height_pct)) if top_box_enabled else None,
        "top_box_text": top_box_text or "",
    }


def apply_cover_edit(out_dir: Path, meta, values: dict, frame_size) -> dict:
    """Cập nhật thông số che rồi ghi ``render_meta.json``; trả meta mới.

    Lỗi (``ValueError`` khi video đã che sẵn, ``OSError`` khi không ghi được) thì file cũ còn nguyên.
    """
    updated = update_cover_meta(meta, values, frame_size)
    save_render_meta(out_dir, updated)
    return updated


def save_render_meta(out_dir: Path, meta: dict) -> Path:
    """Ghi ``render_meta.json`` qua file tạm rồi đổi tên: hỏng giữa chừng không mất bản cũ."""
    target = Path(out_dir) / "render_meta.json"
    part = target.with_suffix(".json.part")
    part.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(part, target)
    return target
