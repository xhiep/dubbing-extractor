"""Burn subtitles into video."""
import logging
import subprocess
from pathlib import Path
from typing import Optional, Callable

logger = logging.getLogger(__name__)

# Hệ tọa độ libass khi đọc SRT: header ASS do ffmpeg sinh ra có PlayRes 384x288 và MarginL/R = 10.
# FontSize/MarginV/Outline trong force_style là đơn vị của hệ này, KHÔNG phải pixel video.
SRT_PLAY_RES_X = 384
SRT_PLAY_RES_Y = 288
SRT_DEFAULT_MARGIN_X = 10
BURN_OUTLINE = 2

from .ffmpeg_wrapper import ffmpeg_cmd, get_dims
from .video_encoder import _has_nvenc, _build_enc_args, _run_ff

def _check_libass() -> bool:
    """Check if ffmpeg has libass support for subtitle rendering."""
    try:
        ff = ffmpeg_cmd()
        r  = subprocess.run([ff, "-hide_banner", "-filters"],
                            capture_output=True, text=True, timeout=5)
        return "subtitles" in r.stdout
    except (subprocess.SubprocessError, OSError) as e:
        logger.debug(f"Could not check libass support: {e}")
        return False

def _compute_burn_margin(h: int, subtitle_top_y: Optional[int], subtitle_bottom_y: Optional[int]) -> int:
    """Calculate margin for burning subtitles.
    
    Args:
        h: Video height
        subtitle_top_y: Top Y position of detected old subtitles
    
    Returns:
        Margin value in pixels
    """
    if subtitle_bottom_y is not None:
        return min(max(28, h - subtitle_bottom_y + 18), int(h * 0.22))
    if subtitle_top_y is None:
        return max(28, int(h * 0.035))
    return min(max(28, h - subtitle_top_y + 14), int(h * 0.22))

def center_in_band_margin(video_height: int, band_top_y: int, band_bottom_y: int, font_size: int) -> int:
    """MarginV (đơn vị libass) để tâm ô chữ một dòng trùng tâm dải ``band_top_y..band_bottom_y``."""
    scale = video_height / SRT_PLAY_RES_Y
    center = (band_top_y + band_bottom_y) / 2
    return round((video_height - center) / scale - font_size / 2)


def compute_subtitle_layout(
    video_height: int,
    subtitle_top_y: Optional[int],
    subtitle_bottom_y: Optional[int] = None,
    font_scale: float = 1.0,
    font_size_override: int = 0,
    margin_offset: int = 0,
) -> dict:
    """Return the same subtitle sizing/position values used by burn_subtitle.

    Khi biết cả mép trên và mép dưới của dải che sub gốc, dòng sub Việt được đặt NẰM GIỮA dải
    (luật kiểm tra trước khi đăng). MarginV tính theo đơn vị libass (cao ``SRT_PLAY_RES_Y``),
    không phải pixel video: ``(h - tâm_dải) / (h / 288) - font_size / 2``.
    ``margin_offset`` vẫn cộng thêm để người dùng tinh chỉnh.
    """
    if font_size_override and font_size_override > 0:
        font_size = max(10, int(font_size_override))
    else:
        font_size = max(14, int(video_height * 0.030 * max(font_scale, 0.5)))
    if subtitle_top_y is not None and subtitle_bottom_y is not None and video_height > 0:
        margin_v = center_in_band_margin(video_height, subtitle_top_y, subtitle_bottom_y, font_size) + margin_offset
    else:
        margin_v = _compute_burn_margin(video_height, subtitle_top_y, subtitle_bottom_y) + margin_offset
    margin_v = max(8, min(margin_v, int(video_height * 0.45)))
    return {
        "margin_v": margin_v,
        "font_size": font_size,
    }

def build_burn_force_style(font_size: int, margin_v: int) -> str:
    """``force_style`` dùng chung cho video xuất và khung xem trước FFmpeg."""
    return (
        f"FontName=Arial,"
        f"FontSize={font_size},"
        f"PrimaryColour=&H00FFFFFF,"
        f"OutlineColour=&H00000000,"
        f"BackColour=&H60000000,"
        f"Bold=1,"
        f"Outline={BURN_OUTLINE},"
        f"Shadow=1,"
        f"Alignment=2,"
        f"MarginV={margin_v}"
    )

def project_layout_to_frame(layout: dict, frame_width: float, frame_height: float) -> dict:
    """Đổi kết quả ``compute_subtitle_layout`` (đơn vị libass) ra pixel của một khung hình.

    Khung có thể là video gốc hoặc vùng video đang hiển thị (cùng tỉ lệ khung).

    Returns:
        ``font_cell_px``: chiều cao ô chữ (ascent + descent, cũng là khoảng cách giữa hai dòng);
        ``margin_bottom_px``: từ đáy khung tới đáy ô chữ dòng cuối;
        ``wrap_width_px``: bề rộng tối đa của một dòng trước khi libass ngắt;
        ``outline_px``: độ dày viền.
    """
    scale = frame_height / SRT_PLAY_RES_Y
    text_area = (SRT_PLAY_RES_X - 2 * SRT_DEFAULT_MARGIN_X) / SRT_PLAY_RES_X
    return {
        "font_cell_px": layout["font_size"] * scale,
        "margin_bottom_px": layout["margin_v"] * scale,
        "wrap_width_px": frame_width * text_area,
        "outline_px": BURN_OUTLINE * scale,
    }

def burn_subtitle(
    src: Path,
    srt: Path,
    dst: Path,
    subtitle_top_y: Optional[int],
    subtitle_bottom_y: Optional[int] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    font_scale: float = 1.0,
    font_size_override: int = 0,
    margin_offset: int = 0,
) -> None:
    """Burn Vietnamese subtitles into video using FFmpeg libass.

    Embeds SRT subtitles directly into video frames with customizable styling.
    Automatically positions subtitles based on detected original subtitle locations.
    Uses NVENC GPU encoding when available, falls back to CPU.

    Args:
        src: Path to source video file
        srt: Path to SRT subtitle file
        dst: Path where output video will be saved
        subtitle_top_y: Top Y coordinate of original subtitles (for positioning)
        subtitle_bottom_y: Bottom Y coordinate of original subtitles
        log_cb: Optional callback function for logging progress
        font_scale: Font size scale multiplier
        font_size_override: Override font size in points (0 = auto-calculate)
        margin_offset: Additional margin offset in pixels

    Raises:
        RuntimeError: If FFmpeg subtitle burning fails
    """
    def _log(m):
        if log_cb:
            log_cb(m)
    
    # Check libass support
    if not _check_libass():
        _log("⚠  ffmpeg thieu libass - khong the burn subtitle")
        return
    
    _, h = get_dims(src)
    layout = compute_subtitle_layout(
        h,
        subtitle_top_y,
        subtitle_bottom_y,
        font_scale=font_scale,
        font_size_override=font_size_override,
        margin_offset=margin_offset,
    )
    margin_v = layout["margin_v"]
    font_size = layout["font_size"]
    
    _log(f"->  Ghi sub | MarginV={margin_v}px | FontSize={font_size}pt")
    
    # Escape SRT path for ffmpeg
    srt_esc = str(srt).replace("\\", "\\\\").replace(":", "\\:")
    style = build_burn_force_style(font_size, margin_v)
    
    nvenc = _has_nvenc()
    enc_args, label = _build_enc_args(nvenc)
    _log(f"->  Encoder: {label}")

    ff = ffmpeg_cmd()

    def _make_cmd(enc: list, hwaccel: bool) -> list:
        return [
            ff, "-y",
            *(["-hwaccel", "cuda"] if hwaccel else []),
            "-i", str(src),
            "-vf", f"subtitles='{srt_esc}':force_style='{style}'",
            "-map", "0:v:0",
            "-map", "0:a?",
            *enc,
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(dst),
        ]

    _log("->  Dang render sub vao video...")
    try:
        if not nvenc:
            _run_ff(_make_cmd(enc_args, False), log_cb)
        else:
            # NVENC thử giải mã CUDA trước (khung về RAM, libass vẫn chạy CPU); lỗi thì thử lại không hwaccel
            try:
                _run_ff(_make_cmd(enc_args, True), log_cb)
            except RuntimeError:
                _log("⚠  Giai ma CUDA that bai khi burn sub, thu lai NVENC khong hwaccel...")
                _run_ff(_make_cmd(enc_args, False), log_cb)
    except RuntimeError:
        if not nvenc:
            raise
        _log("⚠  NVENC that bai khi burn sub, thu CPU...")
        enc_args_cpu, _ = _build_enc_args(False)
        _run_ff(_make_cmd(enc_args_cpu, False), log_cb)
    
    _log(f"✓  Video co sub: {dst.stat().st_size/1024/1024:.1f} MB")
