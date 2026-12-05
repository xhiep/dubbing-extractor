"""Locate dub_timeline.json and explain clearly why it is missing.

Pure logic (no Qt / tkinter) so it can be unit-tested anywhere.

Background: the preview tab resolves the output folder by ``file_sub_viet.srt``,
but ``dub_timeline.json`` is only written when the run had dubbing enabled
(``enable_dub=True``). A folder can therefore exist for preview while the
timeline editor has nothing to load.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

TIMELINE_FILENAME = "dub_timeline.json"
# Bản dở ghi trong lúc đang tạo giọng (U6); file RIÊNG, không bao giờ đè bản thật. Hằng này là nơi định nghĩa duy nhất.
PARTIAL_FILENAME = "dub_timeline.partial.json"

NO_OUTPUT_SHORT = "Chưa có output"
MISSING_TIMELINE_SHORT = "Chưa có timeline lồng tiếng"
NO_OUTPUT_MESSAGE = (
    "Chưa có output nào. Hãy chạy Xử lý ở tab 'Xử lý' trước."
)
MISSING_TIMELINE_MESSAGE = (
    "Chưa có timeline lồng tiếng — bật 'Tạo video lồng tiếng Việt' "
    "ở tab Lồng tiếng rồi Xử lý lại."
)


@dataclass(frozen=True)
class TimelineLookup:
    """Result of looking for a dub timeline.

    ``path`` is set only when the file exists. ``message`` is always a
    user-facing Vietnamese sentence; ``searched`` is the exact path that was
    looked at (None when there was no output folder at all).
    ``is_partial`` is True when ``path`` is the in-progress timeline
    (``dub_timeline.partial.json``): view/listen only, never saved or exported.
    """

    path: Optional[Path]
    message: str
    searched: Optional[Path] = None
    other_with_timeline: Optional[Path] = None
    short: str = ""
    is_partial: bool = False

    @property
    def found(self) -> bool:
        return self.path is not None


def _newest_dir_with_timeline(output_root: Path, exclude: Optional[Path]) -> Optional[Path]:
    if not output_root.exists():
        return None
    candidates = [
        p for p in output_root.iterdir()
        if p.is_dir() and p != exclude and (p / TIMELINE_FILENAME).exists()
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def plan_timeline_reload(output_dir: Optional[str], current: Optional[Path]) -> tuple[Optional[Path], bool]:
    """Sau khi xử lý xong: trả ``(timeline cần nạp hoặc None, có lưu timeline đang mở trước không)``.

    Không lưu khi timeline đang mở chính là file vừa được ghi lại: bản trong bộ nhớ đã cũ,
    lưu sẽ đè mất kết quả mới.
    """
    if not output_dir:
        return None, False
    target = Path(output_dir) / TIMELINE_FILENAME
    if not target.exists():
        return None, False
    save_first = current is not None and Path(current).resolve() != target.resolve()
    return target, save_first


def locate_dub_timeline(output_dir: str, output_root: Path) -> TimelineLookup:
    """Look for ``dub_timeline.json`` in ``output_dir``; if absent, fall back to the partial one.

    ``output_dir`` is what ``resolve_latest_srt_output`` returned ('' if none).
    ``output_root`` is only used to hint at another run that does have a
    timeline; it never changes which file is loaded.
    """
    if not output_dir:
        return TimelineLookup(path=None, message=NO_OUTPUT_MESSAGE, short=NO_OUTPUT_SHORT)

    folder = Path(output_dir)
    target = folder / TIMELINE_FILENAME
    if target.exists():
        return TimelineLookup(path=target, message="", searched=target)

    partial = folder / PARTIAL_FILENAME
    if partial.exists():
        return TimelineLookup(path=partial, message="", searched=target, is_partial=True)

    other = _newest_dir_with_timeline(output_root, exclude=folder)
    message = f"{MISSING_TIMELINE_MESSAGE}\nĐã tìm: {target}"
    if other is not None:
        message += (
            f"\nLưu ý: thư mục khác có timeline: {other} "
            "(không phải bản xử lý mới nhất)."
        )
    return TimelineLookup(
        path=None,
        message=message,
        searched=target,
        other_with_timeline=other,
        short=MISSING_TIMELINE_SHORT,
    )
