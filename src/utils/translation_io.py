"""Export the translation for an external editor/AI and import the corrected file.

Pure module (no Qt, no torch). Rows are identified by ``id`` = 1-based position in
``segs_vi``; every original id must come back exactly once, so lines can never be
merged, split or dropped silently.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Callable, Optional, Sequence

from .review_table import rows_to_segments

logger = logging.getLogger(__name__)

EXPORT_FILE_NAME = "ban_dich_can_sua.json"
GUIDE_FILE_NAME = "huong_dan_cho_AI.txt"
_OVERLAP_TOLERANCE = 0.0006  # same half-millisecond slack as the review table
_CODE_FENCE_RE = re.compile(r"\A```[a-zA-Z]*\s*\n(.*?)\n?```\Z", re.DOTALL)

_GUIDE = """HƯỚNG DẪN CHO AI SỬA BẢN DỊCH (dán nội dung này kèm file {file_name})

Bạn là biên tập viên phụ đề lồng tiếng. Hãy sửa trường "text" (tiếng Việt) cho đúng nghĩa
với "original" (tiếng gốc), tự nhiên khi đọc thành tiếng và đủ ngắn để đọc kịp khung thời gian.

QUY TẮC BẮT BUỘC
1. Giữ nguyên "id" của mọi dòng.
2. KHÔNG gộp câu, KHÔNG tách câu, KHÔNG xóa dòng, KHÔNG thêm dòng. File có {count} dòng,
   kết quả phải có đúng {count} dòng, id từ 1 đến {count}.
3. Nội dung của dòng nào ở lại đúng dòng đó, không chuyển chữ sang dòng khác.
4. Mỗi "text" không được để trống và phải kết thúc bằng dấu chấm câu (. ! ? …).
5. Không sửa "original".
6. Thời gian "start"/"end" có dạng phút:giây.mili (ví dụ "01:02.345"). Nên giữ nguyên.
   Nếu buộc phải sửa: end lớn hơn start, và các dòng không được chồng thời gian lên nhau.
7. CHỈ trả về JSON (cùng cấu trúc với file đầu vào), không giải thích, không thêm chữ nào khác.
"""


def _format_time(seconds: float) -> str:
    millis = int(round(float(seconds) * 1000))
    minutes, millis = divmod(millis, 60_000)
    return f"{minutes:02d}:{millis // 1000:02d}.{millis % 1000:03d}"


def export_for_translation(segs: Sequence[dict], out_dir: Path) -> tuple[Path, Path]:
    """Write the editable JSON and the instructions for the external AI.

    Returns:
        (json_path, guide_path)

    Raises:
        ValueError: If there is nothing to export
        OSError: If the files cannot be written
    """
    if not segs:
        raise ValueError("Không có phân đoạn nào để xuất.")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "id": index,
            "start": _format_time(seg["start"]),
            "end": _format_time(seg["end"]),
            "original": str(seg.get("original", "")),
            "text": str(seg.get("text", "")),
        }
        for index, seg in enumerate(segs, start=1)
    ]
    json_path = out_dir / EXPORT_FILE_NAME
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    guide_path = out_dir / GUIDE_FILE_NAME
    guide_path.write_text(_GUIDE.format(file_name=EXPORT_FILE_NAME, count=len(rows)), encoding="utf-8")
    return json_path, guide_path


def _read_rows(path: Path) -> list:
    try:
        content = Path(path).read_text(encoding="utf-8-sig").strip()
    except UnicodeDecodeError:
        raise ValueError("File không phải UTF-8. Hãy lưu lại với mã hóa UTF-8.") from None
    except OSError as exc:
        raise ValueError(f"Không đọc được file: {exc}") from None
    fenced = _CODE_FENCE_RE.match(content)  # AI chat thường bọc JSON trong ```json
    if fenced:
        content = fenced.group(1)
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"File không phải JSON hợp lệ (dòng {exc.lineno}, cột {exc.colno}).") from None
    if not isinstance(data, list):
        raise ValueError("File JSON phải là một danh sách các dòng [{...}, {...}].")
    return data


def _rows_by_id(data: list, count: int) -> list[dict]:
    """Return the imported rows ordered by id, requiring ids 1..count exactly once each."""
    found: dict[int, dict] = {}
    for position, row in enumerate(data, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Mục thứ {position} trong file không phải là một dòng {{...}}.")
        row_id = row.get("id")
        if type(row_id) is not int:
            raise ValueError(f"Mục thứ {position} trong file thiếu \"id\" dạng số nguyên.")
        if not 1 <= row_id <= count:
            raise ValueError(f"Dòng {row_id}: id không có trong bản gốc (chỉ có 1 đến {count}).")
        if row_id in found:
            raise ValueError(f"Dòng {row_id}: id bị trùng.")
        found[row_id] = row
    missing = [row_id for row_id in range(1, count + 1) if row_id not in found]
    if missing:
        shown = ", ".join(map(str, missing[:10])) + ("..." if len(missing) > 10 else "")
        raise ValueError(f"Dòng {missing[0]}: bị thiếu (có thể bị gộp hoặc xóa). Các id thiếu: {shown}.")
    return [found[row_id] for row_id in range(1, count + 1)]


def import_translation(
    path: Path,
    original_segs: Sequence[dict],
    log_cb: Optional[Callable[[str], None]] = None,
) -> list[dict]:
    """Read a corrected translation file and merge it onto the original segments.

    Only ``start``, ``end`` and ``text`` come from the file; every other field
    (``original``, ``timing_source``...) is kept from the original with the same id.
    Splitting one line into several is not supported.

    Raises:
        ValueError: Vietnamese message naming the offending line ("Dòng N: ...")
    """
    rows = _rows_by_id(_read_rows(path), len(original_segs))
    table = []
    for index, row in enumerate(rows, start=1):
        for key in ("start", "end", "text"):
            if key not in row:
                raise ValueError(f"Dòng {index}: thiếu \"{key}\".")
        if not isinstance(row["text"], str):
            raise ValueError(f"Dòng {index}: \"text\" phải là chuỗi chữ.")
        table.append((row["start"], row["end"], row["text"]))
    # Kiểm tra thời gian, chữ rỗng, và thêm dấu kết câu giống hệt khi sửa trên bảng.
    reviewed = rows_to_segments(table, original_segs)

    for index in range(1, len(reviewed)):
        overlap = reviewed[index - 1]["end"] - reviewed[index]["start"]
        # Chồng lấn có sẵn trong bản gốc thì cho qua; chỉ chặn chồng lấn do file sửa tạo ra.
        original_overlap = float(original_segs[index - 1]["end"]) - float(original_segs[index]["start"])
        if overlap > max(0.0, original_overlap) + _OVERLAP_TOLERANCE:
            raise ValueError(f"Dòng {index + 1}: thời gian chồng lên dòng {index}.")

    for index, (new, old) in enumerate(zip(reviewed, original_segs), start=1):
        if new["start"] != float(old["start"]) or new["end"] != float(old["end"]):
            message = (
                f"Dòng {index} đổi thời gian: {_format_time(old['start'])}–{_format_time(old['end'])}"
                f" → {_format_time(new['start'])}–{_format_time(new['end'])}"
            )
            logger.info(message)
            if log_cb:
                log_cb(f"[INFO] {message}")
    return reviewed
