"""Cham diem ket qua detect sub goc so voi dap an that (phan J0 cua PROGRESS.md).

Ham thuan, khong phu thuoc Qt/ffmpeg. Moi event la dict co khoa
start, end (giay) va top_y, bottom_y (pixel). Tinh tren hop cac khoang thoi gian
nen khong phu thuoc buoc lay mau.
"""
from typing import Dict, List, Sequence, Tuple

Event = Dict[str, float]


def _union(intervals: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    merged: List[Tuple[float, float]] = []
    for start, end in sorted(i for i in intervals if i[1] > i[0]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _length(intervals: Sequence[Tuple[float, float]]) -> float:
    return sum(end - start for start, end in intervals)


def _intersection_length(a: Sequence[Tuple[float, float]], b: Sequence[Tuple[float, float]]) -> float:
    total = 0.0
    for a0, a1 in a:
        for b0, b1 in b:
            total += max(0.0, min(a1, b1) - max(a0, b0))
    return total


def _overlap(a: Event, b: Event) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def band_iou(a: Event, b: Event) -> float:
    """IoU cua hai dai doc [top_y, bottom_y] (bao gom ca hai dau)."""
    top = max(a["top_y"], b["top_y"])
    bottom = min(a["bottom_y"], b["bottom_y"])
    inter = max(0.0, bottom - top + 1)
    union = (a["bottom_y"] - a["top_y"] + 1) + (b["bottom_y"] - b["top_y"] + 1) - inter
    return inter / union if union > 0 else 0.0


def score_detection(events: Sequence[Event], truth: Sequence[Event]) -> Dict[str, float]:
    """So event detect duoc voi dap an that.

    Tra ve:
      time_recall    phan thoi gian sub that duoc event phu (1.0 neu khong co sub that)
      time_precision phan thoi gian event nam trong thoi gian sub that (1.0 neu khong co event)
      band_iou       trung binh IoU dai doc theo tung sub that, lay event trung nhieu
                     nhat ve thoi gian; sub that khong co event nao trung = 0
      missed         so sub that khong co event nao trung thoi gian
      extra          so event khong trung sub that nao
    """
    ev_union = _union([(e["start"], e["end"]) for e in events])
    tr_union = _union([(t["start"], t["end"]) for t in truth])
    inter = _intersection_length(ev_union, tr_union)
    recall = inter / _length(tr_union) if tr_union else 1.0
    precision = inter / _length(ev_union) if ev_union else 1.0

    ious: List[float] = []
    missed = 0
    for t in truth:
        best = max(events, key=lambda e: _overlap(e, t), default=None)
        if best is None or _overlap(best, t) <= 0:
            missed += 1
            ious.append(0.0)
        else:
            ious.append(band_iou(best, t))
    extra = sum(1 for e in events if not any(_overlap(e, t) > 0 for t in truth))
    return {
        "time_recall": recall,
        "time_precision": precision,
        "band_iou": sum(ious) / len(ious) if ious else 1.0,
        "missed": missed,
        "extra": extra,
    }
