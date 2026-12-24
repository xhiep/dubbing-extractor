"""Main video processing workflow."""
import json
import logging
import os
import shutil
import gc
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable, Dict, List, Any

logger = logging.getLogger(__name__)

from .downloader.ytdlp_wrapper import download
from .transcription.vocal_isolator import separate_audio_stems
from .transcription.whisper_engine import transcribe
from .transcription.translator import translate
from .transcription.srt_generator import write_srt, parse_srt
from .video_processing.ffmpeg_wrapper import extract_audio_local, get_dims
from .video_processing.video_encoder import clamp_band, render_clean_video
from ..utils.render_preview import keep_original_video, ORIGINAL_STEM
from .transcription.combined import recognize
from ..utils.cover_band import DEFAULT_BAND_BOTTOM_PCT, DEFAULT_BAND_HEIGHT_PCT, band_from_percent, top_box_from_percent
from .video_processing.logo_detector import detect_logo_boxes, logo_boxes_to_pixels
from .video_processing.moving_logo import find_moving_logo
from .transcription.translation_review import write_review_report
from .video_processing.subtitle_burner import burn_subtitle
from .tts.audio_dubber import render_dubbed_outputs
from .tts.voicestudio_launcher import ensure_from_settings as ensure_voicestudio_ready
from .tts.voicestudio_launcher import server_state as _voicestudio_state, ONLINE as _VOICESTUDIO_ONLINE, DEFAULT_API_BASE as _VOICESTUDIO_DEFAULT_BASE
from ..utils.gpu_memory import log_vram, whisper_need_mb, VOICESTUDIO_WARN_FREE_MB
from .tts import release_tts_resources
from ..utils.file_utils import is_local_file
from ..utils.text_utils import sanitize_filename
from ..utils.segment_filter import drop_junk_segments
from ..utils.checkpoint_files import apply_resume_check
from ..utils.timeline_locator import PARTIAL_FILENAME
from ..timeline.preview_timeline import write_preview_timeline
from ..timeline.subtitle_edits import clear_subtitle_edits, take_subtitle_edits, unlock_subtitle_edits
from ..config import config


_CHECKPOINT_NAME = "pipeline_checkpoint.json"
_ACTIVE_CHECKPOINTS: dict[str, Path] = {}

# Thiết lập được đọc lại ngay trước mỗi bước (U8). Tốc độ/timing chốt ở bước dịch vì đã ghi vào mốc phụ đề.
LIVE_STAGE_KEYS = {
    "transcribe": ("isolate_vocals", "subtitle_source", "band_bottom_pct", "band_height_pct"),
    "translate": ("subtitle_offset_sec", "subtitle_timing_scale", "video_speed"),
    "review": ("stop_after_translate",),
    "cover": ("cover_mode", "blur_power", "band_bottom_pct", "band_height_pct", "top_box_pct", "top_box_text",
              "auto_logo_cover", "logo_ai_inpaint", "logo_remove_ai_label",
              "burn_sub", "enable_dub", "srt_max_chars_per_line", "subtitle_font_scale", "subtitle_font_size",
              "subtitle_margin_px"),
    "dub": ("dub_preset_voice",),
}


def _source_key(source_input: str) -> str:
    """Return a stable key without resolving remote URLs as file paths."""
    source = source_input.strip()
    return str(Path(source).resolve()) if is_local_file(source) else source


def _save_checkpoint(source_input: str, state: dict[str, Any]) -> None:
    out_dir = Path(state["out_dir"])
    path = out_dir / _CHECKPOINT_NAME
    payload = json.dumps({"source_input": _source_key(source_input), **state}, ensure_ascii=False)
    # Ghi file tạm rồi đổi tên: sập/mất điện giữa lúc ghi vẫn còn checkpoint cũ nguyên vẹn
    # (video dài mất ~3 giờ ở bước Whisper, checkpoint là bản duy nhất của kết quả đó).
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    _ACTIVE_CHECKPOINTS[_source_key(source_input)] = path


def _find_checkpoint(source_input: str) -> tuple[Path, dict[str, Any]] | None:
    """Return (path, state) of the newest resumable checkpoint for this source."""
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
                # Checkpoint cũ có thể còn đoạn Whisper trống (start == end); bỏ để bảng review xuất được.
                if isinstance(state.get("segs_vi"), list):
                    state["segs_vi"] = drop_junk_segments(state["segs_vi"])[0]
                return path, state
        except (OSError, ValueError, TypeError):
            continue

    return None


def _load_checkpoint(source_input: str, enable_dub: bool) -> dict[str, Any] | None:
    found = _find_checkpoint(source_input)
    return found[1] if found else None


def load_pending_segments(source_input: str) -> list[dict] | None:
    """Translated segments waiting for review (checkpoint stopped right after step 3)."""
    found = _find_checkpoint(source_input)
    if not found or int(found[1].get("current_step", 0)) != 3:
        return None
    segs_vi = found[1].get("segs_vi")
    return segs_vi if isinstance(segs_vi, list) else None


def save_reviewed_segments(source_input: str, segs_vi: list[dict]) -> Path:
    """Replace the translated segments in a step-3 checkpoint with reviewed ones."""
    found = _find_checkpoint(source_input)
    if not found or int(found[1].get("current_step", 0)) != 3:
        raise ValueError("Không có bản dịch nào đang chờ kiểm tra cho nguồn này.")
    if not segs_vi:
        raise ValueError("Danh sách phân đoạn trống.")
    for index, seg in enumerate(segs_vi, start=1):
        if not isinstance(seg, dict) or not {"start", "end", "text"} <= seg.keys():
            raise ValueError(f"Phân đoạn {index} thiếu start/end/text.")
        if float(seg["end"]) <= float(seg["start"]):
            raise ValueError(f"Phân đoạn {index} có end <= start.")
    path, state = found
    state["segs_vi"] = segs_vi
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    return path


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


def _log_vram_before_whisper(log_cb: Optional[Callable]) -> None:
    """Báo VRAM trống trước Whisper; thiếu thì Whisper dễ OOM rồi rơi sang CPU (rất chậm). Chỉ cảnh báo."""
    log_vram(
        "truoc Whisper (buoc 2)", log_cb,
        need_mb=whisper_need_mb(str(config.get("whisper_model", ""))),
        hint="Whisper co the het VRAM va roi sang CPU (rat cham). Dong VoiceStudio/chuong trinh dung GPU khac truoc khi chay.",
    )


def _log_vram_before_voicestudio(api_base: str, log_cb: Optional[Callable]) -> None:
    """Trả cache VRAM của chính app rồi báo VRAM trống trước khi mở/dùng VoiceStudio (bước 7). Chỉ cảnh báo."""
    try:
        online = _voicestudio_state(api_base or _VOICESTUDIO_DEFAULT_BASE) == _VOICESTUDIO_ONLINE
    except Exception:
        online = False
    log_vram(
        "truoc VoiceStudio (buoc 7)", log_cb,
        # đang chạy sẵn thì VRAM của nó đã nằm trong số 'đang dùng', không cảnh báo theo ngưỡng
        need_mb=None if online else VOICESTUDIO_WARN_FREE_MB,
        hint="VoiceStudio co the thieu VRAM/chay cham. Dong chuong trinh dung GPU khac (trinh duyet, game, Whisper cu).",
        release_own=True,
    )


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


# ─────────────────────────────────────────────
#  CÁC HÀM STEP RIÊNG LẺ
# ─────────────────────────────────────────────

def _adopt_downloaded_video(raw_video: Path, out_dir: Path) -> Path:
    """Chuyển video vừa tải từ `_temp` dùng chung sang output riêng của nó.

    `_temp/raw_video.mp4` là một đường dẫn cố định: xử lý link khác sẽ ghi đè hoặc xoá nó
    trong lúc video này còn dừng ở điểm duyệt bản dịch. Cùng ổ đĩa nên `shutil.move` chỉ
    đổi tên. Tên `video_goc.<đuôi>` trùng tên mà bước 4 (`keep_original_video`) tạo, nên
    bước đó nhận ra đã có và không làm gì thêm.
    """
    raw_video, out_dir = Path(raw_video), Path(out_dir)
    target = out_dir / f"{ORIGINAL_STEM}{raw_video.suffix or '.mp4'}"
    for old in out_dir.glob(f"{ORIGINAL_STEM}.*"):
        old.unlink()
    shutil.move(str(raw_video), str(target))
    return target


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

    downloaded = not is_local_file(source_input)
    if not downloaded:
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

    if downloaded:
        raw_video = _adopt_downloaded_video(raw_video, out_dir)
        _log(f"✓  Video gốc giữ tại: {raw_video.name}")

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
    video_path: Optional[str] = None,
    out_dir: Optional[str] = None,
    subtitle_source: str = "whisper",
    band_bottom_pct: float = DEFAULT_BAND_BOTTOM_PCT,
    band_height_pct: float = DEFAULT_BAND_HEIGHT_PCT,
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

    def _run_whisper() -> list:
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
        _log_vram_before_whisper(log_cb)
        segs = transcribe(transcribe_target, log_cb)
        return segs or []

    return recognize(
        subtitle_source, _run_whisper, video_path, band_bottom_pct, band_height_pct, out_dir, _log,
    )


def step3_translate(
    segs: list,
    subtitle_timing_scale: float = 1.0,
    subtitle_offset_sec: float = 0.0,
    video_speed: float = 1.0,
    log_cb: Optional[Callable[[str], None]] = None,
    translation_progress: Optional[list[str | list[dict]]] = None,
    progress_cb: Optional[Callable[[list[str | list[dict]]], None]] = None,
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
    segs, dropped = drop_junk_segments(segs)
    if dropped:
        _log(f"->  Bo qua {dropped} doan khong co chu (Whisper tra ve doan trong hoac chi co ky hieu).")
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
    out_dir: str,
    cover_mode: str = "blur",
    blur_power: int = 4,
    video_speed: float = 1.0,
    log_cb: Optional[Callable[[str], None]] = None,
    band_bottom_pct: float = DEFAULT_BAND_BOTTOM_PCT,
    band_height_pct: float = DEFAULT_BAND_HEIGHT_PCT,
    top_box_pct: Optional[tuple] = None,
    top_box_text: str = "",
    logo_boxes: Optional[list] = None,
    logo_ai: bool = False,
    moving_logo: bool = False,
) -> Dict[str, Any]:
    """Cover original subtitles and render clean video.

    Covers a full-width band, placed by the user over the original subtitles,
    for the whole video. Adjusts video speed if specified.

    Args:
        raw_video: Path to raw video file
        out_dir: Output directory path
        cover_mode: Covering method (none, blur, blackbar)
        blur_power: Blur intensity (1-10)
        video_speed: Video playback speed multiplier
        log_cb: Optional callback function for logging progress
        band_bottom_pct: Gap between the band and the bottom edge, % of height
        band_height_pct: Band height, % of video height
        top_box_pct: (left%, width%, height%) black box at the top edge, or None
        top_box_text: Text drawn on that box; blank for a plain box
        logo_boxes: Logo boxes (x, y, w, h) as fractions of the frame, removed with delogo
        logo_ai: Repaint logos with LaMa instead of delogo
        moving_logo: The film has a faint channel name drifting around; repaint it too (needs logo_ai)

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
    top_box = None if top_box_pct is None else top_box_from_percent(w, h, *top_box_pct)
    band = None if cover_mode == "none" else band_from_percent(h, band_bottom_pct, band_height_pct)

    cover_meta = render_clean_video(
        raw_video_path,
        final_video,
        cover_mode,
        band,
        log_cb,
        blur_power=blur_power,
        video_speed=video_speed,
        top_box=top_box,
        top_box_text=top_box_text,
        logo_boxes=logo_boxes_to_pixels(logo_boxes or [], w, h),
        logo_ai=logo_ai, moving_logo=moving_logo,
    )
    keep_original_video(raw_video_path, out_dir_path)

    return {
        "final_video": str(final_video),
        "cover_meta": cover_meta or {},
    }


def step4_defer_cover(
    raw_video: str,
    out_dir: str,
    cover_mode: str = "blur",
    blur_power: int = 4,
    video_speed: float = 1.0,
    log_cb: Optional[Callable[[str], None]] = None,
    band_bottom_pct: float = DEFAULT_BAND_BOTTOM_PCT,
    band_height_pct: float = DEFAULT_BAND_HEIGHT_PCT,
) -> Dict[str, Any]:
    """Bước 4 của lượt có lồng tiếng: chuẩn bị video nền CHƯA che; việc che dời sang lúc Xuất.

    Video nền là bản gốc giữ trong thư mục output; đổi tốc độ thì dựng thêm ``video_nen.mp4``.
    ``cover_meta`` vẫn mang vị trí dải che để sub Việt nằm đúng chỗ như khi che ở bước 4.

    Returns:
        Cùng khoá với :func:`step4_cover`: ``final_video`` và ``cover_meta``.
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 4: CHUẨN BỊ VIDEO NỀN (che sub gốc lúc Xuất)\n" + "="*52)

    if cover_mode not in ("none", "blur", "blackbar"):
        cover_mode = "blur"
    original = keep_original_video(Path(raw_video), Path(out_dir))
    _w, h = get_dims(original)

    base = original
    if abs(float(video_speed or 1.0) - 1.0) > 0.001:
        base = Path(out_dir) / "video_nen.mp4"
        render_clean_video(original, base, "none", None, log_cb, blur_power=blur_power, video_speed=video_speed)

    top_y = bottom_y = None
    if cover_mode != "none":
        top_y, bottom_y = clamp_band(h, band_from_percent(h, band_bottom_pct, band_height_pct))
    _log(f"✓  Video nền: {base.name} (chưa che)")
    return {
        "final_video": str(base),
        "cover_meta": {
            "mode": cover_mode,
            "video_speed": float(video_speed or 1.0),
            "subtitle_top_y": top_y,
            "subtitle_bottom_y": bottom_y,
            "cover_top_y": top_y,
            "cover_bottom_y": bottom_y,
            "cover_at_export": True,
        },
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
    blur_power: int = 4,
    subtitle_offset_sec: float = 0.0,
    subtitle_timing_scale: float = 1.0,
    video_speed: float = 1.0,
    cover_mode: str = "blur",
    log_cb: Optional[Callable[[str], None]] = None,
    band_bottom_pct: float = DEFAULT_BAND_BOTTOM_PCT,
    band_height_pct: float = DEFAULT_BAND_HEIGHT_PCT,
    top_box_pct: Optional[tuple] = None,
    top_box_text: str = "",
    logo_boxes: Optional[list] = None,
    logo_ai: bool = False,
    moving_logo: bool = False,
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
        blur_power: Blur power used in covering
        subtitle_offset_sec: Subtitle time offset
        subtitle_timing_scale: Subtitle timing scale
        video_speed: Video speed multiplier
        cover_mode: Cover mode used
        log_cb: Optional callback function for logging progress
        band_bottom_pct: Gap between the cover band and the bottom edge, % of height
        band_height_pct: Cover band height, % of video height
        top_box_pct: (left%, width%, height%) black box at the top edge, or None
        top_box_text: Text drawn on that box; blank for a plain box
        logo_boxes: Logo boxes (x, y, w, h) as fractions of the frame, covered at export
        logo_ai: Repaint logos with LaMa at export
        moving_logo: The film has a drifting channel name to repaint at export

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
                "subtitle_offset_sec": subtitle_offset_sec,
                "subtitle_timing_scale": subtitle_timing_scale,
                "video_speed": video_speed,
                "subtitle_font_scale": subtitle_font_scale,
                "subtitle_font_size": subtitle_font_size,
                "subtitle_margin_px": subtitle_margin_px,
                "srt_max_chars_per_line": srt_max_chars_per_line,
                "blur_power": blur_power,
                "band_bottom_pct": band_bottom_pct,
                "band_height_pct": band_height_pct,
                "top_box_pct": None if top_box_pct is None else list(top_box_pct),
                "top_box_text": top_box_text,
                "logo_boxes": [list(box) for box in (logo_boxes or [])],
                "logo_ai": logo_ai,
                "moving_logo": moving_logo,
                # True: video nền chưa che, bước Xuất của tab Biên tập phải che.
                "cover_at_export": cover_meta.get("cover_at_export") is True,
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
    render_video: bool = True,
    partial_cb: Optional[Callable[[Path, int, int], None]] = None,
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
        render_video: False builds voices and timeline only (no MP4)
        partial_cb: ``(đường dẫn, số câu xong, tổng)`` gọi mỗi khi có bản timeline dở (U6)

    Returns:
        Dictionary containing:
            - dub_track: Path to dubbed audio track (WAV)
            - dub_video: Path to final dubbed video (MP4), only when render_video

    Raises:
        RuntimeError: If TTS synthesis or audio mixing fails
        ValueError: If no segments provided
    """
    _log = _make_log(log_cb)
    _log("\n" + "="*52 + "\n  BƯỚC 7: LỒNG TIẾNG TIẾNG VIỆT\n" + "="*52)

    # Cùng quy tắc chọn địa chỉ với render_dubbed_outputs.
    api_base = dub_remote_api_base if "3900" in (dub_remote_api_base or "") else ""
    _log_vram_before_voicestudio(api_base, log_cb)
    ensure_voicestudio_ready(api_base, log_cb)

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
        render_video=render_video,
        partial_cb=partial_cb,
    )
    _log(f"✓  Exported: {dubbed['dub_track'].name}")
    if "dub_video" in dubbed:
        _log(f"✓  Exported: {dubbed['dub_video'].name}")
    return dubbed


# ─────────────────────────────────────────────
#  PIPELINE ĐẦY ĐỦ (giữ nguyên cho nút "Bắt Đầu Xử Lý")
# ─────────────────────────────────────────────

def _log_translation_review(segs_vi: list, out_dir: str, _log: Callable[[str], None]) -> None:
    """Rà bản dịch vừa xong (luật: dịch xong bắt buộc kiểm tra) và ghi ``kiem_tra_ban_dich.txt``."""
    try:
        report, issues = write_review_report(segs_vi, Path(out_dir))
    except OSError as exc:
        logger.warning("Cannot write translation review: %s", exc)
        _log(f"⚠  Không ghi được báo cáo kiểm tra bản dịch: {exc}")
        return
    if not issues:
        _log(f"✓  Rà bản dịch: {len(segs_vi)} câu, không thấy lỗi máy bắt được ({report.name}).")
        return
    _log(f"⚠  Rà bản dịch: {len(issues)} vấn đề / {len(segs_vi)} câu, xem {report.name}. Sửa trước khi lồng tiếng:")
    for issue in issues[:10]:
        _log(f"   #{issue.index} [{issue.message}] {issue.text}")
    if len(issues) > 10:
        _log(f"   ... và {len(issues) - 10} vấn đề khác trong {report.name}")


def _has_moving_logo(raw_video: str, enabled: bool, log_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Phim có dòng chữ mờ trôi quanh khung hình không; lỗi dò không chặn cả pipeline."""
    if not enabled:
        return False
    try:
        return bool(find_moving_logo(Path(raw_video), log_cb)[1])
    except Exception as exc:  # OCR/ffmpeg đủ loại lỗi, bước này chỉ là phần thêm
        logger.warning("Moving logo detection failed: %s", exc)
        _make_log(log_cb)(f"⚠  Không dò được chữ trôi ({exc}); hãy tự xem video.")
        return False


def _find_logos(
    raw_video: str,
    enabled: bool,
    cover_mode: str,
    band_bottom_pct: float,
    band_height_pct: float,
    log_cb: Optional[Callable[[str], None]] = None,
    keep_disclosure: bool = True,
) -> list:
    """Dò logo/watermark cố định ở góc video (luật: có logo thì phải che).

    Bỏ qua vùng dải che sub gốc để chữ sub không bị nhận nhầm. Lỗi dò không chặn cả pipeline:
    ghi cảnh báo để người dùng tự kiểm tra và bật ô đen che logo bằng tay.
    """
    if not enabled:
        return []
    _log = _make_log(log_cb)
    _log("->  Dò logo/watermark ở góc video...")
    exclude = None
    try:
        _w, h = get_dims(Path(raw_video))
        if cover_mode != "none" and h:
            top_y, bottom_y = band_from_percent(h, band_bottom_pct, band_height_pct)
            exclude = (top_y / h, bottom_y / h)
        return [list(box) for box in detect_logo_boxes(Path(raw_video), exclude_rows=exclude, log_cb=log_cb,
                                                           keep_disclosure=keep_disclosure)]
    except (OSError, RuntimeError, ValueError) as exc:
        logger.warning("Logo detection failed: %s", exc)
        _log(f"⚠  Không dò được logo ({exc}); hãy tự xem video và bật ô che logo nếu cần.")
        return []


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
    stop_after_translate: bool = False,
    subtitle_source: str = "whisper",
    band_bottom_pct: float = DEFAULT_BAND_BOTTOM_PCT,
    band_height_pct: float = DEFAULT_BAND_HEIGHT_PCT,
    top_box_pct: Optional[tuple] = None,
    top_box_text: str = "",
    auto_logo_cover: bool = True,
    logo_ai_inpaint: bool = True,
    logo_remove_ai_label: bool = False,
    partial_cb: Optional[Callable[[Path, int, int], None]] = None,
    options_cb: Optional[Callable[[str], dict]] = None,
    preview_cb: Optional[Callable[[Path], None]] = None,
) -> Optional[str]:
    """Process video: download, transcribe, translate, and add subtitles.

    Args:
        source_input: Video URL or local file path
        cover_mode: Subtitle covering mode (none, blur, blackbar)
        burn_sub: Whether to burn subtitles into video
        log_cb: Logging callback function
        stop_after_translate: Stop right after step 3 (checkpoint kept) so the
            translation can be reviewed; call again to resume from step 4.
        partial_cb: Called as ``(path, done, total)`` whenever dubbing writes a partial
            ``dub_timeline.partial.json`` (the timeline tab may open it read-only early).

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

    def _latest(stage: str) -> dict:
        return (options_cb(stage) or {}) if options_cb else {}

    def _preview(video, segments) -> None:
        """Đẩy kết quả đang có sang tab Biên tập; lỗi ở đây không được làm hỏng lượt xử lý."""
        if not preview_cb or not video:
            return
        try:
            preview_cb(write_preview_timeline(Path(out_dir), Path(video), segments))
        except Exception as exc:
            _log(f"[WARN] Khong cap nhat duoc xem truoc o tab Bien tap: {exc}")

    try:
        _log_runtime_memory(log_cb, "start")
        state = _load_checkpoint(source_input, enable_dub) or {"current_step": 0}
        state, resume_notes = apply_resume_check(state)
        for note in resume_notes:
            _log(f"⚠  {note}")
        if (not enable_dub and state["current_step"] >= 4
                and (state.get("cover_meta") or {}).get("cover_at_export") is True):
            # Lượt trước có lồng tiếng nên video nền chưa che; không lồng tiếng thì phải che ngay.
            _log("⚠  Lượt trước chưa che sub gốc (để dành lúc Xuất); lượt này không lồng tiếng nên làm lại từ bước 4.")
            state["current_step"] = 3  # bước 4 chạy lại sẽ ghi đè final_video / cover_meta / srt_path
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

        if state["current_step"] < 4:
            unlock_subtitle_edits(out_dir)  # U11: chưa qua điểm khoá thì tab Biên tập sửa lại được phụ đề

        _preview(final_video if state["current_step"] >= 4 else raw_video, segs_vi or segs)

        if state["current_step"] < 2:
            live = _latest("transcribe")
            isolate_vocals = live.get("isolate_vocals", isolate_vocals)
            segs = step2_transcribe(
                raw_audio, log_cb, isolate_vocals=isolate_vocals,
                video_path=raw_video, out_dir=out_dir,
                subtitle_source=live.get("subtitle_source", subtitle_source),
                band_bottom_pct=live.get("band_bottom_pct", band_bottom_pct),
                band_height_pct=live.get("band_height_pct", band_height_pct),
            )
            state.update(segs=segs, current_step=2)
            _save_checkpoint(source_input, state)
            _preview(raw_video, segs)

        if state["current_step"] < 3:
            live = _latest("translate")
            subtitle_offset_sec = live.get("subtitle_offset_sec", subtitle_offset_sec)
            subtitle_timing_scale = live.get("subtitle_timing_scale", subtitle_timing_scale)
            video_speed = live.get("video_speed", video_speed)

            def save_translation_progress(translated: list[str | list[dict]]) -> None:
                state["translation_progress"] = translated
                _save_checkpoint(source_input, state)

            segs_vi = step3_translate(
                segs, subtitle_timing_scale, subtitle_offset_sec, video_speed, log_cb,
                translation_progress=translation_progress, progress_cb=save_translation_progress,
            )
            if not segs_vi:
                # Video không có lời (hoặc chỉ có tiếng ồn): báo rõ thay vì chạy tiếp tới "HOÀN TẤT".
                # Lùi checkpoint về bước 1 để lần sau nhận dạng lại từ đầu (đổi tuỳ chọn tách nhạc nền...).
                state["current_step"] = 1
                for key in ("segs", "segs_vi", "translation_progress"):
                    state.pop(key, None)
                _save_checkpoint(source_input, state)
                raise RuntimeError(
                    "Không có lời thoại để dịch (Whisper không nhận ra tiếng nói). "
                    "Kiểm tra video có tiếng nói không, hoặc thử đổi tuỳ chọn tách nhạc nền rồi xử lý lại; "
                    "lần sau sẽ nhận dạng lại từ bước 2."
                )
            state.update(segs_vi=segs_vi, current_step=3)
            state.pop("translation_progress", None)
            _save_checkpoint(source_input, state)
            _log_translation_review(segs_vi, out_dir, _log)
            _preview(raw_video, segs_vi)

        if state["current_step"] == 3:
            stop_after_translate = _latest("review").get("stop_after_translate", stop_after_translate)
        if stop_after_translate and state["current_step"] == 3:
            _log("⏸  Đã dịch xong — dừng để kiểm tra bản dịch trước khi che sub/lồng tiếng.")
            return str(Path(out_dir).resolve())

        if state["current_step"] < 4:
            live = _latest("cover")
            cover_mode = live.get("cover_mode", cover_mode)
            blur_power = live.get("blur_power", blur_power)
            band_bottom_pct = live.get("band_bottom_pct", band_bottom_pct)
            band_height_pct = live.get("band_height_pct", band_height_pct)
            top_box_pct = live.get("top_box_pct", top_box_pct)
            top_box_text = live.get("top_box_text", top_box_text)
            auto_logo_cover = live.get("auto_logo_cover", auto_logo_cover)
            logo_ai_inpaint = live.get("logo_ai_inpaint", logo_ai_inpaint)
            logo_remove_ai_label = live.get("logo_remove_ai_label", logo_remove_ai_label)
            burn_sub = live.get("burn_sub", burn_sub)
            enable_dub = live.get("enable_dub", enable_dub)
            srt_max_chars_per_line = live.get("srt_max_chars_per_line", srt_max_chars_per_line)
            subtitle_font_scale = live.get("subtitle_font_scale", subtitle_font_scale)
            subtitle_font_size = live.get("subtitle_font_size", subtitle_font_size)
            subtitle_margin_px = live.get("subtitle_margin_px", subtitle_margin_px)
            logo_boxes = _find_logos(raw_video, auto_logo_cover, cover_mode, band_bottom_pct, band_height_pct, log_cb,
                                     keep_disclosure=not logo_remove_ai_label)
            moving_logo = _has_moving_logo(raw_video, auto_logo_cover and logo_ai_inpaint, log_cb)
            if enable_dub:
                result4 = step4_defer_cover(
                    raw_video, out_dir, cover_mode,
                    blur_power=blur_power, video_speed=video_speed, log_cb=log_cb,
                    band_bottom_pct=band_bottom_pct, band_height_pct=band_height_pct,
                )
            else:
                result4 = step4_cover(
                    raw_video, out_dir, cover_mode,
                    blur_power=blur_power, video_speed=video_speed, log_cb=log_cb,
                    band_bottom_pct=band_bottom_pct, band_height_pct=band_height_pct,
                    top_box_pct=top_box_pct, top_box_text=top_box_text,
                    logo_boxes=logo_boxes, logo_ai=logo_ai_inpaint, moving_logo=moving_logo,
                )
            final_video, cover_meta = result4["final_video"], result4["cover_meta"]
            # U11: điểm khoá — chỉnh sửa phụ đề ở tab Biên tập đi vào segs_vi trước khi xuất SRT và lồng tiếng.
            segs_vi = take_subtitle_edits(out_dir, segs_vi, _log)
            srt_path = step5_export(
                segs_vi, out_dir, title, cover_meta, raw_video,
                srt_max_chars_per_line=srt_max_chars_per_line, subtitle_font_scale=subtitle_font_scale,
                subtitle_font_size=subtitle_font_size, subtitle_margin_px=subtitle_margin_px,
                blur_power=blur_power,
                subtitle_offset_sec=subtitle_offset_sec, subtitle_timing_scale=subtitle_timing_scale,
                video_speed=video_speed, cover_mode=cover_mode, log_cb=log_cb,
                band_bottom_pct=band_bottom_pct, band_height_pct=band_height_pct,
                top_box_pct=top_box_pct, top_box_text=top_box_text,
                logo_boxes=logo_boxes, logo_ai=logo_ai_inpaint, moving_logo=moving_logo,
            )
            state.update(segs_vi=segs_vi, final_video=final_video, cover_meta=cover_meta, srt_path=srt_path, current_step=4)
            _save_checkpoint(source_input, state)
            clear_subtitle_edits(out_dir)  # U11: checkpoint đã giữ bản đã sửa nên bỏ file chỉnh sửa
            _preview(final_video, segs_vi)

        # Bước 6: Burn sub (optional). Lượt có lồng tiếng không tạo video ở đây: che sub gốc,
        # ghi sub Việt và trộn giọng đều làm lúc Xuất ở tab Biên tập.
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
            dub_segments = list(segs_vi)
            if srt_path:
                parsed = parse_srt(Path(srt_path))
                if parsed:
                    dub_segments = parsed

            dub_preset_voice = _latest("dub").get("dub_preset_voice", dub_preset_voice)
            step7_dub(
                final_video, dub_segments, out_dir,
                dub_mode=dub_mode,
                dub_backend_mode=dub_backend_mode,
                dub_remote_api_base=dub_remote_api_base,
                dub_preset_voice=dub_preset_voice,
                dub_ref_audio=dub_ref_audio,
                dub_ref_text=dub_ref_text,
                dub_voice_volume=dub_voice_volume,
                dub_source_volume=dub_source_volume,
                dub_mix_mode=dub_mix_mode,
                log_cb=log_cb,
                render_video=False,
                partial_cb=partial_cb,
            )
            _log("→  Chưa tạo file video. Mở tab 'Biên tập video', chỉnh sub / giọng rồi bấm Xuất.")

        if preview_cb and not enable_dub:  # không lồng tiếng thì không có timeline thật thay bản xem trước
            (Path(out_dir) / PARTIAL_FILENAME).unlink(missing_ok=True)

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
            if Path(temp_dir).exists():
                _log(f"[WARN] Khong xoa het thu muc tam {temp_dir}; lan tai sau se tu don file cu truoc khi tai.")
        elif temp_dir and Path(temp_dir).exists():
            _log("[INFO] Giu file tam de lan xu ly sau tiep tuc dung buoc dang do.")
