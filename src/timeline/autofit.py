"""Auto-fit dubbing clips to their subtitle windows and available gaps."""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import SPEED_MAX_SAFE, SPEED_MIN_HARD, Clip


@dataclass
class AutofitResult:
    fitted_count: int = 0
    borrowed_count: int = 0
    red_clip_ids: list[int] = field(default_factory=list)


def autofit_clip(clip: Clip, window_start_ms: int, window_end_ms: int, max_speed: float = 2.0) -> bool:
    """Fit one clip into [window_start_ms, window_end_ms] up to max_speed."""
    window = max(1, int(window_end_ms) - int(window_start_ms))
    clip.start_ms = max(0, int(window_start_ms))
    raw_ms = clip.trimmed_raw_ms
    if raw_ms <= window:
        clip.speed = 1.0
    else:
        required = raw_ms / window
        clip.speed = round(min(max_speed, max(SPEED_MIN_HARD, required)), 4)
    return clip.end_ms <= window_end_ms


def autofit_track(
    clips: list[Clip],
    max_speed: float = SPEED_MAX_SAFE,
    borrow_gap: bool = True,
    min_gap_ms: int = 40,
) -> AutofitResult:
    """Fit all clips to their subtitle target windows; borrow gap before next clip; flag remaining red."""
    result = AutofitResult()
    ordered = sorted(clips, key=lambda c: (int(c.target_start_ms or c.start_ms), c.id))
    prev_end_ms = 0

    for idx, clip in enumerate(ordered):
        t_start = max(0, int(clip.target_start_ms if clip.target_start_ms is not None else clip.start_ms))
        t_end = max(t_start + 1, int(clip.target_end_ms if clip.target_end_ms is not None else t_start + clip.duration_ms))
        window = t_end - t_start
        raw_ms = clip.trimmed_raw_ms

        start = max(t_start, prev_end_ms + min_gap_ms if idx > 0 and t_start < prev_end_ms + min_gap_ms else t_start)

        if raw_ms <= window:
            clip.start_ms = start
            clip.speed = 1.0
            result.fitted_count += 1
        else:
            needed_speed = raw_ms / window
            if needed_speed <= max_speed:
                clip.start_ms = start
                clip.speed = round(needed_speed, 4)
                if clip.end_ms > t_end and clip.speed + 0.001 <= max_speed:
                    clip.speed = round(min(max_speed, clip.speed + 0.001), 4)
                result.fitted_count += 1
            else:
                clip.speed = round(max_speed, 3)
                dur_at_max = int(round(raw_ms / clip.speed))
                clip.start_ms = start
                # Try borrowing gap after t_end (up to next clip's target_start - min_gap_ms)
                next_t_start = None
                if idx + 1 < len(ordered):
                    nxt = ordered[idx + 1]
                    next_t_start = int(nxt.target_start_ms if nxt.target_start_ms is not None else nxt.start_ms)
                if borrow_gap:
                    borrow_end = (next_t_start - min_gap_ms) if next_t_start is not None else (start + dur_at_max)
                    if borrow_end >= start + dur_at_max:
                        result.borrowed_count += 1
                    else:
                        # Also try borrowing up to 150ms earlier if prev clip leaves room
                        earliest_start = max(0, prev_end_ms + min_gap_ms if idx > 0 else 0, t_start - 150)
                        if earliest_start < start and borrow_end - earliest_start >= dur_at_max:
                            clip.start_ms = max(earliest_start, borrow_end - dur_at_max)
                            result.borrowed_count += 1
                        else:
                            result.red_clip_ids.append(clip.id)
                else:
                    result.red_clip_ids.append(clip.id)

        prev_end_ms = clip.end_ms

    return result
