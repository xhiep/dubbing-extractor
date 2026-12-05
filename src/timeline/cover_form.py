"""Chuyển thông số che giữa ``render_meta.json`` và các ô nhập ở tab Biên tập (U5e-2). Không dùng Qt."""
from __future__ import annotations

from ..utils.cover_band import DEFAULT_TOP_BOX_HEIGHT_PCT, cover_settings_from_meta

# Ô đen mặc định khi người dùng tick lần đầu: sát mép trên, full ngang (như phần N).
DEFAULT_TOP_BOX_FORM = (0.0, 100.0, DEFAULT_TOP_BOX_HEIGHT_PCT)


def _pct(value, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return min(100.0, max(0.0, number))


def form_from_meta(meta) -> dict:
    """Giá trị ban đầu cho các ô nhập, đọc bằng cùng hàm với bước Xuất."""
    settings = cover_settings_from_meta(meta)
    box = settings["top_box_pct"]
    left, width, height = box if box is not None else DEFAULT_TOP_BOX_FORM
    return {
        "cover_mode": settings["cover_mode"],
        "band_bottom_pct": settings["band_bottom_pct"],
        "band_height_pct": settings["band_height_pct"],
        "top_box_enabled": box is not None,
        "top_box_left_pct": left,
        "top_box_width_pct": width,
        "top_box_height_pct": height,
        "top_box_text": settings["top_box_text"],
    }


def values_from_form(form: dict) -> dict:
    """Giá trị đưa cho ``cover_edit.update_cover_meta``: ô đen tắt thì ``top_box_pct`` là None."""
    enabled = bool(form.get("top_box_enabled"))
    box = None
    if enabled:
        box = (
            _pct(form.get("top_box_left_pct"), DEFAULT_TOP_BOX_FORM[0]),
            _pct(form.get("top_box_width_pct"), DEFAULT_TOP_BOX_FORM[1]),
            _pct(form.get("top_box_height_pct"), DEFAULT_TOP_BOX_FORM[2]),
        )
    text = form.get("top_box_text")
    return {
        "cover_mode": form.get("cover_mode"),
        "band_bottom_pct": _pct(form.get("band_bottom_pct"), 5.0),
        "band_height_pct": _pct(form.get("band_height_pct"), 14.0),
        "top_box_pct": box,
        "top_box_text": text if isinstance(text, str) else "",
    }
