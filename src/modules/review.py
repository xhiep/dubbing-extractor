"""Export translated files for an external AI and import the revised versions.

Only subtitle *text* is ever replaced on import: cue numbers and timing lines are
kept byte-for-byte from the project files.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from .tts.audio_dubber import (
    _group_dub_segments, _group_dub_segments_with_ai, _remove_overlapping_duplicate_segments,
)
from ..utils.text_utils import srt_time

SCRIPT_NAME = "kich_ban_dich.txt"
SUB_NAME = "file_sub_viet.srt"
DUB_NAME = "file_sub_viet_long_tieng.srt"
REFERENCE_NAME = "song_ngu_tham_chieu.txt"
PROMPT_NAME = "huong_dan_ai.txt"
STATE_NAME = "review_state.json"
BACKUP_DIR_NAME = "_backup_truoc_import"

_TIME_TOLERANCE_SECONDS = 0.05
_TIMING_RE = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")

_PROMPT = f"""Bạn là biên dịch viên phụ đề và lồng tiếng Việt. Tôi gửi các file của CÙNG một video:
- {REFERENCE_NAME} (nếu có): câu gốc [CN] kèm bản dịch máy [VI]. Hãy dịch theo CÂU GỐC.
- {SCRIPT_NAME}: kịch bản, mỗi dòng ứng với một câu trong {SUB_NAME}.
- {SUB_NAME}: phụ đề tiếng Việt.
- {DUB_NAME}: lời lồng tiếng (các câu đã gom thành cụm).

Việc cần làm:
1. Đọc toàn bộ trước để hiểu mạch truyện, nhân vật và quan hệ giữa họ.
2. Dịch lại tự nhiên theo ngữ cảnh, xưng hô nhất quán, thống nhất tên riêng.
3. Thêm dấu câu hợp lý để máy đọc có nhịp nghỉ. Câu ngắn gọn, vừa thời lượng của cue.
4. Nội dung ba file phải khớp nhau.

QUY TẮC BẮT BUỘC:
- Giữ nguyên số thứ tự và dòng thời gian của từng cue. Không gộp, tách, thêm hay xóa cue.
- {SCRIPT_NAME} giữ nguyên số dòng, đúng thứ tự, giữ hai dòng tiêu đề.
- Trả về đủ ba file {SCRIPT_NAME}, {SUB_NAME}, {DUB_NAME} (UTF-8), giữ nguyên tên, không thêm giải thích.
"""


def _log(log_cb: Optional[Callable[[str], None]], message: str) -> None:
    if log_cb:
        log_cb(message)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: file không phải UTF-8.") from exc


def _content_lines(path: Path) -> List[str]:
    """Stripped lines of a text file; Markdown fences from chat tools become blank lines."""
    lines = (line.strip() for line in _read_text(path).splitlines())
    return ["" if line.startswith("```") else line for line in lines]


def read_cues(path: Path) -> List[Dict]:
    """Strictly parse an SRT file, keeping each original timing line."""
    lines = _content_lines(path)
    marks = [index for index, line in enumerate(lines) if "-->" in line]
    if not marks:
        raise ValueError(f"{path.name}: không tìm thấy cue SRT nào.")

    def is_cue_number(index: int) -> bool:
        return index >= 0 and lines[index].isdigit()

    cues: List[Dict] = []
    for position, mark in enumerate(marks):
        match = _TIMING_RE.match(lines[mark])
        if not match:
            raise ValueError(f"{path.name}: dòng thời gian sai định dạng: {lines[mark]!r}")
        values = match.groups()
        start, end = (
            int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000
            for h, m, s, ms in (values[:4], values[4:])
        )
        if position + 1 < len(marks):
            stop = marks[position + 1]
            if is_cue_number(stop - 1):
                stop -= 1
        else:
            stop = len(lines)
        body = lines[mark + 1:stop]
        while body and not body[0]:
            body.pop(0)
        end_of_text = body.index("") if "" in body else len(body)
        leftover = [line for line in body[end_of_text:] if line]
        if leftover:
            raise ValueError(f"{path.name}: có chữ thừa ngoài cue {position + 1}: {leftover[0][:60]!r}")
        text = " ".join(" ".join(body[:end_of_text]).split())
        if not text:
            raise ValueError(f"{path.name}: cue {position + 1} bị trống.")
        cues.append({"start": start, "end": end, "timing": lines[mark], "text": text})
    return cues


def _wrap(text: str, max_chars: int) -> str:
    lines: List[str] = []
    for word in text.split():
        if lines and len(lines[-1]) + len(word) + 1 <= max_chars:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return "\n".join(lines)


def _format_srt(cues: Iterable[Dict], max_chars: int) -> str:
    blocks = []
    for number, cue in enumerate(cues, 1):
        timing = cue.get("timing") or (
            # +0.5 ms so srt_time's truncation cannot shave a millisecond off.
            f"{srt_time(cue['start'] + 0.0005)} --> {srt_time(cue['end'] + 0.0005)}"
        )
        blocks.append(f"{number}\n{timing}\n{_wrap(cue['text'], max_chars)}\n\n")
    return "".join(blocks)


def _max_chars(project_dir: Path) -> int:
    try:
        meta = json.loads((project_dir / "render_meta.json").read_text(encoding="utf-8"))
        return max(10, int(meta.get("srt_max_chars_per_line") or 45))
    except (OSError, ValueError, TypeError, AttributeError):
        return 45


def read_script(path: Path) -> List[str]:
    """Return script lines without the title header."""
    lines = [line for line in _content_lines(path) if line]
    for index, line in enumerate(lines[:3]):
        if len(line) >= 10 and set(line) == {"="}:
            return lines[index + 1:]
    return lines


def _format_script(title_header: str, texts: Iterable[str]) -> str:
    return f"{title_header}\n{'=' * 60}\n\n" + "".join(f"{text}\n" for text in texts)


def _script_header(project_dir: Path) -> str:
    path = project_dir / SCRIPT_NAME
    if path.is_file():
        first = _read_text(path).split("\n", 1)[0].strip()
        if first.startswith("KICH BAN"):
            return first
    return f"KICH BAN DICH: {project_dir.name}"


def _require_project(project_dir: Path) -> Path:
    sub_path = project_dir / SUB_NAME
    if not sub_path.is_file():
        raise ValueError(f"Thư mục project chưa có {SUB_NAME}. Hãy chạy bước dịch trước.")
    return sub_path


def _backup(project_dir: Path, names: Iterable[str]) -> None:
    folder = project_dir / BACKUP_DIR_NAME / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    for name in names:
        if (project_dir / name).is_file():
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(project_dir / name, folder / name)


def _sub_digest(project_dir: Path) -> str:
    """Hash cue timings and words, so re-saving the same subtitles changes nothing."""
    cues = read_cues(project_dir / SUB_NAME)
    payload = json.dumps([[cue["timing"], cue["text"]] for cue in cues], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read_state(project_dir: Path) -> Dict:
    try:
        state = json.loads((project_dir / STATE_NAME).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _dub_is_stale(project_dir: Path) -> bool:
    """True when the subtitles were edited after the dubbing SRT was produced."""
    digest = _read_state(project_dir).get("sub_sha256")
    if digest:
        return digest != _sub_digest(project_dir)
    return (project_dir / SUB_NAME).stat().st_mtime > (project_dir / DUB_NAME).stat().st_mtime + 1.0


def ensure_dub_draft(
    project_dir: Path,
    log_cb: Optional[Callable[[str], None]] = None,
    use_ai: bool = False,
) -> Path:
    """Create the grouped dubbing SRT without TTS, or rebuild it if it is out of date.

    ``use_ai`` allows network grouping and must stay False on the UI thread.
    """
    project_dir = Path(project_dir)
    sub_path = _require_project(project_dir)
    dub_path = project_dir / DUB_NAME
    if dub_path.is_file():
        if not _dub_is_stale(project_dir):
            return dub_path
        _log(log_cb, f"! {DUB_NAME} cũ hơn phụ đề; gom lại (bản cũ nằm trong {BACKUP_DIR_NAME}).")
        _backup(project_dir, [DUB_NAME])
    segments = _remove_overlapping_duplicate_segments(read_cues(sub_path))
    clusters = _group_dub_segments_with_ai(segments, log_cb) if use_ai else _group_dub_segments(segments)
    dub_path.write_text(_format_srt(clusters, _max_chars(project_dir)), encoding="utf-8")
    mark_reviewed(project_dir)
    _log(log_cb, f"✓  Exported: {dub_path.name} (bản nháp {len(clusters)} cụm, chưa lồng tiếng)")
    return dub_path


def mark_reviewed(project_dir: Path, dub_pending: bool = False) -> None:
    """Remember that the dubbing SRT is the approved voice script for this project.

    ``dub_pending`` records an imported voice script still waiting for its subtitles.
    """
    project_dir = Path(project_dir)
    (project_dir / STATE_NAME).write_text(
        json.dumps({"sub_sha256": _sub_digest(project_dir), "dub_pending": dub_pending}), encoding="utf-8"
    )


def reviewed_dub_segments(project_dir: Path, log_cb: Optional[Callable[[str], None]] = None) -> Optional[List[Dict]]:
    """Return the approved dubbing cues, or None when the subtitle SRT should be regrouped.

    A subtitle file edited after the review is newer than the dubbing script, so it wins.
    """
    project_dir = Path(project_dir)
    dub_path = project_dir / DUB_NAME
    digest = _read_state(project_dir).get("sub_sha256")
    if not (digest and dub_path.is_file() and (project_dir / SUB_NAME).is_file()):
        return None
    if digest != _sub_digest(project_dir):
        _log(log_cb, f"! {SUB_NAME} đã được sửa sau khi duyệt; gom lại lời lồng từ file này.")
        _backup(project_dir, [DUB_NAME])
        return None
    return read_cues(dub_path)


def export_review_files(project_dir: Path, dest_dir: Path, log_cb: Optional[Callable[[str], None]] = None) -> List[Path]:
    """Copy the three translation files (plus reference and prompt) to ``dest_dir``."""
    project_dir, dest_dir = Path(project_dir), Path(dest_dir)
    sub_path = _require_project(project_dir)
    script_path = project_dir / SCRIPT_NAME
    if not script_path.is_file():
        texts = [cue["text"] for cue in read_cues(sub_path)]
        script_path.write_text(_format_script(_script_header(project_dir), texts), encoding="utf-8")
    ensure_dub_draft(project_dir, log_cb)

    dest_dir.mkdir(parents=True, exist_ok=True)
    exported: List[Path] = []
    for name in (SCRIPT_NAME, SUB_NAME, DUB_NAME, REFERENCE_NAME):
        source = project_dir / name
        if not source.is_file():
            continue
        target = dest_dir / name
        if target.resolve() != source.resolve():
            shutil.copy2(source, target)
        exported.append(target)
    prompt_path = dest_dir / PROMPT_NAME
    prompt_path.write_text(_PROMPT, encoding="utf-8")
    exported.append(prompt_path)
    return exported


def _same_timeline(left: List[Dict], right: List[Dict]) -> bool:
    return len(left) == len(right) and all(
        abs(a["start"] - b["start"]) <= _TIME_TOLERANCE_SECONDS
        and abs(a["end"] - b["end"]) <= _TIME_TOLERANCE_SECONDS
        for a, b in zip(left, right)
    )


def _with_texts(cues: List[Dict], texts: Iterable[str]) -> List[Dict]:
    return [{**cue, "text": text} for cue, text in zip(cues, texts)]


def _texts(cues: List[Dict]) -> List[str]:
    return [cue["text"] for cue in cues]


def import_review_files(
    project_dir: Path,
    files: Iterable[Path],
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, List[str]]:
    """Validate revised files and write their text into the project.

    Accepts any subset of the three files. Nothing is written unless all of them
    pass validation; the previous versions are backed up first.

    Returns:
        ``{"updated": [file names], "warnings": [messages]}``

    Raises:
        ValueError: If a file does not match the project.
    """
    project_dir = Path(project_dir)
    old_sub = read_cues(_require_project(project_dir))
    old_dub = read_cues(ensure_dub_draft(project_dir, log_cb))
    dub_pending = bool(_read_state(project_dir).get("dub_pending"))

    new_script: Optional[List[str]] = None
    new_sub: Optional[List[str]] = None
    new_dub: Optional[List[str]] = None
    for path in map(Path, files):
        suffix = path.suffix.lower()
        lower_name = path.name.lower()
        if suffix == ".txt":
            if "song_ngu" in lower_name or "huong_dan" in lower_name:
                raise ValueError(f"{path.name}: đây là file tham chiếu, không import.")
            if new_script is not None:
                raise ValueError("Chỉ chọn một file kịch bản .txt.")
            new_script = read_script(path)
            if len(new_script) != len(old_sub):
                raise ValueError(f"{path.name}: có {len(new_script)} dòng, cần đúng {len(old_sub)} dòng.")
        elif suffix == ".srt":
            cues = read_cues(path)
            is_sub, is_dub = _same_timeline(cues, old_sub), _same_timeline(cues, old_dub)
            if is_sub and is_dub:
                is_dub = "long_tieng" in lower_name
                is_sub = not is_dub
            if not (is_sub or is_dub):
                raise ValueError(
                    f"{path.name}: số cue hoặc mốc thời gian không khớp project "
                    f"(file có {len(cues)} cue; phụ đề cần {len(old_sub)}, lồng tiếng cần {len(old_dub)})."
                )
            if (is_sub and new_sub is not None) or (is_dub and new_dub is not None):
                raise ValueError(f"{path.name}: trùng loại với một file SRT khác đã chọn.")
            if is_sub:
                new_sub = _texts(cues)
            else:
                new_dub = _texts(cues)
        else:
            raise ValueError(f"{path.name}: chỉ nhận file .txt hoặc .srt.")
    if new_script is None and new_sub is None and new_dub is None:
        raise ValueError("Chưa chọn file nào.")

    warnings: List[str] = []
    current = _texts(old_sub)
    sub_texts = current
    srt_changed = new_sub is not None and new_sub != current
    script_changed = new_script is not None and new_script != current
    if srt_changed:
        sub_texts = new_sub
        if script_changed and new_script != new_sub:
            warnings.append(f"{SCRIPT_NAME} khác {SUB_NAME}; dùng nội dung file SRT.")
    elif script_changed:
        sub_texts = new_script

    max_chars = _max_chars(project_dir)
    outputs: Dict[str, str] = {}
    if sub_texts != current:
        outputs[SUB_NAME] = _format_srt(_with_texts(old_sub, sub_texts), max_chars)
        outputs[SCRIPT_NAME] = _format_script(_script_header(project_dir), sub_texts)

    if new_dub is not None:
        if new_dub != _texts(old_dub):
            outputs[DUB_NAME] = _format_srt(_with_texts(old_dub, new_dub), max_chars)
        elif sub_texts != current:
            warnings.append(f"{DUB_NAME} không đổi trong khi phụ đề đã đổi; lời lồng giữ theo file này.")
        if sub_texts == current:
            warnings.append(f"{SUB_NAME} không đổi; nếu chỉ ghi sub (không lồng) thì video vẫn dùng chữ cũ.")
    elif sub_texts != current and dub_pending:
        warnings.append(f"Giữ {DUB_NAME} bạn đã import trước đó.")
    elif sub_texts != current:
        segments = _remove_overlapping_duplicate_segments(_with_texts(old_sub, sub_texts))
        outputs[DUB_NAME] = _format_srt(_group_dub_segments(segments), max_chars)
        warnings.append(f"Không có {DUB_NAME} mới; đã gom lại lời lồng từ phụ đề mới.")

    if outputs:
        _backup(project_dir, outputs)
        for name, content in outputs.items():
            (project_dir / name).write_text(content, encoding="utf-8")
    else:
        warnings.append("Nội dung giống hệt bản hiện tại; không có gì thay đổi.")
    mark_reviewed(project_dir, dub_pending=DUB_NAME in outputs and SUB_NAME not in outputs)

    for name in outputs:
        _log(log_cb, f"✓  Imported: {name}")
    for message in warnings:
        _log(log_cb, f"! {message}")
    return {"updated": list(outputs), "warnings": warnings}
