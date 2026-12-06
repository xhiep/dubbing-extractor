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
from .text_utils import ensure_sentence_end
from .translation_style import DUBBING_FIT_RULES, VIETNAMESE_STYLE_RULES

logger = logging.getLogger(__name__)

EXPORT_FILE_NAME = "ban_dich_can_sua.json"
GUIDE_FILE_NAME = "huong_dan_cho_AI.txt"
MANUAL_EXPORT_FILE_NAME = "ban_goc_can_dich.json"
MANUAL_PROMPT_FILE_NAME = "prompt_gemini_dich.txt"
CONTEXT_FILE_NAME = "ngu_canh_ai.txt"
_OVERLAP_TOLERANCE = 0.0006  # same half-millisecond slack as the review table
_CODE_FENCE_RE = re.compile(r"\A```[a-zA-Z]*\s*\n(.*?)\n?```\Z", re.DOTALL)
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")

_GUIDE = """HƯỚNG DẪN CHO AI SỬA BẢN DỊCH (dán nội dung này kèm file {file_name}; có thể đính kèm thêm ngu_canh_ai.txt để đọc mạch truyện nhanh)

BỐI CẢNH VIDEO (bạn điền trước khi dán; bỏ trống thì AI tự suy ra từ nội dung):
- Thể loại, nội dung chính: ........
- Nhân vật (tên, giới tính, tuổi, quan hệ với nhau): ........
- Xưng hô muốn dùng (ví dụ: chủ nuôi xưng "mình", gọi khán giả là "mọi người"): ........

Bạn là biên tập viên phụ đề lồng tiếng tiếng Việt. Hãy sửa trường "text" (tiếng Việt) cho đúng nghĩa
với "original" (tiếng gốc), đúng xưng hô theo ngữ cảnh, đúng văn phong tiếng Việt và đủ ngắn để đọc kịp
khung thời gian. "text" hiện tại thường là bản máy dịch nên hay sai xưng hô và cứng câu chữ: đừng chỉ vá
vài từ, hãy hiểu "original" rồi viết lại. Dòng nào đã đúng và tự nhiên thì giữ nguyên.

CÁCH LÀM
1. Đọc toàn bộ file trước, nắm mạch truyện và chốt bảng xưng hô giữa các nhân vật (tự ghi nhớ, KHÔNG in ra).
   Mục BỐI CẢNH VIDEO ở trên nếu đã điền thì phải làm theo.
2. Sửa "text" từng dòng theo các yêu cầu dưới đây.
3. Trước khi trả kết quả, đọc lại toàn bộ "text" từ đầu đến cuối như đang nghe lồng tiếng: chỗ nào xưng hô
   lệch hoặc nghe như máy dịch thì viết lại.

{style_rules}

{fit_rules}

QUY TẮC BẮT BUỘC
1. Giữ nguyên "id" của mọi dòng.
2. KHÔNG gộp câu, KHÔNG tách câu, KHÔNG xóa dòng, KHÔNG thêm dòng. File có {count} dòng,
   kết quả phải có đúng {count} dòng, id từ 1 đến {count}.
3. Nội dung của dòng nào ở lại đúng dòng đó, không chuyển chữ sang dòng khác.
4. Mỗi "text" không được để trống, không còn chữ Hán, và phải kết thúc bằng dấu chấm câu (. ! hoặc ?), không dùng dấu ba chấm.
5. Không sửa "original".
6. Thời gian "start"/"end" có dạng phút:giây.mili (ví dụ "01:02.345"). Nên giữ nguyên.
   Nếu buộc phải sửa: end lớn hơn start, và các dòng không được chồng thời gian lên nhau.
7. CHỈ trả về JSON (cùng cấu trúc với file đầu vào), không giải thích, không thêm chữ nào khác.
8. Nếu câu trả lời bị cắt giữa chừng, người dùng sẽ gõ "tiếp tục từ id N": trả một danh sách JSON hợp lệ
   bắt đầu từ trọn dòng id N đến hết, giữ nguyên cách xưng hô đã dùng. Người dùng ghép các phần thành MỘT danh sách JSON trước khi nhập vào app.
"""

_MANUAL_PROMPT = """PROMPT DỊCH PHỤ ĐỀ LỒNG TIẾNG SANG TIẾNG VIỆT
(Dán toàn bộ nội dung này vào Gemini, rồi đính kèm hoặc dán nội dung file {file_name}; có thể đính kèm thêm ngu_canh_ai.txt để đọc mạch truyện nhanh)

BỐI CẢNH VIDEO (bạn điền trước khi dán; bỏ trống thì AI tự suy ra từ nội dung):
- Thể loại, nội dung chính: ........
- Nhân vật (tên, giới tính, tuổi, quan hệ với nhau): ........
- Xưng hô muốn dùng (ví dụ: chủ nuôi xưng "mình", gọi khán giả là "mọi người"): ........

Bạn là biên dịch viên chuyên nghiệp cho phụ đề và lồng tiếng tiếng Việt. File JSON có {count} dòng; mỗi dòng
gồm "id", "start", "end", "original" (câu gốc, thường là tiếng Trung) và "text" (đang để trống).
Hãy dịch "original" sang tiếng Việt và điền vào "text".

CÁCH LÀM
1. Đọc toàn bộ file trước, nắm mạch truyện, cảm xúc và chốt bảng xưng hô giữa các nhân vật
   (tự ghi nhớ, KHÔNG in ra). Mục BỐI CẢNH VIDEO ở trên nếu đã điền thì phải làm theo.
2. Dịch từng dòng theo các yêu cầu dưới đây.
3. Trước khi trả kết quả, đọc lại toàn bộ "text" từ đầu đến cuối như đang nghe lồng tiếng: chỗ nào xưng hô
   lệch hoặc nghe như máy dịch thì viết lại.

{style_rules}

{fit_rules}

QUY TẮC BẮT BUỘC (vi phạm thì app từ chối file hoặc lồng tiếng sai)
- Giữ nguyên "id", "start", "end", "original" của mọi dòng; chỉ điền "text".
- Đúng {count} dòng, id từ 1 đến {count}: KHÔNG gộp, KHÔNG tách, KHÔNG xóa, KHÔNG thêm dòng;
  nội dung của dòng nào ở lại đúng dòng đó.
- "text" không để trống, không còn chữ Hán, và kết thúc bằng dấu . ! hoặc ?, không dùng dấu ba chấm
- CHỈ trả về JSON cùng cấu trúc với file đầu vào, không giải thích, không thêm chữ nào khác.
- Nếu câu trả lời bị cắt giữa chừng, người dùng sẽ gõ "tiếp tục từ id N": trả một danh sách JSON hợp lệ
  bắt đầu từ trọn dòng id N đến hết, giữ nguyên cách xưng hô đã dùng. Người dùng ghép các phần thành MỘT danh sách JSON trước khi nhập vào app.
"""


def _format_time(seconds: float) -> str:
    millis = int(round(float(seconds) * 1000))
    minutes, millis = divmod(millis, 60_000)
    return f"{minutes:02d}:{millis // 1000:02d}.{millis % 1000:03d}"


def guide_text(count: int, file_name: str = EXPORT_FILE_NAME) -> str:
    """Instructions for the external AI that corrects an existing translation."""
    return _GUIDE.format(
        file_name=file_name, count=count, style_rules=VIETNAMESE_STYLE_RULES, fit_rules=DUBBING_FIT_RULES
    )


def _write_context_file(rows: Sequence[dict], out_dir: Path) -> Path:
    """Write a compact 'id: text' transcript so an external AI can scan full-video context cheaply."""
    lines = [
        f"BẢN ĐỌC NGỮ CẢNH TOÀN VIDEO ({len(rows)} dòng — chỉ để AI nắm mạch truyện, nhân vật, xưng hô; KHÔNG nhập file này vào app)",
        "",
    ]
    for row in rows:
        body = " ".join(str(row.get("original") or row.get("text") or "").split())
        lines.append(f"{row['id']}: {body}")
    context_path = out_dir / CONTEXT_FILE_NAME
    context_path.write_text("\n".join(lines), encoding="utf-8")
    return context_path


def export_for_translation(segs: Sequence[dict], out_dir: Path) -> tuple[Path, Path]:
    """Write the editable JSON, instructions and compact context file for the external AI.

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
    guide_path.write_text(guide_text(len(rows)), encoding="utf-8")
    _write_context_file(rows, out_dir)
    return json_path, guide_path


def manual_prompt_text(count: int, file_name: str = MANUAL_EXPORT_FILE_NAME) -> str:
    """Prompt to paste into an external AI (Gemini) together with the exported file."""
    return _MANUAL_PROMPT.format(
        file_name=file_name, count=count, style_rules=VIETNAMESE_STYLE_RULES, fit_rules=DUBBING_FIT_RULES
    )


def export_for_manual_translation(segs: Sequence[dict], out_dir: Path) -> tuple[Path, Path]:
    """Write the untranslated lines (``text`` empty) and the Gemini prompt.

    Used when step 3 cannot run (e.g. Google blocks the IP): ``segs`` are the
    recognised source segments, so ``original`` holds the source text.

    Returns:
        (json_path, prompt_path)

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
            "original": str(seg.get("text", "")).strip(),
            "text": "",
        }
        for index, seg in enumerate(segs, start=1)
    ]
    json_path = out_dir / MANUAL_EXPORT_FILE_NAME
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    prompt_path = out_dir / MANUAL_PROMPT_FILE_NAME
    prompt_path.write_text(manual_prompt_text(len(rows)), encoding="utf-8")
    _write_context_file(rows, out_dir)
    return json_path, prompt_path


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


def import_manual_translation(path: Path, source_segs: Sequence[dict]) -> list[dict]:
    """Turn the file translated by an external AI into translated segments.

    ``source_segs`` are the recognised segments (``text`` = source language). Timing is
    ALWAYS taken from them (the file's start/end are ignored), ``original`` is the source
    text, and every line must come back exactly once with a non-empty Vietnamese ``text``.

    Returns:
        Segments with ``start``, ``end``, ``original``, ``text`` and ``timing_source="manual"``

    Raises:
        ValueError: Vietnamese message naming the offending line ("Dòng N: ...")
    """
    rows = _rows_by_id(_read_rows(path), len(source_segs))
    result = []
    for index, (row, source) in enumerate(zip(rows, source_segs), start=1):
        text = row.get("text")
        if not isinstance(text, str):
            raise ValueError(f"Dòng {index}: thiếu \"text\" dạng chữ.")
        text = text.strip()
        if not text:
            raise ValueError(f"Dòng {index}: bản dịch đang trống.")
        if _CJK_RE.search(text):
            raise ValueError(f"Dòng {index}: vẫn còn chữ Hán, máy đọc tiếng Việt sẽ đọc sai.")
        result.append({
            "start": float(source["start"]),
            "end": float(source["end"]),
            "original": str(source.get("text", "")).strip(),
            "text": ensure_sentence_end(text),
            "timing_source": "manual",
        })
    return result
