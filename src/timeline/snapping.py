"""Magnetic snapping helpers for timeline editing."""
from __future__ import annotations

from .model import Project


def collect_snap_points(
    project: Project,
    playhead_ms: int = 0,
    exclude_clip_ids: set[int] | None = None,
    exclude_subtitle_ids: set[int] | None = None,
) -> list[int]:
    """Collect snap targets: 0, playhead, target windows, other clips, other subtitles, markers, scene cuts."""
    excluded_clips = exclude_clip_ids or set()
    excluded_subs = exclude_subtitle_ids or set()
    points: set[int] = {0, max(0, int(playhead_ms))}
    for marker in project.markers:
        points.add(max(0, int(marker.time_ms)))
    for cut in project.scene_cuts:
        points.add(max(0, int(cut)))
    for track in project.tracks:
        for clip in track.clips:
            if clip.target_start_ms is not None:
                points.add(int(clip.target_start_ms))
            if clip.target_end_ms is not None:
                points.add(int(clip.target_end_ms))
            if clip.id not in excluded_clips:
                points.add(clip.start_ms)
                points.add(clip.end_ms)
    for sub in project.subtitles:
        if sub.id not in excluded_subs:
            points.add(sub.start_ms)
            points.add(sub.end_ms)
    return sorted(points)


def snap_ms(value: int, points: list[int], threshold_ms: int = 80) -> int:
    if not points or threshold_ms <= 0:
        return int(value)
    nearest = min(points, key=lambda point: abs(point - value))
    return nearest if abs(nearest - value) <= threshold_ms else int(value)


def snap_clip_move(
    start_ms: int,
    duration_ms: int,
    points: list[int],
    threshold_ms: int = 80,
) -> tuple[int, int | None]:
    """Snap either start edge or end edge to nearest snap point; return (snapped_start, guide_ms)."""
    start_ms = max(0, int(start_ms))
    if not points or threshold_ms <= 0:
        return start_ms, None
    end_ms = start_ms + max(1, int(duration_ms))

    nearest_start = min(points, key=lambda p: abs(p - start_ms))
    dist_start = abs(nearest_start - start_ms)

    nearest_end = min(points, key=lambda p: abs(p - end_ms))
    dist_end = abs(nearest_end - end_ms)

    if dist_start <= threshold_ms and dist_start <= dist_end:
        return max(0, nearest_start), nearest_start
    if dist_end <= threshold_ms:
        return max(0, nearest_end - duration_ms), nearest_end
    return start_ms, None
