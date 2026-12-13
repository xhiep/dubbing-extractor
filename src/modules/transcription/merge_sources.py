"""Ghép phụ đề OCR với kết quả Whisper (hàm thuần)."""

import re
from difflib import SequenceMatcher

TRUSTED_SCORE = 0.6
_JUNK = re.compile(r"请不吝点赞|感谢观看|感谢收看|中文字幕|字幕由|明镜与点点|Amara", re.IGNORECASE)


def _clean(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


def _overlap(a: dict, b: dict) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def _match_ratio(ocr_text: str, whisper_text: str) -> float:
    """Tỉ lệ chữ của câu OCR cũng có trong phần Whisper cùng thời gian."""
    a, b = _clean(ocr_text), _clean(whisper_text)
    if not a:
        return 0.0
    blocks = SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks) / len(a)


def merge_segments(ocr: list[dict], whisper: list[dict]) -> tuple[list[dict], list[dict]]:
    """Trả ``(segments, review)``; ``review`` là các chỗ cần người xem lại."""
    merged, review, used = [], [], []

    def flag(seg: dict, reason: str, other: str = "") -> None:
        review.append({"start": seg["start"], "end": seg["end"], "text": seg["text"],
                       "reason": reason, "other": other})

    for line in ocr:
        near = [w for w in whisper if _overlap(line, w) > 0]
        heard = "".join(str(w.get("text", "")).strip() for w in near)
        trusted = line.get("score", 1.0) >= TRUSTED_SCORE
        if not trusted and near:
            continue  # OCR đọc không chắc: để Whisper lo đoạn này
        if not trusted:
            flag(line, "OCR tin cậy thấp")
        elif near and _match_ratio(line["text"], heard) < 0.5:
            flag(line, "Lệch nhiều so với Whisper", heard)
        merged.append({"start": line["start"], "end": line["end"], "text": line["text"]})
        used.append(line)

    for seg in whisper:
        text = str(seg.get("text", "")).strip()
        duration = seg["end"] - seg["start"]
        covered = sum(_overlap(seg, line) for line in used)
        if not text or (duration > 0 and covered / duration >= 0.5):
            continue
        if _JUNK.search(text):
            continue
        item = {"start": seg["start"], "end": seg["end"], "text": text}
        merged.append(item)
        if used:
            flag(item, "Chỉ Whisper nghe thấy")

    merged.sort(key=lambda s: (s["start"], s["end"]))
    for prev, nxt in zip(merged, merged[1:]):
        if prev["end"] > nxt["start"] > prev["start"]:
            prev["end"] = nxt["start"]
    for index, seg in enumerate(merged):
        seg["id"] = index
    review.sort(key=lambda r: r["start"])
    return merged, review


def format_review(review: list[dict]) -> str:
    def clock(seconds: float) -> str:
        total = int(seconds)
        return f"{total // 3600:02d}:{total // 60 % 60:02d}:{total % 60:02d}"

    lines = []
    for item in review:
        lines.append(f"{clock(item['start'])}  [{item['reason']}]  {item['text']}")
        if item["other"]:
            lines.append(f"          Whisper: {item['other']}")
    return "\n".join(lines) + "\n"
