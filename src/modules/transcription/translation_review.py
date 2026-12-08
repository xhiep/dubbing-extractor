"""Rà bản dịch tự động trước khi lồng tiếng (luật: dịch xong BẮT BUỘC kiểm tra).

Bắt các lỗi máy phát hiện được: còn chữ Hán, câu rỗng, câu chưa dịch (giống hệt bản gốc),
dấu ba chấm (TTS đọc ngập ngừng), câu quá dài so với khung thời gian (máy đọc không kịp).
Kết quả ghi ra ``kiem_tra_ban_dich.txt`` để người dùng sửa ở tab Biên tập trước khi lồng.
Nghĩa và xưng hô vẫn phải người (hoặc AI) đọc lại; công cụ này chỉ là lớp lọc đầu tiên.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_CJK_RE = re.compile(r"[㐀-鿿豈-﫿]")
_ELLIPSIS_RE = re.compile(r"\.\.\.|…")
# Khớp ngân sách lúc dịch (_DUB_SYLLABLES_PER_SECOND trong translator): 5 tiếng/giây, +2 tiếng dung sai.
SYLLABLES_PER_SECOND = 5.0
_SYLLABLE_SLACK = 2
_MIN_BUDGET = 3

REPORT_NAME = "kiem_tra_ban_dich.txt"


@dataclass(frozen=True)
class ReviewIssue:
    """Một vấn đề tìm thấy ở câu số ``index`` (đếm từ 1)."""

    index: int
    kind: str
    message: str
    text: str


def syllable_count(text: str) -> int:
    """Số tiếng (âm tiết) tiếng Việt, xấp xỉ bằng số từ cách nhau bởi khoảng trắng."""
    return len([word for word in re.split(r"\s+", text.strip()) if re.search(r"\w", word)])


def syllable_budget(duration_sec: float) -> int:
    """Số tiếng tối đa máy đọc kịp trong ``duration_sec`` giây."""
    return max(_MIN_BUDGET, int(SYLLABLES_PER_SECOND * max(0.0, duration_sec))) + _SYLLABLE_SLACK


def review_segments(segments: Iterable[dict]) -> list[ReviewIssue]:
    """Kiểm tra từng câu đã dịch (``text``, ``original``, ``start``, ``end``)."""
    issues: list[ReviewIssue] = []
    for index, seg in enumerate(segments, start=1):
        text = str(seg.get("text") or "").strip()
        original = str(seg.get("original") or "").strip()
        if not text:
            issues.append(ReviewIssue(index, "empty", "câu rỗng", text))
            continue
        if _CJK_RE.search(text):
            kind = "untranslated" if original and text == original else "cjk"
            message = "chưa dịch (giữ nguyên bản gốc)" if kind == "untranslated" else "còn chữ Hán"
            issues.append(ReviewIssue(index, kind, message, text))
        if _ELLIPSIS_RE.search(text):
            issues.append(ReviewIssue(index, "ellipsis", "có dấu ba chấm (TTS đọc ngập ngừng)", text))
        try:
            duration = float(seg.get("end", 0)) - float(seg.get("start", 0))
        except (TypeError, ValueError):
            duration = 0.0
        if duration > 0:
            count, budget = syllable_count(text), syllable_budget(duration)
            if count > budget:
                issues.append(ReviewIssue(
                    index, "too_long", f"dài {count} tiếng / khung {duration:.1f}s (tối đa ~{budget})", text))
    return issues


def format_report(issues: list[ReviewIssue], total: int) -> str:
    """Báo cáo dạng chữ, mỗi vấn đề một dòng."""
    lines = [
        "KIỂM TRA BẢN DỊCH TỰ ĐỘNG",
        f"Tổng {total} câu, {len(issues)} vấn đề.",
        "Sửa ở tab Biên tập trước khi lồng tiếng. Nghĩa/xưng hô vẫn phải đọc lại toàn bộ.",
        "",
    ]
    lines += [f"#{issue.index} [{issue.message}] {issue.text}" for issue in issues]
    return "\n".join(lines) + "\n"


def write_review_report(segments: list[dict], out_dir: Path) -> tuple[Path, list[ReviewIssue]]:
    """Rà ``segments`` rồi ghi báo cáo vào ``out_dir``; trả (đường dẫn, danh sách vấn đề)."""
    issues = review_segments(segments)
    path = Path(out_dir) / REPORT_NAME
    path.write_text(format_report(issues, len(segments)), encoding="utf-8")
    return path, issues
