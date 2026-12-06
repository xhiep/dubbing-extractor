"""U11: sửa phụ đề Việt ở tab Biên tập TRƯỚC khi có giọng; lồng tiếng dùng đúng bản đã sửa.

Tab Biên tập mở bản xem trước (``preview_timeline``) ngay sau khi dịch. Chỉnh sửa phụ đề ở đó được
lưu riêng ra ``dub_timeline.edits.json`` (cơ chế của U6e). Đến "điểm khoá" (ngay trước khi xuất SRT
ở bước 5) ``workflow.process_video`` gọi :func:`apply_subtitle_edits` để đưa chỉnh sửa vào
``segs_vi``; SRT và giọng đọc đều sinh từ bản đã sửa. Sau điểm khoá, phụ đề không còn chỉnh được
(``LOCK_FILENAME``) vì danh sách câu đọc đã chốt. Thuần Python, không phụ thuộc Qt.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from .live_edits import apply_edits, load_edits, save_edits

LOCK_FILENAME = "subtitle_edits.locked"
MIN_SUB_MS = 100  # đúng ngưỡng ô sửa phụ đề của tab Biên tập


def preview_rows(segments: Optional[list]) -> list[dict]:
    """Các dòng phụ đề của bản xem trước. ``id`` = số thứ tự trong bản xem trước (bắt đầu từ 1).

    ``seg`` là chỉ số của dòng đó trong ``segments``. Đoạn rỗng/không có thời lượng bị bỏ qua nên
    ``id`` và ``seg`` có thể lệch nhau. ``write_preview_timeline`` dùng chính hàm này.
    """
    rows: list[dict] = []
    for index, segment in enumerate(segments or []):
        start_ms = int(round(float(segment["start"]) * 1000))
        end_ms = int(round(float(segment["end"]) * 1000))
        text = str(segment.get("text", "")).strip()
        if text and end_ms > start_ms:
            rows.append({"id": len(rows) + 1, "seg": index, "start_ms": start_ms, "end_ms": end_ms, "text": text})
    return rows


def _empty_report() -> dict:
    return {"changed": 0, "deleted": 0, "added": 0, "skipped": 0}


def apply_subtitle_edits(segments: Optional[list], edits: Optional[dict]) -> tuple[list, dict]:
    """Đưa chỉnh sửa phụ đề (``edits["subtitles"]``) vào ``segments``.

    Trả ``(danh sách mới, báo cáo)``. Báo cáo: ``changed``/``deleted``/``added`` là số dòng đã áp,
    ``skipped`` là số chỉnh sửa bị bỏ vì dòng đó đã đổi chữ ở chỗ khác (ví dụ ở bảng kiểm tra bản
    dịch) nên không còn đúng câu mà người dùng đã sửa. Dòng không bị sửa giữ NGUYÊN số thực gốc
    (không làm tròn qua mili giây). Không có gì áp được thì trả lại đúng thứ tự ban đầu.
    """
    segments = list(segments or [])
    report = _empty_report()
    part = (edits or {}).get("subtitles")
    if not part:
        return segments, report

    rows = preview_rows(segments)
    by_id = {row["id"]: row for row in rows}
    for entry in part.get("changed", []):
        row = by_id.get(entry["item"]["id"])
        if row is None or row["text"] != entry["was"]:
            report["skipped"] += 1
    for entry in part.get("deleted", []):
        row = by_id.get(entry["id"])
        if row is None or row["text"] != entry["was"]:
            report["skipped"] += 1
    for item in part.get("added", []):
        if item["id"] in by_id:
            report["skipped"] += 1

    payload = {"subtitles": [{k: row[k] for k in ("id", "start_ms", "end_ms", "text")} for row in rows]}
    result = apply_edits(payload, {"subtitles": part})["subtitles"]

    kept = {row["seg"] for row in rows}
    output = [seg for index, seg in enumerate(segments) if index not in kept]  # đoạn rỗng: để nguyên
    survivors: set[int] = set()
    for sub in result:
        row = by_id.get(sub["id"])
        text = str(sub.get("text", "")).strip()
        start_ms = max(0, int(sub["start_ms"]))
        end_ms = max(int(sub["end_ms"]), start_ms + MIN_SUB_MS)
        if row is not None:
            survivors.add(row["id"])
        if not text:  # xoá hết chữ = bỏ dòng (TTS không đọc được dòng trống)
            continue
        if row is not None and (start_ms, end_ms, text) == (row["start_ms"], row["end_ms"], row["text"]):
            output.append(segments[row["seg"]])
            continue
        merged = dict(segments[row["seg"]]) if row is not None else {}
        merged.update(start=start_ms / 1000.0, end=end_ms / 1000.0, text=text)
        output.append(merged)
        report["changed" if row is not None else "added"] += 1
    report["deleted"] = len(rows) - len(survivors) + sum(
        1 for sub in result if sub["id"] in by_id and not str(sub.get("text", "")).strip()
    )
    if not (report["changed"] or report["deleted"] or report["added"]):
        return segments, report
    output.sort(key=lambda seg: (float(seg["start"]), float(seg["end"])))
    return output, report


def collect_subtitle_edits(out_dir: Path, segments: Optional[list]) -> tuple[list, dict]:
    """Đọc ``dub_timeline.edits.json`` trong ``out_dir`` rồi áp vào ``segments`` (không ghi gì)."""
    return apply_subtitle_edits(segments, load_edits(out_dir))


def take_subtitle_edits(out_dir: Path, segments: Optional[list], log: Optional[Callable[[str], None]] = None) -> list:
    """Điểm khoá (ngay trước khi xuất SRT): áp chỉnh sửa vào ``segments``, ghi log, rồi khoá.

    Chưa xoá file chỉnh sửa: ``workflow`` gọi :func:`clear_subtitle_edits` sau khi đã lưu checkpoint,
    nên nếu bị dừng giữa chừng thì lần chạy sau áp lại được (câu đã đổi chữ thì tự bỏ qua).
    """
    try:
        taken, report = collect_subtitle_edits(out_dir, segments)
    except (KeyError, TypeError, ValueError, AttributeError):
        # File chỉnh sửa hỏng không được làm hỏng cả lượt xử lý: dùng bản dịch hiện có.
        taken, report = list(segments or []), _empty_report()
        if log:
            log("⚠  Không đọc được chỉnh sửa phụ đề ở tab Biên tập (file hỏng); dùng bản dịch hiện có.")
    lock_subtitle_edits(out_dir)
    if log:
        applied = report["changed"] + report["deleted"] + report["added"]
        if applied:
            log(f"✓  Đã áp {applied} chỉnh sửa phụ đề từ tab Biên tập "
                f"(sửa {report['changed']}, xoá {report['deleted']}, thêm {report['added']}); SRT và lồng tiếng dùng bản này.")
        if report["skipped"]:
            log(f"⚠  Bỏ qua {report['skipped']} chỉnh sửa phụ đề ở tab Biên tập vì câu đó đã đổi ở bảng kiểm tra bản dịch.")
    return taken


def clear_subtitle_edits(out_dir: Path) -> None:
    """Bỏ phần phụ đề khỏi file chỉnh sửa (phần clip giữ nguyên). Gọi SAU khi đã lưu checkpoint."""
    edits = load_edits(out_dir)
    if edits and "subtitles" in edits:
        save_edits(out_dir, {kind: part for kind, part in edits.items() if kind != "subtitles"})


def lock_subtitle_edits(out_dir: Path) -> None:
    """Từ đây trở đi tab Biên tập không cho sửa phụ đề chưa có giọng (danh sách câu đọc đã chốt)."""
    (Path(out_dir) / LOCK_FILENAME).write_text("1", encoding="utf-8")


def unlock_subtitle_edits(out_dir: Path) -> None:
    (Path(out_dir) / LOCK_FILENAME).unlink(missing_ok=True)


def subtitle_edits_open(out_dir: Path, has_clips: bool) -> bool:
    """Bản xem trước (chưa có giọng nào) và chưa qua điểm khoá thì sửa được phụ đề."""
    return not has_clips and not (Path(out_dir) / LOCK_FILENAME).exists()
