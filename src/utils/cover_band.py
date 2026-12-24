"""Dải che phụ đề gốc do người dùng chỉnh tay: ngang hết khung, đặt theo % chiều cao video."""

import math

DEFAULT_BAND_BOTTOM_PCT = 5.0
DEFAULT_BAND_HEIGHT_PCT = 14.0
_MIN_BAND_PX = 8  # boxblur cần mặt phẳng chroma đủ cao
DEFAULT_TOP_BOX_HEIGHT_PCT = 8.0
_MIN_BOX_PX = 2


def band_from_percent(frame_height: int, bottom_pct: float, height_pct: float) -> tuple[int, int]:
    """Đổi (cách đáy %, độ cao %) ra ``(top_y, bottom_y)`` pixel, tính cả hai đầu.

    Dải luôn nằm trong khung và cao ít nhất 8px.
    """
    band_h = max(_MIN_BAND_PX, round(frame_height * max(0.0, float(height_pct)) / 100.0))
    band_h = min(band_h, frame_height)
    gap = max(0, round(frame_height * max(0.0, float(bottom_pct)) / 100.0))
    gap = min(gap, frame_height - band_h)
    bottom_y = frame_height - 1 - gap
    return bottom_y - band_h + 1, bottom_y


def top_box_from_percent(
    frame_width: int, frame_height: int, left_pct: float, width_pct: float, height_pct: float,
) -> tuple[int, int, int, int]:
    """Ô đen sát mép trên (che logo): đổi (cách trái %, rộng %, cao %) ra ``(x, y, w, h)`` pixel.

    Ô luôn nằm trong khung và mỗi cạnh ít nhất 2px.
    """
    def pixels(total: int, pct: float) -> int:
        return round(total * min(100.0, max(0.0, float(pct))) / 100.0)

    x = min(pixels(frame_width, left_pct), frame_width - _MIN_BOX_PX)
    width = min(max(_MIN_BOX_PX, pixels(frame_width, width_pct)), frame_width - x)
    height = min(max(_MIN_BOX_PX, pixels(frame_height, height_pct)), frame_height)
    return x, 0, width, height


_VALID_COVER_MODES = ("none", "blur", "blackbar")
_DEFAULT_BLUR_POWER = 4


def _number(value, default):
    """Số hữu hạn từ ``value`` (bool và chuỗi không hợp lệ bị loại), ngược lại ``default``."""
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def cover_settings_from_meta(meta) -> dict:
    """Đọc thông số che từ ``render_meta.json``; trường thiếu hoặc hỏng rơi về mặc định.

    Meta ghi trước U5a không có dải/ô đen nên vẫn đọc được. Trả ``top_box_pct`` là
    tuple ``(trái %, rộng %, cao %)`` hoặc ``None`` khi không có ô đen.
    """
    meta = meta if isinstance(meta, dict) else {}

    mode = meta.get("cover_mode")
    blur_power = _number(meta.get("blur_power"), _DEFAULT_BLUR_POWER)
    speed = _number(meta.get("video_speed"), 1.0)

    def percent(key: str, default: float) -> float:
        value = _number(meta.get(key), default)
        return value if value >= 0 else default

    top_box = meta.get("top_box_pct")
    if isinstance(top_box, (list, tuple)) and len(top_box) == 3:
        parts = [_number(item, None) for item in top_box]
        top_box = None if any(part is None for part in parts) else tuple(parts)
    else:
        top_box = None

    text = meta.get("top_box_text")
    return {
        "cover_mode": mode if mode in _VALID_COVER_MODES else "blur",
        "blur_power": int(round(blur_power)),
        "video_speed": speed if speed > 0 else 1.0,
        "band_bottom_pct": percent("band_bottom_pct", DEFAULT_BAND_BOTTOM_PCT),
        "band_height_pct": percent("band_height_pct", DEFAULT_BAND_HEIGHT_PCT),
        "top_box_pct": top_box,
        "top_box_text": text if isinstance(text, str) else "",
        "logo_boxes": _logo_boxes(meta.get("logo_boxes")),
        "logo_ai": meta.get("logo_ai") is True,
        "moving_logo": meta.get("moving_logo") is True,
    }


def _logo_boxes(value) -> list[tuple[float, float, float, float]]:
    """Hộp logo ``(x, y, w, h)`` theo tỉ lệ khung (0..1); mục hỏng bị bỏ qua."""
    boxes = []
    for item in value if isinstance(value, (list, tuple)) else ():
        if not isinstance(item, (list, tuple)) or len(item) != 4:
            continue
        parts = [_number(part, None) for part in item]
        if any(part is None or part < 0 or part > 1 for part in parts) or parts[2] <= 0 or parts[3] <= 0:
            continue
        boxes.append(tuple(parts))
    return boxes
