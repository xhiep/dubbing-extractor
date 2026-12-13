"""Chọn nguồn lời thoại: Whisper, OCR hoặc cả hai chạy song song."""

import threading
from pathlib import Path
from typing import Callable, Optional

from .merge_sources import format_review, merge_segments
from .subtitle_ocr import read_hardsubs

SOURCES = ("whisper", "ocr", "both")


def recognize(
    source: str,
    run_whisper: Callable[[], list],
    video: Optional[str],
    band_bottom_pct: float,
    band_height_pct: float,
    out_dir: Optional[str],
    log: Callable[[str], None],
    read_ocr: Callable[..., list] = read_hardsubs,
) -> list:
    """Một bên lỗi thì dùng bên còn lại; không có chữ trên hình thì về Whisper."""
    if source not in SOURCES or source == "whisper" or not video or not Path(video).exists():
        return run_whisper()

    cache = Path(out_dir) / "ocr_phu_de.json" if out_dir else None
    stop = threading.Event()
    box: dict = {}

    def ocr_job() -> None:
        try:
            box["segments"] = read_ocr(video, band_bottom_pct, band_height_pct,
                                       cache_path=cache, log_cb=log, stop=stop)
        except Exception as exc:  # thiếu thư viện, ffmpeg lỗi...
            log(f"! OCR lỗi: {exc}")

    worker = threading.Thread(target=ocr_job, daemon=True, name="subtitle-ocr")
    heard, whisper_error = [], None
    try:
        worker.start()
        if source == "both":
            try:
                heard = run_whisper()
            except Exception as exc:
                whisper_error = exc
                log(f"! Whisper lỗi: {exc}")
        worker.join()
    except BaseException:
        stop.set()
        raise

    lines = box.get("segments") or []
    if not lines:
        if whisper_error:
            raise whisper_error
        log("! OCR không đọc được phụ đề trong dải che; dùng Whisper.")
        return heard if source == "both" else run_whisper()

    segments, review = merge_segments(lines, heard)
    log(f"->  Ghép nguồn: {len(segments)} câu, {len(review)} câu cần xem lại.")
    if out_dir and review:
        path = Path(out_dir) / "can_xem_lai.txt"
        path.write_text(format_review(review), encoding="utf-8")
        log(f"->  Danh sách cần xem lại: {path}")
    return segments
