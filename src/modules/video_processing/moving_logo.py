"""Tìm và xoá dòng chữ mờ (tên kênh) trôi chậm quanh khung hình bằng LaMa.

Nhận ra nhờ OCR: cùng một dòng chữ xuất hiện ở nhiều chỗ khác nhau trong phim. Sau đó bám theo nó bằng khớp mẫu,
vẽ lại nền ở từng khung và ghi ra một lớp phủ trong suốt để bước render dán lên cả khung hình.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, NamedTuple, Optional, Sequence

import numpy as np

from .ffmpeg_wrapper import ffmpeg_cmd, get_dims, probe_duration
from .logo_detector import _sample_frames
from .logo_inpaint import _BATCH, LogoPatch, _frame_rate, load_lama

logger = logging.getLogger(__name__)

_VERSION = 3
_OCR_FRAMES = 24
_TRACK_WIDTH = 960  # cỡ khung khi bám theo chữ
_TRACK_FPS = 4
_SURE = 0.65  # điểm khớp chắc chắn là dòng chữ
_WEAK = 0.3  # chấp nhận khi nằm đúng trên đường đi giữa hai điểm chắc chắn
_MAX_SPEED = 200.0  # pixel/giây ở cỡ khung bám
_MAX_GAP = 12.0  # mất dấu lâu hơn (giây) thì coi như dòng chữ không có mặt
_TAIL = 4.0  # mất dấu hẳn thì vẫn đi tiếp theo hướng cũ chừng này giây (chữ lẫn vào logo hay nền sáng)
_MARGIN = 48


class Sighting(NamedTuple):
    frame: int
    text: str
    box: tuple[int, int, int, int]  # x, y, w, h


def pick_moving_text(sightings: Sequence[Sighting], width: int, height: int) -> tuple[list[Sighting], list[Sighting]]:
    """``(các lần thấy dòng chữ trôi, các chữ đứng yên)``: chữ trôi lặp lại ở nhiều khung và nhiều chỗ."""
    # Phụ đề và logo đứng yên cũng lặp lại, nhưng lần nào mép trái cũng ở đúng một chỗ.
    spots = np.array([(s.box[0] / width, (s.box[1] + s.box[3] / 2) / height) for s in sightings]).reshape(-1, 2)
    still = [(np.abs(spots - spot) < 0.02).all(axis=1).sum() >= 3 for spot in spots]
    fixed = [s for s, stays in zip(sightings, still) if stays]
    sightings = [s for s, stays in zip(sightings, still) if not stays]
    best: list[Sighting] = []
    for seed in sightings:
        group: dict[int, Sighting] = {}
        for item in sightings:
            if SequenceMatcher(None, seed.text, item.text).ratio() >= 0.7:
                group.setdefault(item.frame, item)
        members = list(group.values())
        centers = np.array([(s.box[0] + s.box[2] / 2, s.box[1] + s.box[3] / 2) for s in members])
        places = {(int(x / width * 8), int(y / height * 8)) for x, y in centers}
        if len(members) >= 4 and len(places) >= 3 and len(members) > len(best):
            best = members
    return best, fixed


def _read_sightings(video: Path, dims: tuple[int, int], duration: float) -> tuple[np.ndarray, list[Sighting]]:
    from ..transcription.subtitle_ocr import _default_engine

    frames = _sample_frames(video, _OCR_FRAMES, *dims, duration)
    engine = _default_engine(8)
    found = []
    for index, frame in enumerate(frames):
        for points, text, _score in engine(np.repeat(frame[..., None], 3, axis=2))[0] or []:
            text = "".join(str(text).split())
            if len(text) < 4:
                continue
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            found.append(Sighting(index, text, (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)))))
    return frames, found


def find_moving_logo(video: Path, log_cb: Optional[Callable[[str], None]] = None) -> tuple[np.ndarray, list[Sighting], list[Sighting]]:
    """``(khung xám đã lấy mẫu, các lần thấy dòng chữ trôi, các chữ đứng yên)``; rỗng nếu phim không có."""
    video = Path(video)
    dims = get_dims(video)
    frames, sightings = _read_sightings(video, dims, probe_duration(video))
    found, fixed = pick_moving_text(sightings, *dims)
    if found and log_cb:
        log_cb(f"->  Phát hiện chữ mờ trôi quanh khung hình: {found[0].text}")
    return frames, found, fixed


def _detail(frame: np.ndarray, blur: int) -> np.ndarray:
    import cv2

    frame = frame.astype(np.float32)
    return np.clip(frame - cv2.blur(frame, (blur, blur)), -8, 40)


def _median_patch(frames: np.ndarray, found: Sequence[Sighting], scale: float) -> np.ndarray:
    """Hình dòng chữ (đã tách nền) ở cỡ khung bám: trung vị các lần thấy sau khi căn thẳng hàng."""
    import cv2

    small = {s.frame: _detail(cv2.resize(frames[s.frame], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), 15)
             for s in found}
    w = int(np.median([s.box[2] for s in found]) * scale) + 4
    h = int(np.median([s.box[3] for s in found]) * scale) + 4
    spots = {}
    for s in found:
        limit_h, limit_w = small[s.frame].shape
        spots[s.frame] = (min(max(0, int(s.box[0] * scale) - 2), limit_w - w), min(max(0, int(s.box[1] * scale) - 2), limit_h - h))

    def crop(index: int) -> np.ndarray:
        x, y = spots[index]
        return small[index][y:y + h, x:x + w]

    template = crop(found[len(found) // 2].frame)
    for _round in range(3):  # khung OCR lệch vài pixel mỗi lần: căn theo mẫu rồi lấy lại trung vị
        for index, (x, y) in spots.items():
            x0, y0 = max(0, x - 10), max(0, y - 10)
            area = small[index][y0:y + h + 10, x0:x + w + 10]
            _low, _high, _at, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
            spots[index] = (x0 + dx, y0 + dy)
        template = np.median(np.stack([crop(index) for index in spots]), axis=0).astype(np.float32)
    return template


def track_path(scores: Callable[[int, Optional[tuple[float, float]]], tuple[float, float, float]], count: int,
               step: float) -> np.ndarray:
    """Vị trí ``(x, y)`` của dòng chữ ở ``count`` mốc cách nhau ``step`` giây; NaN là không có mặt.

    ``scores(i, gần)`` trả ``(điểm khớp, x, y)`` tốt nhất của mốc ``i``, chỉ tìm quanh ``gần`` nếu có.
    """
    path = np.full((count, 2), np.nan)
    for i in range(count):
        score, x, y = scores(i, None)
        if score >= _SURE:
            path[i] = x, y
    sure = np.flatnonzero(~np.isnan(path[:, 0]))
    # Chữ trôi chậm: điểm nhảy xa khỏi cả điểm trước lẫn điểm sau là khớp nhầm.
    for before, i, after in zip(sure, sure[1:], sure[2:]):
        far = [np.abs(path[i] - path[k]).max() > _MAX_SPEED * abs(i - k) * step + 6 for k in (before, after)
               if not np.isnan(path[k, 0])]
        if far and all(far):
            path[i] = np.nan
    sure = np.flatnonzero(~np.isnan(path[:, 0]))
    for a, b in zip(sure, sure[1:]):
        if (b - a) * step > _MAX_GAP:
            continue
        for i in range(a + 1, b):
            guess = path[a] + (path[b] - path[a]) * (i - a) / (b - a)
            score, x, y = scores(i, tuple(guess))
            path[i] = (x, y) if score >= _WEAK else guess
    seen = np.flatnonzero(~np.isnan(path[:, 0]))
    if len(seen) > 1:
        last, first = seen[-1], seen[max(0, len(seen) - 1 - round(2 / step))]
        speed = (path[last] - path[first]) / (last - first)
        for i in range(last + 1, min(count, last + 1 + round(_TAIL / step))):
            path[i] = path[last] + speed * (i - last)
    return path


def _track_step(rate: str) -> tuple[int, float]:
    """``(cứ mấy khung thì bám một lần, khung/giây)``."""
    top, bottom = rate.split("/")
    fps = int(top) / int(bottom)
    return max(1, round(fps / _TRACK_FPS)), fps


def _track(video: Path, template: np.ndarray, size: tuple[int, int], fixed: Sequence[tuple[int, int]],
           rate: str) -> np.ndarray:
    """Đường đi của dòng chữ; ``fixed`` là góc trên trái các chữ đứng yên (logo cùng tên) không được nhận nhầm."""
    import cv2

    width, height = size
    step, fps = _track_step(rate)
    # Cùng dãy khung với lúc vẽ rồi mới bỏ bớt: `fps=4` lấy khung lệch giờ làm mặt nạ chạy trước chữ.
    reader = subprocess.Popen(
        [ffmpeg_cmd(), "-v", "error", "-i", str(video), "-an", "-vf",
         f"fps={rate}:start_time=0,select='not(mod(n,{step}))',scale={width}:{height},format=gray",
         "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    h, w = template.shape
    best: list[tuple[float, float, float]] = []

    def match(raw: bytes):
        frame = np.frombuffer(raw, np.uint8).reshape(height, width)
        result = cv2.matchTemplate(_detail(frame, 15), template, cv2.TM_CCOEFF_NORMED)
        for fx, fy in fixed:
            result[max(0, fy - 10):fy + 11, max(0, fx - 30):fx + 31] = 0
        _low, score, _at, (x, y) = cv2.minMaxLoc(result)
        if score >= _SURE:
            return (score, float(x), float(y)), None
        # Khung khó khớp giữ lại để dò lần hai; nén JPEG vì phim 2 tiếng có hàng nghìn khung.
        return (score, float(x), float(y)), cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 92])[1]

    weak: dict[int, np.ndarray] = {}
    try:
        with ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) - 2)) as pool:
            while True:
                batch = []
                while len(batch) < 128 and len(raw := reader.stdout.read(width * height)) == width * height:
                    batch.append(raw)
                for result, frame in pool.map(match, batch):
                    if frame is not None:
                        weak[len(best)] = frame
                    best.append(result)
                if len(batch) < 128:
                    break
    finally:
        reader.stdout.close()
        if reader.poll() is None:
            reader.kill()
        reader.wait()

    def scores(i: int, near: Optional[tuple[float, float]]) -> tuple[float, float, float]:
        if near is None:
            return best[i]
        frame = weak.get(i)
        if frame is None:  # điểm mạnh nhưng đã bị loại vì nằm sai chỗ
            return 0.0, 0.0, 0.0
        x0, y0 = max(0, int(near[0]) - 8), max(0, int(near[1]) - 8)
        area = _detail(cv2.imdecode(frame, cv2.IMREAD_GRAYSCALE), 15)[y0:y0 + h + 16, x0:x0 + w + 16]
        if area.shape[0] < h or area.shape[1] < w:
            return 0.0, 0.0, 0.0
        _low, score, _at, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
        return score, float(x0 + dx), float(y0 + dy)

    path = track_path(scores, len(best), step / fps)
    return np.clip(path, 0, (width - w, height - h))


def _stroke_mask(template: np.ndarray, scale: float) -> np.ndarray:
    """Mặt nạ nét chữ ở cỡ khung thật, nới rộng để bù sai số vài pixel khi bám."""
    import cv2

    strokes = (template > max(2.0, float(template.max()) * 0.2)).astype(np.uint8)
    size = (int(round(template.shape[1] / scale)), int(round(template.shape[0] / scale)))
    grow = int(round(5 / scale / 2)) * 2 + 1
    strokes = np.pad(cv2.resize(strokes, size, interpolation=cv2.INTER_NEAREST), grow)
    return cv2.dilate(strokes, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow, grow)))


def _window(center: float, size: int, limit: int) -> int:
    return int(min(max(0, round(center - size / 2)), limit - size)) // 2 * 2


def _render_overlay(net, video: Path, path: np.ndarray, mask: np.ndarray, scale: float, dims: tuple[int, int],
                    rate: str, dst: Path, total: float, log: Callable[[str], None],
                    logo_patches: Sequence[LogoPatch] = ()) -> None:
    import cv2
    import torch

    width, height = dims
    step, fps = _track_step(rate)
    pad = mask.shape[1] / 2, mask.shape[0] / 2
    win_w = min(width // 8 * 8, -(-(mask.shape[1] + 2 * _MARGIN) // 8) * 8)
    win_h = min(height // 8 * 8, -(-(mask.shape[0] + 2 * _MARGIN) // 8) * 8)
    ticks = np.arange(len(path)) * step
    present = ~np.isnan(path[:, 0])
    size = width * height * 3 // 2
    # Vẽ trên hình đã xoá logo đứng yên: chữ trôi ngang qua logo thì AI không vẽ lại nét logo.
    # shortcut: lúc hai dòng chữ đè nhau vẫn còn vệt mờ vài giây, gộp hai mặt nạ vẽ một lần nếu thấy khó chịu.
    chain, current = "", "[0:v]"
    for n, logo in enumerate(logo_patches, 1):
        chain += f"[{n}:v]setpts=PTS-{logo.half_frame:.6f}/TB[p{n}];{current}[p{n}]overlay={logo.x}:{logo.y}[c{n}];"
        current = f"[c{n}]"
    reader = subprocess.Popen(
        [ffmpeg_cmd(), "-v", "error", "-i", str(video), *(a for logo in logo_patches for a in ("-i", str(logo.path))),
         "-filter_complex", f"{chain}{current}fps={rate}:start_time=0,format=yuv420p[out]", "-map", "[out]",
         "-f", "rawvideo", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    # Lớp phủ cả khung, trong suốt ngoài nét chữ: vị trí nằm sẵn trong từng khung nên không thể dán lệch.
    writer = subprocess.Popen(
        [ffmpeg_cmd(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuva420p", "-s", f"{width}x{height}",
         "-r", rate, "-i", "-", "-c:v", "ffv1", "-level", "3", "-slices", "16", "-threads", "0", str(dst)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def locate(index: int) -> Optional[tuple[float, float]]:
        k = min(int(round(index / step)), len(path) - 1)
        if not present[k]:
            return None
        left, top = (np.interp(index, ticks[present], path[present, axis]) / scale for axis in (0, 1))
        return left, top

    def read(first: int) -> tuple[int, list, list, list]:
        spots, crops, masks = [], [], []
        got = 0
        while got < _BATCH * 2 and len(raw := reader.stdout.read(size)) == size:
            place = locate(first + got)
            got += 1
            if place is None:
                spots.append(None)
                continue
            left, top = place[0] + text_w / 2, place[1] + text_h / 2
            x, y = _window(left, win_w, width), _window(top, win_h, height)
            frame = np.frombuffer(raw, np.uint8).reshape(height * 3 // 2, width)
            half = frame[height:].reshape(2, height // 2, width // 2)
            i420 = np.concatenate([frame[y:y + win_h, x:x + win_w].reshape(-1),
                                   half[:, y // 2:(y + win_h) // 2, x // 2:(x + win_w) // 2].reshape(-1)])
            region = np.zeros((win_h, win_w), np.uint8)
            mx, my = int(round(left - pad[0])) - x, int(round(top - pad[1])) - y
            sx, sy = max(0, -mx), max(0, -my)
            part = mask[sy:sy + win_h - max(0, my), sx:sx + win_w - max(0, mx)]
            region[max(0, my):max(0, my) + part.shape[0], max(0, mx):max(0, mx) + part.shape[1]] = part
            spots.append((x, y))
            crops.append(cv2.cvtColor(i420.reshape(win_h * 3 // 2, win_w), cv2.COLOR_YUV2RGB_I420))
            masks.append(region)
        return got, spots, crops, masks

    blank = np.zeros(width * height * 5 // 2, np.uint8)
    blank[width * height:size] = 128

    def write(spots: list, painted: Sequence[np.ndarray], masks: list) -> None:
        ready = iter(zip(painted, masks))
        luma, chroma = width * height, (width // 2) * (height // 2)
        for spot in spots:
            canvas = blank.copy()
            if spot is not None:
                image, region = next(ready)
                x, y = spot
                i420 = cv2.cvtColor(image, cv2.COLOR_RGB2YUV_I420).reshape(-1)
                keep = region > 0
                canvas[:luma].reshape(height, width)[y:y + win_h, x:x + win_w][keep] = i420[:win_w * win_h].reshape(win_h, win_w)[keep]
                colors = i420[win_w * win_h:].reshape(2, win_h // 2, win_w // 2)
                for plane in range(2):
                    start = luma + plane * chroma
                    canvas[start:start + chroma].reshape(height // 2, width // 2)[
                        y // 2:(y + win_h) // 2, x // 2:(x + win_w) // 2] = colors[plane]
                canvas[size:].reshape(height, width)[y:y + win_h, x:x + win_w] = region * 255
            writer.stdin.write(canvas)

    def paint(crops: list, masks: list) -> list:
        out: list = []
        with torch.inference_mode():
            for k in range(0, len(crops), _BATCH):
                x = torch.from_numpy(np.stack(crops[k:k + _BATCH])).cuda().permute(0, 3, 1, 2).float() / 255
                m = torch.from_numpy(np.stack(masks[k:k + _BATCH]).astype(np.float32)).cuda()[:, None]
                y = (net(x, m).clamp(0, 1) * 255).round().byte()
                out.extend(y.permute(0, 2, 3, 1).cpu().numpy())
        return out

    text_w, text_h = _text_size(mask, scale)
    expected, began, reported, done = max(1, int(total * fps)), time.time(), 0, 0
    try:
        with ThreadPoolExecutor(max_workers=2) as ahead:
            upcoming, writing = ahead.submit(read, 0), None
            while True:
                got, spots, crops, masks = upcoming.result()
                if writing is not None:
                    writing.result()
                if not got:
                    break
                done += got
                upcoming = ahead.submit(read, done)
                writing = ahead.submit(write, spots, paint(crops, masks), masks)
                percent = min(99, done * 100 // expected)
                if percent >= reported + 5:
                    reported = percent
                    left_s = (time.time() - began) * (expected - done) / max(1, done)
                    log(f"  Xoá chữ trôi bằng AI: {percent}% (còn khoảng {max(1, round(left_s / 60))} phút)")
        writer.stdin.close()
        if writer.wait() != 0 or reader.wait() != 0 or done < expected * 0.95:
            raise RuntimeError(f"lop phu xoa chu troi khong du khung ({done}/{expected})")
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


def _text_size(mask: np.ndarray, scale: float) -> tuple[float, float]:
    grow = int(round(5 / scale / 2)) * 2 + 1
    return mask.shape[1] - 2 * grow, mask.shape[0] - 2 * grow


def make_moving_patch(video: Path, out_dir: Path, log_cb: Optional[Callable[[str], None]] = None,
                      logo_patches: Sequence[LogoPatch] = ()) -> Optional[LogoPatch]:
    """Lớp phủ đã xoá dòng chữ trôi, dán sau ``logo_patches``; None nếu phim không có. Dùng lại bản cũ nếu không đổi.

    Raises:
        RuntimeError: Không bám được chữ, thiếu model/GPU, hết VRAM hoặc FFmpeg lỗi.
    """
    log = log_cb or (lambda _m: None)
    video = Path(video)
    width, height = dims = get_dims(video)
    rate = _frame_rate(video)
    stat = video.stat()
    key = json.dumps([_VERSION, stat.st_size, stat.st_mtime_ns, [logo.path.name for logo in logo_patches]])
    path = Path(out_dir) / f"logo_ai_troi_{hashlib.sha1(key.encode()).hexdigest()[:12]}.mkv"
    patch = LogoPatch(path, 0, 0, 0.5 * int(rate.split("/")[1]) / int(rate.split("/")[0]))
    if path.exists():
        log("->  Dùng lại phần xoá chữ trôi đã làm (video không đổi).")
        return patch
    if width % 2 or height % 2:
        raise RuntimeError("khung hinh le, khong xoa chu troi duoc")
    frames, found, fixed = find_moving_logo(video, log)
    if not found:
        return None
    total = probe_duration(video)
    scale = _TRACK_WIDTH / width
    small = _TRACK_WIDTH, int(round(height * scale / 2)) * 2
    template = _median_patch(frames, found, scale)
    del frames
    log("->  Bám theo chữ trôi cả phim...")
    track = _track(video, template, small, sorted({(int(s.box[0] * scale), int(s.box[1] * scale)) for s in fixed}), rate)
    share = float((~np.isnan(track[:, 0])).mean()) if len(track) else 0.0
    if share < 0.2:
        raise RuntimeError(f"khong bam duoc chu troi (chi thay o {share:.0%} phim)")
    log(f"->  Bám được chữ trôi ở {share:.0%} thời lượng phim.")

    from ...utils.gpu_lock import gpu_turn
    part = path.with_suffix(".part.mkv")
    with gpu_turn("xoá chữ trôi", log=log, minutes=max(1, round(total / 60))):
        net = load_lama()
        import torch
        try:
            _render_overlay(net, video, track, _stroke_mask(template, scale), scale, dims, rate, part, total, log,
                            logo_patches)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
            del net
            torch.cuda.empty_cache()
    log("✓  Đã xoá chữ trôi bằng AI.")
    return patch
