"""Che sub gốc + ô đen lúc Xuất (U5b), từ video nền CHƯA che.

Thông số che lấy từ ``render_meta.json`` (U5a). Chỉ che khi meta có ``cover_at_export: true``;
thiếu cờ nghĩa là video nền đã được che ở bước 4 (thư mục cũ) và không được che lần hai.
Bản đã che lưu cạnh file xuất, kèm file khoá để dùng lại khi thông số và video nền không đổi.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable, Optional

from ..utils.cover_band import band_from_percent, cover_settings_from_meta, top_box_from_percent

COVERED_NAME = "video_nen_da_che.mp4"
CACHE_NAME = "video_nen_da_che.json"
_PART_NAME = "video_nen_da_che.part.mp4"
_CACHE_VERSION = 2


def cover_at_export_enabled(meta) -> bool:
    """Chỉ ``True`` thật sự mới bật (chuỗi "true", số 1... không tính)."""
    return isinstance(meta, dict) and meta.get("cover_at_export") is True


def cover_geometry(settings: dict, width: int, height: int):
    """``(mode, band, top_box)`` tính bằng pixel cho video nền cỡ ``width`` x ``height``."""
    mode = settings["cover_mode"]
    band = None if mode == "none" else band_from_percent(height, settings["band_bottom_pct"], settings["band_height_pct"])
    top_box = None if settings["top_box_pct"] is None else top_box_from_percent(width, height, *settings["top_box_pct"])
    return mode, band, top_box


def logo_geometry(settings: dict, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Hộp logo pixel (cho ``delogo``) từ hộp tỉ lệ trong ``render_meta.json``."""
    from ..modules.video_processing.logo_detector import logo_boxes_to_pixels
    return logo_boxes_to_pixels(settings.get("logo_boxes") or [], width, height)


def _cache_key(video: Path, dims: tuple[int, int], settings: dict, band, top_box, logos=()) -> dict:
    stat = video.stat()
    moving = settings["moving_logo"] and settings["logo_ai"]
    return {
        "version": _CACHE_VERSION,
        "src": str(video.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "width": dims[0],
        "height": dims[1],
        "mode": settings["cover_mode"],
        "blur_power": settings["blur_power"],
        "band": list(band) if band is not None else None,
        "top_box": list(top_box) if top_box is not None else None,
        "top_box_text": settings["top_box_text"],
        "logo_boxes": [list(box) for box in logos],
        **({"logo_ai": True} if settings["logo_ai"] and (logos or moving) else {}),
        **({"moving_logo": True} if moving else {}),
    }


def _read_cache(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ensure_covered_video(
    video_path: Path,
    out_dir: Path,
    render_meta: dict,
    log_cb: Optional[Callable[[str], None]] = None,
    *,
    render=None,
    dims=None,
) -> Path:
    """Trả đường dẫn video đã che sub gốc / ô đen; trả ``video_path`` nếu không có gì để che.

    ``render`` và ``dims`` chỉ để test thay thế (mặc định ``render_clean_video`` và ``get_dims``).
    Render lỗi thì ném ``RuntimeError``: không bao giờ âm thầm xuất video chưa che.
    """
    video_path, out_dir = Path(video_path), Path(out_dir)
    settings = cover_settings_from_meta(render_meta)
    if render is None:
        from ..modules.video_processing.video_encoder import render_clean_video as render
    if dims is None:
        from ..modules.video_processing.ffmpeg_wrapper import get_dims as dims

    width, height = dims(video_path)
    mode, band, top_box = cover_geometry(settings, width, height)
    logos = logo_geometry(settings, width, height)
    if band is None and top_box is None and not logos and not (settings["moving_logo"] and settings["logo_ai"]):
        return video_path

    covered, cache_file, part = out_dir / COVERED_NAME, out_dir / CACHE_NAME, out_dir / _PART_NAME
    key = _cache_key(video_path, (width, height), settings, band, top_box, logos)
    if covered.exists() and covered.stat().st_size > 0 and _read_cache(cache_file) == key:
        if log_cb:
            log_cb("Dùng lại video nền đã che (thông số không đổi).")
        return covered

    # Bỏ khoá cũ trước: nếu render dở dang thì lần sau không được tin bản đã che cũ.
    cache_file.unlink(missing_ok=True)
    part.unlink(missing_ok=True)
    if log_cb:
        log_cb("Che sub gốc lúc xuất (video nền chưa che)…")
    try:
        rendered = render(
            video_path, part, mode, band, log_cb,
            blur_power=settings["blur_power"], video_speed=1.0,
            top_box=top_box, top_box_text=settings["top_box_text"],
            logo_boxes=logos, logo_ai=settings["logo_ai"], moving_logo=settings["moving_logo"],
        )
        if not part.exists() or part.stat().st_size == 0:
            raise RuntimeError("Che sub gốc lúc xuất không tạo ra video.")
        os.replace(part, covered)
    except BaseException:
        part.unlink(missing_ok=True)
        covered.unlink(missing_ok=True)
        raise
    # AI lỗi nên phải dùng delogo: không ghi khoá, để lần xuất sau thử lại AI.
    if key.get("logo_ai") and not (rendered or {}).get("logo_ai"):
        return covered
    cache_file.write_text(json.dumps(key, ensure_ascii=False), encoding="utf-8")
    return covered
