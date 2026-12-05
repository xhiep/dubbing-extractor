"""Hình học cho việc xoá logo/sub bằng ProPainter theo từng ô nhỏ (tiết kiệm VRAM).

Toàn bộ là hàm thuần (không torch, không numpy, không ffmpeg) để test được ở mọi máy.
Quy ước: toạ độ pixel, ``Box(x, y, w, h)`` với (x, y) là góc trên trái.
ProPainter cần chiều rộng/cao chia hết cho 8 nên mọi ``Tile`` đều thoả điều đó.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

TILE_ALIGN = 8
DEFAULT_MAX_TILE_PIXELS = 512 * 256  # ~131k px; ProPainter 320x240 fp16 ~2-3 GB VRAM (ước lượng, cần đo)
DEFAULT_OVERLAP = 32
MIN_REGION_PX = 16
_MIN_TILE_SIDE = 64


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h


Tile = Box  # một ô cắt đưa vào ProPainter


def _ceil8(n: int) -> int:
    return -(-int(n) // TILE_ALIGN) * TILE_ALIGN


def _floor8(n: int) -> int:
    return int(n) // TILE_ALIGN * TILE_ALIGN


def clamp_box(box: Box, frame_w: int, frame_h: int, min_size: int = MIN_REGION_PX) -> Box:
    """Đưa ``box`` nằm trọn trong khung, rộng/cao ít nhất ``min_size`` (nếu khung đủ lớn)."""
    if frame_w <= 0 or frame_h <= 0:
        raise ValueError("Kích thước khung phải dương.")
    w = min(max(int(box.w), min(min_size, frame_w)), frame_w)
    h = min(max(int(box.h), min(min_size, frame_h)), frame_h)
    x = min(max(int(box.x), 0), frame_w - w)
    y = min(max(int(box.y), 0), frame_h - h)
    return Box(x, y, w, h)


def box_from_points(p1: tuple[float, float], p2: tuple[float, float], frame_w: int, frame_h: int) -> Box:
    """Hộp từ hai điểm kéo chuột (bất kể kéo theo hướng nào), đã kẹp vào khung."""
    x1, x2 = sorted((p1[0], p2[0]))
    y1, y2 = sorted((p1[1], p2[1]))
    x1, x2 = round(x1), round(x2)
    y1, y2 = round(y1), round(y2)
    return clamp_box(Box(x1, y1, x2 - x1, y2 - y1), frame_w, frame_h)


def box_to_percent(box: Box, frame_w: int, frame_h: int) -> tuple[float, float, float, float]:
    """(x%, y%, w%, h%) so với khung — để lưu config độc lập độ phân giải."""
    return (
        100.0 * box.x / frame_w,
        100.0 * box.y / frame_h,
        100.0 * box.w / frame_w,
        100.0 * box.h / frame_h,
    )


def box_from_percent(
    frame_w: int, frame_h: int, x_pct: float, y_pct: float, w_pct: float, h_pct: float
) -> Box:
    return clamp_box(
        Box(
            round(frame_w * float(x_pct) / 100.0),
            round(frame_h * float(y_pct) / 100.0),
            round(frame_w * float(w_pct) / 100.0),
            round(frame_h * float(h_pct) / 100.0),
        ),
        frame_w,
        frame_h,
    )


def _split_axis(start: int, length: int, frame_len: int, max_len: int, overlap: int) -> list[tuple[int, int]]:
    """Chia đoạn [start, start+length) thành các (pos, len) phủ kín; len chia hết 8, nằm trong khung."""
    if length <= max_len:
        tile_len = min(_ceil8(length), _floor8(frame_len))
        if tile_len < length:
            raise ValueError("Khung không đủ lớn (chia hết cho 8) để phủ vùng.")
        pos = min(start, frame_len - tile_len)
        return [(max(pos, 0), tile_len)]
    step = max_len - overlap
    n = max(2, math.ceil((length - overlap) / step))
    tile_len = _ceil8(math.ceil((length + (n - 1) * overlap) / n))
    tile_len = min(tile_len, max_len)
    out = []
    for i in range(n):
        pos = start + round(i * (length - tile_len) / (n - 1))
        pos = min(max(pos, 0), frame_len - tile_len)
        out.append((pos, tile_len))
    return out


def plan_tiles(
    frame_w: int,
    frame_h: int,
    region: Box,
    max_pixels: int = DEFAULT_MAX_TILE_PIXELS,
    overlap: int = DEFAULT_OVERLAP,
) -> list[Tile]:
    """Chia ``region`` thành các ô ≤ ``max_pixels`` px, mỗi ô chia hết cho 8, nằm trong khung.

    Các ô liền kề chồng nhau ≥ ``overlap`` px để dán lại mượt. Dải mỏng (sub) được cắt theo
    chiều ngang với đủ chiều cao; ô vuông vức (logo) thường chỉ ra 1 ô.
    """
    region = clamp_box(region, frame_w, frame_h)
    if max_pixels < _MIN_TILE_SIDE * _MIN_TILE_SIDE:
        raise ValueError("max_pixels quá nhỏ.")
    side = max(_MIN_TILE_SIDE, _floor8(math.isqrt(max_pixels)))
    max_h = min(_ceil8(region.h), side, _floor8(frame_h))
    max_h = max(max_h, min(_MIN_TILE_SIDE, _floor8(frame_h)))
    max_w = max(_MIN_TILE_SIDE, _floor8(max_pixels // max_h))
    max_w = min(max_w, _floor8(frame_w))
    ov_x = min(overlap, max_w // 4)
    ov_y = min(overlap, max_h // 4)
    cols = _split_axis(region.x, region.w, frame_w, max_w, ov_x)
    rows = _split_axis(region.y, region.h, frame_h, max_h, ov_y)
    return [Tile(x, y, w, h) for (y, h) in rows for (x, w) in cols]


def edge_ramp(length: int, feather: int) -> list[float]:
    """Trọng số 1 chiều: tăng dần từ mép ô vào trong, luôn > 0.

    Dùng để dán các ô chồng nhau: trọng số 2 chiều = tích hai ramp, rồi chuẩn hoá bằng tổng
    trọng số của mọi ô phủ pixel đó (nên pixel chỉ có 1 ô vẫn ra đúng giá trị của ô đó).
    """
    if length <= 0:
        return []
    feather = max(1, int(feather))
    return [min(1.0, (min(i, length - 1 - i) + 1) / feather) for i in range(length)]


def region_mask(tile: Tile, region: Box, shape: str = "rect", dilate: int = 0) -> bytes:
    """Mask (0/255, ``tile.w * tile.h`` byte, theo hàng) cho vùng cần xoá, trong toạ độ của ``tile``.

    ``shape``: ``"rect"`` hoặc ``"ellipse"`` (elip nội tiếp hộp). ``dilate`` nới hộp ra mỗi cạnh
    vài px — ProPainter che sát quá thì còn sót viền chữ/logo.
    """
    if shape not in ("rect", "ellipse"):
        raise ValueError(f"shape không hợp lệ: {shape!r}")
    d = max(0, int(dilate))
    x0, y0 = region.x - d - tile.x, region.y - d - tile.y
    x1, y1 = region.right + d - tile.x, region.bottom + d - tile.y
    data = bytearray(tile.w * tile.h)
    if shape == "rect":
        for y in range(max(0, y0), min(tile.h, y1)):
            lo, hi = max(0, x0), min(tile.w, x1)
            if hi > lo:
                data[y * tile.w + lo : y * tile.w + hi] = b"\xff" * (hi - lo)
        return bytes(data)
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    rx, ry = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    if rx <= 0 or ry <= 0:
        return bytes(data)
    for y in range(max(0, y0), min(tile.h, y1)):
        dy = ((y + 0.5 - cy) / ry) ** 2
        for x in range(max(0, x0), min(tile.w, x1)):
            if ((x + 0.5 - cx) / rx) ** 2 + dy <= 1.0:
                data[y * tile.w + x] = 255
    return bytes(data)
