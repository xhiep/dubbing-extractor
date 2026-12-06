"""U10: timeline tạm để tab Biên tập hiện video / phụ đề ngay khi từng bước xử lý xong.

Dùng chung tên file bản dở (``dub_timeline.partial.json``) nên được mở chỉ xem; lúc lồng tiếng
ghi bản dở có giọng thì file này được thay.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from ..utils.timeline_locator import PARTIAL_FILENAME
from .model import Project, SubtitleItem, Track, save_project
from .subtitle_edits import preview_rows


def _has_voices(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return any(track.get("clips") for track in data.get("tracks", []))
    except (OSError, ValueError, AttributeError):
        return False


def write_preview_timeline(out_dir: Path, video: Path, segments: Optional[list]) -> Path:
    """Ghi (nguyên tử) timeline chỉ có video và phụ đề; trả đường dẫn.

    Bản dở đã có giọng (lượt trước dừng giữa chừng) được giữ nguyên.
    """
    out_dir = Path(out_dir)
    target = out_dir / PARTIAL_FILENAME
    if target.exists() and _has_voices(target):
        return target
    try:
        video_ref = os.path.relpath(Path(video).resolve(), out_dir.resolve())
    except ValueError:  # Windows: khác ổ đĩa
        video_ref = str(Path(video).resolve())
    # id phụ đề do preview_rows đặt: U11 dựa vào đó để áp chỉnh sửa về đúng câu.
    subtitles = [
        SubtitleItem(id=row["id"], start_ms=row["start_ms"], end_ms=row["end_ms"], text=row["text"])
        for row in preview_rows(segments)
    ]
    project = Project(video=video_ref, tracks=[Track("A2", "dub", [])], subtitles=subtitles)
    temp = target.with_suffix(".json.part")
    save_project(project, temp)
    os.replace(temp, target)
    return target
