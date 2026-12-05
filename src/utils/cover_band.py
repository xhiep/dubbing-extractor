"""Dải che phụ đề gốc do người dùng chỉnh tay: ngang hết khung, đặt theo % chiều cao video."""

DEFAULT_BAND_BOTTOM_PCT = 5.0
DEFAULT_BAND_HEIGHT_PCT = 14.0
_MIN_BAND_PX = 8  # boxblur cần mặt phẳng chroma đủ cao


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
