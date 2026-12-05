"""Locate render artifacts for an exact subtitle preview."""
import os
import shutil
from pathlib import Path

ORIGINAL_STEM = "video_goc"


def keep_original_video(raw_video: Path, output_dir: Path) -> Path:
    """Giữ video gốc trong thư mục output để canh dải che trên đúng sub gốc.

    Dùng hard link (không tốn thêm đĩa), không được thì chép file.
    """
    raw_video, output_dir = Path(raw_video), Path(output_dir)
    target = output_dir / f"{ORIGINAL_STEM}{raw_video.suffix or '.mp4'}"
    if target.exists() and os.path.samefile(raw_video, target):
        return target
    for old in output_dir.glob(f"{ORIGINAL_STEM}.*"):
        old.unlink()
    try:
        os.link(raw_video, target)
    except OSError:
        shutil.copy2(raw_video, target)
    return target


def resolve_render_preview(output_dir: str) -> tuple[Path | None, Path | None]:
    """Return the video to preview paired with its real SRT.

    The kept original comes first, so the cover band can be fitted over the old
    subtitles; outputs rendered before it was kept fall back to the clean render.
    """
    folder = Path(output_dir)
    srt_path = folder / "file_sub_viet.srt"
    if not folder.is_dir() or not srt_path.is_file():
        return None, None
    for video_path in [*sorted(folder.glob(f"{ORIGINAL_STEM}.*")), folder / "video_ready.mp4"]:
        if video_path.is_file():
            return video_path, srt_path
    return None, srt_path


def subtitle_time(video_path: str, video_sec: float, render_meta: dict) -> float:
    """Giây trên video đang xem -> giây trên file SRT (đã chia tốc độ video)."""
    if Path(video_path).stem != ORIGINAL_STEM:
        return video_sec
    return video_sec / (float(render_meta.get("video_speed") or 1.0) or 1.0)
