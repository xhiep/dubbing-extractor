"""Xoá logo bằng LaMa (AI vẽ lại nền sau logo), chạy trên GPU của máy.

Mỗi logo được xử lý riêng trong một ô nhỏ quanh nó rồi ghi thành "miếng vá" (video nhỏ); bước render dán
miếng vá đè lên đúng chỗ. Miếng vá giữ lại cạnh file xuất, nên đổi dải che sub không phải chạy lại AI.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple, Optional, Sequence

import numpy as np

from .ffmpeg_wrapper import ffmpeg_cmd, ffprobe_cmd, get_dims, probe_duration
from .logo_detector import _sample_frames

logger = logging.getLogger(__name__)

MODEL_PATH = Path(os.getenv("LAMA_MODEL", r"E:\dubbing-extractor\tools\lama\big-lama.pt"))
_VERSION = 1  # tăng khi đổi cách vẽ, để không dùng lại miếng vá cũ
_MARGIN = 64  # nền quanh logo cho AI nhìn (pixel)
_BATCH = 16  # ~1,3 GB VRAM
_CHUNK = 128
_SAME_FRAME_DIFF = 0.5  # nền quanh logo gần như không đổi so với khung vừa vẽ: dùng lại, vừa nhanh vừa đỡ nhấp nháy
_CALM_DIFF = 4.0  # cảnh ít chuyển động: lấy trung vị 5 khung để hết nhấp nháy


class LogoPatch(NamedTuple):
    path: Path
    x: int
    y: int
    half_frame: float  # nửa khung (giây): dán sớm nửa khung để làm tròn mốc thời gian không lệch một khung


def crop_around(box: Sequence[int], width: int, height: int) -> tuple[int, int, int, int]:
    """Ô ``(x, y, w, h)`` quanh logo: nằm trong khung, vị trí chẵn, cạnh chia hết cho 8 (LaMa cần)."""
    def axis(start: int, size: int, limit: int) -> tuple[int, int]:
        low = max(0, start - _MARGIN)
        length = min(limit // 8 * 8, -(-(min(limit, start + size + _MARGIN) - low) // 8) * 8)
        return min(low, limit - length) // 2 * 2, length

    x, w = axis(box[0], box[2], width)
    y, h = axis(box[1], box[3], height)
    return x, y, w, h


def logo_mask(gray: np.ndarray, box: Sequence[int]) -> np.ndarray:
    """Mặt nạ 0/1 các nét chữ của logo trong ``box``, từ nhiều khung xám rải đều cả phim."""
    import cv2

    x, y, w, h = box
    scale = max(0.5, gray.shape[1] / 1080)
    blur = int(30 * scale) * 2 + 1
    contrast = np.median(np.stack([f - cv2.blur(f, (blur, blur)) for f in gray.astype(np.float32)]), axis=0)
    inside = np.zeros(gray.shape[1:], np.uint8)
    inside[y:y + h, x:x + w] = 1
    grow = int(6 * scale) * 2 + 1
    mask = cv2.dilate((np.abs(contrast) > 14).astype(np.uint8) * inside,
                      cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow, grow)))
    # Không tách được nét chữ (logo quá mờ): vẽ lại cả hộp.
    return mask if mask[y:y + h, x:x + w].mean() >= 0.05 else inside


def smooth_calm_frames(original: np.ndarray, cleaned: np.ndarray, mask: np.ndarray, start: int, stop: int) -> np.ndarray:
    """Khung ``start..stop`` của ``cleaned``; cảnh tĩnh thì vùng vẽ lại lấy trung vị 5 khung liền nhau."""
    result = cleaned[start:stop].copy()
    outside, inside = mask == 0, mask > 0
    steps = np.array([
        np.abs(original[i + 1][outside].astype(np.int16) - original[i][outside]).mean() for i in range(len(original) - 1)
    ])
    for i in range(max(start, 2), min(stop, len(original) - 2)):
        if steps[i - 2:i + 2].max() < _CALM_DIFF:
            result[i - start][inside] = np.median(cleaned[i - 2:i + 3][:, inside], axis=0)
    return result


def _frame_rate(video: Path) -> str:
    cmd = [ffprobe_cmd(), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
           "-of", "default=nw=1:nk=1", str(video)]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout.split()
    num, _, den = (out[0] if out else "").partition("/")
    if not num.isdigit() or not int(num) or not int(den or 1):
        raise RuntimeError(f"Khong doc duoc toc do khung cua {video.name}")
    return f"{num}/{den or 1}"


def _paint(net, mask, frames: np.ndarray, last: list) -> np.ndarray:
    """Vẽ lại vùng logo; ``last`` nhớ (khung gốc, khung đã vẽ) gần nhất giữa các đoạn."""
    import torch

    outside = mask == 0
    todo, source = [], []
    for i, frame in enumerate(frames):
        if last and np.abs(frame[outside].astype(np.int16) - last[0][outside]).mean() < _SAME_FRAME_DIFF:
            source.append(last[1])
            continue
        todo.append(i)
        last[:] = [frame.copy(), i]
        source.append(i)
    painted: dict[int, np.ndarray] = {}
    region = torch.from_numpy(mask.astype(np.float32)).cuda()[None, None]
    with torch.inference_mode():
        for k in range(0, len(todo), _BATCH):
            part = todo[k:k + _BATCH]
            x = torch.from_numpy(frames[part]).cuda().permute(0, 3, 1, 2).float() / 255
            y = net(x, region.expand(len(part), -1, -1, -1))
            y = (y.clamp(0, 1) * 255).round().byte().permute(0, 2, 3, 1).cpu().numpy()
            painted.update(zip(part, y))
    result = frames.copy()
    inside = ~outside
    for i, ref in enumerate(source):
        result[i][inside] = (painted[ref] if isinstance(ref, int) else ref)[inside]
    if last and isinstance(last[1], int):
        last[1] = painted[last[1]]
    return result


def _render_patch(net, video: Path, crop, mask, rate: str, dst: Path, total: float, log: Callable[[str], None]) -> None:
    x, y, w, h = crop
    size = w * h * 3
    # Cùng một ma trận màu cho cả hai chiều, nếu không miếng vá sẽ lệch màu so với hình.
    reader = subprocess.Popen(
        [ffmpeg_cmd(), "-v", "error", "-i", str(video), "-an", "-vf",
         f"fps={rate}:start_time=0,crop={w}:{h}:{x}:{y},scale=in_color_matrix=bt709:in_range=tv,format=rgb24",
         "-f", "rawvideo", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    writer = subprocess.Popen(
        [ffmpeg_cmd(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", rate,
         "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", str(dst)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    last: list = []
    original = cleaned = np.empty((0, h, w, 3), np.uint8)
    emitted = done = 0  # emitted: số khung đầu bộ đệm đã ghi, chỉ giữ lại làm ngữ cảnh cho trung vị
    fps = int(rate.split("/")[0]) / int(rate.split("/")[1])
    expected, began, reported = max(1, int(total * fps)), time.time(), 0

    def read() -> np.ndarray:
        data = reader.stdout.read(size * _CHUNK)
        return np.frombuffer(data[:len(data) // size * size], np.uint8).reshape(-1, h, w, 3)

    def write(source: np.ndarray, painted: np.ndarray, start: int, stop: int) -> None:
        writer.stdin.write(smooth_calm_frames(source, painted, mask, start, stop).tobytes())

    try:
        with ThreadPoolExecutor(max_workers=2) as ahead:  # đọc đoạn kế và ghi đoạn trước trong lúc GPU vẽ
            upcoming, writing = ahead.submit(read), None
            while True:
                frames = upcoming.result()
                final = len(frames) == 0
                if not final:
                    upcoming = ahead.submit(read)
                    original = np.concatenate([original, frames])
                    cleaned = np.concatenate([cleaned, _paint(net, mask, frames, last)])
                stop = len(cleaned) if final else max(emitted, len(cleaned) - 2)
                if writing is not None:
                    writing.result()
                writing = ahead.submit(write, original, cleaned, emitted, stop)
                done += stop - emitted
                if final:
                    writing.result()
                    break
                keep = max(0, stop - 2)
                original, cleaned, emitted = original[keep:], cleaned[keep:], stop - keep
                percent = min(99, done * 100 // expected)
                if percent >= reported + 5:
                    reported = percent
                    left = (time.time() - began) * (expected - done) / max(1, done)
                    log(f"  Xoá logo AI: {percent}% (còn khoảng {max(1, round(left / 60))} phút)")
        writer.stdin.close()
        if writer.wait() != 0 or reader.wait() != 0 or done < expected * 0.95:
            raise RuntimeError(f"mieng va logo khong du khung ({done}/{expected})")
    finally:
        for process in (reader, writer):
            if process.poll() is None:
                process.kill()
                process.wait()
            for pipe in (process.stdin, process.stdout):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass  # ống đã gãy vì tiến trình vừa bị dừng


def load_lama():
    """Nạp LaMa lên GPU; RuntimeError khi thiếu model hoặc không có GPU."""
    if not MODEL_PATH.exists():
        raise RuntimeError(f"thieu model LaMa: {MODEL_PATH}")
    from ...utils.runtime_env import ensure_local_runtime_env
    ensure_local_runtime_env()
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("khong co GPU cho LaMa")
    return torch.jit.load(str(MODEL_PATH), map_location="cuda").eval()


def make_logo_patches(
    video: Path, boxes: Sequence[Sequence[int]], out_dir: Path, log_cb: Optional[Callable[[str], None]] = None,
) -> list[LogoPatch]:
    """Miếng vá đã xoá logo cho từng hộp pixel ``(x, y, w, h)``; dùng lại bản cũ nếu video và hộp không đổi.

    Raises:
        RuntimeError: Thiếu model/GPU, hết VRAM hoặc FFmpeg lỗi (nơi gọi quay về ``delogo``).
    """
    log = log_cb or (lambda _m: None)
    video = Path(video)
    width, height = get_dims(video)
    rate = _frame_rate(video)
    half_frame = 0.5 * int(rate.split("/")[1]) / int(rate.split("/")[0])
    stat = video.stat()
    patches, missing = [], []
    for box in boxes:
        crop = crop_around(box, width, height)
        key = json.dumps([_VERSION, stat.st_size, stat.st_mtime_ns, [int(v) for v in box]])
        path = Path(out_dir) / f"logo_ai_{hashlib.sha1(key.encode()).hexdigest()[:12]}.mp4"
        patches.append(LogoPatch(path, crop[0], crop[1], half_frame))
        if not path.exists():
            missing.append((box, crop, path))
    if not missing:
        log("->  Dùng lại phần xoá logo AI đã làm (video và logo không đổi).")
        return patches
    if not MODEL_PATH.exists():
        raise RuntimeError(f"thieu model LaMa: {MODEL_PATH}")

    from ...utils.gpu_lock import gpu_turn
    total = probe_duration(video)
    log(f"->  Xoá {len(missing)} logo bằng AI (LaMa, phim dài mất khá lâu)...")
    gray = _sample_frames(video, 40, width, height, total)
    if len(gray) < 5:
        raise RuntimeError("khong doc du khung hinh de tach net logo")
    with gpu_turn("xoá logo", log=log, minutes=max(1, round(total / 80))):
        net = load_lama()
        import torch
        try:
            for box, crop, path in missing:
                x, y, w, h = crop
                mask = logo_mask(gray, box)[y:y + h, x:x + w]
                part = path.with_suffix(".part.mp4")
                try:
                    _render_patch(net, video, crop, mask, rate, part, total, log)
                    os.replace(part, path)
                finally:
                    part.unlink(missing_ok=True)
        finally:
            del net
            torch.cuda.empty_cache()
    log("✓  Đã xoá logo bằng AI.")
    return patches
