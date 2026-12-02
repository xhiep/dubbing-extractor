"""Pure-Python helpers to pick the subtitle shown on the video preview at a given time."""
from __future__ import annotations

from typing import Iterable

from .model import Clip


def subtitle_at(clips: Iterable[Clip], ms: int) -> str:
    """Return the subtitle text visible at ``ms``.

    A clip's subtitle is visible inside its target window
    ``[target_start_ms, target_end_ms)``. When windows overlap, the clip that
    started most recently wins, so a new line replaces the previous one.
    """
    ms = int(ms)
    best: Clip | None = None
    for clip in clips:
        start = int(clip.target_start_ms or 0)
        end = int(clip.target_end_ms or 0)
        if not (start <= ms < end):
            continue
        if not (clip.text or "").strip():
            continue
        if best is None or start >= int(best.target_start_ms or 0):
            best = clip
    return (best.text or "").strip() if best else ""
