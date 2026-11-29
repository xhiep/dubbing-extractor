"""Resolve the folder opened by the output shortcut."""
from pathlib import Path


def resolve_output_folder(last_render_dir: str, output_base_dir: str, project_dir: Path) -> Path:
    """Use an existing render folder, otherwise always expose the output root."""
    last_folder = Path(last_render_dir) if last_render_dir else None
    if last_folder and last_folder.is_dir():
        return last_folder
    base_folder = Path(output_base_dir)
    return base_folder if base_folder.is_absolute() else project_dir / base_folder
