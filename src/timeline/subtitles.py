"""Pure-Python helpers to pick and validate subtitles shown on S1 and video preview."""
from __future__ import annotations

from typing import Iterable

from .model import SubtitleItem


def subtitle_at(items: Iterable[SubtitleItem], ms: int) -> str:
    """Return the subtitle text visible at ``ms``.

    A subtitle item is visible inside ``[start_ms, end_ms)``. When items
    overlap, the one that started most recently wins, so a new line replaces
    the previous one.
    """
    ms = int(ms)
    best: SubtitleItem | None = None
    for item in items:
        start = int(item.start_ms)
        end = int(item.end_ms)
        if not (start <= ms < end):
            continue
        if not (item.text or "").strip():
            continue
        if best is None or (start, item.id) >= (int(best.start_ms), best.id):
            best = item
    return (best.text or "").strip() if best else ""


def find_overlapping_subtitle_ids(items: Iterable[SubtitleItem]) -> set[int]:
    """Return subtitle IDs that overlap another subtitle on S1."""
    ordered = sorted(items, key=lambda s: (s.start_ms, s.id))
    overlaps: set[int] = set()
    for i in range(len(ordered) - 1):
        curr = ordered[i]
        nxt = ordered[i + 1]
        if curr.end_ms > nxt.start_ms:
            overlaps.add(curr.id)
            overlaps.add(nxt.id)
    return overlaps
