"""Đọc phụ đề in cứng trên hình bằng RapidOCR (ONNX, chạy CPU)."""

import json
import re
import shutil
import subprocess
import threading
from collections import Counter, deque
from concurrent.futures import Executor, Future, ThreadPoolExecutor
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
CALIBRATE_SAMPLES = 120  # khung mẫu để dò độ cao phụ đề
CALIBRATE_BOTTOM_FRACTION = 0.45  # phụ đề cứng hầu như luôn nằm ở nửa dưới
# Số engine RapidOCR chạy song song, mỗi engine 1 luồng ONNX. Đo trên i5-14600KF (17/12): 1 engine x 6 luồng
# 698 ms/khung, 4x4 552, 4x1 265, 6x1 229, 8x1 230 (nghẽn GIL ở hậu xử lý); nhiều luồng ONNX/engine chỉ chậm hơn.
OCR_WORKERS = 6
_CACHE_VERSION = 2  # 2: tự dò vùng phụ đề thay vì tin dải che
_CJK = re.compile(r"[\u3400-\u9fff]")


def region_pixels(height: int, bottom_pct: float, height_pct: float) -> tuple[int, int]:
    """(y, cao) vùng quét: dải che phụ đề gốc nới thêm mỗi phía."""
    top, bottom = band_from_percent(height, bottom_pct, height_pct)
    margin = round(height * REGION_MARGIN_PCT / 100.0)
    y = max(0, top - margin)
    return y, min(height, bottom + 1 + margin) - y


def _centered_lines(result, width: int) -> list[tuple[float, float, float, str, float]]:
    """(y trên, y dưới, x trái, chữ, điểm) của các dòng có chữ Hán, đủ tin cậy, nằm gần giữa khung."""
    rows = []
    for box, text, score in result or []:
        text, score = str(text).strip(), float(score)
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        if score < MIN_SCORE or not _CJK.search(text):
            continue
        if not (min(xs) <= width * 0.65 and max(xs) >= width * 0.35):
            continue
        rows.append((min(ys), max(ys), min(xs), text, score))
    return sorted(rows)


def lines_from_result(result, width: int) -> list[tuple[str, float]]:
    """Giữ dòng có chữ Hán, đủ tin cậy, nằm gần giữa khung; xếp từ trên xuống."""
    return [(text, score) for _, _, _, text, score in _centered_lines(result, width)]


def pick_subtitle_rows(hits: list[tuple[float, float]], samples: int) -> Optional[tuple[float, float]]:
    """``hits``: (y trên, y dưới) các dòng đọc được ở khung mẫu -> (y trên, y dưới) vùng phụ đề, hoặc None.

    Phụ đề lặp lại ở cùng một độ cao qua rất nhiều khung; chữ trong cảnh thì không.
    """
    if len(hits) < max(5, samples * 0.05):
        return None
    line_h = sorted(b - t for t, b in hits)[len(hits) // 2]
    centers = [(t + b) / 2 for t, b in hits]
    best, count = max(((c, sum(abs(o - c) <= line_h / 2 for o in centers)) for c in centers), key=lambda p: p[1])
    if count < max(5, len(hits) * 0.15):
        return None
    # Chừa chỗ một dòng nữa phía trên cho phụ đề 2 dòng.
    return best - line_h * 1.8, best + line_h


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


def locate_subtitle_region(video: Path, width: int, height: int, pool: Executor, ocr: Callable,
                           samples: int = CALIBRATE_SAMPLES):
    """Đọc thử khung rải đều cả video ở nửa dưới khung hình -> (y, cao) vùng phụ đề, hoặc None.

    ``ocr(khung) -> result`` chạy trên ``pool``; kết quả gom lại đúng thứ tự khung.
    """
    import cv2

    top = round(height * (1 - CALIBRATE_BOTTOM_FRACTION))
    scale = min(1.0, MAX_WIDTH / width)
    cap = cv2.VideoCapture(str(video))
    jobs: list[tuple[Future, int]] = []
    try:
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if frames <= 0:
            return None
        for k in range(samples):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(frames * (k + 0.5) / samples))
            ok, frame = cap.read()
            if not ok:
                continue
            crop = frame[top:]
            if scale < 1.0:
                crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            jobs.append((pool.submit(ocr, crop), crop.shape[1]))
    finally:
        cap.release()
    hits: list[tuple[float, float]] = []
    for job, crop_w in jobs:
        for y0, y1, _x, _t, _s in _centered_lines(job.result(), crop_w):
            hits.append((top + y0 / scale, top + y1 / scale))
    rows = pick_subtitle_rows(hits, len(jobs))
    if not rows:
        return None
    y = max(0, int(rows[0]))
    return y, min(height, int(rows[1]) + 1) - y


def _default_engine(threads: int):
    from rapidocr_onnxruntime import RapidOCR

    # Vùng quét dẹt: mặc định RapidOCR phóng cạnh ngắn lên 736px (rất chậm) và bỏ dò chữ khi quá dẹt.
    return RapidOCR(intra_op_num_threads=threads, inter_op_num_threads=1,
                    det_limit_type="max", det_limit_side_len=960, width_height_ratio=-1)


def _ocr_pool(engine, threads: int) -> tuple[ThreadPoolExecutor, Callable]:
    """(pool, ocr(khung) -> result). Có ``engine`` (test) thì 1 luồng gọi lần lượt đúng engine đó như cũ."""
    if engine is not None:
        return ThreadPoolExecutor(max_workers=1), lambda frame: engine(frame)[0]
    local = threading.local()

    def ocr(frame):
        if not hasattr(local, "engine"):
            local.engine = _default_engine(threads)  # mỗi luồng một engine, không dùng chung giữa luồng
        return local.engine(frame)[0]

    return ThreadPoolExecutor(max_workers=OCR_WORKERS, thread_name_prefix="ocr"), ocr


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
    pool, ocr = _ocr_pool(engine, threads or 1)
    found = locate_subtitle_region(video, width, height, pool, ocr)
    if found:
        y, crop_h = found
        log(f"->  OCR: tự dò thấy phụ đề ở y={y}-{y + crop_h}px.")
    else:
        y, crop_h = region_pixels(height, band_bottom_pct, band_height_pct)
        log(f"->  OCR: không dò được vị trí phụ đề, quét theo dải che y={y}-{y + crop_h}px.")
    out_w = min(width, MAX_WIDTH) // 2 * 2
    out_h = max(32, round(crop_h * out_w / width) // 2 * 2)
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
    # Dò đổi chữ (mask) vẫn tuần tự như cũ, chỉ đẩy lần OCR vào pool; mỗi khung ghi chỉ số lần OCR gần nhất
    # trước nó (= last_lines cũ), điền kết quả sau khi pool chạy xong.
    marks, jobs, inflight, last_mask, last_ocr = [], [], deque(), None, -10.0
    index = 0
    stopped = True  # lỗi giữa chừng cũng hủy các lần OCR còn chờ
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
                jobs.append(pool.submit(ocr, frame))
                inflight.append(jobs[-1])
                if len(inflight) > OCR_WORKERS * 4:  # giới hạn số khung chờ OCR nằm trong RAM
                    inflight.popleft().result()
                last_mask, last_ocr = mask, time_s
            marks.append((time_s, len(jobs) - 1))
            index += 1
            if index % int(FPS * 300) == 0:
                log(f"->  OCR: đã quét {int(time_s // 60) + 1} phút video ({len(jobs)} lần đọc chữ)")
        stopped = stop is not None and stop.is_set()
    finally:
        pool.shutdown(wait=True, cancel_futures=stopped)
        proc.stdout.close()
        try:
            proc.wait(timeout=10)  # vừa đọc hết thì ffmpeg có thể chưa kịp thoát; kill lúc đó ra mã lỗi giả
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    if stopped:
        return []
    if proc.returncode != 0 or not index:
        raise RuntimeError(f"ffmpeg không đọc được video (mã {proc.returncode})")

    read = [lines_from_result(job.result(), out_w) for job in jobs]
    samples = [(time_s, read[job]) for time_s, job in marks]
    segments = build_segments(samples, step)
    if cache_path:
        Path(cache_path).write_text(
            json.dumps({"key": key, "segments": segments}, ensure_ascii=False), encoding="utf-8")
    log(f"->  OCR xong: {len(segments)} câu phụ đề.")
    return segments
