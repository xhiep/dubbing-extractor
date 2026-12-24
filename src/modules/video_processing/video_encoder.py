"""Video encoding with NVENC GPU support."""
import logging
import re
import subprocess
from pathlib import Path
from typing import Optional, Callable, Tuple, List, Dict, Any, Sequence

logger = logging.getLogger(__name__)

from .ffmpeg_wrapper import ffmpeg_cmd
from .logo_inpaint import LogoPatch, make_logo_patches
from .moving_logo import make_moving_patch
from ...utils.top_box_text import render_top_box_text

def _has_nvenc() -> bool:
    try:
        ff = ffmpeg_cmd()
        r  = subprocess.run([ff, "-hide_banner", "-encoders"],
                            capture_output=True, text=True, timeout=5)
        return "h264_nvenc" in r.stdout
    except (subprocess.SubprocessError, OSError) as e:
        logger.debug(f"Could not detect NVENC support: {e}")
        return False

def _build_enc_args(use_nvenc: bool) -> tuple:
    """Trả về (enc_args_list, label)."""
    if use_nvenc:
        return (
            ["-pix_fmt", "yuv420p",
             "-c:v", "h264_nvenc", "-preset", "p4",
             "-cq", "18", "-rc", "vbr", "-b:v", "0"],
            "NVENC GPU",
        )
    return (
        ["-pix_fmt", "yuv420p",
         "-c:v", "libx264", "-crf", "18", "-preset", "fast"],
        "libx264 CPU",
    )

def boxblur_radii(band_h: int) -> tuple[int, int]:
    """Bán kính boxblur hợp lệ cho FFmpeg (luôn < nửa kích thước mặt phẳng Y/UV kể cả khi band_h lẻ)."""
    luma_r = min(25, max(0, band_h // 2 - 1))
    chroma_r = min(25, max(0, (band_h // 2) // 2 - 1))
    return luma_r, chroma_r


def _blur_band_filter(top_y: int, band_h: int, blur_power: int, source: str = "[0:v]") -> tuple[str, str]:
    """Làm mờ một dải ngang hết khung, suốt cả video.

    Trả về (filter_complex_string, output_label).
    """
    luma_r, chroma_r = boxblur_radii(band_h)
    parts = [
        f"{source}split=2[base][src]",
        f"[src]crop=iw:{band_h}:0:{top_y},boxblur=luma_radius={luma_r}:luma_power={blur_power}:"
        f"chroma_radius={chroma_r}:chroma_power={blur_power}[blurred]",
        f"[base][blurred]overlay=0:{top_y}[vcov]",
    ]
    return ";".join(parts), "[vcov]"


def _blackbar_band_filter(top_y: int, band_h: int, source: str = "[0:v]") -> tuple[str, str]:
    return f"{source}drawbox=x=0:y={top_y}:w=iw:h={band_h}:color=black:t=fill[vcov]", "[vcov]"

def clamp_band(frame_height: int, band: Tuple[int, int]) -> Tuple[int, int]:
    """Ép dải che ``(top_y, bottom_y)`` nằm trong khung."""
    top_y = max(0, min(int(band[0]), frame_height - 2))
    bottom_y = max(top_y + 1, min(int(band[1]), frame_height - 1))
    return top_y, bottom_y


def build_cover_chains(
    mode: str,
    band: Optional[Tuple[int, int]],
    blur_power: int,
    top_box: Optional[Tuple[int, int, int, int]],
    has_text_image: bool,
    logo_boxes: Sequence[Tuple[int, int, int, int]] = (),
    logo_patches: Sequence[LogoPatch] = (),
) -> Tuple[List[str], str]:
    """Các đoạn filter_complex che sub gốc / ô đen, dùng chung cho video xuất và 'Khung thật'.

    ``band`` đã qua :func:`clamp_band`; ảnh chữ trên ô đen (nếu có) là input số 1.
    ``logo_boxes`` là các hộp pixel ``(x, y, w, h)`` (không chạm mép khung) xoá bằng ``delogo``.
    ``logo_patches`` là miếng vá AI đã xoá logo, là các input đứng sau ảnh chữ (hộp đã vá thì không đưa vào ``logo_boxes``).
    Trả ``(các đoạn, nhãn đầu ra)``; không có gì để che thì ``([], "[0:v]")``.
    """
    chains: List[str] = []
    current = "[0:v]"
    # Xoá logo trước, để dải che sub gốc luôn là lớp cuối (delogo nội suy từ viền, không được làm sáng dải che).
    for index, patch in enumerate(logo_patches):
        source = index + (2 if has_text_image else 1)
        chains.append(f"[{source}:v]setpts=PTS-{patch.half_frame:.6f}/TB[vpatch{index}]")
        chains.append(f"{current}[vpatch{index}]overlay={patch.x}:{patch.y}[vlogo{index}]")
        current = f"[vlogo{index}]"
    for index, (x, y, box_w, box_h) in enumerate(logo_boxes or (), len(logo_patches)):
        chains.append(f"{current}delogo=x={x}:y={y}:w={box_w}:h={box_h}[vlogo{index}]")
        current = f"[vlogo{index}]"
    if mode != "none" and band is not None:
        top_y, bottom_y = band
        band_h = bottom_y - top_y + 1
        if mode == "blackbar":
            cover_chain, current = _blackbar_band_filter(top_y, band_h, current)
        else:
            power = max(1, min(10, int(blur_power or 4)))
            cover_chain, current = _blur_band_filter(top_y, band_h, power, current)
        chains.append(cover_chain)
    if top_box is not None:
        x, y, box_w, box_h = top_box
        chains.append(f"{current}drawbox=x={x}:y={y}:w={box_w}:h={box_h}:color=black:t=fill[vtop]")
        current = "[vtop]"
        if has_text_image:
            chains.append(f"{current}[1:v]overlay={x}:{y}[vtxt]")
            current = "[vtxt]"
    return chains, current


def _atempo_chain(speed: float) -> str:
    speed = max(0.5, min(100.0, float(speed)))
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    while speed < 0.5:
        parts.append("atempo=0.5")
        speed /= 0.5
    parts.append(f"atempo={speed:.5f}")
    return ",".join(parts)

def _run_ff(cmd, log_cb=None) -> int:
    """Chạy ffmpeg, parse progress, trả về returncode. Raise RuntimeError nếu lỗi."""
    proc = subprocess.Popen(
        cmd,
        stderr=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
    )
    # "with" đóng pipe stderr và đợi tiến trình, kể cả khi có lỗi giữa chừng.
    with proc:
        dur       = None
        err_lines = []
        for line in proc.stderr:
            err_lines.append(line.rstrip())
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", line)
            if m:
                h2, mi, s = m.groups()
                dur = int(h2)*3600 + int(mi)*60 + float(s)
            m2 = re.search(r"time=\s*(\d+):(\d+):(\d+\.\d+)", line)
            if m2 and dur:
                h2, mi, s = m2.groups()
                cur = int(h2)*3600 + int(mi)*60 + float(s)
                pct = min(cur / dur * 100, 100)
                if log_cb:
                    log_cb(f"  Render: {pct:.1f}%")
        proc.wait()
    if proc.returncode != 0:
        tail = "\n".join(err_lines[-20:])
        raise RuntimeError(f"ffmpeg that bai! (code {proc.returncode})\n{tail}")
    return proc.returncode

def _copy_video_passthrough(src: Path, dst: Path, log_cb=None, video_speed: float = 1.0):
    """Copy video without re-encoding when no speed adjustment is required."""
    def _log(m): 
        if log_cb:
            log_cb(m)

    if abs(float(video_speed) - 1.0) > 0.001:
        raise ValueError("Passthrough chi hop le khi toc do video = 1.0")

    _log("->  Copy video (passthrough)...")
    ff = ffmpeg_cmd()
    cmd = [
        ff, "-y",
        "-i", str(src),
        "-c", "copy",
        "-movflags", "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    _log(f"✓  Video copied: {dst.stat().st_size/1024/1024:.1f} MB")

def render_clean_video(
    src: Path,
    dst: Path,
    mode: str,
    band: Optional[Tuple[int, int]],
    log_cb: Optional[Callable[[str], None]] = None,
    blur_power: int = 4,
    video_speed: float = 1.0,
    top_box: Optional[Tuple[int, int, int, int]] = None,
    top_box_text: str = "",
    logo_boxes: Sequence[Tuple[int, int, int, int]] = (),
    logo_ai: bool = False,
    moving_logo: bool = False,
) -> Dict[str, Any]:
    """Render video with subtitle covering.
    
    Args:
        src: Source video path
        dst: Destination video path
        mode: Cover mode (none, blur, blackbar)
        band: (top_y, bottom_y) of the full-width area covered for the whole video
        top_box: (x, y, w, h) painted black for the whole video (logo cover), or None
        top_box_text: Call-to-action drawn on top_box; blank for a plain box
        logo_boxes: Pixel boxes (x, y, w, h) of logos/watermarks removed with ``delogo``
        logo_ai: Repaint the logos with LaMa instead; falls back to ``delogo`` when it cannot run
        moving_logo: Also repaint a faint channel name drifting around the frame (needs ``logo_ai``)
        log_cb: Logging callback
    
    Returns:
        Metadata dict with subtitle_top_y and other info
    """
    from .ffmpeg_wrapper import get_dims
    
    def _log(m): 
        if log_cb:
            log_cb(m)
    
    w, h = get_dims(src)
    orient = "Portrait" if h > w else "Landscape"
    meta = {
        "mode": mode,
        "video_speed": float(video_speed or 1.0),
        "applied": False,
        "subtitle_top_y": None,
        "subtitle_bottom_y": None,
        "cover_top_y": None,
        "cover_bottom_y": None,
        "region_count": 0,
    }

    speed = max(0.25, min(4.0, float(video_speed or 1.0)))
    logo_boxes = list(logo_boxes or ())
    moving_logo = moving_logo and logo_ai
    nothing_else = top_box is None and not logo_boxes and not moving_logo

    if mode == "none" and nothing_else and abs(speed - 1.0) <= 0.001:
        _log(f"->  {w}x{h} ({orient}) | Giu nguyen sub goc, khong che.")
        _copy_video_passthrough(src, dst, log_cb, speed)
        meta["subtitle_top_y"] = None
        return meta

    effective_mode = mode
    power = max(1, min(10, int(blur_power or 4)))
    top_y = bottom_y = 0

    if mode == "none" or band is None:
        effective_mode = "none"
        if nothing_else and abs(speed - 1.0) <= 0.001:
            _copy_video_passthrough(src, dst, log_cb, speed)
            return meta
    else:
        top_y, bottom_y = clamp_band(h, band)
        meta.update({
            "applied": True,
            "subtitle_top_y": top_y,
            "subtitle_bottom_y": bottom_y,
            "cover_top_y": top_y,
            "cover_bottom_y": bottom_y,
            "region_count": 1,
            "blur_power": power,
        })

    if top_box is not None:
        meta["top_box"] = list(top_box)
        _log(f"->  O den mep tren (che logo): x={top_box[0]} rong={top_box[2]} cao={top_box[3]}")

    if logo_boxes:
        meta["logo_boxes"] = [list(box) for box in logo_boxes]
        _log(f"->  Che {len(logo_boxes)} logo/watermark: " + ", ".join(f"x={b[0]} y={b[1]} {b[2]}x{b[3]}" for b in logo_boxes))

    logo_patches: list[LogoPatch] = []
    delogo_boxes = logo_boxes
    if logo_boxes and logo_ai:
        try:
            logo_patches = make_logo_patches(src, logo_boxes, dst.parent, log_cb)
            delogo_boxes = []
        except (RuntimeError, OSError) as e:
            _log(f"⚠  Khong xoa logo bang AI duoc ({str(e)[:200]}); dung delogo thay the.")
        meta["logo_ai"] = bool(logo_patches)
    if moving_logo:
        try:
            moving_patch = make_moving_patch(src, dst.parent, log_cb, logo_patches)
            if moving_patch is not None:
                logo_patches.append(moving_patch)
            meta["logo_ai"] = meta.get("logo_ai", True)
        except (RuntimeError, OSError) as e:
            _log(f"⚠  Khong xoa duoc chu troi ({str(e)[:200]}); chu nay con trong video.")
            meta["logo_ai"] = False

    text_image = None
    if top_box is not None and top_box_text.strip():
        text_image = render_top_box_text(top_box_text, top_box[2], top_box[3], dst.parent / "_top_box_text.png")
        if text_image is None:
            _log("⚠  O den qua nho, khong ve duoc chu. Tang do cao/rong cua o den.")

    nvenc = _has_nvenc()
    _log(f"->  {w}x{h} ({orient}) | che theo mode {effective_mode.upper()}")
    if abs(speed - 1.0) > 0.001:
        _log(f"->  Toc do video output = {speed:.2f}x")
    if effective_mode != "none":
        _log(f"->  Dai che ngang full, suot video: y={top_y}..{bottom_y} | Do mo={power}")

    def _make_cmd(use_nvenc: bool) -> tuple[list, str]:
        enc_args, label = _build_enc_args(use_nvenc)
        sped_up = abs(speed - 1.0) > 0.001
        chains, current = build_cover_chains(
            effective_mode, (top_y, bottom_y), power, top_box, text_image is not None,
            logo_boxes=delogo_boxes, logo_patches=logo_patches,
        )
        if sped_up:
            chains.append(f"{current}setpts=PTS/{speed:.6f}[vout];[0:a]{_atempo_chain(speed)}[aout]")
            current = "[vout]"
        filter_complex, output_label = ";".join(chains), current
        cmd = [
            ffmpeg_cmd(), "-y",
            "-i", str(src),
            *(["-i", str(text_image)] if text_image is not None else []),
            *(arg for patch in logo_patches for arg in ("-i", str(patch.path))),
            "-filter_complex", filter_complex,
            "-map", output_label,
            "-map", "[aout]" if sped_up else "0:a?",
            *enc_args,
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(dst),
        ]
        return cmd, label

    try:
        for attempt_nvenc in ([True, False] if nvenc else [False]):
            cmd, label = _make_cmd(attempt_nvenc)
            _log(f"->  Encoder: {label}")
            _log("->  Dang render video clean...")
            try:
                _run_ff(cmd, log_cb)
                _log(f"✓  Video ready: {dst.stat().st_size/1024/1024:.1f} MB")
                return meta
            except RuntimeError as e:
                if attempt_nvenc:
                    _log("⚠  NVENC that bai, chuyen sang CPU...")
                    _log(f"   Chi tiet: {str(e)[:220]}")
                    dst.unlink(missing_ok=True)
                    continue
                raise

        raise RuntimeError("Khong the render video (ca NVENC lan CPU deu that bai).")
    finally:
        if text_image is not None:
            text_image.unlink(missing_ok=True)
