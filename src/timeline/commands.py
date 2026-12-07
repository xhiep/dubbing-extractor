"""Undoable timeline commands and command stack."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .autofit import AutofitResult, PackResult, autofit_track, pack_left
from .model import (
    MIN_CLIP_DURATION_MS, MIN_SUBTITLE_DURATION_MS, SPEED_MAX_HARD, SPEED_MIN_HARD, Clip, Marker, Project, SubtitleItem, Track,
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
        # U6e: ảnh chụp phần không được đổi (câu chưa có giọng); lệnh nào làm nó đổi thì bị huỷ.
        self.guard: Callable[[], object] | None = None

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
        before = self.guard() if self.guard else None
        command.apply()
        if self.guard and self.guard() != before:
            command.revert()
            return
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
        voice_text=clip.voice_text,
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


def make_edit_clip_command(clip: Clip, linked_sub: SubtitleItem | None = None, **changes) -> Command:
    old = {
        "start_ms": clip.start_ms,
        "speed": clip.speed,
        "volume": clip.volume,
        "mute": clip.mute,
        "text": clip.text,
        "target_start_ms": clip.target_start_ms,
        "target_end_ms": clip.target_end_ms,
        "sub_text": linked_sub.text if linked_sub is not None else None,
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
            if linked_sub is not None:
                linked_sub.text = str(changes["text"])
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
        if linked_sub is not None and old["sub_text"] is not None:
            linked_sub.text = old["sub_text"]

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


def make_pack_left_command(
    track: Track,
    anchor_clip_id: int | None,
    min_gap_ms: int = 40,
    result_out: list[PackResult] | None = None,
) -> Command:
    snapshot: list[tuple[Clip, int]] = []

    def _apply() -> None:
        # Chụp lúc chạy (không phải lúc tạo lệnh) để redo/undo đúng cả khi người dùng kéo thêm giữa chừng.
        snapshot[:] = [(c, c.start_ms) for c in track.clips]
        res = pack_left(track.clips, anchor_clip_id=anchor_clip_id, min_gap_ms=min_gap_ms)
        if result_out is not None:
            result_out.clear()
            result_out.append(res)

    def _revert() -> None:
        for clip, start_ms in snapshot:
            clip.start_ms = start_ms

    return Command(_apply, _revert, description="Dồn giọng về trái")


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



def _find_clip_for_sub(project: Project, clip_id: int | None) -> Clip | None:
    if clip_id is None:
        return None
    for track in project.tracks:
        clip = track.clip_by_id(clip_id)
        if clip is not None:
            return clip
    return None


def _resolve_subtitle_overlaps(subtitles: list[SubtitleItem], priority_ids: set[int]) -> None:
    """Push overlapping later subtitles forward on S1 while preserving durations."""
    ordered = sorted(subtitles, key=lambda s: (s.start_ms, 0 if s.id in priority_ids else 1, s.id))
    cursor = 0
    for idx, sub in enumerate(ordered):
        dur = sub.duration_ms
        if idx > 0 and sub.start_ms < cursor:
            sub.start_ms = cursor
            sub.end_ms = sub.start_ms + dur
        cursor = sub.end_ms


def make_move_subtitles_command(
    project: Project,
    sub_ids: list[int] | set[int],
    delta_ms: int,
    ripple: bool = False,
    prevent_overlap: bool = True,
) -> Command:
    id_set = set(sub_ids)
    before = {s.id: (s.start_ms, s.end_ms) for s in project.subtitles}
    min_start = min((s.start_ms for s in project.subtitles if s.id in id_set), default=0)
    clamped_delta = max(-min_start, int(delta_ms))
    affected = set(id_set)
    if ripple and id_set:
        pivot = min_start
        for sub in project.subtitles:
            if sub.start_ms >= pivot:
                affected.add(sub.id)
        min_affected = min((s.start_ms for s in project.subtitles if s.id in affected), default=0)
        clamped_delta = max(-min_affected, clamped_delta)
        if prevent_overlap and clamped_delta < 0:
            prev_end = max((s.end_ms for s in project.subtitles if s.id not in affected and s.end_ms <= pivot), default=0)
            clamped_delta = max(prev_end - pivot, clamped_delta)

    def _apply() -> None:
        for sub in project.subtitles:
            if sub.id in affected:
                s0, e0 = before[sub.id]
                dur = max(MIN_SUBTITLE_DURATION_MS, e0 - s0)
                sub.start_ms = max(0, s0 + clamped_delta)
                sub.end_ms = sub.start_ms + dur
        if prevent_overlap:
            _resolve_subtitle_overlaps(project.subtitles, affected)

    def _revert() -> None:
        for sub in project.subtitles:
            if sub.id in before:
                sub.start_ms, sub.end_ms = before[sub.id]

    return Command(_apply, _revert, description="Di chuyển phụ đề")


def compute_sub_trim_left(
    project: Project,
    sub: SubtitleItem,
    new_start_ms: int,
    prevent_overlap: bool = True,
) -> tuple[int, int]:
    """Return clamped (start_ms, end_ms) when trimming subtitle left edge."""
    max_start = sub.end_ms - MIN_SUBTITLE_DURATION_MS
    min_start = 0
    if prevent_overlap:
        for other in project.subtitles:
            if other.id != sub.id and other.end_ms <= sub.start_ms:
                min_start = max(min_start, other.end_ms)
    clamped = max(min_start, min(max_start, int(new_start_ms)))
    return clamped, sub.end_ms


def compute_sub_trim_right(
    project: Project,
    sub: SubtitleItem,
    new_end_ms: int,
    prevent_overlap: bool = True,
) -> tuple[int, int]:
    """Return clamped (start_ms, end_ms) when trimming subtitle right edge."""
    min_end = sub.start_ms + MIN_SUBTITLE_DURATION_MS
    clamped = max(min_end, int(new_end_ms))
    if prevent_overlap:
        for other in project.subtitles:
            if other.id != sub.id and other.start_ms >= sub.end_ms:
                clamped = min(clamped, max(min_end, other.start_ms))
    return sub.start_ms, clamped


def make_trim_subtitle_command(
    project: Project,
    sub: SubtitleItem,
    new_start_ms: int,
    new_end_ms: int,
    prevent_overlap: bool = True,
) -> Command:
    old_start = sub.start_ms
    old_end = sub.end_ms
    ns = max(0, int(new_start_ms))
    ne = max(0, int(new_end_ms))
    if ns != old_start:
        ns, _ = compute_sub_trim_left(project, sub, ns, prevent_overlap=prevent_overlap)
    if ne != old_end:
        _, ne = compute_sub_trim_right(project, sub, ne, prevent_overlap=prevent_overlap)
    if ne - ns < MIN_SUBTITLE_DURATION_MS:
        if ns != old_start and ne == old_end:
            ns = max(0, ne - MIN_SUBTITLE_DURATION_MS)
        else:
            ne = ns + MIN_SUBTITLE_DURATION_MS

    def _set(s: int, e: int) -> None:
        sub.start_ms = max(0, int(s))
        sub.end_ms = max(sub.start_ms + MIN_SUBTITLE_DURATION_MS, int(e))

    return Command(
        lambda: _set(ns, ne),
        lambda: _set(old_start, old_end),
        description=f"Trim phụ đề #{sub.id}",
    )


def make_edit_subtitle_command(project: Project, sub: SubtitleItem, **changes) -> Command:
    linked_clip = _find_clip_for_sub(project, sub.clip_id)
    old = {
        "start_ms": sub.start_ms,
        "end_ms": sub.end_ms,
        "text": sub.text,
        "clip_text": linked_clip.text if linked_clip is not None else None,
    }

    def _apply() -> None:
        ns = max(0, int(changes.get("start_ms", sub.start_ms)))
        ne = max(ns + MIN_SUBTITLE_DURATION_MS, int(changes.get("end_ms", sub.end_ms)))
        sub.start_ms = ns
        sub.end_ms = ne
        if "text" in changes:
            sub.text = str(changes["text"])
            if linked_clip is not None:
                linked_clip.text = str(changes["text"])

    def _revert() -> None:
        sub.start_ms = old["start_ms"]
        sub.end_ms = old["end_ms"]
        sub.text = old["text"]
        if linked_clip is not None and old["clip_text"] is not None:
            linked_clip.text = old["clip_text"]

    return Command(_apply, _revert, description=f"Sửa phụ đề #{sub.id}")


def make_split_subtitle_command(project: Project, sub_id: int, split_ms: int) -> Command | None:
    sub = project.subtitle_by_id(sub_id)
    if not sub:
        return None
    split_ms = int(split_ms)
    if split_ms < sub.start_ms + MIN_SUBTITLE_DURATION_MS or split_ms > sub.end_ms - MIN_SUBTITLE_DURATION_MS:
        return None

    idx = project.subtitles.index(sub)
    left_sub = SubtitleItem(
        id=sub.id,
        start_ms=sub.start_ms,
        end_ms=split_ms,
        text=sub.text,
        clip_id=sub.clip_id,
    )
    right_sub = SubtitleItem(
        id=project.next_subtitle_id(),
        start_ms=split_ms,
        end_ms=sub.end_ms,
        text=sub.text,
        clip_id=None,
    )

    def _apply() -> None:
        if sub in project.subtitles:
            pos = project.subtitles.index(sub)
            project.subtitles[pos:pos + 1] = [left_sub, right_sub]

    def _revert() -> None:
        if left_sub in project.subtitles:
            pos = project.subtitles.index(left_sub)
            end = pos + (2 if pos + 1 < len(project.subtitles) and project.subtitles[pos + 1] is right_sub else 1)
            project.subtitles[pos:end] = [sub]
        else:
            project.subtitles.insert(min(idx, len(project.subtitles)), sub)

    return Command(_apply, _revert, description=f"Tách phụ đề #{sub.id}")


def make_add_subtitle_command(
    project: Project,
    start_ms: int,
    end_ms: int,
    text: str = "",
    out: list | None = None,
) -> Command:
    """Thêm một phụ đề mới (chưa gắn clip giọng) vào S1; có undo/redo.

    ``out`` (nếu truyền) nhận phụ đề vừa tạo để giao diện chọn nó. Id lấy lúc chạy lệnh nên
    redo sau undo vẫn dùng đúng id cũ.
    """
    start = max(0, int(start_ms))
    end = max(start + MIN_SUBTITLE_DURATION_MS, int(end_ms))
    holder: dict = {}

    def _apply() -> None:
        sub = holder.get("sub")
        if sub is None:
            sub = SubtitleItem(id=project.next_subtitle_id(), start_ms=start, end_ms=end, text=text, clip_id=None)
            holder["sub"] = sub
        if sub not in project.subtitles:
            project.subtitles.append(sub)
        if out is not None:
            out[:] = [sub]

    def _revert() -> None:
        sub = holder.get("sub")
        if sub is not None and sub in project.subtitles:
            project.subtitles.remove(sub)

    return Command(_apply, _revert, description="Thêm phụ đề")


def make_add_subtitles_command(project: Project, rows: list[dict], out: list | None = None) -> Command | None:
    """Thêm nhiều phụ đề cùng lúc (kết quả nhận diện lại một khoảng) bằng MỘT bước hoàn tác.

    ``rows``: các dict ``{start_ms, end_ms, text}``. Không có dòng nào thì trả ``None``.
    """
    if not rows:
        return None
    holder: dict = {}

    def _apply() -> None:
        subs = holder.get("subs")
        if subs is None:
            subs = []
            next_id = project.next_subtitle_id()
            for row in rows:
                subs.append(SubtitleItem(id=next_id, start_ms=row["start_ms"], end_ms=row["end_ms"],
                                         text=row.get("text", ""), clip_id=None))
                next_id += 1
            holder["subs"] = subs
        for sub in subs:
            if sub not in project.subtitles:
                project.subtitles.append(sub)
        if out is not None:
            out[:] = list(subs)

    def _revert() -> None:
        for sub in holder.get("subs", []):
            if sub in project.subtitles:
                project.subtitles.remove(sub)

    return Command(_apply, _revert, description=f"Thêm {len(rows)} phụ đề nhận diện lại")


def make_attach_voice_clip_command(
    project: Project,
    sub_id: int,
    raw_audio: str,
    raw_duration_ms: int,
    voice_text: str = "",
    out: list | None = None,
    trim_in_ms: int = 0,
    trim_out_ms: int = 0,
) -> Command | None:
    """Tạo clip giọng (A2) cho phụ đề CHƯA có giọng và gắn nó vào phụ đề đó; có undo/redo.

    Clip bắt đầu đúng chỗ phụ đề, cửa sổ mục tiêu (``target_*``) = cửa sổ phụ đề. Trả ``None`` nếu
    không có phụ đề đó hoặc phụ đề đã gắn một clip còn tồn tại (khi đó dùng 'Tạo lại giọng' thường).
    """
    sub = project.subtitle_by_id(sub_id)
    if sub is None:
        return None
    if _find_clip_for_sub(project, sub.clip_id) is not None:
        return None
    track = project.dub_track
    old_clip_id = sub.clip_id
    holder: dict = {}

    def _apply() -> None:
        clip = holder.get("clip")
        if clip is None:
            clip = Clip(
                id=track.next_clip_id(),
                raw_audio=raw_audio,
                start_ms=sub.start_ms,
                raw_duration_ms=raw_duration_ms,
                trim_in_ms=trim_in_ms,
                trim_out_ms=trim_out_ms,
                target_start_ms=sub.start_ms,
                target_end_ms=sub.end_ms,
                text=sub.text,
                voice_text=voice_text,
            )
            holder["clip"] = clip
        if clip not in track.clips:
            track.clips.append(clip)
        sub.clip_id = clip.id
        if out is not None:
            out[:] = [clip]

    def _revert() -> None:
        clip = holder.get("clip")
        if clip is not None and clip in track.clips:
            track.clips.remove(clip)
        sub.clip_id = old_clip_id

    return Command(_apply, _revert, description=f"Tạo giọng cho phụ đề #{sub.id}")


def make_delete_subtitles_command(project: Project, sub_ids: list[int] | set[int]) -> Command | None:
    id_set = set(sub_ids)
    removed = [(idx, sub) for idx, sub in enumerate(project.subtitles) if sub.id in id_set]
    if not removed:
        return None

    def _apply() -> None:
        project.subtitles[:] = [s for s in project.subtitles if s.id not in id_set]

    def _revert() -> None:
        for idx, sub in removed:
            project.subtitles.insert(min(idx, len(project.subtitles)), sub)

    return Command(_apply, _revert, description=f"Xóa {len(removed)} phụ đề")
