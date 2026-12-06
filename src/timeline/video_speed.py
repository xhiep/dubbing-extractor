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


# ---- Z4: phát hình theo tốc độ -------------------------------------------------------------

from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

ORIGINAL_VIDEO_STEM = "video_goc"  # trùng `utils.render_preview.ORIGINAL_STEM` (không import để module này luôn thuần)
_RATE_EPS = 0.001
_DRIFT_FAST_MS = 20.0   # lệch hơn ngưỡng này (mốc timeline) thì nhích tốc độ phát +-2%
_DRIFT_SETTLED_MS = 8.0  # lệch nhỏ hơn ngưỡng này thì về đúng tốc độ gốc


@dataclass(frozen=True)
class VideoPlan:
    """Hình nào được phát/chuẩn bị và ở tốc độ nào."""

    path: Optional[Path]
    speed: float          # hệ số media/timeline áp cho hình; 1.0 khi dùng video nền đã nướng sẵn
    overridden: bool      # True = đang dựng từ video gốc theo tốc độ chỉnh tay
    reason: str = ""      # "" | "missing_original" (có chỉnh tay nhưng không còn video_goc.*)


def find_original_video(output_dir: Optional[Path]) -> Optional[Path]:
    """File ``video_goc.*`` trong thư mục output (None nếu không có)."""
    if output_dir is None:
        return None
    folder = Path(output_dir)
    if not folder.is_dir():
        return None
    for candidate in sorted(folder.glob(f"{ORIGINAL_VIDEO_STEM}.*")):
        if candidate.is_file():
            return candidate
    return None


def plan_video_source(output_dir: Optional[Path], project_video: Optional[Path], project_speed: Optional[float]) -> VideoPlan:
    """Chọn nguồn hình.

    - ``project_speed is None``: chưa chỉnh tay -> y như cũ (video của project, đã nướng tốc độ nếu có).
    - có chỉnh tay + có ``video_goc.*``: phát video gốc ở ``project_speed`` (video nền đã nướng tốc độ cũ, không dùng được).
    - có chỉnh tay nhưng thiếu video gốc: giữ video của project, tốc độ 1.0, ``reason='missing_original'``.
    """
    if project_speed is None:
        return VideoPlan(project_video, 1.0, False)
    original = find_original_video(output_dir)
    if original is None:
        return VideoPlan(project_video, 1.0, False, "missing_original")
    return VideoPlan(original, clamp_video_speed(project_speed), True)


def timeline_duration_ms(media_duration_ms: int, speed: Any) -> int:
    """Thời lượng trên timeline của một file media dài ``media_duration_ms`` ở tốc độ ``speed``."""
    return media_ms_to_timeline_ms(media_duration_ms, speed)


def cuts_to_timeline(cuts: Any, speed: Any) -> list[int]:
    """Mốc cắt cảnh đo trên media gốc (ms) -> mốc timeline."""
    return [media_ms_to_timeline_ms(int(c), speed) for c in (cuts or [])]


def next_playback_rate(speed: Any, ema_drift_ms: float, current_rate: float) -> float:
    """Tốc độ phát hình kế tiếp để bám đồng hồ âm thanh.

    ``ema_drift_ms`` đo trên TRỤC TIMELINE (vị trí hình đổi sang timeline trừ vị trí âm thanh):
    âm = hình chậm hơn tiếng -> phát nhanh thêm 2%; dương = hình nhanh hơn -> chậm đi 2%; gần 0 -> đúng ``speed``.
    Vùng giữa hai ngưỡng giữ nguyên ``current_rate`` (tránh nhấp nhả).
    """
    base = clamp_video_speed(speed)
    if ema_drift_ms < -_DRIFT_FAST_MS:
        return round(base * 1.02, 5)
    if ema_drift_ms > _DRIFT_FAST_MS:
        return round(base * 0.98, 5)
    if abs(ema_drift_ms) < _DRIFT_SETTLED_MS:
        return base
    return current_rate


def speed_control_state(has_original: bool, cover_at_export: bool) -> tuple[bool, str]:
    """Ô 'Tốc độ video' có dùng được không: ``(bật, lý do khi tắt)``.

    Cần ``video_goc.*`` (video nền đã nướng tốc độ cũ, không dựng lại được) và lượt che logo/sub làm lúc Xuất
    (nếu đã che sẵn vào video nền thì dựng từ video gốc sẽ mất phần che).
    """
    if not has_original:
        return False, "Không có video_goc.* trong thư mục output: chỉ chỉnh được tốc độ ở tab Xử lý rồi xử lý lại."
    if not cover_at_export:
        return False, "Lượt này đã che logo/sub sẵn vào video nền, dựng lại từ video gốc sẽ mất phần che: xử lý lại để chỉnh tốc độ."
    return True, ""
