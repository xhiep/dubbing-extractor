from .model import Clip


def autofit_clip(clip: Clip, window_start_ms: int, window_end_ms: int, max_speed: float = 2.0) -> bool:
    window = max(1, window_end_ms - window_start_ms)
    clip.start_ms = max(0, window_start_ms)
    required = clip.raw_duration_ms / window
    clip.speed = min(max_speed, max(0.01, required))
    clip.end_ms = clip.start_ms + round(clip.raw_duration_ms / clip.speed)
    return clip.end_ms <= window_end_ms
