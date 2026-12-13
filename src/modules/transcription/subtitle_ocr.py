"""Đọc phụ đề in cứng trên hình bằng RapidOCR (ONNX, chạy CPU)."""

import json
import os
import re
import shutil
import subprocess
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Optional

from ...utils.cover_band import band_from_percent
from ..video_processing.ffmpeg_wrapper import LOCAL_FFMPEG

FPS = 4.0
MAX_WIDTH = 1280
REGION_MARGIN_PCT = 3.0
MIN_SCORE = 0.5
MAX_STATIC_SEC = 30.0  # chữ đứng yên lâu hơn là logo/watermark
_CACHE_VERSION = 1
_CJK = re.compile(r"[\u3400-\u9fff]")


def region_pixels(height: int, bottom_pct: float, height_pct: float) -> tuple[int, int]:
    """(y, cao) vùng quét: dải che phụ đề gốc nới thêm mỗi phía."""
    top, bottom = band_from_percent(height, bottom_pct, height_pct)
    margin = round(height * REGION_MARGIN_PCT / 100.0)
    y = max(0, top - margin)
    return y, min(height, bottom + 1 + margin) - y


def lines_from_result(result, width: int) -> list[tuple[str, float]]:
    """Giữ dòng có chữ Hán, đủ tin cậy, nằm gần giữa khung; xếp từ trên xuống."""
    rows = []
    for box, text, score in result or []:
        text, score = str(text).strip(), float(score)
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        if score < MIN_SCORE or not _CJK.search(text):
            continue
        if not (min(xs) <= width * 0.65 and max(xs) >= width * 0.35):
            continue
        rows.append((min(ys), min(xs), text, score))
    return [(text, score) for _, _, text, score in sorted(rows)]


def _similar(a: str, b: str) -> bool:
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.8


def build_segments(samples: list, step: float) -> list[dict]:
    """``samples``: [(giây, [(chữ, điểm)])] theo thứ tự -> các câu {start,end,text,score}."""
    seen = Counter(text for _, lines in samples for text, _ in lines)
    static = set()
    if len(samples) >= 200:
        static = {t for t, n in seen.items() if n > len(samples) * 0.25}

    groups: list[dict] = []
    current = None
    for time_s, lines in samples:
        lines = [(t, s) for t, s in lines if t not in static]
        if not lines:
            current = None
            continue
        text = "".join(t for t, _ in lines)
        score = sum(s for _, s in lines) / len(lines)
        if current and _similar(current["text"], text):
            current["end"] = time_s + step
            if score > current["score"]:
                current.update(text=text, score=score)
        else:
            current = {"start": time_s, "end": time_s + step, "text": text, "score": score}
            groups.append(current)
    return [g for g in groups
            if g["end"] - g["start"] <= MAX_STATIC_SEC
            and (g["end"] - g["start"] > step * 1.5 or g["score"] >= 0.75)]


def _video_size(video: Path) -> tuple[int, int]:
    import cv2

    cap = cv2.VideoCapture(str(video))
    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        cap.release()
    if width <= 0 or height <= 0:
        raise RuntimeError(f"Không đọc được kích thước video: {video}")
    return width, height


def _default_engine(threads: int):
    from rapidocr_onnxruntime import RapidOCR

    # Vùng quét dẹt: mặc định RapidOCR phóng cạnh ngắn lên 736px (rất chậm) và bỏ dò chữ khi quá dẹt.
    return RapidOCR(intra_op_num_threads=threads, inter_op_num_threads=1,
                    det_limit_type="max", det_limit_side_len=960, width_height_ratio=-1)


def read_hardsubs(
    video: Path,
    band_bottom_pct: float,
    band_height_pct: float,
    cache_path: Optional[Path] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    stop=None,
    engine=None,
    threads: int = 0,
) -> list[dict]:
    """Quét vùng phụ đề, chỉ OCR khi chữ đổi (hoặc sau 1,5 giây). Trả về danh sách câu."""
    log = log_cb or (lambda _msg: None)
    video = Path(video)
    key = [_CACHE_VERSION, video.stat().st_size, float(band_bottom_pct), float(band_height_pct), FPS]
    if cache_path and Path(cache_path).exists():
        try:
            data = json.loads(Path(cache_path).read_text(encoding="utf-8"))
            if data.get("key") == key:
                log("->  OCR: dùng kết quả đã lưu.")
                return data["segments"]
        except (OSError, ValueError, KeyError):
            pass

    import cv2
    import numpy as np

    width, height = _video_size(video)
    y, crop_h = region_pixels(height, band_bottom_pct, band_height_pct)
    out_w = min(width, MAX_WIDTH) // 2 * 2
    out_h = max(32, round(crop_h * out_w / width) // 2 * 2)
    threads = threads or max(1, min(6, (os.cpu_count() or 4) // 2))
    engine = engine or _default_engine(threads)
    ffmpeg = str(LOCAL_FFMPEG) if LOCAL_FFMPEG.exists() else (shutil.which("ffmpeg") or "ffmpeg")
    command = [
        ffmpeg, "-v", "error", "-nostdin", "-i", str(video), "-an", "-sn",
        "-vf", f"fps={FPS},crop={width}:{crop_h}:0:{y},scale={out_w}:{out_h}",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    frame_bytes = out_w * out_h * 3
    step = 1.0 / FPS
    samples, last_mask, last_lines, last_ocr = [], None, [], -10.0
    index = calls = 0
    try:
        while not (stop is not None and stop.is_set()):
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            frame = np.frombuffer(raw, np.uint8).reshape(out_h, out_w, 3)
            time_s = index * step
            mask = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) > 200
            changed = last_mask is None
            if not changed:
                union = np.count_nonzero(mask | last_mask)
                changed = union > 0 and np.count_nonzero(mask ^ last_mask) / union > 0.15
            if changed or time_s - last_ocr >= 1.5:
                result, _ = engine(frame)
                last_lines = lines_from_result(result, out_w)
                last_mask, last_ocr = mask, time_s
                calls += 1
            samples.append((time_s, last_lines))
            index += 1
            if index % int(FPS * 300) == 0:
                log(f"->  OCR: đã quét {int(time_s // 60) + 1} phút video ({calls} lần đọc chữ)")
        stopped = stop is not None and stop.is_set()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.wait()
    if stopped:
        return []
    if proc.returncode != 0 or not index:
        raise RuntimeError(f"ffmpeg không đọc được video (mã {proc.returncode})")

    segments = build_segments(samples, step)
    if cache_path:
        Path(cache_path).write_text(
            json.dumps({"key": key, "segments": segments}, ensure_ascii=False), encoding="utf-8")
    log(f"->  OCR xong: {len(segments)} câu phụ đề.")
    return segments
