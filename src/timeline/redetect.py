"""Y2a: nhận diện lại MỘT khoảng trên timeline (chỗ Whisper bỏ sót câu, nên không có phụ đề/giọng).

Thuần Python, không phụ thuộc Qt/Whisper. Phụ đề trên timeline đã qua bước chỉnh mốc của workflow
(``_apply_subtitle_timing``: ``giây_timeline = giây_audio * scale / speed + offset``), còn Whisper làm
việc trên audio gốc, nên phải đổi mốc hai chiều bằng đúng công thức đó.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence

from .model import MIN_SUBTITLE_DURATION_MS, SubtitleItem

MIN_RANGE_MS = 500
MAX_RANGE_MS = 10 * 60 * 1000  # công cụ vá chỗ sót, không để nhận dạng lại cả video
OVERLAP_SKIP_RATIO = 0.5  # câu mới trùm >= nửa thời lượng lên phụ đề đã có thì bỏ


def timing_params(meta: Optional[dict]) -> tuple[float, float, float]:
    """``(scale, offset_s, speed)`` từ ``render_meta``; thiếu hoặc hỏng thì 1, 0, 1 như workflow."""
    meta = meta or {}

    def _num(key: str, default: float) -> float:
        try:
            return float(meta.get(key, default))
        except (TypeError, ValueError):
            return default

    scale, speed = _num("subtitle_timing_scale", 1.0), _num("video_speed", 1.0)
    return (scale if scale > 0 else 1.0), _num("subtitle_offset_sec", 0.0), (speed if speed > 0 else 1.0)


def _effective_scale(scale: float, speed: float) -> float:
    return scale / speed


def timeline_ms_to_audio_s(ms: int, scale: float = 1.0, offset_s: float = 0.0, speed: float = 1.0) -> float:
    return max(0.0, (ms / 1000.0 - offset_s) / _effective_scale(scale, speed))


def audio_s_to_timeline_ms(sec: float, scale: float = 1.0, offset_s: float = 0.0, speed: float = 1.0) -> int:
    return max(0, int(round((float(sec) * _effective_scale(scale, speed) + offset_s) * 1000)))


def validate_range(start_ms: int, end_ms: int) -> tuple[int, int]:
    """Khoảng hợp lệ ``[start, end]`` (ms) hoặc ``ValueError`` với câu báo cho người dùng."""
    start_ms, end_ms = max(0, int(start_ms)), int(end_ms)
    if end_ms - start_ms < MIN_RANGE_MS:
        raise ValueError("Khoảng chọn quá ngắn (cần ít nhất 0,5 giây).")
    if end_ms - start_ms > MAX_RANGE_MS:
        raise ValueError("Khoảng chọn quá dài (tối đa 10 phút một lần).")
    return start_ms, end_ms


def suggest_range(subs: Iterable[SubtitleItem], playhead_ms: int, fallback_ms: int = 10_000) -> tuple[int, int]:
    """Khoảng gợi ý quanh playhead: đúng khoảng trống giữa hai phụ đề kề nhau nếu trống >= 1 giây.

    Không có khoảng trống đủ rộng (playhead nằm trong một phụ đề, hoặc hai phụ đề sát nhau) thì lấy
    ``[playhead, playhead + fallback_ms]``.
    """
    subs = list(subs)
    playhead_ms = max(0, int(playhead_ms))
    inside = any(s.start_ms <= playhead_ms < s.end_ms for s in subs)
    if not inside:
        prev_end = max((s.end_ms for s in subs if s.end_ms <= playhead_ms), default=0)
        later = [s.start_ms for s in subs if s.start_ms > playhead_ms]
        if later and min(later) - prev_end >= 1000:
            return prev_end, min(later)
    return playhead_ms, playhead_ms + fallback_ms


def _overlap_ms(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def rows_from_translated(
    segments: Sequence[dict[str, Any]],
    start_ms: int,
    end_ms: int,
    existing: Iterable[SubtitleItem] = (),
    scale: float = 1.0,
    offset_s: float = 0.0,
    speed: float = 1.0,
) -> tuple[list[dict[str, Any]], int]:
    """Đổi câu đã dịch (mốc = giây audio gốc) thành dòng phụ đề mới ``{start_ms, end_ms, text, original}``.

    Mốc đổi sang mốc timeline, kẹp trong ``[start_ms, end_ms]``. Bỏ câu rỗng, câu ngắn hơn mức tối thiểu
    sau khi kẹp, và câu đã bị phụ đề có sẵn che >= một nửa. Trả ``(các dòng, số câu bị bỏ)``.
    """
    existing = list(existing)
    rows: list[dict[str, Any]] = []
    skipped = 0
    for seg in segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            skipped += 1
            continue
        s = max(start_ms, audio_s_to_timeline_ms(seg["start"], scale, offset_s, speed))
        e = min(end_ms, audio_s_to_timeline_ms(seg["end"], scale, offset_s, speed))
        if e - s < MIN_SUBTITLE_DURATION_MS:
            skipped += 1
            continue
        covered = max((_overlap_ms(s, e, x.start_ms, x.end_ms) for x in existing), default=0)
        if covered >= OVERLAP_SKIP_RATIO * (e - s):
            skipped += 1
            continue
        rows.append({"start_ms": s, "end_ms": e, "text": text, "original": str(seg.get("original", ""))})
    return rows, skipped
