"""Locate render artifacts for an exact subtitle preview."""
from pathlib import Path


def resolve_render_preview(output_dir: str) -> tuple[Path | None, Path | None]:
    """Return the clean render paired with its real SRT for a single overlay pass."""
    folder = Path(output_dir)
    srt_path = folder / "file_sub_viet.srt"
    if not folder.is_dir() or not srt_path.is_file():
        return None, None
    video_path = folder / "video_ready.mp4"
    if video_path.is_file():
        return video_path, srt_path
    return None, srt_path
