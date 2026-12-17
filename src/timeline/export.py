"""Timeline v2 export helpers: FFmpeg command construction, SRT generation, duration check."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..modules.transcription.srt_generator import write_srt
from ..modules.tts.audio_dubber import _atempo_chain, _build_dub_track, _mux_dubbed_video
from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd, ffprobe_cmd, get_dims, probe_duration
from ..modules.video_processing.subtitle_burner import (
    build_burn_force_style,
    burn_subtitle,
    compute_subtitle_layout,
)
from ..modules.video_processing.video_encoder import build_cover_chains, clamp_band
from ..utils.cover_band import cover_settings_from_meta
from ..utils.top_box_text import render_top_box_text
from .check_frames import CHECK_SHEET_NAME, pick_check_times, write_check_sheet
from .cover_at_export import cover_at_export_enabled, cover_geometry, ensure_covered_video, logo_geometry
from .model import MAX_MUSIC_VOLUME, Clip, Project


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


def build_subtitle_srt_segments(
    project: Project,
    fallback_clips: Optional[list[Clip]] = None,
) -> list[dict]:
    """Build SRT segments from Project.subtitles (edited S1 timing/text), falling back to clips if empty."""
    if project.subtitles:
        return [
            {
                "start": sub.start_ms / 1000.0,
                "end": sub.end_ms / 1000.0,
                "text": sub.text,
            }
            for sub in project.sorted_subtitles()
            if (sub.text or "").strip()
        ]
    return [
        {
            "start": clip.start_ms / 1000.0,
            "end": clip.end_ms / 1000.0,
            "text": clip.text,
        }
        for clip in (fallback_clips or [])
        if (clip.text or "").strip()
    ]


def render_export_preview_frame(
    video_path: Path,
    time_sec: float,
    text: str,
    cache_dir: Path,
    burn_sub: bool,
    cover_meta: Optional[dict] = None,
    font_scale: float = 1.0,
    font_size_override: int = 0,
    margin_offset: int = 0,
) -> Path:
    """Dựng một khung đúng như file xuất sẽ có: cùng ``write_srt`` + ``burn_subtitle`` style.

    Khi meta có ``cover_at_export``, che sub gốc / ô đen bằng cùng filter với bước Xuất, rồi mới ghi sub.

    Raises:
        RuntimeError: Nếu FFmpeg không dựng được khung (vd. thời điểm ngoài video).
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    subtitle_filter = ""
    if burn_sub and text.strip():
        srt_path = cache_dir / "real_frame.srt"
        write_srt([{"start": 0.0, "end": 3600.0, "text": text}], srt_path)
        meta = cover_meta or {}
        layout = compute_subtitle_layout(
            get_dims(video_path)[1],
            meta.get("subtitle_top_y"),
            meta.get("subtitle_bottom_y"),
            font_scale=font_scale,
            font_size_override=font_size_override,
            margin_offset=margin_offset,
        )
        style = build_burn_force_style(layout["font_size"], layout["margin_v"])
        escaped = str(srt_path).replace("\\", "\\\\").replace(":", "\\:")
        subtitle_filter = f"subtitles='{escaped}':force_style='{style}'"

    extra_inputs, chains, label = _preview_cover_filters(video_path, cache_dir, cover_meta)
    if chains:
        if subtitle_filter:
            chains.append(f"{label}{subtitle_filter}[vsub]")
            label = "[vsub]"
        filters = [*extra_inputs, "-filter_complex", ";".join(chains), "-map", label]
    else:
        filters = ["-vf", subtitle_filter] if subtitle_filter else []
    return _grab_frame(video_path, time_sec, cache_dir / "real_frame.png", filters)


def _preview_cover_filters(
    video_path: Path, cache_dir: Path, cover_meta: Optional[dict],
) -> tuple[list[str], list[str], str]:
    """``(input thêm, các đoạn filter che, nhãn đầu ra)`` cho 'Khung thật'; rỗng nếu không che lúc xuất."""
    if not cover_at_export_enabled(cover_meta):
        return [], [], "[0:v]"
    settings = cover_settings_from_meta(cover_meta)
    width, height = get_dims(video_path)
    mode, band, top_box = cover_geometry(settings, width, height)
    if band is not None:
        band = clamp_band(height, band)
    text_image = None
    if top_box is not None and settings["top_box_text"].strip():
        text_image = render_top_box_text(
            settings["top_box_text"], top_box[2], top_box[3], cache_dir / "real_frame_top_box.png")
    chains, label = build_cover_chains(
        mode, band, settings["blur_power"], top_box, text_image is not None,
        logo_boxes=logo_geometry(settings, width, height),
    )
    extra_inputs = ["-i", str(text_image)] if text_image is not None else []
    return extra_inputs, chains, label


def extract_video_frame(video_path: Path, time_sec: float, cache_dir: Path) -> Path:
    """Lấy nguyên một khung từ file video có sẵn (dùng để soi lại file vừa xuất).

    Raises:
        RuntimeError: Nếu FFmpeg không lấy được khung.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    return _grab_frame(video_path, time_sec, cache_dir / "exported_frame.png", [])


def _grab_frame(video_path: Path, time_sec: float, out_path: Path, filters: list[str]) -> Path:
    out_path.unlink(missing_ok=True)
    cmd = [ffmpeg_cmd(), "-y", "-ss", f"{max(0.0, time_sec):.3f}", "-i", str(video_path), *filters]
    cmd += ["-frames:v", "1", "-update", "1", str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"FFmpeg không dựng được khung:\n{(proc.stderr or '')[-500:]}")
    return out_path


def export_timeline_project(
    video_path: Path,
    out_dir: Path,
    project: Project,
    log_cb: Optional[Callable[[str], None]] = None,
    burn_sub: bool = False,
    cover_meta: Optional[dict] = None,
    subtitle_font_scale: float = 1.0,
    subtitle_font_size: int = 0,
    subtitle_margin_px: int = 0,
) -> dict[str, Path]:
    """Export v2 timeline: audio_long_tieng_chinh_sua.wav, video_long_tieng_chinh_sua.mp4, and aligned SRT."""
    dub_dir = out_dir / "dub_segments"
    dub_dir.mkdir(parents=True, exist_ok=True)
    plans = build_export_plans(project, dub_dir)
    if not plans:
        raise ValueError("Timeline lồng tiếng không có clip nào đang bật.")

    if cover_at_export_enabled(cover_meta):
        # Video nền chưa che sub gốc: che ở đây (một lần, có cache) rồi trộn giọng/ghi sub lên bản đã che.
        video_path = ensure_covered_video(video_path, out_dir, cover_meta, log_cb=log_cb)

    clip_by_id = {c.id: c for t in project.tracks for c in t.clips}

    def render(plan: ExportClipPlan) -> Path:
        clip = clip_by_id.get(plan.clip_id)
        need_trim = bool(clip and (clip.trim_in_ms > 0 or clip.trim_out_ms > 0))
        if log_cb:
            log_cb(f"Render clip #{plan.clip_id} ({plan.speed:.2f}x)…")
        return _render_clip_audio(plan, need_trim=need_trim, log_cb=log_cb)

    # mỗi clip một tiến trình ffmpeg độc lập (file ra riêng): chạy hết luồng CPU, map giữ đúng thứ tự
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        placements: list[tuple[Path, float]] = [
            (rendered, plan.start_sec) for rendered, plan in zip(pool.map(render, plans), plans)
        ]
    exported_clips: list[Clip] = [clip for clip in (clip_by_id.get(plan.clip_id) for plan in plans) if clip]

    srt_segments = build_subtitle_srt_segments(project, fallback_clips=exported_clips)

    # Độ dài luồng hình (không phải container): tiếng cắt đúng bằng hình, khỏi ghép lại cả file ở bước căn A/V.
    total_duration = probe_av_durations(video_path)[0] or probe_duration(video_path)
    dub_track = out_dir / "audio_long_tieng_chinh_sua.wav"
    dub_video = out_dir / "video_long_tieng_chinh_sua.mp4"
    dub_srt = out_dir / "file_sub_viet_long_tieng_chinh_sua.srt"

    _build_dub_track(placements, total_duration, dub_track, log_cb)

    vocals_wav = out_dir / "audio_giong_noi.wav"
    music_wav = out_dir / "audio_nhac_nen.wav"
    has_stems = (music_wav.exists() and music_wav.stat().st_size > 44) or (
        vocals_wav.exists() and vocals_wav.stat().st_size > 44
    )

    # Mux with separated music/vocals stems when available, else fallback to video audio
    if has_stems:
        _mux_with_stems(
            video_path,
            dub_track,
            dub_video,
            vocals_wav=vocals_wav if (vocals_wav.exists() and vocals_wav.stat().st_size > 44) else None,
            music_wav=music_wav if (music_wav.exists() and music_wav.stat().st_size > 44) else None,
            source_volume=project.source_volume,
            music_volume=project.music_volume,
            dub_volume=project.dub_volume,
            ducking=project.ducking,
            total_duration=total_duration,
        )
    elif not _has_audio_stream(video_path):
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

    result: dict[str, Path] = {"dub_track": dub_track, "dub_video": dub_video, "dub_srt": dub_srt}
    if burn_sub and srt_segments:
        meta = cover_meta or {}
        burned_video = out_dir / "video_sub_viet_long_tieng_chinh_sua.mp4"
        burn_subtitle(
            dub_video,
            dub_srt,
            burned_video,
            meta.get("subtitle_top_y"),
            meta.get("subtitle_bottom_y"),
            log_cb=log_cb,
            font_scale=subtitle_font_scale,
            font_size_override=subtitle_font_size,
            margin_offset=subtitle_margin_px,
        )
        result["burned_video"] = burned_video

    # Luật trước khi đăng: soi dải mờ / sub Việt / logo trên vài khung có sub.
    sheet = write_check_sheet(
        result.get("burned_video", dub_video), pick_check_times(srt_segments),
        out_dir / CHECK_SHEET_NAME, log_cb=log_cb,
    )
    if sheet is not None:
        result["check_sheet"] = sheet

    return result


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

def _mux_with_stems(
    video_path: Path,
    dub_track: Path,
    out_path: Path,
    vocals_wav: Path | None,
    music_wav: Path | None,
    source_volume: float,
    music_volume: float,
    dub_volume: float,
    ducking: bool,
    total_duration: float,
) -> Path:
    """Mux dub track with separated original vocals + background music stems."""
    src_vol = max(0.0, min(1.0, float(source_volume)))
    mus_vol = max(0.0, min(MAX_MUSIC_VOLUME, float(music_volume)))
    dub_vol = max(0.0, float(dub_volume))
    use_vocals = vocals_wav is not None and src_vol > 0.0
    use_music = music_wav is not None and mus_vol > 0.0

    if not use_vocals and not use_music:
        return _mux_dub_only(video_path, dub_track, out_path, dub_vol, total_duration)

    cmd = [ffmpeg_cmd(), "-y", "-i", str(video_path), "-i", str(dub_track)]
    filters: list[str] = []
    mix_labels: list[str] = []
    sc_count = (1 if (ducking and use_vocals) else 0) + (1 if (ducking and use_music) else 0)

    if sc_count > 0:
        sc_names = "".join(f"[dub_sc{i}]" for i in range(sc_count))
        filters.append(f"[1:a]volume={dub_vol:.3f},asplit={sc_count + 1}[dub_mix]{sc_names}")
    else:
        filters.append(f"[1:a]volume={dub_vol:.3f}[dub_mix]")
    mix_labels.append("[dub_mix]")

    sc_idx = 0
    in_idx = 2
    if use_vocals:
        cmd.extend(["-i", str(vocals_wav)])
        if ducking:
            filters.append(f"[{in_idx}:a]volume={src_vol:.3f}[voc_raw]")
            filters.append(f"[voc_raw][dub_sc{sc_idx}]sidechaincompress=threshold=0.02:ratio=6:attack=40:release=250[voc_out]")
            sc_idx += 1
        else:
            filters.append(f"[{in_idx}:a]volume={src_vol:.3f}[voc_out]")
        mix_labels.append("[voc_out]")
        in_idx += 1

    if use_music:
        cmd.extend(["-i", str(music_wav)])
        if ducking:
            filters.append(f"[{in_idx}:a]volume={mus_vol:.3f}[mus_raw]")
            filters.append(f"[mus_raw][dub_sc{sc_idx}]sidechaincompress=threshold=0.03:ratio=2.2:attack=60:release=300[mus_out]")
            sc_idx += 1
        else:
            filters.append(f"[{in_idx}:a]volume={mus_vol:.3f}[mus_out]")
        mix_labels.append("[mus_out]")

    filters.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
        # Chong re khi nhac/giong cong lai vuot 0 dBFS (user 9/12 tang nhac ngang giong long).
        f"alimiter=limit=0.95:attack=5:release=50:level=disabled,apad,atrim=0:{max(0.1, total_duration):.6f}[aout]"
    )
    cmd.extend([
        "-filter_complex", ";".join(filters),
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ])
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mux stems loi:\n{(proc.stderr or '')[-800:]}")
    return out_path
