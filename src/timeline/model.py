"""Pure-Python timeline domain model (v2) and v1->v2 migration."""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .video_speed import clamp_video_speed

SPEED_MIN_SAFE = 0.85
SPEED_MAX_SAFE = 1.30
SPEED_MIN_HARD = 0.25
SPEED_MAX_HARD = 4.0
MIN_CLIP_DURATION_MS = 40
MIN_SUBTITLE_DURATION_MS = 100


def sec_to_ms(value: Any) -> int:
    return max(0, int(round(float(value) * 1000.0)))


def ms_to_sec(ms: int) -> float:
    return max(0, int(ms)) / 1000.0


def format_ms_timecode(ms: int) -> str:
    ms = max(0, int(ms))
    minutes, rem = divmod(ms, 60_000)
    return f"{minutes:02d}:{rem // 1000:02d}.{rem % 1000:03d}"


@dataclass
class Clip:
    id: int
    raw_audio: str
    start_ms: int
    raw_duration_ms: int
    speed: float = 1.0
    volume: float = 1.0
    mute: bool = False
    trim_in_ms: int = 0
    trim_out_ms: int = 0
    target_start_ms: int | None = None
    target_end_ms: int | None = None
    text: str = ""
    voice_text: str = ""  # chữ đã dùng để tạo raw_audio; "" = không rõ (timeline cũ)

    def __post_init__(self) -> None:
        self.id = int(self.id)
        self.start_ms = max(0, int(self.start_ms))
        self.raw_duration_ms = max(1, int(self.raw_duration_ms))
        self.speed = max(SPEED_MIN_HARD, min(SPEED_MAX_HARD, float(self.speed)))
        self.volume = max(0.0, min(3.0, float(self.volume)))
        self.mute = bool(self.mute)
        self.trim_in_ms = max(0, int(self.trim_in_ms))
        self.trim_out_ms = max(0, int(self.trim_out_ms))
        if self.trim_in_ms + self.trim_out_ms >= self.raw_duration_ms:
            self.trim_in_ms = min(self.trim_in_ms, max(0, self.raw_duration_ms - 1))
            self.trim_out_ms = min(self.trim_out_ms, max(0, self.raw_duration_ms - 1 - self.trim_in_ms))
        if self.target_start_ms is None:
            self.target_start_ms = self.start_ms
        else:
            self.target_start_ms = max(0, int(self.target_start_ms))
        if self.target_end_ms is None:
            self.target_end_ms = self.target_start_ms + self.duration_ms
        else:
            self.target_end_ms = max(self.target_start_ms + 1, int(self.target_end_ms))

    @property
    def trimmed_raw_ms(self) -> int:
        return max(1, self.raw_duration_ms - self.trim_in_ms - self.trim_out_ms)

    @property
    def duration_ms(self) -> int:
        return max(MIN_CLIP_DURATION_MS, int(round(self.trimmed_raw_ms / self.speed)))

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    @property
    def target_duration_ms(self) -> int:
        return max(1, int(self.target_end_ms) - int(self.target_start_ms))

    @property
    def overflows_target(self) -> bool:
        return self.end_ms > int(self.target_end_ms) or self.start_ms < int(self.target_start_ms)

    @property
    def voice_stale(self) -> bool:
        """Chữ đã đổi so với chữ mà giọng đang đọc (bỏ qua khác biệt khoảng trắng)."""
        return bool(self.voice_text) and self.voice_text.split() != self.text.split()

    @property
    def speed_warning(self) -> bool:
        return self.speed < SPEED_MIN_SAFE or self.speed > SPEED_MAX_SAFE

    def clone(self) -> "Clip":
        return Clip(
            id=self.id,
            raw_audio=self.raw_audio,
            start_ms=self.start_ms,
            raw_duration_ms=self.raw_duration_ms,
            speed=self.speed,
            volume=self.volume,
            mute=self.mute,
            trim_in_ms=self.trim_in_ms,
            trim_out_ms=self.trim_out_ms,
            target_start_ms=self.target_start_ms,
            target_end_ms=self.target_end_ms,
            text=self.text,
            voice_text=self.voice_text,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "raw_audio": self.raw_audio,
            "start_ms": self.start_ms,
            "raw_duration_ms": self.raw_duration_ms,
            "speed": round(self.speed, 4),
            "volume": round(self.volume, 3),
            "mute": self.mute,
            "target": {
                "start_ms": int(self.target_start_ms),
                "end_ms": int(self.target_end_ms),
            },
            "text": self.text,
        }
        if self.voice_text:
            payload["voice_text"] = self.voice_text
        if self.trim_in_ms:
            payload["trim_in_ms"] = self.trim_in_ms
        if self.trim_out_ms:
            payload["trim_out_ms"] = self.trim_out_ms
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any], default_id: int = 1) -> "Clip":
        target = raw.get("target") or {}
        start_ms = int(raw.get("start_ms", target.get("start_ms", 0)))
        t_start = target.get("start_ms", start_ms)
        t_end = target.get("end_ms")
        raw_dur = int(raw.get("raw_duration_ms", 1))
        speed = float(raw.get("speed", 1.0))
        if t_end is None:
            t_end = int(t_start) + max(MIN_CLIP_DURATION_MS, int(round(raw_dur / max(SPEED_MIN_HARD, speed))))
        return cls(
            id=int(raw.get("id", default_id)),
            raw_audio=str(raw.get("raw_audio", "")),
            start_ms=start_ms,
            raw_duration_ms=raw_dur,
            speed=speed,
            volume=float(raw.get("volume", 1.0)),
            mute=bool(raw.get("mute", False)),
            trim_in_ms=int(raw.get("trim_in_ms", 0)),
            trim_out_ms=int(raw.get("trim_out_ms", 0)),
            target_start_ms=int(t_start),
            target_end_ms=int(t_end),
            text=str(raw.get("text", "")),
            voice_text=str(raw.get("voice_text", "")),
        )


@dataclass
class Track:
    id: str
    type: str
    clips: list[Clip] = field(default_factory=list)
    mute: bool = False
    solo: bool = False
    # Không lưu ra file. Đặt khi sửa bản dở để mảnh tách không trùng số với câu sắp được tạo giọng.
    id_floor: int = 0

    def clip_by_id(self, clip_id: int) -> Clip | None:
        for clip in self.clips:
            if clip.id == clip_id:
                return clip
        return None

    def next_clip_id(self) -> int:
        return max(self.id_floor, max((clip.id for clip in self.clips), default=0)) + 1

    def sorted_clips(self) -> list[Clip]:
        return sorted(self.clips, key=lambda c: (c.start_ms, c.id))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "mute": self.mute,
            "solo": self.solo,
            "clips": [c.to_dict() for c in self.clips],
        }


@dataclass
class Marker:
    time_ms: int
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"time_ms": int(self.time_ms), "label": self.label}


@dataclass
class SubtitleItem:
    id: int
    start_ms: int
    end_ms: int
    text: str = ""
    clip_id: int | None = None

    def __post_init__(self) -> None:
        self.id = int(self.id)
        self.start_ms = max(0, int(self.start_ms))
        self.end_ms = max(self.start_ms + MIN_SUBTITLE_DURATION_MS, int(self.end_ms))
        self.text = str(self.text or "")
        self.clip_id = int(self.clip_id) if self.clip_id is not None else None

    @property
    def duration_ms(self) -> int:
        return max(MIN_SUBTITLE_DURATION_MS, self.end_ms - self.start_ms)

    def clone(self) -> "SubtitleItem":
        return SubtitleItem(
            id=self.id,
            start_ms=self.start_ms,
            end_ms=self.end_ms,
            text=self.text,
            clip_id=self.clip_id,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
        }
        if self.clip_id is not None:
            payload["clip_id"] = self.clip_id
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any], default_id: int = 1) -> "SubtitleItem":
        start_ms = max(0, int(raw.get("start_ms", 0)))
        end_ms = max(start_ms + MIN_SUBTITLE_DURATION_MS, int(raw.get("end_ms", start_ms + MIN_SUBTITLE_DURATION_MS)))
        clip_raw = raw.get("clip_id")
        return cls(
            id=int(raw.get("id", default_id)),
            start_ms=start_ms,
            end_ms=end_ms,
            text=str(raw.get("text", "")),
            clip_id=int(clip_raw) if clip_raw is not None else None,
        )


def derive_subtitles_from_clips(clips: Iterable[Clip]) -> list[SubtitleItem]:
    """Seed S1 subtitles from dub clips' original target windows without mutating Clip.target_*."""
    ordered = sorted(
        clips,
        key=lambda c: (int(c.target_start_ms if c.target_start_ms is not None else c.start_ms), c.id),
    )
    items: list[SubtitleItem] = []
    used_ids: set[int] = set()
    next_id = 1
    for clip in ordered:
        sub_id = clip.id if clip.id > 0 and clip.id not in used_ids else next_id
        while sub_id in used_ids:
            sub_id += 1
        used_ids.add(sub_id)
        next_id = max(next_id, sub_id + 1)
        start_ms = max(0, int(clip.target_start_ms if clip.target_start_ms is not None else clip.start_ms))
        raw_end = int(clip.target_end_ms if clip.target_end_ms is not None else clip.end_ms)
        end_ms = max(start_ms + MIN_SUBTITLE_DURATION_MS, raw_end)
        items.append(
            SubtitleItem(
                id=sub_id,
                start_ms=start_ms,
                end_ms=end_ms,
                text=clip.text,
                clip_id=clip.id,
            )
        )
    return items


@dataclass
class Project:
    video: str
    fps: float = 30.0
    audio_track: str = ""
    source_volume: float = 0.0
    music_volume: float = 0.0
    dub_volume: float = 1.0
    ducking: bool = False
    tracks: list[Track] = field(default_factory=list)
    subtitles: list[SubtitleItem] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    scene_cuts: list[int] = field(default_factory=list)
    # Tốc độ hình + âm thanh gốc chỉnh trong tab Biên tập (xem timeline/video_speed.py).
    # None = chưa chỉnh: dùng video nền như đang có (hành vi cũ), không ghi khoá này ra file.
    video_speed: float | None = None

    @property
    def dub_track(self) -> Track:
        for track in self.tracks:
            if track.type == "dub":
                return track
        track = Track(id="A2", type="dub", clips=[])
        self.tracks.append(track)
        return track

    def audible_dub_tracks(self) -> list[Track]:
        dub_tracks = [t for t in self.tracks if t.type == "dub"]
        if any(t.solo for t in dub_tracks):
            return [t for t in dub_tracks if t.solo and not t.mute]
        return [t for t in dub_tracks if not t.mute]

    def subtitle_by_id(self, sub_id: int) -> SubtitleItem | None:
        for sub in self.subtitles:
            if sub.id == sub_id:
                return sub
        return None

    def subtitle_for_clip(self, clip_id: int) -> SubtitleItem | None:
        for sub in self.subtitles:
            if sub.clip_id == clip_id:
                return sub
        return None

    def next_subtitle_id(self) -> int:
        return max((sub.id for sub in self.subtitles), default=0) + 1

    def sorted_subtitles(self) -> list[SubtitleItem]:
        return sorted(self.subtitles, key=lambda s: (s.start_ms, s.id))

    def duration_ms(self, video_duration_ms: int = 0) -> int:
        clip_end = max((c.end_ms for t in self.tracks for c in t.clips), default=0)
        target_end = max((int(c.target_end_ms or 0) for t in self.tracks for c in t.clips), default=0)
        sub_end = max((s.end_ms for s in self.subtitles), default=0)
        return max(1, int(video_duration_ms), clip_end, target_end, sub_end)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Project":
        v2 = migrate_v1_dict(data)
        tracks: list[Track] = []
        for raw_track in v2.get("tracks", []):
            clips = [
                Clip.from_dict(raw_clip, default_id=idx + 1)
                for idx, raw_clip in enumerate(raw_track.get("clips", []))
            ]
            tracks.append(
                Track(
                    id=str(raw_track.get("id", "A2")),
                    type=str(raw_track.get("type", "dub")),
                    clips=clips,
                    mute=bool(raw_track.get("mute", False)),
                    solo=bool(raw_track.get("solo", False)),
                )
            )
        if not tracks:
            tracks.append(Track(id="A2", type="dub", clips=[]))
        if "subtitles" in v2 and v2.get("subtitles") is not None:
            subtitles = [
                SubtitleItem.from_dict(raw_sub, default_id=idx + 1)
                for idx, raw_sub in enumerate(v2.get("subtitles", []))
            ]
        else:
            dub_clips = [c for t in tracks if t.type == "dub" for c in t.clips]
            if not dub_clips:
                dub_clips = [c for t in tracks for c in t.clips]
            subtitles = derive_subtitles_from_clips(dub_clips)
        markers = [
            Marker(time_ms=max(0, int(m.get("time_ms", 0))), label=str(m.get("label", "")))
            for m in v2.get("markers", [])
        ]
        scene_cuts = sorted({max(0, int(ms)) for ms in v2.get("scene_cuts", [])})
        return cls(
            video=str(v2.get("video", "")),
            fps=max(1.0, float(v2.get("fps", 30.0))),
            audio_track=str(v2.get("audio_track", "")),
            source_volume=max(0.0, min(1.0, float(v2.get("source_volume", 0.0)))),
            music_volume=max(0.0, min(1.5, float(v2.get("music_volume", 0.0)))),
            dub_volume=max(0.0, min(3.0, float(v2.get("dub_volume", 1.0)))),
            ducking=bool(v2.get("ducking", False)),
            tracks=tracks,
            subtitles=subtitles,
            markers=markers,
            scene_cuts=scene_cuts,
            video_speed=None if v2.get("video_speed") is None else clamp_video_speed(v2.get("video_speed")),
        )

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": 2,
            "video": self.video,
            "fps": self.fps,
            "audio_track": self.audio_track,
            "source_volume": round(self.source_volume, 3),
            "music_volume": round(self.music_volume, 3),
            "dub_volume": round(self.dub_volume, 3),
            "ducking": self.ducking,
            "tracks": [t.to_dict() for t in self.tracks],
            "subtitles": [s.to_dict() for s in self.subtitles],
            "markers": [m.to_dict() for m in self.markers],
            "scene_cuts": list(self.scene_cuts),
        }
        if self.video_speed is not None:
            data["video_speed"] = clamp_video_speed(self.video_speed)
        return data


def migrate_v1_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Migrate dub_timeline.json v1 -> v2 in memory (idempotent on v2)."""
    if int(data.get("version", 1)) >= 2 or "tracks" in data:
        return data
    clips: list[dict[str, Any]] = []
    for idx, entry in enumerate(data.get("entries", []), start=1):
        start_ms = sec_to_ms(entry.get("start", 0))
        end_ms = max(start_ms + MIN_CLIP_DURATION_MS, sec_to_ms(entry.get("end", 0)))
        slot_ms = max(1, end_ms - start_ms)
        raw_ms = max(1, sec_to_ms(entry.get("raw_duration", entry.get("duration", slot_ms / 1000.0))))
        speed = max(SPEED_MIN_HARD, min(SPEED_MAX_HARD, round(raw_ms / slot_ms, 4)))
        clips.append(
            {
                "id": int(entry.get("id", idx)),
                "raw_audio": str(entry.get("raw_audio", entry.get("audio", ""))),
                "start_ms": start_ms,
                "raw_duration_ms": raw_ms,
                "speed": speed,
                "volume": 1.0,
                "mute": False,
                "target": {"start_ms": start_ms, "end_ms": end_ms},
                "text": str(entry.get("text", "")),
            }
        )
    return {
        "version": 2,
        "video": str(data.get("video", "")),
        "fps": float(data.get("fps", 30.0)),
        "audio_track": str(data.get("audio_track", "")),
        "source_volume": float(data.get("source_volume", 0.0)),
        "dub_volume": float(data.get("dub_volume", 1.0)),
        "ducking": bool(data.get("ducking", False)),
        "tracks": [{"id": "A2", "type": "dub", "mute": False, "solo": False, "clips": clips}],
        "markers": [],
        "scene_cuts": [],
    }


def load_project(path: Path, backup_v1: bool = True) -> tuple[Project, bool]:
    """Load dub_timeline.json (v1 or v2). Returns (Project, was_migrated)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    was_v1 = int(raw.get("version", 1)) < 2
    if was_v1 and backup_v1:
        bak = path.with_suffix(path.suffix + ".bak")
        if not bak.exists():
            shutil.copy2(path, bak)
    project = Project.from_dict(raw)
    if was_v1 and backup_v1:
        save_project(project, path)
    return project, was_v1


def save_project(project: Project, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(project.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def find_overlapping_clip_ids(clips: list[Clip]) -> set[int]:
    """Return clip IDs that overlap another clip on the same track (yellow warning)."""
    ordered = sorted(clips, key=lambda c: (c.start_ms, c.id))
    overlaps: set[int] = set()
    for i in range(len(ordered) - 1):
        curr = ordered[i]
        nxt = ordered[i + 1]
        if curr.end_ms > nxt.start_ms:
            overlaps.add(curr.id)
            overlaps.add(nxt.id)
    return overlaps


def find_red_clip_ids(clips: list[Clip]) -> set[int]:
    """Return clip IDs whose speech exceeds their target window (red alert)."""
    return {clip.id for clip in clips if clip.overflows_target}
