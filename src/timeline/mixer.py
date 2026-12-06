"""In-memory audio chunk mixer and FFmpeg atempo preview cache."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from collections import OrderedDict
from pathlib import Path

import numpy as np

from ..modules.tts.audio_dubber import _atempo_chain
from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from .model import Clip, Project


# Trần bộ nhớ cho các clip giọng đã giải mã (float32 48 kHz stereo ~ 384 KB/giây). Không có trần
# thì nghe hết video 2h (~4300 clip) sẽ giữ ~5 GB RAM; 1 GiB đủ cho ~870 clip 3 giây.
CLIP_CACHE_MAX_BYTES = 1 << 30


def _cache_key(path: Path, tag: str) -> str:
    stat = path.stat()
    raw = f"{path.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{tag}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def prepare_atempo_clip(raw_audio: Path, cache_dir: Path, speed: float) -> Path:
    """Render and cache speed-adjusted WAV using FFmpeg atempo (rounded to 0.01)."""
    speed_q = round(max(0.25, min(4.0, float(speed))), 2)
    if abs(speed_q - 1.0) < 0.01 or not raw_audio.exists():
        return raw_audio

    cache_dir.mkdir(parents=True, exist_ok=True)
    key = _cache_key(raw_audio, f"spd_{speed_q:.2f}")
    out_wav = cache_dir / f"{raw_audio.stem}_x{speed_q:.2f}_{key}.wav"
    if out_wav.exists() and out_wav.stat().st_size > 44:
        return out_wav

    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(raw_audio),
        "-filter:a", _atempo_chain(speed_q),
        "-ar", "48000",
        "-ac", "2",
        str(out_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not out_wav.exists():
        out_wav.unlink(missing_ok=True)
        return raw_audio
    return out_wav


def ensure_pcm_f32_memmap(
    media_path: Path,
    cache_dir: Path,
    sample_rate: int = 48000,
    channels: int = 2,
) -> np.memmap | None:
    """Decode full media audio track to float32 PCM file once and return read-only memmap."""
    if not media_path.exists():
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = _cache_key(media_path, f"f32_{sample_rate}_{channels}")
    f32_path = cache_dir / f"a1_{key}.f32"
    if not f32_path.exists():
        tmp = f32_path.with_suffix(".tmp")
        cmd = [
            ffmpeg_cmd(), "-y",
            "-i", str(media_path),
            "-vn",
            "-ar", str(sample_rate),
            "-ac", str(channels),
            "-f", "f32le",
            str(tmp),
        ]
        proc = subprocess.run(cmd, capture_output=True)
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            return None
        shutil.move(str(tmp), str(f32_path))

    frame_bytes = channels * 4
    total_frames = f32_path.stat().st_size // frame_bytes
    if total_frames <= 0:
        return None
    return np.memmap(f32_path, dtype=np.float32, mode="r", shape=(total_frames, channels))


def load_clip_pcm_f32(
    audio_path: Path,
    sample_rate: int = 48000,
    channels: int = 2,
) -> np.ndarray:
    """Decode an individual audio file to float32 (frames, channels)."""
    if not audio_path.exists():
        return np.zeros((0, channels), dtype=np.float32)
    cmd = [
        ffmpeg_cmd(),
        "-v", "error",
        "-i", str(audio_path),
        "-vn",
        "-ar", str(sample_rate),
        "-ac", str(channels),
        "-f", "f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        return np.zeros((0, channels), dtype=np.float32)
    raw = np.frombuffer(proc.stdout, dtype=np.float32)
    usable = (len(raw) // channels) * channels
    return raw[:usable].reshape(-1, channels).copy()


class TimelineAudioMixer:
    """Real-time chunk mixer for A1 original audio + A2 dubbed clips."""

    def __init__(
        self,
        project: Project,
        dub_dir: Path,
        cache_dir: Path,
        sample_rate: int = 48000,
        channels: int = 2,
        source_audio: np.ndarray | np.memmap | None = None,
        music_audio: np.ndarray | np.memmap | None = None,
        clip_cache_max_bytes: int = CLIP_CACHE_MAX_BYTES,
    ) -> None:
        self.project = project
        self.dub_dir = dub_dir
        self.cache_dir = cache_dir
        self.sample_rate = int(sample_rate)
        self.channels = int(channels)
        self.source_audio = source_audio
        self.music_audio = music_audio
        self._clip_cache: OrderedDict[tuple[str, float], np.ndarray] = OrderedDict()
        self._clip_cache_bytes = 0
        self._clip_cache_max_bytes = max(0, int(clip_cache_max_bytes))

    def invalidate_clip_cache(self, raw_audio: str | None = None) -> None:
        if raw_audio is None:
            self._clip_cache.clear()
            self._clip_cache_bytes = 0
        else:
            for key in [k for k in self._clip_cache if k[0] == raw_audio]:
                self._clip_cache_bytes -= self._clip_cache.pop(key).nbytes

    def get_clip_buffer(self, clip: Clip) -> np.ndarray:
        speed_q = round(clip.speed, 2)
        key = (clip.raw_audio, speed_q)
        cached = self._clip_cache.get(key)
        if cached is not None:
            self._clip_cache.move_to_end(key)
            return cached
        raw_path = self.dub_dir / clip.raw_audio
        stretched = prepare_atempo_clip(raw_path, self.cache_dir, speed_q)
        buf = load_clip_pcm_f32(stretched, self.sample_rate, self.channels)
        self._clip_cache[key] = buf
        self._clip_cache_bytes += buf.nbytes
        # LRU theo dung lượng: bỏ clip lâu chưa dùng nhất, luôn giữ lại clip vừa nạp.
        while self._clip_cache_bytes > self._clip_cache_max_bytes and len(self._clip_cache) > 1:
            _, evicted = self._clip_cache.popitem(last=False)
            self._clip_cache_bytes -= evicted.nbytes
        return buf

    def preload_clips(self) -> None:
        for track in self.project.tracks:
            if track.type != "dub":
                continue
            for clip in track.clips:
                if not clip.mute:
                    self.get_clip_buffer(clip)

    def _ms_to_frame(self, ms: int) -> int:
        return int(round(max(0, ms) * self.sample_rate / 1000.0))

    def render_chunk(self, start_frame: int, num_frames: int) -> np.ndarray:
        out = np.zeros((num_frames, self.channels), dtype=np.float32)
        if num_frames <= 0:
            return out

        end_frame = start_frame + num_frames
        dub_active_mask = np.zeros(num_frames, dtype=bool) if self.project.ducking else None

        dub_gain = float(self.project.dub_volume)
        for track in self.project.audible_dub_tracks():
            for clip in track.clips:
                if clip.mute or clip.volume <= 0.0:
                    continue
                c_start_f = self._ms_to_frame(clip.start_ms)
                c_end_f = self._ms_to_frame(clip.end_ms)
                if c_end_f <= start_frame or c_start_f >= end_frame:
                    continue

                buf = self.get_clip_buffer(clip)
                if len(buf) == 0:
                    continue
                trim_offset_f = int(round((clip.trim_in_ms / max(0.25, clip.speed)) * self.sample_rate / 1000.0))
                ov_start = max(start_frame, c_start_f)
                ov_end = min(end_frame, c_end_f)
                buf_start = trim_offset_f + (ov_start - c_start_f)
                buf_end = buf_start + (ov_end - ov_start)
                if buf_start >= len(buf):
                    continue
                if buf_end > len(buf):
                    ov_end -= (buf_end - len(buf))
                    buf_end = len(buf)
                if ov_end <= ov_start:
                    continue

                out[ov_start - start_frame:ov_end - start_frame] += buf[buf_start:buf_end] * float(clip.volume * dub_gain)
                if dub_active_mask is not None:
                    dub_active_mask[ov_start - start_frame:ov_end - start_frame] = True

        if self.source_audio is not None and self.project.source_volume > 0.0 and start_frame < len(self.source_audio):
            src_end = min(len(self.source_audio), end_frame)
            src_len = src_end - start_frame
            if src_len > 0:
                src_slice = np.array(self.source_audio[start_frame:src_end], dtype=np.float32) * float(self.project.source_volume)
                if dub_active_mask is not None:
                    duck_mult = np.where(dub_active_mask[:src_len], 0.25, 1.0)[:, None].astype(np.float32)
                    src_slice *= duck_mult
                out[:src_len] += src_slice

        if self.music_audio is not None and self.project.music_volume > 0.0 and start_frame < len(self.music_audio):
            mus_end = min(len(self.music_audio), end_frame)
            mus_len = mus_end - start_frame
            if mus_len > 0:
                mus_slice = np.array(self.music_audio[start_frame:mus_end], dtype=np.float32) * float(self.project.music_volume)
                if dub_active_mask is not None:
                    duck_mult = np.where(dub_active_mask[:mus_len], 0.65, 1.0)[:, None].astype(np.float32)
                    mus_slice *= duck_mult
                out[:mus_len] += mus_slice

        return np.clip(out, -1.0, 1.0)
