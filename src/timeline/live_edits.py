"""Chỉnh sửa của người dùng trên bản timeline dở, trong lúc lượt lồng tiếng còn chạy (U6e).

Bản dở và bản thật do lượt lồng tiếng ghi đè liên tục, nên chỉnh sửa được lưu RIÊNG dưới dạng
chênh lệch theo từng câu (sửa / xoá / thêm), rồi áp lại lên mỗi bản mới. Thuần Python.
"""
from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

EDITS_FILENAME = "dub_timeline.edits.json"
# Trường nhận diện câu: khác đi nghĩa là số thứ tự này giờ thuộc câu khác, không được áp chỉnh sửa cũ.
_IDENTITY = {"clips": "raw_audio", "subtitles": "text"}
# U12: mức trộn cả video (giọng gốc, nhạc, A2, duck, mute/solo A2). Giá trị mặc định = mặc định của ``Project``.
MIX_KEY = "mix"
_MIX_DEFAULTS = {
    "source_volume": 0.0, "music_volume": 0.0, "dub_volume": 1.0, "ducking": False,
    "dub_mute": False, "dub_solo": False,
    "video_speed": None,  # Z5: None = chưa chỉnh tay (file không có khoá)
}
_MIX_VOLUMES = ("source_volume", "music_volume", "dub_volume")


def _items(payload: dict, kind: str) -> list:
    if kind == "subtitles":
        return payload.setdefault("subtitles", [])
    for track in payload.get("tracks", []):
        if track.get("type") == "dub":
            return track.setdefault("clips", [])
    return []


def _dub_track(payload: dict) -> Optional[dict]:
    for track in payload.get("tracks", []):
        if track.get("type") == "dub":
            return track
    return None


def _mix_values(payload: dict) -> dict:
    track = _dub_track(payload) or {}
    values = {key: payload.get(key, default) for key, default in _MIX_DEFAULTS.items()}
    values["dub_mute"] = track.get("mute", False)
    values["dub_solo"] = track.get("solo", False)
    return values


def _same_mix_value(key: str, before, after) -> bool:
    if key in _MIX_VOLUMES:  # thanh trượt chỉ có bước 1%: lệch làm tròn không phải chỉnh tay
        return round(float(before) * 100) == round(float(after) * 100)
    if key == "video_speed":  # None (chưa chỉnh) khác mọi giá trị; ô chỉnh có bước 0,01
        if before is None or after is None:
            return before is None and after is None
        return round(float(before) * 100) == round(float(after) * 100)
    return bool(before) == bool(after)


def diff_edits(base: dict, current: dict) -> dict:
    """Chênh lệch giữa bản do lượt lồng tiếng ghi (``base``) và bản người dùng đang có."""
    edits: dict = {}
    before_mix, after_mix = _mix_values(base), _mix_values(current)
    mix = {key: after_mix[key] for key in _MIX_DEFAULTS if not _same_mix_value(key, before_mix[key], after_mix[key])}
    if mix:
        edits[MIX_KEY] = mix
    for kind, key in _IDENTITY.items():
        before = {item["id"]: item for item in _items(copy.deepcopy(base), kind)}
        after = {item["id"]: item for item in _items(copy.deepcopy(current), kind)}
        part = {
            "changed": [{"was": before[i][key], "item": after[i]} for i in after if i in before and after[i] != before[i]],
            "deleted": [{"id": i, "was": before[i][key]} for i in before if i not in after],
            "added": [after[i] for i in after if i not in before],
        }
        if any(part.values()):
            edits[kind] = part
    return edits


def apply_edits(payload: dict, edits: Optional[dict]) -> dict:
    """Trả bản sao của ``payload`` đã áp chỉnh sửa. Áp nhiều lần cho cùng kết quả."""
    result = copy.deepcopy(payload)
    mix = (edits or {}).get(MIX_KEY)
    if isinstance(mix, dict):
        for key in ("source_volume", "music_volume", "dub_volume", "ducking"):
            if key in mix:
                result[key] = mix[key]
        if mix.get("video_speed") is not None:  # Z5; None không bao giờ là chỉnh tay (UI luôn ghi một số)
            result["video_speed"] = mix["video_speed"]
        track = _dub_track(result)
        if track is not None:
            for key, field in (("dub_mute", "mute"), ("dub_solo", "solo")):
                if key in mix:
                    track[field] = bool(mix[key])
    for kind, key in _IDENTITY.items():
        part = (edits or {}).get(kind)
        if not part:
            continue
        items = _items(result, kind)
        changed = {entry["item"]["id"]: entry for entry in part.get("changed", [])}
        deleted = {entry["id"]: entry["was"] for entry in part.get("deleted", [])}
        merged = []
        for item in items:
            entry = changed.get(item["id"])
            if item["id"] in deleted and item.get(key) == deleted[item["id"]]:
                continue
            merged.append(copy.deepcopy(entry["item"]) if entry and item.get(key) == entry["was"] else item)
        present = {item["id"] for item in merged}
        merged += [copy.deepcopy(item) for item in part.get("added", []) if item["id"] not in present]
        items[:] = merged
    return result


def load_edits(out_dir: Path) -> Optional[dict]:
    path = Path(out_dir) / EDITS_FILENAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Không đọc được %s, bỏ qua", path, exc_info=True)
        return None
    return data if isinstance(data, dict) else None


def save_edits(out_dir: Path, edits: dict) -> None:
    """Ghi qua file tạm; không còn chỉnh sửa nào thì xoá file."""
    path = Path(out_dir) / EDITS_FILENAME
    if not edits:
        path.unlink(missing_ok=True)
        return
    temp = path.with_suffix(".json.part")
    temp.write_text(json.dumps(edits, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)
