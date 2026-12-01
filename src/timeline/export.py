"""Timeline v2 export helpers: FFmpeg command construction, SRT generation, duration check."""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..modules.transcription.srt_generator import write_srt
from ..modules.tts.audio_dubber import _atempo_chain, _build_dub_track, _mux_dubbed_video
from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd, ffprobe_cmd, probe_duration
from .model import Clip, Project


@dataclass
class ExportClipPlan:
    clip_id: int
    raw_audio: Path
    fitted_audio: Path
    start_sec: float
    trim_in_sec: float
    trimmed_raw_sec: float
    speed: float
    volume: float
    text: str


def build_export_plans(project: Project, dub_dir: Path) -> list[ExportClipPlan]:
    """Build deterministic export clip plans from audible v2 tracks."""
    plans: list[ExportClipPlan] = []
    for track in project.audible_dub_tracks():
        for clip in track.sorted_clips():
            if clip.mute or clip.volume <= 0.0:
                continue
            raw_path = dub_dir / clip.raw_audio
            fitted_path = dub_dir / f"seg_{clip.id:04d}_edit.wav"
            plans.append(
                ExportClipPlan(
                    clip_id=clip.id,
                    raw_audio=raw_path,
                    fitted_audio=fitted_path,
                    start_sec=clip.start_ms / 1000.0,
                    trim_in_sec=clip.trim_in_ms / 1000.0,
                    trimmed_raw_sec=clip.trimmed_raw_ms / 1000.0,
                    speed=clip.speed,
                    volume=clip.volume,
                    text=clip.text,
                )
            )
    return plans


def build_clip_filter_args(plan: ExportClipPlan, need_trim: bool = False) -> list[str]:
    """Return FFmpeg filter arguments for trim + atempo + volume, or [] if pure copy."""
    filters: list[str] = []
    if need_trim:
        end_sec = plan.trim_in_sec + plan.trimmed_raw_sec
        filters.append(f"atrim=start={plan.trim_in_sec:.4f}:end={end_sec:.4f},asetpts=PTS-STARTPTS")
    if abs(plan.speed - 1.0) >= 0.01:
        filters.append(_atempo_chain(plan.speed))
    if abs(plan.volume - 1.0) >= 0.01:
        filters.append(f"volume={plan.volume:.3f}")
    return filters


def _render_clip_audio(plan: ExportClipPlan, need_trim: bool, log_cb=None) -> Path:
    if not plan.raw_audio.exists():
        raise FileNotFoundError(f"Khong tim thay audio goc cua cum {plan.clip_id}: {plan.raw_audio.name}")
    filters = build_clip_filter_args(plan, need_trim=need_trim)

    if not filters:
        shutil.copy2(plan.raw_audio, plan.fitted_audio)
        return plan.fitted_audio

    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(plan.raw_audio),
        "-filter:a", ",".join(filters),
        "-ar", "24000",
        "-ac", "1",
        str(plan.fitted_audio),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg loi khi render clip #{plan.clip_id}:\n{(proc.stderr or '')[-800:]}")
    return plan.fitted_audio


def _has_audio_stream(video_path: Path) -> bool:
    cmd = [
        ffprobe_cmd(), "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_type", "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode == 0 and "audio" in (proc.stdout or "")


def probe_av_durations(video_path: Path) -> tuple[float, float]:
    """Return (video_stream_duration_sec, audio_stream_duration_sec) via ffprobe."""
    cmd = [
        ffprobe_cmd(),
        "-v", "error",
        "-show_entries", "stream=codec_type,duration",
        "-of", "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return 0.0, 0.0
    data = json.loads(proc.stdout or "{}")
    v_dur, a_dur = 0.0, 0.0
    for stream in data.get("streams", []):
        dur = float(stream.get("duration") or 0.0)
        if stream.get("codec_type") == "video" and v_dur == 0.0:
            v_dur = dur
        elif stream.get("codec_type") == "audio" and a_dur == 0.0:
            a_dur = dur
    return v_dur, a_dur


def export_timeline_project(
    video_path: Path,
    out_dir: Path,
    project: Project,
    log_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Path]:
    """Export v2 timeline: audio_long_tieng_chinh_sua.wav, video_long_tieng_chinh_sua.mp4, and aligned SRT."""
    dub_dir = out_dir / "dub_segments"
    dub_dir.mkdir(parents=True, exist_ok=True)
    plans = build_export_plans(project, dub_dir)
    if not plans:
        raise ValueError("Timeline lồng tiếng không có clip nào đang bật.")

    clip_by_id = {c.id: c for t in project.tracks for c in t.clips}
    placements: list[tuple[Path, float]] = []
    srt_segments: list[dict] = []

    for plan in plans:
        clip = clip_by_id.get(plan.clip_id)
        need_trim = bool(clip and (clip.trim_in_ms > 0 or clip.trim_out_ms > 0))
        if log_cb:
            log_cb(f"Render clip #{plan.clip_id} ({plan.speed:.2f}x)…")
        rendered = _render_clip_audio(plan, need_trim=need_trim, log_cb=log_cb)
        placements.append((rendered, plan.start_sec))
        if clip:
            srt_segments.append({
                "start": clip.start_ms / 1000.0,
                "end": clip.end_ms / 1000.0,
                "text": clip.text,
            })

    total_duration = probe_duration(video_path)
    dub_track = out_dir / "audio_long_tieng_chinh_sua.wav"
    dub_video = out_dir / "video_long_tieng_chinh_sua.mp4"
    dub_srt = out_dir / "file_sub_viet_long_tieng_chinh_sua.srt"

    _build_dub_track(placements, total_duration, dub_track, log_cb)

    # Mux with optional ducking if source video has audio
    if not _has_audio_stream(video_path):
        _mux_dub_only(video_path, dub_track, dub_video, project.dub_volume, total_duration)
    elif project.ducking and project.source_volume > 0.0:
        _mux_with_ducking(video_path, dub_track, dub_video, project.source_volume, project.dub_volume, total_duration, log_cb)
    else:
        _mux_dubbed_video(video_path, dub_track, dub_video, project.source_volume, project.dub_volume, log_cb)

    write_srt(srt_segments, dub_srt)

    # Validate audio vs video duration within 1 frame
    v_dur, a_dur = probe_av_durations(dub_video)
    frame_sec = 1.0 / max(1.0, float(project.fps))
    if v_dur > 0 and a_dur > 0 and abs(v_dur - a_dur) > frame_sec:
        if log_cb:
            log_cb(f"Cảnh báo: lệch độ dài A/V ({a_dur:.3f}s vs {v_dur:.3f}s), đang căn lại đúng {v_dur:.3f}s…")
        _fix_av_duration_match(dub_video, v_dur)

    return {"dub_track": dub_track, "dub_video": dub_video, "dub_srt": dub_srt}


def _mux_dub_only(
    video_path: Path,
    dub_track: Path,
    out_path: Path,
    dub_volume: float,
    total_duration: float,
) -> Path:
    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(video_path),
        "-i", str(dub_track),
        "-filter_complex", f"[1:a]volume={max(0.0, dub_volume):.3f},apad,atrim=0:{max(0.1, total_duration):.6f}[aout]",
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mux dub-only loi:\n{(proc.stderr or '')[-800:]}")
    return out_path


def _mux_with_ducking(
    video_path: Path,
    dub_track: Path,
    out_path: Path,
    source_volume: float,
    dub_volume: float,
    total_duration: float,
    log_cb=None,
) -> Path:
    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(video_path),
        "-i", str(dub_track),
        "-filter_complex",
        (
            f"[0:a]volume={max(0.0, min(1.0, source_volume)):.3f}[orig];"
            f"[1:a]volume={max(0.0, dub_volume):.3f},asplit=2[dub_sc][dub_mix];"
            f"[orig][dub_sc]sidechaincompress=threshold=0.02:ratio=6:attack=40:release=250[ducked];"
            f"[ducked][dub_mix]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            f"apad,atrim=0:{max(0.1, total_duration):.6f}[aout]"
        ),
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mux ducking loi:\n{(proc.stderr or '')[-800:]}")
    return out_path


def _fix_av_duration_match(dub_video: Path, target_duration: float) -> None:
    tmp = dub_video.with_suffix(".fix.mp4")
    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(dub_video),
        "-filter:a", f"apad,atrim=0:{target_duration:.6f}",
        "-map", "0:v:0",
        "-map", "0:a:0",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(tmp),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode == 0 and tmp.exists():
        shutil.move(str(tmp), str(dub_video))
    else:
        tmp.unlink(missing_ok=True)
