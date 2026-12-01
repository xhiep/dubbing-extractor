"""Undoable timeline commands and command stack."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .autofit import AutofitResult, autofit_track
from .model import (
    MIN_CLIP_DURATION_MS, SPEED_MAX_HARD, SPEED_MIN_HARD, Clip, Marker, Project, Track,
)


@dataclass
class Command:
    apply: Callable[[], None]
    revert: Callable[[], None]
    description: str = ""


class CommandStack:
    def __init__(self, max_history: int = 200) -> None:
        self.undo_stack: list[Command] = []
        self.redo_stack: list[Command] = []
        self.max_history = max(1, int(max_history))
        self.on_change: Callable[[], None] | None = None

    @property
    def can_undo(self) -> bool:
        return bool(self.undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self.redo_stack)

    def clear(self) -> None:
        self.undo_stack.clear()
        self.redo_stack.clear()
        if self.on_change:
            self.on_change()

    def execute(self, command: Command) -> None:
        command.apply()
        self.undo_stack.append(command)
        if len(self.undo_stack) > self.max_history:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        if self.on_change:
            self.on_change()

    def undo(self) -> Command | None:
        if not self.undo_stack:
            return None
        command = self.undo_stack.pop()
        command.revert()
        self.redo_stack.append(command)
        if self.on_change:
            self.on_change()
        return command

    def redo(self) -> Command | None:
        if not self.redo_stack:
            return None
        command = self.redo_stack.pop()
        command.apply()
        self.undo_stack.append(command)
        if self.on_change:
            self.on_change()
        return command


def make_move_clips_command(
    track: Track,
    clip_ids: list[int] | set[int],
    delta_ms: int,
    ripple: bool = False,
) -> Command:
    id_set = set(clip_ids)
    before = {c.id: c.start_ms for c in track.clips}
    min_start = min((c.start_ms for c in track.clips if c.id in id_set), default=0)
    clamped_delta = max(-min_start, int(delta_ms))
    affected = set(id_set)
    if ripple and id_set:
        pivot = min_start
        for clip in track.clips:
            if clip.start_ms >= pivot:
                affected.add(clip.id)
        min_affected = min((c.start_ms for c in track.clips if c.id in affected), default=0)
        clamped_delta = max(-min_affected, clamped_delta)

    def _apply() -> None:
        for clip in track.clips:
            if clip.id in affected:
                clip.start_ms = max(0, before[clip.id] + clamped_delta)

    def _revert() -> None:
        for clip in track.clips:
            if clip.id in affected:
                clip.start_ms = before[clip.id]

    return Command(_apply, _revert, description="Di chuyển clip")


def make_trim_clip_command(
    clip: Clip,
    old_start_ms: int,
    old_trim_in_ms: int,
    old_trim_out_ms: int,
    new_start_ms: int,
    new_trim_in_ms: int,
    new_trim_out_ms: int,
) -> Command:
    def _set(s: int, ti: int, to: int) -> None:
        clip.start_ms = max(0, int(s))
        clip.trim_in_ms = max(0, int(ti))
        clip.trim_out_ms = max(0, int(to))

    return Command(
        lambda: _set(new_start_ms, new_trim_in_ms, new_trim_out_ms),
        lambda: _set(old_start_ms, old_trim_in_ms, old_trim_out_ms),
        description=f"Trim clip #{clip.id}",
    )


def compute_trim_left(clip: Clip, new_start_ms: int) -> tuple[int, int, int]:
    """Return (start_ms, trim_in_ms, trim_out_ms) when dragging left edge."""
    new_start_ms = max(0, int(new_start_ms))
    delta_timeline = new_start_ms - clip.start_ms
    delta_raw = int(round(delta_timeline * clip.speed))
    max_trim_in = max(0, clip.raw_duration_ms - clip.trim_out_ms - int(round(MIN_CLIP_DURATION_MS * clip.speed)))
    new_trim_in = max(0, min(max_trim_in, clip.trim_in_ms + delta_raw))
    actual_raw_delta = new_trim_in - clip.trim_in_ms
    actual_start = max(0, clip.start_ms + int(round(actual_raw_delta / clip.speed)))
    return actual_start, new_trim_in, clip.trim_out_ms


def compute_trim_right(clip: Clip, new_end_ms: int) -> tuple[int, int, int]:
    """Return (start_ms, trim_in_ms, trim_out_ms) when dragging right edge."""
    min_end = clip.start_ms + MIN_CLIP_DURATION_MS
    target_end = max(min_end, int(new_end_ms))
    desired_dur = target_end - clip.start_ms
    desired_raw = int(round(desired_dur * clip.speed))
    max_raw = max(1, clip.raw_duration_ms - clip.trim_in_ms)
    clamped_raw = max(int(round(MIN_CLIP_DURATION_MS * clip.speed)), min(max_raw, desired_raw))
    new_trim_out = max(0, clip.raw_duration_ms - clip.trim_in_ms - clamped_raw)
    return clip.start_ms, clip.trim_in_ms, new_trim_out


def make_split_clip_command(track: Track, clip_id: int, split_ms: int) -> Command | None:
    clip = track.clip_by_id(clip_id)
    if not clip:
        return None
    if split_ms <= clip.start_ms + MIN_CLIP_DURATION_MS or split_ms >= clip.end_ms - MIN_CLIP_DURATION_MS:
        return None

    idx = track.clips.index(clip)
    original = clip.clone()
    left_dur_ms = split_ms - clip.start_ms
    left_raw_ms = max(1, int(round(left_dur_ms * clip.speed)))
    right_trim_in = clip.trim_in_ms + left_raw_ms
    left_trim_out = clip.raw_duration_ms - right_trim_in
    if right_trim_in >= clip.raw_duration_ms - clip.trim_out_ms or left_trim_out < 0:
        return None

    left_clip = clip.clone()
    left_clip.trim_out_ms = left_trim_out
    left_clip.target_end_ms = max(left_clip.target_start_ms + 1, min(int(clip.target_end_ms), split_ms))

    right_clip = Clip(
        id=track.next_clip_id(),
        raw_audio=clip.raw_audio,
        start_ms=split_ms,
        raw_duration_ms=clip.raw_duration_ms,
        speed=clip.speed,
        volume=clip.volume,
        mute=clip.mute,
        trim_in_ms=right_trim_in,
        trim_out_ms=clip.trim_out_ms,
        target_start_ms=max(int(clip.target_start_ms), split_ms),
        target_end_ms=max(max(int(clip.target_start_ms), split_ms) + 1, int(clip.target_end_ms)),
        text=clip.text,
    )

    def _apply() -> None:
        if clip in track.clips:
            pos = track.clips.index(clip)
            track.clips[pos:pos + 1] = [left_clip, right_clip]

    def _revert() -> None:
        if left_clip in track.clips:
            pos = track.clips.index(left_clip)
            end = pos + (2 if pos + 1 < len(track.clips) and track.clips[pos + 1] is right_clip else 1)
            track.clips[pos:end] = [clip]
        else:
            track.clips.insert(min(idx, len(track.clips)), clip)
        clip.trim_in_ms = original.trim_in_ms
        clip.trim_out_ms = original.trim_out_ms
        clip.target_start_ms = original.target_start_ms
        clip.target_end_ms = original.target_end_ms

    return Command(_apply, _revert, description=f"Tách clip #{clip.id}")


def make_delete_clips_command(track: Track, clip_ids: list[int] | set[int]) -> Command | None:
    id_set = set(clip_ids)
    removed = [(idx, clip) for idx, clip in enumerate(track.clips) if clip.id in id_set]
    if not removed:
        return None

    def _apply() -> None:
        track.clips[:] = [c for c in track.clips if c.id not in id_set]

    def _revert() -> None:
        for idx, clip in removed:
            track.clips.insert(min(idx, len(track.clips)), clip)

    return Command(_apply, _revert, description=f"Xóa {len(removed)} clip")


def make_edit_clip_command(clip: Clip, **changes) -> Command:
    old = {
        "start_ms": clip.start_ms,
        "speed": clip.speed,
        "volume": clip.volume,
        "mute": clip.mute,
        "text": clip.text,
        "target_start_ms": clip.target_start_ms,
        "target_end_ms": clip.target_end_ms,
    }

    def _apply() -> None:
        if "start_ms" in changes:
            clip.start_ms = max(0, int(changes["start_ms"]))
        if "speed" in changes:
            clip.speed = max(SPEED_MIN_HARD, min(SPEED_MAX_HARD, float(changes["speed"])))
        if "volume" in changes:
            clip.volume = max(0.0, min(3.0, float(changes["volume"])))
        if "mute" in changes:
            clip.mute = bool(changes["mute"])
        if "text" in changes:
            clip.text = str(changes["text"])
        if "target_start_ms" in changes:
            clip.target_start_ms = max(0, int(changes["target_start_ms"]))
        if "target_end_ms" in changes:
            clip.target_end_ms = max(int(clip.target_start_ms) + 1, int(changes["target_end_ms"]))

    def _revert() -> None:
        clip.start_ms = old["start_ms"]
        clip.speed = old["speed"]
        clip.volume = old["volume"]
        clip.mute = old["mute"]
        clip.text = old["text"]
        clip.target_start_ms = old["target_start_ms"]
        clip.target_end_ms = old["target_end_ms"]

    return Command(_apply, _revert, description=f"Sửa clip #{clip.id}")


def make_autofit_command(
    track: Track,
    max_speed: float = 1.30,
    borrow_gap: bool = True,
    result_out: list[AutofitResult] | None = None,
) -> Command:
    snapshots = [(c, c.start_ms, c.speed) for c in track.clips]

    def _apply() -> None:
        res = autofit_track(track.clips, max_speed=max_speed, borrow_gap=borrow_gap)
        if result_out is not None:
            result_out.clear()
            result_out.append(res)

    def _revert() -> None:
        for clip, start_ms, speed in snapshots:
            clip.start_ms = start_ms
            clip.speed = speed

    return Command(_apply, _revert, description="Auto-fit timeline")


def make_add_marker_command(project: Project, time_ms: int, label: str = "") -> Command:
    marker = Marker(time_ms=max(0, int(time_ms)), label=label)

    def _apply() -> None:
        if all(m.time_ms != marker.time_ms for m in project.markers):
            project.markers.append(marker)
            project.markers.sort(key=lambda m: m.time_ms)

    def _revert() -> None:
        if marker in project.markers:
            project.markers.remove(marker)

    return Command(_apply, _revert, description="Thêm marker")
