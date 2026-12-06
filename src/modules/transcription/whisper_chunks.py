"""Chia audio dài thành các đoạn cho Whisper + lưu tiến độ từng đoạn (V5).

Module thuần: không import torch/whisper nên test được ở bất kỳ máy nào.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Sequence

SAMPLE_RATE = 16000  # Whisper luôn làm việc ở 16 kHz mono
DEFAULT_CHUNK_SEC = 600.0
DEFAULT_MIN_CHUNK_SEC = 60.0
_PROGRESS_VERSION = 1


def plan_chunks(
    total_sec: float,
    target_sec: float = DEFAULT_CHUNK_SEC,
    min_sec: float = DEFAULT_MIN_CHUNK_SEC,
    cut_points: Iterable[float] = (),
) -> list[tuple[float, float]]:
    """Trả về danh sách (start, end) phủ kín [0, total_sec], không chồng lấn.

    Ranh giới ưu tiên rơi vào điểm lặng (`cut_points`) gần mốc target nhất,
    trong biên độ ±20% target; không có thì cắt đúng mốc target.
    Đoạn cuối ngắn hơn `min_sec` được gộp vào đoạn trước.
    """
    total = float(total_sec)
    if total <= 0:
        return []
    target = max(float(target_sec), 1.0)
    if total <= target * 1.5:
        return [(0.0, total)]
    points = sorted(float(p) for p in cut_points)
    reach = target * 0.2
    chunks: list[tuple[float, float]] = []
    start = 0.0
    while total - start > target * 1.5:
        boundary = start + target
        near = [p for p in points if abs(p - boundary) <= reach and p > start + min_sec]
        cut = min(near, key=lambda p: abs(p - boundary)) if near else boundary
        chunks.append((start, cut))
        start = cut
    if chunks and total - start < min_sec:
        chunks[-1] = (chunks[-1][0], total)
    else:
        chunks.append((start, total))
    return chunks


def quiet_points(energies: Sequence[float], hop_sec: float, fraction: float = 0.1) -> list[float]:
    """Thời điểm (giây) của các khung có năng lượng thấp nhất (`fraction` thấp nhất)."""
    if not energies or hop_sec <= 0:
        return []
    ranked = sorted(energies)
    threshold = ranked[max(0, min(len(ranked) - 1, int(len(ranked) * fraction) - 1))]
    return [(i + 0.5) * hop_sec for i, e in enumerate(energies) if e <= threshold]


def shift_segments(segments: Iterable[dict], offset: float) -> list[dict]:
    """Cộng `offset` giây vào start/end của segment và của từng từ (không sửa bản gốc)."""
    shifted: list[dict] = []
    for seg in segments:
        item = dict(seg)
        for key in ("start", "end"):
            if item.get(key) is not None:
                item[key] = round(float(item[key]) + offset, 3)
        words = item.get("words")
        if isinstance(words, list):
            new_words = []
            for word in words:
                if isinstance(word, dict):
                    word = dict(word)
                    for key in ("start", "end"):
                        if word.get(key) is not None:
                            word[key] = round(float(word[key]) + offset, 3)
                new_words.append(word)
            item["words"] = new_words
        shifted.append(item)
    return shifted


def merge_chunk_results(results: Iterable[tuple[float, Sequence[dict]]]) -> list[dict]:
    """Ghép kết quả các đoạn (offset, segments) theo thứ tự thời gian, đánh lại `id`."""
    merged: list[dict] = []
    for offset, segments in sorted(results, key=lambda r: r[0]):
        merged.extend(shift_segments(segments, offset))
    for index, seg in enumerate(merged):
        if "id" in seg:
            seg["id"] = index
    return merged


def make_progress_key(audio: Path, model_name: str, language: Any, plan: Sequence[tuple[float, float]]) -> dict:
    """Khoá nhận diện: đổi audio/model/ngôn ngữ/cách chia thì tiến độ cũ không dùng lại."""
    try:
        stat = audio.stat()
        size, mtime = stat.st_size, int(stat.st_mtime)
    except OSError:
        size, mtime = -1, -1
    return {
        "version": _PROGRESS_VERSION,
        "audio": audio.name,
        "size": size,
        "mtime": mtime,
        "model": str(model_name),
        "language": language or "",
        "plan": [[round(a, 3), round(b, 3)] for a, b in plan],
    }


def load_progress(path: Path, key: dict) -> dict[int, list[dict]]:
    """Đọc các đoạn đã xong. File thiếu/hỏng/khác khoá → {} (chạy lại từ đầu, không crash)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("key") != key:
            return {}
        done = {int(i): segs for i, segs in data["done"].items()}
        if not all(isinstance(segs, list) for segs in done.values()):
            return {}
        return done
    except Exception:
        return {}


def save_progress(path: Path, key: dict, done: dict[int, list[dict]]) -> None:
    """Ghi nguyên tử (file tạm + os.replace) để sập giữa chừng không làm hỏng file cũ."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(
            json.dumps({"key": key, "done": {str(i): s for i, s in done.items()}}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
