"""Y2a: nhận diện lại MỘT khoảng trên timeline (chỗ Whisper bỏ sót câu, nên không có phụ đề/giọng).

Thuần Python, không phụ thuộc Qt/Whisper. Phụ đề trên timeline đã qua bước chỉnh mốc của workflow
(``_apply_subtitle_timing``: ``giây_timeline = giây_audio * scale / speed + offset``), còn Whisper làm
việc trên audio gốc, nên phải đổi mốc hai chiều bằng đúng công thức đó.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence

from .model import MIN_SUBTITLE_DURATION_MS, SubtitleItem
from .snapping import snap_ms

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


_TIME_HINT = "ví dụ 08:09.491 hoặc 489.491"


def parse_timecode(text: str) -> int:
    """Giờ người dùng gõ -> mili giây. Nhận ``M:SS(.mmm)``, ``H:MM:SS(.mmm)`` hoặc giây thuần ``489.491``.

    Dấu thập phân là ``.`` hoặc ``,``. Chỉ giây thuần được vượt 59; khi có dấu ``:`` thì giây (và phút nếu
    có giờ) phải nhỏ hơn 60. Sai định dạng thì ``ValueError`` kèm ví dụ.
    """
    raw = str(text or "").strip().replace(",", ".")
    if not raw:
        raise ValueError(f"Chưa nhập thời gian ({_TIME_HINT}).")
    parts = raw.split(":")
    if len(parts) > 3 or not all(p.isdigit() for p in parts[:-1]):
        raise ValueError(f"Thời gian '{text.strip()}' không đúng định dạng ({_TIME_HINT}).")
    whole, _, frac = parts[-1].partition(".")
    if not whole.isdigit() or (frac and not frac.isdigit()) or (parts[-1].count(".") > 1):
        raise ValueError(f"Thời gian '{text.strip()}' không đúng định dạng ({_TIME_HINT}).")
    if len(parts) > 1 and int(whole) >= 60:
        raise ValueError(f"Giây phải nhỏ hơn 60 khi viết kiểu phút:giây ('{text.strip()}').")
    if len(parts) == 3 and int(parts[1]) >= 60:
        raise ValueError(f"Phút phải nhỏ hơn 60 khi có giờ ('{text.strip()}').")
    seconds = int(whole)
    if len(parts) == 2:
        seconds += int(parts[0]) * 60
    elif len(parts) == 3:
        seconds += int(parts[1]) * 60 + int(parts[0]) * 3600
    millis = round(int(frac) / 10 ** len(frac) * 1000) if frac else 0
    return seconds * 1000 + millis


def parse_range_text(start_text: str, end_text: str) -> tuple[int, int]:
    """Hai ô giờ trong hộp 'Nhận diện lại' -> ``(start_ms, end_ms)`` hợp lệ, hoặc ``ValueError`` nói rõ ô nào sai."""
    try:
        start_ms = parse_timecode(start_text)
    except ValueError as exc:
        raise ValueError(f"Ô 'Từ': {exc}") from None
    try:
        end_ms = parse_timecode(end_text)
    except ValueError as exc:
        raise ValueError(f"Ô 'Đến': {exc}") from None
    if end_ms <= start_ms:
        raise ValueError("Giờ 'Đến' phải sau giờ 'Từ'.")
    return validate_range(start_ms, end_ms)


def format_range_summary(start_ms: int, end_ms: int) -> str:
    """Độ dài khoảng cho người đọc: ``29,1 giây`` hoặc ``1 phút 05 giây`` (không âm)."""
    seconds = max(0, int(end_ms) - int(start_ms)) / 1000.0
    if seconds < 60:
        return ("0" if seconds == 0 else f"{seconds:.1f}".replace(".", ",")) + " giây"
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes} phút {rest:02d} giây"


def range_from_drag(
    anchor_ms: int,
    current_ms: int,
    duration_ms: Optional[int] = None,
    snap_points: Sequence[int] = (),
    threshold_ms: int = 0,
) -> tuple[int, int]:
    """Khoảng ``(start, end)`` từ thao tác kéo chuột trên thước: kẹp ``[0, duration]``, bám mép gần nhất
    (trong ``threshold_ms``) rồi sắp thứ tự, kéo ngược chiều vẫn ra khoảng xuôi."""
    def fix(ms: int) -> int:
        ms = max(0, int(ms))
        if duration_ms is not None:
            ms = min(ms, int(duration_ms))
        return snap_ms(ms, list(snap_points), threshold_ms)

    a, b = fix(anchor_ms), fix(current_ms)
    return (a, b) if a <= b else (b, a)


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
