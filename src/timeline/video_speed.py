"""Tốc độ video chỉnh trong tab Biên tập (hàm thuần, không phụ thuộc Qt/FFmpeg).

Quy ước (chủ repo 2026-12-06): tốc độ này chỉ đổi HÌNH và ÂM THANH GỐC (Giọng gốc, Nhạc nền).
Clip giọng lồng tiếng và phụ đề giữ nguyên vị trí lẫn độ dài.

Hai trục thời gian:
- thời gian timeline: thứ người dùng thấy trên thước, cũng là thời gian của video xuất;
- thời gian media: thời gian trong file video gốc (``video_goc.*``) và stem gốc.
Ở tốc độ ``s``: ``media = timeline * s`` (``s = 2`` thì hết 1 giây timeline đã chạy hết 2 giây media).
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional

MIN_VIDEO_SPEED = 0.5  # atempo của FFmpeg nhận 0.5..100; chuỗi atempo hiện dùng chặn dưới 0.5
MAX_VIDEO_SPEED = 4.0  # trùng trần của `render_clean_video`


def clamp_video_speed(value: Any) -> float:
    """Đưa giá trị bất kỳ về tốc độ hợp lệ, làm tròn 0,01; rác hoặc <= 0 thành 1.0."""
    try:
        speed = float(value)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(speed) or speed <= 0:
        return 1.0
    return round(max(MIN_VIDEO_SPEED, min(MAX_VIDEO_SPEED, speed)), 2)


def resolve_video_speed(project_speed: Optional[float], render_meta: Optional[Mapping[str, Any]]) -> float:
    """Tốc độ đang hiệu lực: chỉnh tay trong tab Biên tập > ``render_meta['video_speed']`` > 1.0.

    ``project_speed is None`` nghĩa là chưa chỉnh; 1.0 là một lựa chọn thật, không phải 'thiếu'.
    """
    if project_speed is not None:
        return clamp_video_speed(project_speed)
    return clamp_video_speed((render_meta or {}).get("video_speed", 1.0))


def timeline_ms_to_media_ms(timeline_ms: int, speed: Any) -> int:
    """Mốc timeline -> mốc trong file media gốc."""
    return max(0, int(round(max(0, int(timeline_ms)) * clamp_video_speed(speed))))


def media_ms_to_timeline_ms(media_ms: int, speed: Any) -> int:
    """Mốc trong file media gốc -> mốc timeline."""
    return max(0, int(round(max(0, int(media_ms)) / clamp_video_speed(speed))))


def stem_cache_name(stem_filename: str, speed: Any) -> str:
    """Tên file cache của stem đã co giãn, ví dụ ``audio_giong_noi_x1.25.wav``."""
    stem = stem_filename.rsplit(".", 1)[0]
    return f"{stem}_x{clamp_video_speed(speed):.2f}.wav"


def speed_label(speed: Any) -> str:
    return f"{clamp_video_speed(speed):.2f}x"


def atempo_chain(speed: Any) -> str:
    """Chuỗi bộ lọc FFmpeg ``atempo`` cho tốc độ 0.5-4.0 (mỗi tầng atempo nhận 0.5-2.0)."""
    speed = clamp_video_speed(speed)
    if speed > 2.0:
        return f"atempo=2.0,atempo={speed / 2.0:.5f}"
    return f"atempo={speed:.5f}"
