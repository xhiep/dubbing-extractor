"""Drop recognised/translated segments that carry no words (pure helper, no Qt, no torch).

Whisper keeps instantaneous segments (``start == end``) and segments with no text in its
result but blanks their text. Such rows have nothing to translate, show, voice or export,
so they are removed before translation and when an old checkpoint is read back.
"""
from __future__ import annotations

from typing import Any, Sequence


def has_words(text: Any) -> bool:
    """True when ``text`` contains at least one letter or digit (any script)."""
    return isinstance(text, str) and any(char.isalnum() for char in text)


def drop_junk_segments(segments: Sequence[Any]) -> tuple[list[Any], int]:
    """Return (kept segments in order, number dropped).

    A segment is dropped when its ``text`` is missing, blank or only punctuation/symbols
    (for example ``""``, ``"  "``, ``"…"``, ``"♪"``). Kept segments are returned unchanged
    (same objects); entries that are not dicts are kept so later validation can report them.
    """
    kept = [seg for seg in segments if not isinstance(seg, dict) or has_words(seg.get("text"))]
    return kept, len(segments) - len(kept)
