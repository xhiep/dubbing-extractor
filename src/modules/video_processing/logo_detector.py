"""Dò logo/watermark đứng yên ở góc video để che lúc xuất.

Ý tưởng: logo là vùng có cạnh (edge) rõ, xuất hiện ở cùng chỗ trên hầu hết khung hình,
trong khi nội dung phim thay đổi liên tục. Lấy mẫu vài chục khung rải đều cả video, đo tần suất
mỗi điểm ảnh là cạnh và độ lệch chuẩn độ sáng theo thời gian, rồi gom các ô lưới "tĩnh + có cạnh"
ở bốn góc thành hộp bao.

Hộp trả về theo tỉ lệ khung (0..1) để dùng được cho mọi độ phân giải của cùng một video.
"""
from __future__ import annotations

import logging
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional, Sequence

import numpy as np

from .ffmpeg_wrapper import ffmpeg_cmd, get_dims, probe_duration

logger = logging.getLogger(__name__)

# Khung phân tích nhỏ cho nhanh: rộng 480px, giữ tỉ lệ.
_ANALYSIS_WIDTH = 480
_SAMPLE_COUNT = 30
_CELL = 8                      # ô lưới (pixel khung phân tích)
_EDGE_THRESHOLD = 20.0         # độ lớn gradient coi là cạnh
_EDGE_FREQ_MIN = 0.6           # điểm là cạnh ở >= 60% số khung
_STD_MAX = 40.0                # logo bán trong suốt vẫn đổi sáng theo nền nên nới rộng
_CELL_FILL_MIN = 0.06          # ô có >= 6% điểm tĩnh-có-cạnh thì tính là ô logo
_CORNER_W = 0.40               # vùng góc: 40% bề ngang
_CORNER_H = 0.28               # và 28% bề cao mỗi góc
_MAX_BOX_W = 0.45              # hộp rộng hơn thế là viền khung/letterbox, không phải logo
_PAD = 0.012                   # nới hộp ra một chút để che hết viền chữ
# Vùng giữa khung mà cũng "tĩnh + có cạnh" nhiều thế này thì cả video gần như đứng yên (ảnh tĩnh,
# slide): không phân biệt được logo với nội dung, nên không che gì.
_STATIC_CENTER_MAX = 0.15

# Nhãn công bố nội dung AI / hư cấu ("AI虚构剧情，角色均为成年人", "内容由AI生成"): báo cho người xem, không phải logo.
_DISCLOSURE = re.compile(r"虚构|成年|请勿模仿|人工智能|AI\s*(?:生成|合成|制作|创作|辅助)", re.IGNORECASE)
_GROW_STEP = 8  # nới hộp qua khoảng hở giữa hai chữ (pixel khung phân tích)

LogoBox = tuple[float, float, float, float]  # (x, y, w, h) theo tỉ lệ khung


def _sample_frames(video: Path, count: int, width: int, height: int, duration: float) -> np.ndarray:
    """Đọc ``count`` khung xám cỡ ``width`` x ``height`` rải đều (bỏ 5% đầu/cuối)."""
    start, end = duration * 0.05, duration * 0.95
    times = np.linspace(start, end, count) if duration > 1 else [0.0]

    def grab(t: float) -> Optional[np.ndarray]:
        cmd = [
            ffmpeg_cmd(), "-v", "error", "-ss", f"{t:.2f}", "-i", str(video),
            "-frames:v", "1", "-vf", f"scale={width}:{height},format=gray",
            "-f", "rawvideo", "-",
        ]
        try:
            raw = subprocess.run(cmd, capture_output=True, timeout=60).stdout
        except (subprocess.SubprocessError, OSError) as exc:
            logger.debug("Logo sample at %.1fs failed: %s", t, exc)
            return None
        if len(raw) == width * height:
            return np.frombuffer(raw, dtype=np.uint8).reshape(height, width)
        return None

    # mỗi khung một lần ffmpeg tua độc lập: 8 tiến trình song song, map giữ đúng thứ tự khung
    with ThreadPoolExecutor(max_workers=8) as pool:
        frames = [frame for frame in pool.map(grab, times) if frame is not None]
    if not frames:
        return np.zeros((0, height, width), dtype=np.uint8)
    return np.stack(frames)


def static_edge_mask(frames: np.ndarray) -> np.ndarray:
    """Mặt nạ điểm ảnh vừa là cạnh ở hầu hết khung, vừa gần như không đổi độ sáng."""
    data = frames.astype(np.float32)
    gy, gx = np.gradient(data, axis=(1, 2))
    edges = np.hypot(gx, gy) > _EDGE_THRESHOLD
    edge_freq = edges.mean(axis=0)
    std = data.std(axis=0)
    return (edge_freq >= _EDGE_FREQ_MIN) & (std <= _STD_MAX)


def boxes_from_mask(mask: np.ndarray, exclude_rows: Optional[tuple[float, float]] = None) -> list[LogoBox]:
    """Gom ô lưới logo trong từng góc thành hộp bao (tỉ lệ khung).

    ``exclude_rows``: khoảng (trên, dưới) theo tỉ lệ chiều cao bỏ qua (dải che sub gốc).
    """
    h, w = mask.shape
    if exclude_rows is not None:
        top = int(max(0.0, exclude_rows[0]) * h)
        bottom = int(min(1.0, exclude_rows[1]) * h) + 1
        mask = mask.copy()
        mask[top:bottom, :] = False
    rows, cols = h // _CELL, w // _CELL
    if rows == 0 or cols == 0:
        return []
    cells = mask[:rows * _CELL, :cols * _CELL].reshape(rows, _CELL, cols, _CELL).mean(axis=(1, 3))
    hot = cells >= _CELL_FILL_MIN
    center = hot[rows // 4: rows - rows // 4, cols // 4: cols - cols // 4]
    if center.size and center.mean() > _STATIC_CENTER_MAX:
        return []

    corner_cols = max(1, int(cols * _CORNER_W))
    corner_rows = max(1, int(rows * _CORNER_H))
    corners = {
        "top_left": (slice(0, corner_rows), slice(0, corner_cols)),
        "top_right": (slice(0, corner_rows), slice(cols - corner_cols, cols)),
        "bottom_left": (slice(rows - corner_rows, rows), slice(0, corner_cols)),
        "bottom_right": (slice(rows - corner_rows, rows), slice(cols - corner_cols, cols)),
    }
    boxes: list[LogoBox] = []
    for row_slice, col_slice in corners.values():
        region = hot[row_slice, col_slice]
        # Ô lẻ loi (không có ô kề) là nhiễu, không phải logo.
        padded = np.pad(region, 1)
        neighbours = sum(
            np.roll(np.roll(padded, dy, 0), dx, 1)[1:-1, 1:-1]
            for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx
        )
        region = region & (neighbours > 0)
        if region.sum() < 2:
            continue
        ys, xs = np.nonzero(region)
        y0 = (row_slice.start + ys.min()) * _CELL / h
        y1 = (row_slice.start + ys.max() + 1) * _CELL / h
        x0 = (col_slice.start + xs.min()) * _CELL / w
        x1 = (col_slice.start + xs.max() + 1) * _CELL / w
        if x1 - x0 > _MAX_BOX_W:
            continue
        x0, y0 = max(0.0, x0 - _PAD), max(0.0, y0 - _PAD)
        x1, y1 = min(1.0, x1 + _PAD), min(1.0, y1 + _PAD)
        boxes.append(tuple(float(round(v, 4)) for v in (x0, y0, x1 - x0, y1 - y0)))
    return boxes


def grow_boxes(boxes: Sequence[LogoBox], frames: np.ndarray) -> list[LogoBox]:
    """Nới hộp sang hai bên cho đủ dòng chữ: chữ mảnh ở đầu/cuối logo hay bị lọt khỏi lưới dò."""
    import cv2

    _count, h, w = frames.shape
    diff = np.stack([f - cv2.blur(f, (21, 21)) for f in frames.astype(np.float32)])
    steady = ((diff > 10).mean(axis=0) >= 0.75) | ((diff < -10).mean(axis=0) >= 0.75)
    grown: list[LogoBox] = []
    for x, y, bw, bh in boxes:
        left, right = int(x * w), int(round((x + bw) * w))
        text = steady[int(y * h):int(round((y + bh) * h))].sum(axis=0) >= 2
        x0, x1 = left, right
        while (near := np.flatnonzero(text[max(0, x0 - _GROW_STEP):x0])).size:
            x0 = max(0, x0 - _GROW_STEP) + int(near[0])
        while (near := np.flatnonzero(text[x1:x1 + _GROW_STEP])).size:
            x1 += int(near[-1]) + 1
        fx0 = max(0.0, x0 / w - _PAD) if x0 < left else x
        fx1 = min(1.0, x1 / w + _PAD) if x1 > right else x + bw
        grown.append(tuple(float(round(v, 4)) for v in (fx0, y, fx1 - fx0, bh)))
    return grown


def is_disclosure_text(texts: Sequence[str]) -> bool:
    """Chữ đọc được trong hộp là nhãn công bố nội dung AI/hư cấu chứ không phải logo."""
    return bool(_DISCLOSURE.search("".join(texts)))


def _is_disclosure(video: Path, box: LogoBox, dims: tuple[int, int], duration: float) -> bool:
    """Đọc chữ trong hộp ở vài khung; không đọc được (thiếu OCR) thì coi là logo như trước."""
    x, y, w, h = logo_boxes_to_pixels([box], *dims)[0]
    try:
        from ..transcription.subtitle_ocr import _default_engine
        engine = _default_engine(4)
        texts: list[str] = []
        for frame in _sample_frames(video, 4, *dims, duration):
            result = engine(np.repeat(frame[y:y + h, x:x + w, None], 3, axis=2))[0]
            texts += [str(item[1]) for item in result or []]
    except Exception as exc:  # OCR chỉ để tránh xoá nhầm nhãn, lỗi thì không chặn việc dò logo
        logger.warning("Logo text check failed: %s", exc)
        return False
    return is_disclosure_text(texts)


def detect_logo_boxes(
    video: Path,
    exclude_rows: Optional[tuple[float, float]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    sample_count: int = _SAMPLE_COUNT,
    keep_disclosure: bool = True,
) -> list[LogoBox]:
    """Dò logo đứng yên ở bốn góc video.

    Args:
        video: Video nguồn
        exclude_rows: (trên, dưới) theo tỉ lệ chiều cao, vùng bỏ qua (dải che sub gốc)
        log_cb: Callback ghi log
        sample_count: Số khung lấy mẫu
        keep_disclosure: Chừa lại nhãn công bố nội dung AI/hư cấu, không coi là logo

    Returns:
        Danh sách hộp ``(x, y, w, h)`` theo tỉ lệ khung; rỗng nếu không thấy logo.
    """
    video = Path(video)
    src_w, src_h = get_dims(video)
    width = _ANALYSIS_WIDTH
    height = max(2, int(round(src_h * width / max(1, src_w) / 2)) * 2)
    duration = probe_duration(video)
    frames = _sample_frames(video, sample_count, width, height, duration)
    if len(frames) < 5:
        if log_cb:
            log_cb("⚠  Không đọc đủ khung hình để dò logo; bỏ qua bước che logo.")
        return []
    boxes = []
    for box in grow_boxes(boxes_from_mask(static_edge_mask(frames), exclude_rows), frames):
        if keep_disclosure and _is_disclosure(video, box, (src_w, src_h), duration):
            if log_cb:
                log_cb("->  Giữ nguyên nhãn công bố nội dung AI/hư cấu ở góc video (không phải logo).")
        else:
            boxes.append(box)
    if log_cb:
        if boxes:
            desc = ", ".join(f"x={b[0]:.0%} y={b[1]:.0%} rộng={b[2]:.0%} cao={b[3]:.0%}" for b in boxes)
            log_cb(f"->  Phát hiện {len(boxes)} logo/watermark cần che: {desc}")
        else:
            log_cb("->  Không thấy logo/watermark cố định ở các góc.")
    return boxes


def logo_boxes_to_pixels(boxes: Sequence[Sequence[float]], width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Đổi hộp tỉ lệ ra pixel hợp lệ cho filter ``delogo`` (không chạm mép khung)."""
    result = []
    for box in boxes or []:
        try:
            fx, fy, fw, fh = (float(v) for v in box)
        except (TypeError, ValueError):
            continue
        x = max(1, int(round(fx * width)))
        y = max(1, int(round(fy * height)))
        x2 = min(width - 2, int(round((fx + fw) * width)))
        y2 = min(height - 2, int(round((fy + fh) * height)))
        if x2 - x >= 4 and y2 - y >= 4:
            result.append((x, y, x2 - x, y2 - y))
    return result
