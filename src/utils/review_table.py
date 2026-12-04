"""Pure helpers behind the translation review table (no Qt, unit-testable).

The review step shows ``segs_vi`` (start / end / text) so the user can fix the
translation by hand before dubbing. Rows whose timing came from the character-ratio
fallback (``timing_source == "ratio_fallback"``) are flagged as risky.
"""
from __future__ import annotations

from typing import Any, NamedTuple, Sequence

from .text_utils import ensure_sentence_end

RISKY_TIMING_SOURCE = "ratio_fallback"
_TIME_TOLERANCE = 0.0006  # > half a millisecond: a cell shown with ms precision still maps back to the exact original


class ReviewRow(NamedTuple):
    start: float
    end: float
    text: str
    is_risky: bool


def segments_to_rows(segs_vi: Sequence[dict]) -> list[ReviewRow]:
    """Turn translated segments into table rows, flagging ratio-fallback timing."""
    return [
        ReviewRow(
            float(seg["start"]),
            float(seg["end"]),
            str(seg.get("text", "")),
            seg.get("timing_source") == RISKY_TIMING_SOURCE,
        )
        for seg in segs_vi
    ]


def parse_time(value: Any) -> float:
    """Parse a table cell: seconds ("12.5", "12,5", 12.5) or "mm:ss.mmm" / "h:mm:ss.mmm"."""
    if isinstance(value, bool):
        raise ValueError("Thời gian không hợp lệ.")
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip().replace(",", ".")
        if not text:
            raise ValueError("Thời gian đang để trống.")
        try:
            parts = [float(part) for part in text.split(":")]
        except ValueError:
            raise ValueError(f"Thời gian không hợp lệ: {value!r}") from None
        if not 1 <= len(parts) <= 3 or any(part < 0 for part in parts):
            raise ValueError(f"Thời gian không hợp lệ: {value!r}")
        seconds = 0.0
        for part in parts:
            seconds = seconds * 60 + part
    if seconds != seconds or seconds in (float("inf"), float("-inf")) or seconds < 0:
        raise ValueError(f"Thời gian không hợp lệ: {value!r}")
    return seconds


def rows_to_segments(rows: Sequence[Sequence[Any]], original_segs: Sequence[dict]) -> list[dict]:
    """Build the reviewed segments from table rows, keeping every other field of the originals.

    Each row is ``(start, end, text[, ...])``; every text is returned ending in sentence
    punctuation. The table cannot add or remove rows, so the
    row count must match ``original_segs``. Raises ``ValueError`` (Vietnamese message naming
    the 1-based row) when a row has empty text, an unreadable time, or ``end <= start``.
    """
    if len(rows) != len(original_segs):
        raise ValueError(f"Số dòng trong bảng ({len(rows)}) khác số phân đoạn đã dịch ({len(original_segs)}).")
    reviewed: list[dict] = []
    for index, (row, original) in enumerate(zip(rows, original_segs), start=1):
        if len(row) < 3:
            raise ValueError(f"Dòng {index} thiếu start/end/text.")
        try:
            start = parse_time(row[0])
            end = parse_time(row[1])
        except ValueError as exc:
            raise ValueError(f"Dòng {index}: {exc}") from None
        if abs(start - float(original["start"])) <= _TIME_TOLERANCE:
            start = float(original["start"])
        if abs(end - float(original["end"])) <= _TIME_TOLERANCE:
            end = float(original["end"])
        if end <= start:
            raise ValueError(f"Dòng {index}: thời gian kết thúc phải lớn hơn thời gian bắt đầu.")
        text = ensure_sentence_end(str(row[2]))
        if not text:
            raise ValueError(f"Dòng {index}: nội dung dịch đang để trống.")
        seg = dict(original)
        seg.update(start=start, end=end, text=text)
        reviewed.append(seg)
    return reviewed
