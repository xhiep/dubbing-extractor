"""Main video processing workflow."""
import json
import logging
import os
import shutil
import statistics
import gc
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable, Dict, List, Any

logger = logging.getLogger(__name__)

from .downloader.platform_detector import detect_platform
from .downloader.ytdlp_wrapper import download
from .transcription.vocal_isolator import separate_audio_stems
from .transcription.whisper_engine import transcribe
from .transcription.translator import translate
from .transcription.srt_generator import write_srt, parse_srt
from .video_processing.ffmpeg_wrapper import extract_audio_local, get_dims
from .video_processing.subtitle_detector import detect_sub_events
from .video_processing.video_encoder import render_clean_video
from .video_processing.subtitle_burner import burn_subtitle
from .tts.audio_dubber import render_dubbed_outputs
from .review import ensure_dub_draft, mark_reviewed, reviewed_dub_segments, STATE_NAME
from .tts import release_tts_resources
from ..utils.file_utils import is_local_file, ensure_dir
from ..utils.text_utils import sanitize_filename
from ..config import config


_CHECKPOINT_NAME = "pipeline_checkpoint.json"
_ACTIVE_CHECKPOINTS: dict[str, Path] = {}


def _source_key(source_input: str) -> str:
    """Return a stable key without resolving remote URLs as file paths."""
    source = source_input.strip()
    return str(Path(source).resolve()) if is_local_file(source) else source


def _save_checkpoint(source_input: str, state: dict[str, Any]) -> None:
    out_dir = Path(state["out_dir"])
    path = out_dir / _CHECKPOINT_NAME
    path.write_text(
        json.dumps({"source_input": _source_key(source_input), **state}, ensure_ascii=False),
        encoding="utf-8",
    )
    _ACTIVE_CHECKPOINTS[_source_key(source_input)] = path


def _load_checkpoint(source_input: str, enable_dub: bool) -> dict[str, Any] | None:
    key = _source_key(source_input)
    candidates = []
    active = _ACTIVE_CHECKPOINTS.get(key)
    if active:
        candidates.append(active)
    output_root = Path(config.get("output_base_dir", "output"))
    if output_root.exists():
        candidates.extend(output_root.glob(f"*/{_CHECKPOINT_NAME}"))
    for path in sorted(set(candidates), key=lambda item: item.stat().st_mtime if item.exists() else 0, reverse=True):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            current_step = int(state.get("current_step", 0))
            if state.get("source_input") == key and 1 <= current_step < 5:
                _ACTIVE_CHECKPOINTS[key] = path
                return state
        except (OSError, ValueError, TypeError):
            continue

    return None


def _make_log(log_cb: Optional[Callable]):
    def _log(msg):
        if log_cb:
            try:
                log_cb(msg)
            except UnicodeEncodeError:
                fallback = str(msg).encode("ascii", "replace").decode("ascii")
                log_cb(fallback)
    return _log


def _log_runtime_memory(log_cb: Optional[Callable], stage: str) -> None:
    _log = _make_log(log_cb)
    parts = []

    try:
        import psutil
        process = psutil.Process(os.getpid())
        rss_mb = process.memory_info().rss / 1024 / 1024
        parts.append(f"rss={rss_mb:.0f}MB")
    except (ImportError, AttributeError) as e:
        logger.debug(f"Could not get memory info: {e}")

    try:
        import torch
        if torch.cuda.is_available():
            allocated_mb = torch.cuda.memory_allocated() / 1024 / 1024
            reserved_mb = torch.cuda.memory_reserved() / 1024 / 1024
            parts.append(f"cuda_alloc={allocated_mb:.0f}MB")
            parts.append(f"cuda_reserved={reserved_mb:.0f}MB")
    except (ImportError, AttributeError) as e:
        logger.debug(f"Could not get CUDA memory info: {e}")

    if parts:
        _log(f"[MEM] {stage}: " + " | ".join(parts))


def _apply_subtitle_timing(segments: list, subtitle_timing_scale: float, subtitle_offset_sec: float, video_speed: float) -> list:
    adjusted = []
    scale = subtitle_timing_scale if subtitle_timing_scale > 0 else 1.0
    speed = video_speed if video_speed > 0 else 1.0
    effective_scale = scale / speed
    for seg in segments:
        start = max(0.0, float(seg["start"]) * effective_scale + subtitle_offset_sec)
        end = max(start + 0.05, float(seg["end"]) * effective_scale + subtitle_offset_sec)
        new_seg = dict(seg)
        new_seg["start"] = start
        new_seg["end"] = end
        adjusted.append(new_seg)
    return adjusted


def _retime_cover_events(detected_events: list, segments: list) -> list:
    if not detected_events:
        return []
    if not segments:
        return detected_events
    top_y = int(statistics.median(int(event["top_y"]) for event in detected_events))
    bottom_y = int(statistics.median(int(event["bottom_y"]) for event in detected_events))
    if bottom_y <= top_y:
        top_y = min(int(event["top_y"]) for event in detected_events)
        bottom_y = max(int(event["bottom_y"]) for event in detected_events)
    height = max(18, bottom_y - top_y + 1)
    retimed = []
    for seg in segments:
        start = max(0.0, float(seg.get("start", 0.0) or 0.0) - 0.04)
        end = max(start + 0.08, float(seg.get("end", 0.0) or 0.0) + 0.04)
        retimed.append({
            "start": start,
            "end": end,
            "top_y": top_y,
            "bottom_y": bottom_y,
            "height": height,
        })
    return retimed


# ─────────────────────────────────────────────
#  CÁC HÀM STEP RIÊNG LẺ
# ─────────────────────────────────────────────

def step1_prepare(
    source_input: str,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, str]:
    """Download video or use local file and extract audio.

    Handles both remote URLs (YouTube, Bilibili, Douyin) and local video files.
    Creates output directory and extracts audio for transcription.

    Args:
        source_input: Video URL or local file path
        log_cb: Optional callback function for logging progress

    Returns:
        Dictionary containing paths and metadata:
            - raw_video: Path to video file
            - raw_audio: Path to extracted audio (MP3)
            - title: Video title or filename
            - out_dir: Output directory path
            - temp_dir: Temporary working directory path

    Raises:
        FileNotFoundError: If local file does not exist
        RuntimeError: If download or audio extraction fails
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 1: TẢI VIDEO & AUDIO\n" + "="*52)

    temp_dir = Path(config.get("output_base_dir", "output")) / "_temp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    if is_local_file(source_input):
        raw_video = Path(source_input)
        title = raw_video.stem
        _log(f"->  File: {raw_video.name}  ({raw_video.stat().st_size/1024/1024:.1f} MB)")
        raw_audio = extract_audio_local(raw_video, temp_dir / "audio_goc.mp3", log_cb)
    else:
        raw_video, raw_audio, title = download(source_input, temp_dir, log_cb)

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    safe_title = sanitize_filename(title)
    out_dir = Path(config.get("output_base_dir", "output")) / f"{safe_title}_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    _log(f"✓  Output: {out_dir}")

    shutil.copy2(raw_audio, out_dir / "audio_goc.mp3")

    return {
        "raw_video": str(raw_video),
        "raw_audio": str(out_dir / "audio_goc.mp3"),
        "title": title,
        "out_dir": str(out_dir),
        "temp_dir": str(temp_dir),
    }


def step2_transcribe(
    audio_path: str,
    log_cb: Optional[Callable[[str], None]] = None,
    isolate_vocals: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """Transcribe audio using Whisper speech recognition.

    Uses Whisper model to convert speech to text with timestamps.
    Automatically selects CPU or CUDA device based on hardware compatibility.

    Args:
        audio_path: Path to audio file (MP3 format)
        log_cb: Optional callback function for logging progress

    Returns:
        List of transcription segments, each containing:
            - start: Start time in seconds
            - end: End time in seconds
            - text: Transcribed text

    Raises:
        RuntimeError: If Whisper transcription fails
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 2: NHẬN DẠNG GIỌNG NÓI (WHISPER)\n" + "="*52)
    src_audio = Path(audio_path)
    use_isolation = bool(config.get("isolate_vocals", True)) if isolate_vocals is None else bool(isolate_vocals)
    transcribe_target = src_audio
    if use_isolation and src_audio.exists():
        vocals_wav = src_audio.parent / "audio_giong_noi.wav"
        music_wav = src_audio.parent / "audio_nhac_nen.wav"
        try:
            if vocals_wav.exists() and vocals_wav.stat().st_size > 44 and music_wav.exists() and music_wav.stat().st_size > 44:
                _log(f"->  Dung file da tach san: {vocals_wav.name} + {music_wav.name}")
                transcribe_target = vocals_wav
            else:
                isolated, _ = separate_audio_stems(src_audio, vocals_wav, music_wav, log_cb=log_cb)
                if isolated.exists() and isolated.stat().st_size > 44:
                    transcribe_target = isolated
        except Exception as exc:
            _log(f"! Bo qua tach nhac nen ({exc}); dung audio goc.")
    segs = transcribe(transcribe_target, log_cb)
    return segs or []


def step3_translate(
    segs: list,
    subtitle_timing_scale: float = 1.0,
    subtitle_offset_sec: float = 0.0,
    video_speed: float = 1.0,
    log_cb: Optional[Callable[[str], None]] = None,
    translation_progress: Optional[list[str]] = None,
    progress_cb: Optional[Callable[[list[str]], None]] = None,
) -> List[Dict[str, Any]]:
    """Translate segments to Vietnamese and apply timing adjustments.

    Uses Google Translate to convert transcribed text to Vietnamese.
    Applies timing scale, offset, and video speed adjustments to timestamps.

    Args:
        segs: List of transcription segments with text and timestamps
        subtitle_timing_scale: Timing scale multiplier (default 1.0)
        subtitle_offset_sec: Time offset in seconds to shift all subtitles
        video_speed: Video playback speed multiplier (default 1.0)
        log_cb: Optional callback function for logging progress

    Returns:
        List of translated segments, each containing:
            - start: Adjusted start time in seconds
            - end: Adjusted end time in seconds
            - text: Vietnamese translated text
            - original: Original text before translation

    Raises:
        ConnectionError: If translation API is unreachable
    """
    _log = _make_log(log_cb)
    if not segs:
        _log("⚠  Không có segment để dịch.")
        return []
    _log("\n" + "="*52 + "\n  BƯỚC 3: DỊCH SANG TIẾNG VIỆT\n" + "="*52)
    segs_vi = translate(segs, log_cb, translation_progress, progress_cb)
    if segs_vi:
        segs_vi = _apply_subtitle_timing(segs_vi, subtitle_timing_scale, subtitle_offset_sec, video_speed)
    return segs_vi or []


def step4_cover(
    raw_video: str,
    segs_vi: list,
    out_dir: str,
    cover_mode: str = "blur",
    blur_padding_px: int = 12,
    cover_offset_px: int = 0,
    blur_power: int = 4,
    video_speed: float = 1.0,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Cover original subtitles and render clean video.

    Detects original subtitle regions using OpenCV and covers them with blur
    or black bars. Adjusts video speed if specified.

    Args:
        raw_video: Path to raw video file
        segs_vi: List of Vietnamese subtitle segments for timing
        out_dir: Output directory path
        cover_mode: Covering method (none, blur, blackbar)
        blur_padding_px: Extra padding around subtitle region in pixels
        cover_offset_px: Vertical offset to shift cover region
        blur_power: Blur intensity (1-10)
        video_speed: Video playback speed multiplier
        log_cb: Optional callback function for logging progress

    Returns:
        Dictionary containing:
            - final_video: Path to rendered video
            - cover_meta: Metadata about subtitle covering (positions, mode)

    Raises:
        RuntimeError: If video encoding fails
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 4: CHE PHỤ ĐỀ GỐC\n" + "="*52)

    valid_modes = ["none", "blur", "blackbar"]
    if cover_mode not in valid_modes:
        cover_mode = "blur"

    raw_video_path = Path(raw_video)
    out_dir_path = Path(out_dir)
    final_video = out_dir_path / "video_ready.mp4"

    w, h = get_dims(raw_video_path)
    detected_events = detect_sub_events(raw_video_path, w, h, log_cb)
    timed_cover_events = _retime_cover_events(detected_events, segs_vi)

    if timed_cover_events and detected_events:
        _log(f"->  Dùng vị trí sub cũ đã detect, canh theo {len(timed_cover_events)} mốc thời gian subtitle mới.")

    cover_meta = render_clean_video(
        raw_video_path,
        final_video,
        cover_mode,
        timed_cover_events or detected_events,
        log_cb,
        blur_padding_px=blur_padding_px,
        cover_offset_px=cover_offset_px,
        blur_power=blur_power,
        video_speed=video_speed,
    )

    return {
        "final_video": str(final_video),
        "cover_meta": cover_meta or {},
    }


def step5_export(
    segs_vi: list,
    out_dir: str,
    title: str,
    cover_meta: dict,
    raw_video: str,
    srt_max_chars_per_line: int = 45,
    subtitle_font_scale: float = 1.0,
    subtitle_font_size: int = 0,
    subtitle_margin_px: int = 0,
    blur_padding_px: int = 12,
    blur_power: int = 4,
    cover_offset_px: int = 0,
    subtitle_offset_sec: float = 0.0,
    subtitle_timing_scale: float = 1.0,
    video_speed: float = 1.0,
    cover_mode: str = "blur",
    log_cb: Optional[Callable[[str], None]] = None,
) -> Optional[str]:
    """Export SRT subtitle file, script, bilingual reference, and render metadata.

    Creates multiple output files for different use cases: SRT for video players,
    plain text script for review, bilingual reference for comparison, and JSON
    metadata for reproducing render settings.

    Args:
        segs_vi: List of Vietnamese subtitle segments
        out_dir: Output directory path
        title: Video title for file headers
        cover_meta: Metadata from subtitle covering step
        raw_video: Path to raw video (for dimensions)
        srt_max_chars_per_line: Maximum characters per subtitle line
        subtitle_font_scale: Font size scale multiplier
        subtitle_font_size: Override font size in points
        subtitle_margin_px: Margin offset in pixels
        blur_padding_px: Blur padding used in covering
        blur_power: Blur power used in covering
        cover_offset_px: Cover offset used in covering
        subtitle_offset_sec: Subtitle time offset
        subtitle_timing_scale: Subtitle timing scale
        video_speed: Video speed multiplier
        cover_mode: Cover mode used
        log_cb: Optional callback function for logging progress

    Returns:
        Path to SRT file if successful, None if no segments to export
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 5: XUẤT FILE OUTPUT\n" + "="*52)

    if not segs_vi:
        _log("⚠  Không có segment để xuất.")
        return None

    out_dir_path = Path(out_dir)
    raw_video_path = Path(raw_video)
    w, h = get_dims(raw_video_path)

    srt_path = out_dir_path / "file_sub_viet.srt"
    write_srt(segs_vi, srt_path, max_chars_per_line=srt_max_chars_per_line)
    _log(f"✓  Exported: {srt_path.name}")

    render_meta_path = out_dir_path / "render_meta.json"
    render_meta_path.write_text(
        json.dumps(
            {
                "cover_mode": cover_mode,
                "video_width": w,
                "video_height": h,
                "subtitle_top_y": cover_meta.get("subtitle_top_y"),
                "subtitle_bottom_y": cover_meta.get("subtitle_bottom_y"),
                "cover_top_y": cover_meta.get("cover_top_y"),
                "cover_bottom_y": cover_meta.get("cover_bottom_y"),
                "cover_offset_px": cover_offset_px,
                "subtitle_offset_sec": subtitle_offset_sec,
                "subtitle_timing_scale": subtitle_timing_scale,
                "video_speed": video_speed,
                "subtitle_font_scale": subtitle_font_scale,
                "subtitle_font_size": subtitle_font_size,
                "subtitle_margin_px": subtitle_margin_px,
                "srt_max_chars_per_line": srt_max_chars_per_line,
                "blur_padding_px": blur_padding_px,
                "blur_power": blur_power,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    _log(f"✓  Exported: {render_meta_path.name}")

    script_path = out_dir_path / "kich_ban_dich.txt"
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(f"KICH BAN DICH: {title}\n")
        f.write("=" * 60 + "\n\n")
        for seg in segs_vi:
            f.write(f"{seg['text']}\n")
    _log(f"✓  Exported: {script_path.name}")

    bilingual_path = out_dir_path / "song_ngu_tham_chieu.txt"
    with open(bilingual_path, "w", encoding="utf-8") as f:
        f.write(f"SONG NGU THAM CHIEU: {title}\n")
        f.write("=" * 60 + "\n\n")
        for seg in segs_vi:
            if "original" in seg:
                f.write(f"[CN] {seg['original']}\n")
            f.write(f"[VI] {seg['text']}\n\n")
    _log(f"✓  Exported: {bilingual_path.name}")

    return str(srt_path)


def step6_burn(
    final_video: str,
    srt_path: str,
    cover_meta: dict,
    out_dir: str,
    subtitle_font_scale: float = 1.0,
    subtitle_font_size: int = 0,
    subtitle_margin_px: int = 0,
    output_video_name: str = "video_sub_viet.mp4",
    log_cb: Optional[Callable[[str], None]] = None,
) -> str:
    """Burn Vietnamese subtitles into video using FFmpeg.

    Embeds SRT subtitles directly into video frames with customizable styling.
    Positions subtitles based on detected original subtitle locations.

    Args:
        final_video: Path to clean video (after subtitle covering)
        srt_path: Path to SRT subtitle file
        cover_meta: Metadata containing subtitle position info
        out_dir: Output directory path
        subtitle_font_scale: Font size scale multiplier
        subtitle_font_size: Override font size in points (0 = auto)
        subtitle_margin_px: Additional margin offset in pixels
        log_cb: Optional callback function for logging progress

    Returns:
        Path to video with burned subtitles

    Raises:
        RuntimeError: If FFmpeg subtitle burning fails
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 6: GHI PHỤ ĐỀ TV VÀO VIDEO\n" + "="*52)

    burned = Path(out_dir) / output_video_name
    burn_subtitle(
        Path(final_video),
        Path(srt_path),
        burned,
        cover_meta.get("subtitle_top_y"),
        cover_meta.get("subtitle_bottom_y"),
        log_cb,
        font_scale=subtitle_font_scale,
        font_size_override=subtitle_font_size,
        margin_offset=subtitle_margin_px,
    )
    return str(burned)


def step7_dub(
    video_source: str,
    dub_segments: list,
    out_dir: str,
    dub_mode: str = "preset",
    dub_backend_mode: str = "voicestudio",
    dub_remote_api_base: str = "http://127.0.0.1:3900",
    dub_preset_voice: str = "",
    dub_ref_audio: str = "",
    dub_ref_text: str = "",
    dub_voice_volume: float = 1.35,
    dub_source_volume: float = 0.18,
    dub_mix_mode: str = "nen_nho",
    output_video_name: str = "video_long_tieng.mp4",
    log_cb: Optional[Callable[[str], None]] = None,
    pregrouped: bool = False,
) -> Dict[str, Path]:
    """Dub video with Vietnamese voice using VoiceStudio.

    Synthesizes Vietnamese speech for each subtitle segment and mixes it with
    the original video audio. Supports preset voices and voice cloning.

    Args:
        video_source: Path to source video file
        dub_segments: List of subtitle segments to synthesize
        out_dir: Output directory path
        dub_mode: Voice mode (preset or clone)
        dub_backend_mode: TTS backend (v3turbo, turbo, turbo_gpu, fast, remote)
        dub_remote_api_base: API base URL for remote mode
        dub_preset_voice: Preset voice name
        dub_ref_audio: Reference audio path for voice cloning
        dub_ref_text: Reference text for voice cloning
        dub_voice_volume: Dubbed voice volume multiplier
        dub_source_volume: Original audio volume multiplier
        dub_mix_mode: Mixing mode (nen_nho or tat_goc)
        output_video_name: Output video filename
        log_cb: Optional callback function for logging progress

    Returns:
        Dictionary containing:
            - dub_track: Path to dubbed audio track (WAV)
            - dub_video: Path to final dubbed video (MP4)

    Raises:
        RuntimeError: If TTS synthesis or audio mixing fails
        ValueError: If no segments provided
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 7: LỒNG TIẾNG TIẾNG VIỆT\n" + "="*52)

    dubbed = render_dubbed_outputs(
        Path(video_source),
        dub_segments,
        Path(out_dir),
        mode=dub_mode,
        engine_mode=dub_backend_mode,
        remote_api_base=dub_remote_api_base,
        preset_voice=dub_preset_voice,
        ref_audio=dub_ref_audio,
        ref_text=dub_ref_text,
        dub_volume=dub_voice_volume,
        source_volume=dub_source_volume,
        mix_mode=dub_mix_mode,
        output_video_name=output_video_name,
        log_cb=log_cb,
        pregrouped=pregrouped,
    )
    _log(f"✓  Exported: {dubbed['dub_track'].name}")
    _log(f"✓  Exported: {dubbed['dub_video'].name}")
    return dubbed


def render_project(
    out_dir: str,
    burn_sub: bool,
    enable_dub: bool,
    subtitle_font_scale: float = 1.0,
    subtitle_font_size: int = 0,
    subtitle_margin_px: int = 0,
    dub_preset_voice: str = "",
    dub_voice_volume: float = 1.35,
    dub_source_volume: float = 0.0,
    dub_mix_mode: str = "tat_goc",
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, str]:
    """Dub and/or burn subtitles for an already translated project folder.

    Reuses ``video_ready.mp4`` and the project SRT files; nothing is downloaded,
    transcribed or translated again.

    Returns:
        Paths of the rendered videos, keyed by ``dub_video`` / ``sub_video``.

    Raises:
        ValueError: If the folder is incomplete or no output was requested.
    """
    _log = _make_log(log_cb)
    folder = Path(out_dir)
    final_video = folder / "video_ready.mp4"
    srt_path = folder / "file_sub_viet.srt"
    if not (burn_sub or enable_dub):
        raise ValueError("Hãy bật lồng tiếng hoặc ghi phụ đề trước khi render.")
    if not (final_video.is_file() and srt_path.is_file()):
        raise ValueError("Project thiếu video_ready.mp4 hoặc file_sub_viet.srt.")
    try:
        cover_meta = json.loads((folder / "render_meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cover_meta = {}
    style = dict(
        subtitle_font_scale=subtitle_font_scale,
        subtitle_font_size=subtitle_font_size,
        subtitle_margin_px=subtitle_margin_px,
    )
    result: Dict[str, str] = {}
    try:
        if enable_dub:
            approved = reviewed_dub_segments(folder, log_cb)
            timeline = folder / "dub_timeline.json"
            if timeline.is_file():
                shutil.copy2(timeline, folder / "dub_timeline.truoc_render.json")
            dubbed = step7_dub(
                str(final_video), approved or parse_srt(srt_path), str(folder),
                dub_preset_voice=dub_preset_voice, dub_voice_volume=dub_voice_volume,
                dub_source_volume=dub_source_volume, dub_mix_mode=dub_mix_mode,
                log_cb=log_cb, pregrouped=bool(approved),
            )
            result["dub_video"] = str(dubbed["dub_video"])
            if burn_sub:
                result["sub_video"] = step6_burn(
                    str(dubbed["dub_video"]), str(dubbed["dub_srt"]), cover_meta, str(folder),
                    output_video_name="video_sub_viet_long_tieng.mp4", log_cb=log_cb, **style,
                )
            mark_reviewed(folder)
        else:
            result["sub_video"] = step6_burn(
                str(final_video), str(srt_path), cover_meta, str(folder), log_cb=log_cb, **style,
            )
        _close_checkpoint(folder)
    finally:
        release_tts_resources()
        gc.collect()
    _log("\n  HOÀN TẤT RENDER!")
    return result


def _close_checkpoint(folder: Path) -> None:
    """Mark a paused project finished so the same source starts fresh next time."""
    path = folder / _CHECKPOINT_NAME
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        state["current_step"] = 5
        path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError, TypeError) as e:
        logger.debug(f"No checkpoint to close: {e}")


# ─────────────────────────────────────────────
#  PIPELINE ĐẦY ĐỦ (giữ nguyên cho nút "Bắt Đầu Xử Lý")
# ─────────────────────────────────────────────

def process_video(
    source_input: str,
    cover_mode: str = "blur",
    burn_sub: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
    subtitle_offset_sec: float = 0.0,
    subtitle_timing_scale: float = 1.0,
    video_speed: float = 1.0,
    srt_max_chars_per_line: int = 45,
    subtitle_font_scale: float = 1.0,
    subtitle_font_size: int = 0,
    subtitle_margin_px: int = 0,
    blur_padding_px: int = 12,
    cover_offset_px: int = 0,
    blur_power: int = 4,
    enable_dub: bool = False,
    dub_mode: str = "preset",
    dub_backend_mode: str = "voicestudio",
    dub_remote_api_base: str = "http://127.0.0.1:3900",
    dub_preset_voice: str = "",
    dub_ref_audio: str = "",
    dub_ref_text: str = "",
    dub_voice_volume: float = 1.35,
    dub_source_volume: float = 0.18,
    dub_mix_mode: str = "nen_nho",
    isolate_vocals: bool = True,
    pause_for_review: bool = False,
) -> Optional[str]:
    """Process video: download, transcribe, translate, and add subtitles.

    Args:
        source_input: Video URL or local file path
        cover_mode: Subtitle covering mode (none, blur, blackbar)
        burn_sub: Whether to burn subtitles into video
        log_cb: Logging callback function
        pause_for_review: Stop after exporting the translation files, before
            burning subtitles or dubbing

    Returns:
        Output directory path if successful, None otherwise
    """
    _log = _make_log(log_cb)

    total_steps = 5
    if burn_sub:
        total_steps += 1
    if enable_dub:
        total_steps += 1

    temp_dir = None
    completed = False

    try:
        _log_runtime_memory(log_cb, "start")
        state = _load_checkpoint(source_input, enable_dub) or {"current_step": 0}
        if state["current_step"]:
            _log(f"↻  Tiep tuc tu buoc {state['current_step'] + 1}; giu nguyen file da xu ly.")
        raw_video = state.get("raw_video")
        raw_audio = state.get("raw_audio")
        title = state.get("title")
        out_dir = state.get("out_dir")
        temp_dir = state.get("temp_dir")
        segs = state.get("segs")
        segs_vi = state.get("segs_vi")
        translation_progress = state.get("translation_progress")
        final_video = state.get("final_video")
        cover_meta = state.get("cover_meta") or {}
        srt_path = state.get("srt_path")

        if state["current_step"] < 1:
            result1 = step1_prepare(source_input, log_cb)
            raw_video, raw_audio, title, out_dir, temp_dir = (result1[key] for key in ("raw_video", "raw_audio", "title", "out_dir", "temp_dir"))
            state.update(result1, current_step=1)
            _save_checkpoint(source_input, state)

        if state["current_step"] < 2:
            segs = step2_transcribe(raw_audio, log_cb, isolate_vocals=isolate_vocals)
            state.update(segs=segs, current_step=2)
            _save_checkpoint(source_input, state)

        if state["current_step"] < 3:
            def save_translation_progress(translated: list[str]) -> None:
                state["translation_progress"] = translated
                _save_checkpoint(source_input, state)

            segs_vi = step3_translate(
                segs, subtitle_timing_scale, subtitle_offset_sec, video_speed, log_cb,
                translation_progress=translation_progress, progress_cb=save_translation_progress,
            )
            state.update(segs_vi=segs_vi, current_step=3)
            state.pop("translation_progress", None)
            _save_checkpoint(source_input, state)

        if state["current_step"] < 4:
            result4 = step4_cover(
                raw_video, segs_vi, out_dir, cover_mode,
                blur_padding_px=blur_padding_px, cover_offset_px=cover_offset_px,
                blur_power=blur_power, video_speed=video_speed, log_cb=log_cb,
            )
            final_video, cover_meta = result4["final_video"], result4["cover_meta"]
            srt_path = step5_export(
                segs_vi, out_dir, title, cover_meta, raw_video,
                srt_max_chars_per_line=srt_max_chars_per_line, subtitle_font_scale=subtitle_font_scale,
                subtitle_font_size=subtitle_font_size, subtitle_margin_px=subtitle_margin_px,
                blur_padding_px=blur_padding_px, blur_power=blur_power, cover_offset_px=cover_offset_px,
                subtitle_offset_sec=subtitle_offset_sec, subtitle_timing_scale=subtitle_timing_scale,
                video_speed=video_speed, cover_mode=cover_mode, log_cb=log_cb,
            )
            state.update(final_video=final_video, cover_meta=cover_meta, srt_path=srt_path, current_step=4)
            _save_checkpoint(source_input, state)

        if pause_for_review:
            folder = Path(out_dir)
            ensure_dub_draft(folder, log_cb, use_ai=True)
            _log("\n⏸  Đã dừng sau bước dịch. Xuất file cho AI, import bản dịch lại, rồi bấm Lồng + Sub → Render.")
            return str(folder.resolve())

        # Bước 6: Burn sub (optional). Dubbing starts from the clean video so
        # its subtitles can be burnt again with the shifted voice timeline.
        dub_video_source = final_video
        if burn_sub and segs_vi and srt_path and not enable_dub:
            burned = step6_burn(
                final_video, srt_path, cover_meta, out_dir,
                subtitle_font_scale=subtitle_font_scale,
                subtitle_font_size=subtitle_font_size,
                subtitle_margin_px=subtitle_margin_px,
                log_cb=log_cb,
            )
        # Bước 7: Lồng tiếng (optional)
        if enable_dub and segs_vi:
            approved = reviewed_dub_segments(Path(out_dir), log_cb)
            dub_segments = approved or list(segs_vi)
            if srt_path and not approved:
                parsed = parse_srt(Path(srt_path))
                if parsed:
                    dub_segments = parsed

            dubbed = step7_dub(
                dub_video_source, dub_segments, out_dir,
                dub_mode=dub_mode,
                dub_backend_mode=dub_backend_mode,
                dub_remote_api_base=dub_remote_api_base,
                dub_preset_voice=dub_preset_voice,
                dub_ref_audio=dub_ref_audio,
                dub_ref_text=dub_ref_text,
                dub_voice_volume=dub_voice_volume,
                dub_source_volume=dub_source_volume,
                dub_mix_mode=dub_mix_mode,
                output_video_name="video_long_tieng.mp4",
                log_cb=log_cb,
                pregrouped=bool(approved),
            )
            if (Path(out_dir) / STATE_NAME).exists():
                mark_reviewed(Path(out_dir))
            if burn_sub and dubbed.get("dub_srt"):
                step6_burn(
                    str(dubbed["dub_video"]), str(dubbed["dub_srt"]), cover_meta, out_dir,
                    subtitle_font_scale=subtitle_font_scale, subtitle_font_size=subtitle_font_size,
                    subtitle_margin_px=subtitle_margin_px,
                    output_video_name="video_sub_viet_long_tieng.mp4", log_cb=log_cb,
                )

        state["current_step"] = 5
        _save_checkpoint(source_input, state)

        # Summary
        out_dir_path = Path(out_dir)
        _log("\n" + "="*52)
        _log("  HOÀN TẤT!")
        for f in sorted(out_dir_path.iterdir()):
            icon = {".mp4": "🎥", ".mp3": "🎵", ".srt": "📝", ".txt": "📄"}.get(f.suffix, "📁")
            mb = f.stat().st_size / 1024 / 1024
            _log(f"  {icon}  {f.name:<38} {mb:6.1f} MB")
        _log("="*52)
        _log_runtime_memory(log_cb, "finish")

        completed = True
        return str(out_dir_path.resolve())

    except Exception as e:
        _log(f"\n❌  LỖI: {str(e)}")
        import traceback
        _log(traceback.format_exc())
        return None

    finally:
        release_tts_resources()
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        _log_runtime_memory(log_cb, "cleanup")
        if completed and temp_dir and Path(temp_dir).exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
        elif temp_dir and Path(temp_dir).exists():
            _log("[INFO] Giu file tam de lan xu ly sau tiep tuc dung buoc dang do.")
