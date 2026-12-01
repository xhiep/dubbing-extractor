from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Clip:
    id: int
    raw_audio: str
    start_ms: int
    raw_duration_ms: int
    speed: float = 1.0
    volume: float = 1.0
    mute: bool = False
    end_ms: int | None = None
    text: str = ""

    def __post_init__(self):
        self.start_ms = max(0, int(self.start_ms)); self.raw_duration_ms = max(1, int(self.raw_duration_ms))
        self.speed = max(0.01, float(self.speed)); self.volume = max(0.0, float(self.volume))
        if self.end_ms is None: self.end_ms = self.start_ms + round(self.raw_duration_ms / self.speed)
        self.end_ms = max(self.start_ms + 1, int(self.end_ms))

    @property
    def duration_ms(self): return self.end_ms - self.start_ms


@dataclass
class Track:
    id: str
    type: str
    clips: list[Clip] = field(default_factory=list)


@dataclass
class Project:
    video: str
    fps: float = 30.0
    tracks: list[Track] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict) -> "Project":
        tracks = []
        for raw_track in data.get("tracks", []):
            clips = []
            for raw in raw_track.get("clips", []):
                target = raw.get("target", {})
                clips.append(Clip(raw.get("id", len(clips) + 1), raw.get("raw_audio", ""), target.get("start_ms", raw.get("start_ms", 0)), raw.get("raw_duration_ms", 1), raw.get("speed", 1), raw.get("volume", 1), raw.get("mute", False), target.get("end_ms"), raw.get("text", "")))
            tracks.append(Track(raw_track.get("id", "A2"), raw_track.get("type", "dub"), clips))
        return cls(data.get("video", ""), float(data.get("fps", 30)), tracks)

    def to_dict(self) -> dict:
        return {"version": 2, "video": self.video, "fps": self.fps, "tracks": [{"id": t.id, "type": t.type, "clips": [{"id": c.id, "raw_audio": c.raw_audio, "start_ms": c.start_ms, "raw_duration_ms": c.raw_duration_ms, "speed": c.speed, "volume": c.volume, "mute": c.mute, "target": {"start_ms": c.start_ms, "end_ms": c.end_ms}, "text": c.text} for c in t.clips]} for t in self.tracks]}
