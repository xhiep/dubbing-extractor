"""Xoá logo/sub bằng ProPainter theo từng ô nhỏ để vừa VRAM (ví dụ 8 GB).

Luồng: với mỗi vùng -> chia thành các ô (``plan_tiles``) -> với mỗi đoạn khung ngắn, cắt ô bằng
ffmpeg -> chạy ``runner`` (ProPainter thật hoặc bộ giả khi test) -> dán các ô lại bằng trọng số
mềm ở mép -> ghi dải ảnh "vá" -> một lượt ffmpeg overlay vá lên video gốc, giữ nguyên audio.

ProPainter chạy bằng subprocess trong venv RIÊNG (xem ``find_propainter``) nên không đụng
PyTorch của app. numpy/PIL chỉ import khi thật sự chạy.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Callable, Optional, Sequence

from ...utils.inpaint_regions import (
    DEFAULT_MAX_TILE_PIXELS,
    DEFAULT_OVERLAP,
    Box,
    Tile,
    clamp_box,
    edge_ramp,
    plan_tiles,
    region_mask,
)
from .ffmpeg_wrapper import ffmpeg_cmd, ffprobe_cmd, get_dims
from .video_encoder import _build_enc_args, _has_nvenc, _run_ff

logger = logging.getLogger(__name__)

_OOM_RETRY_DELAY = 5.0  # giây chờ trước khi thử lại khi hết VRAM (các luồng khác sẽ nhả bớt)
DEFAULT_WORKERS = 2  # số tiến trình ProPainter chạy cùng lúc (2 ≈ 3.6GB VRAM cho ô nhỏ)
DEFAULT_CHUNK_FRAMES = 240  # ProPainter nạp cả đoạn lên GPU; đoạn ngắn = ít VRAM, nhiều lần khởi động hơn
_INFERENCE_SCRIPT = "inference_propainter.py"

# runner(frames_dir, mask_path, out_dir, width, height): đọc PNG trong frames_dir, ghi PNG đã xoá
# vùng mask vào out_dir, cùng số lượng và cùng thứ tự tên.
Runner = Callable[[Path, Path, Path, int, int], None]


@dataclass(frozen=True)
class InpaintRegion:
    box: Box
    shape: str = "rect"  # "rect" | "ellipse"
    dilate: int = 0  # ProPainter tự nới mask thêm vài px, nên mặc định không nới thêm


# ───────────────────────── ProPainter thật (subprocess) ─────────────────────────

def propainter_python(propainter_dir: Path) -> Path:
    """Python của venv riêng nằm trong thư mục ProPainter (do script cài tạo)."""
    win = Path(propainter_dir) / "venv" / "Scripts" / "python.exe"
    nix = Path(propainter_dir) / "venv" / "bin" / "python"
    return win if win.exists() or sys.platform == "win32" else nix


def find_propainter(propainter_dir: Optional[str | Path]) -> Optional[Path]:
    """Trả về thư mục ProPainter hợp lệ (có inference_propainter.py), hoặc None."""
    if not propainter_dir:
        return None
    path = Path(propainter_dir)
    return path if (path / _INFERENCE_SCRIPT).is_file() else None


def build_propainter_command(
    python_exe: Path,
    propainter_dir: Path,
    frames_dir: Path,
    mask_path: Path,
    output_dir: Path,
    width: int,
    height: int,
    fp16: bool = True,
    subvideo_length: int = 50,
) -> list[str]:
    # ProPainter chạy với cwd = thư mục ProPainter, nên đường dẫn tương đối (tính từ gốc dự án)
    # sẽ trỏ sai chỗ -> luôn đổi sang tuyệt đối.
    cmd = [
        str(Path(python_exe).absolute()), str((Path(propainter_dir) / _INFERENCE_SCRIPT).absolute()),
        "--video", str(Path(frames_dir).absolute()),
        "--mask", str(Path(mask_path).absolute()),
        "--output", str(Path(output_dir).absolute()),
        "--width", str(width), "--height", str(height),
        "--subvideo_length", str(subvideo_length),
        "--save_frames",
    ]
    if fp16:
        cmd.append("--fp16")
    return cmd


def collect_propainter_frames(output_root: Path, expected: int, dst_dir: Path, log_cb=None) -> int:
    """Chép khung PNG do ProPainter ghi (``<output>/<tên>/frames/*.png``) sang ``dst_dir``.

    Tên file của ProPainter không trùng tên input nên ghép theo thứ tự. Thiếu khung PNG thì thử
    giải nén ``inpaint_out.mp4``. Trả số khung; lệch ``expected`` thì raise.
    """
    dst_dir.mkdir(parents=True, exist_ok=True)
    pngs = sorted(Path(output_root).rglob("frames/*.png"))
    if not pngs:
        mp4 = next(iter(sorted(Path(output_root).rglob("inpaint_out.mp4"))), None)
        if mp4 is None:
            tree = "\n".join(str(p.relative_to(output_root)) for p in sorted(Path(output_root).rglob("*"))[:40])
            raise RuntimeError("ProPainter không ghi khung nào ra. Nội dung thư mục output:\n" + tree)
        subprocess.run(
            [ffmpeg_cmd(), "-y", "-i", str(mp4), "-start_number", "0", str(dst_dir / "%06d.png")],
            check=True, capture_output=True,
        )
        pngs = sorted(dst_dir.glob("*.png"))
        count = len(pngs)
    else:
        for i, p in enumerate(pngs):
            shutil.copyfile(p, dst_dir / f"{i:06d}.png")
        count = len(pngs)
    if count != expected:
        raise RuntimeError(f"ProPainter trả {count} khung, cần {expected}.")
    return count


class ProPainterRunner:
    """Gọi ``inference_propainter.py`` trong venv riêng."""

    def __init__(self, propainter_dir: Path, python_exe: Optional[Path] = None, fp16: bool = True,
                 subvideo_length: int = 50, log_cb: Optional[Callable[[str], None]] = None,
                 workers: int = DEFAULT_WORKERS):
        found = find_propainter(propainter_dir)
        if found is None:
            raise FileNotFoundError(
                f"Chưa cài ProPainter (không thấy {_INFERENCE_SCRIPT} trong {propainter_dir}). "
                "Chạy scripts/install_propainter.ps1 trước."
            )
        self.dir = found
        self.python = Path(python_exe) if python_exe else propainter_python(found)
        self.fp16 = fp16
        self.subvideo_length = subvideo_length
        self.log_cb = log_cb
        self.workers = max(1, int(workers))

    def _stage_base(self) -> Path:
        """Thư mục gốc chỉ có ký tự ASCII để ProPainter đọc/ghi ảnh.

        OpenCV trên Windows không mở được file nằm trong đường dẫn có ký tự không-ASCII
        (vd tên thư mục output tiếng Trung), nên không chạy thẳng trên thư mục output.
        """
        tmp = Path(tempfile.gettempdir())
        if str(tmp).isascii():
            return tmp
        fallback = self.dir.absolute() / "_stage"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

    def __call__(self, frames_dir: Path, mask_path: Path, out_dir: Path, width: int, height: int) -> None:
        frames = sorted(Path(frames_dir).glob("*.png"))
        expected = len(frames)
        with tempfile.TemporaryDirectory(prefix="pp_", dir=str(self._stage_base())) as stage:
            stage = Path(stage)
            stage_in = stage / "in"
            stage_in.mkdir()
            for f in frames:
                shutil.copyfile(f, stage_in / f.name)
            stage_mask = stage / "mask.png"
            shutil.copyfile(mask_path, stage_mask)
            stage_out = stage / "out"
            stage_out.mkdir()
            cmd = build_propainter_command(
                self.python, self.dir, stage_in, stage_mask, stage_out, width, height,
                fp16=self.fp16, subvideo_length=self.subvideo_length,
            )
            if self.log_cb:
                self.log_cb("   ProPainter: " + " ".join(cmd))
            proc = subprocess.run(cmd, cwd=str(self.dir.absolute()), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-25:])
                raise RuntimeError(f"ProPainter lỗi (code {proc.returncode}):\n{tail}")
            collect_propainter_frames(stage_out, expected, out_dir, self.log_cb)


# ───────────────────────────── Dán các ô lại ─────────────────────────────

def blend_region_frame(region: Box, tiles: Sequence[tuple[Tile, "object"]], feather: int):
    """Ghép các ô (``(Tile, ndarray HxWx3 uint8)``) thành ảnh vá đúng bằng ``region``.

    Trọng số mềm ở mép ô, chuẩn hoá theo tổng trọng số nên pixel chỉ thuộc 1 ô giữ nguyên giá trị.
    """
    import numpy as np

    acc = np.zeros((region.h, region.w, 3), dtype=np.float32)
    wsum = np.zeros((region.h, region.w), dtype=np.float32)
    for tile, arr in tiles:
        ix0, iy0 = max(tile.x, region.x), max(tile.y, region.y)
        ix1, iy1 = min(tile.right, region.right), min(tile.bottom, region.bottom)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        ry = np.asarray(edge_ramp(tile.h, feather), dtype=np.float32)[iy0 - tile.y : iy1 - tile.y]
        rx = np.asarray(edge_ramp(tile.w, feather), dtype=np.float32)[ix0 - tile.x : ix1 - tile.x]
        w2 = ry[:, None] * rx[None, :]
        sub = arr[iy0 - tile.y : iy1 - tile.y, ix0 - tile.x : ix1 - tile.x].astype(np.float32)
        acc[iy0 - region.y : iy1 - region.y, ix0 - region.x : ix1 - region.x] += sub * w2[..., None]
        wsum[iy0 - region.y : iy1 - region.y, ix0 - region.x : ix1 - region.x] += w2
    return np.clip(np.rint(acc / np.maximum(wsum, 1e-6)[..., None]), 0, 255).astype(np.uint8)


# ───────────────────────────── ffprobe / ffmpeg ─────────────────────────────

def probe_video_timing(path: Path) -> tuple[Fraction, int]:
    """(fps, số khung). Số khung lấy từ nb_frames, thiếu thì ước từ thời lượng."""
    import json

    out = subprocess.run(
        [ffprobe_cmd(), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=r_frame_rate,nb_frames,duration:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stdout
    data = json.loads(out or "{}")
    stream = (data.get("streams") or [{}])[0]
    try:
        fps = Fraction(stream.get("r_frame_rate", "0/1"))
    except (ValueError, ZeroDivisionError):
        fps = Fraction(0)
    if fps <= 0:
        raise RuntimeError("Không đọc được fps của video.")
    try:
        frames = int(stream.get("nb_frames"))
    except (TypeError, ValueError):
        duration = float(stream.get("duration") or (data.get("format") or {}).get("duration") or 0)
        frames = int(round(duration * float(fps)))
    if frames <= 0:
        raise RuntimeError("Không xác định được số khung của video.")
    return fps, frames


def _extract_tile_frames(src: Path, start_frame: int, count: int, fps: Fraction, tile: Tile, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_cmd(), "-y", "-ss", f"{float(start_frame / fps):.6f}", "-i", str(src),
        "-vf", f"crop={tile.w}:{tile.h}:{tile.x}:{tile.y}",
        "-frames:v", str(count), "-start_number", "0", str(out_dir / "%06d.png"),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg cắt ô lỗi:\n{proc.stderr[-600:]}")
    return len(list(out_dir.glob("*.png")))


# ───────────────────────────── Hàm chính ─────────────────────────────

def inpaint_video_regions(
    src: Path,
    dst: Path,
    regions: Sequence[InpaintRegion],
    runner: Runner,
    *,
    max_tile_pixels: int = DEFAULT_MAX_TILE_PIXELS,
    overlap: int = DEFAULT_OVERLAP,
    chunk_frames: int = DEFAULT_CHUNK_FRAMES,
    work_dir: Optional[Path] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    workers: Optional[int] = None,
) -> dict:
    """Xoá ``regions`` khỏi ``src`` bằng ``runner``, ghi ``dst`` (giữ audio, cùng số khung/kích thước).

    Giả định video có fps cố định (CFR). Mỗi đoạn ``chunk_frames`` khung chạy độc lập nên logo
    đứng yên thì không thấy mối nối; vật chuyển động qua vùng có thể khác nhẹ ở ranh giới đoạn.
    """
    import numpy as np
    from PIL import Image

    log_lock = threading.Lock()

    def _log(msg: str) -> None:
        if log_cb:
            with log_lock:
                log_cb(msg)

    if not regions:
        raise ValueError("Không có vùng nào để xoá.")
    src, dst = Path(src), Path(dst)
    fw, fh = get_dims(src)
    fps, total = probe_video_timing(src)
    chunk_frames = max(1, int(chunk_frames))
    if workers is None:
        workers = getattr(runner, "workers", 1)
    workers = max(1, int(workers))
    own_tmp = work_dir is None
    work = Path(tempfile.mkdtemp(prefix="inpaint_", dir=str(dst.parent))) if own_tmp else Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    plans = []
    for ri, region in enumerate(regions):
        box = clamp_box(region.box, fw, fh)
        plans.append((ri, region, box, plan_tiles(fw, fh, box, max_tile_pixels, overlap)))
        (work / f"patch{ri}").mkdir(parents=True, exist_ok=True)
    tile_total = sum(len(p[3]) for p in plans)
    _log(f"->  ProPainter: {len(plans)} vùng, {tile_total} ô, {total} khung, đoạn {chunk_frames} khung, {workers} luồng")

    def _tile_job(ri: int, a: int, n: int, ti: int, tile: Tile, mask_path: Path):
        base = work / f"r{ri}_c{a}_t{ti}"
        shutil.rmtree(base, ignore_errors=True)
        got_t = _extract_tile_frames(src, a, n, fps, tile, base / "in")
        if got_t == 0:
            raise RuntimeError(f"Không cắt được khung nào tại {a}.")
        for attempt in range(3):
            try:
                runner(base / "in", mask_path, base / "out", tile.w, tile.h)
                break
            except RuntimeError as exc:
                if "out of memory" in str(exc).lower() and attempt < 2:
                    _log(f"⚠  Hết VRAM ở ô {ti + 1} (khung {a}), chờ rồi thử lại...")
                    shutil.rmtree(base / "out", ignore_errors=True)
                    time.sleep(_OOM_RETRY_DELAY * (attempt + 1))
                    continue
                raise
        shutil.rmtree(base / "in", ignore_errors=True)  # chỉ cần giữ đầu ra
        return tile, base / "out", got_t

    futures = []
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            groups = []  # (ri, box, a, n, [future theo ô])
            for ri, region, box, tiles in plans:
                masks = []
                for ti, tile in enumerate(tiles):
                    mpath = work / f"mask_r{ri}_t{ti}.png"
                    Image.frombytes("L", (tile.w, tile.h), region_mask(tile, box, region.shape, region.dilate)).save(mpath)
                    masks.append(mpath)
                for a in range(0, total, chunk_frames):
                    n = min(chunk_frames, total - a)
                    futs = [pool.submit(_tile_job, ri, a, n, ti, tile, masks[ti]) for ti, tile in enumerate(tiles)]
                    futures.extend(futs)
                    groups.append((ri, box, a, n, futs))
            try:
                for ri, box, a, n, futs in groups:
                    results = [f.result() for f in futs]
                    outs = [(tile, out_dir) for tile, out_dir, _got in results]
                    got = min([n] + [g for _t, _o, g in results])
                    for i in range(got):
                        frames = []
                        for tile, out_dir in outs:
                            with Image.open(out_dir / f"{i:06d}.png") as im:
                                frames.append((tile, np.asarray(im.convert("RGB"))))
                        patch = blend_region_frame(box, frames, overlap)
                        Image.fromarray(patch).save(work / f"patch{ri}" / f"{a + i:06d}.png")
                    for _tile, out_dir in outs:
                        shutil.rmtree(out_dir.parent, ignore_errors=True)
                    _log(f"   vùng {ri + 1}/{len(plans)} khung {a}-{a + n - 1} xong")
            except BaseException:
                for f in futures:
                    f.cancel()
                raise

        _compose(src, dst, plans, fps, work, log_cb)
    finally:
        if own_tmp:
            shutil.rmtree(work, ignore_errors=True)
    return {"regions": len(plans), "tiles": tile_total, "frames": total, "output": str(dst)}


def _compose(src: Path, dst: Path, plans, fps: Fraction, work: Path, log_cb) -> None:
    def _log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    tb = f"N/({fps.numerator}/{fps.denominator}*TB)"
    inputs = ["-i", str(src)]
    chain = [f"[0:v]setpts={tb}[v0]"]
    last = "[v0]"
    for k, (ri, _region, box, _tiles) in enumerate(plans, start=1):
        inputs += ["-framerate", f"{fps.numerator}/{fps.denominator}", "-start_number", "0",
                   "-i", str(work / f"patch{ri}" / "%06d.png")]
        out = f"[v{k}]"
        chain.append(f"{last}[{k}:v]overlay={box.x}:{box.y}:eof_action=pass{out}")
        last = out
    filter_complex = ";".join(chain)

    nvenc = _has_nvenc()
    for use_nvenc in ([True, False] if nvenc else [False]):
        enc_args, label = _build_enc_args(use_nvenc)
        cmd = [ffmpeg_cmd(), "-y", *inputs, "-filter_complex", filter_complex,
               "-map", last, "-map", "0:a?", *enc_args, "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", str(dst)]
        _log(f"->  Ghép vùng đã xoá vào video ({label})...")
        try:
            _run_ff(cmd, log_cb)
            return
        except RuntimeError:
            Path(dst).unlink(missing_ok=True)
            if not use_nvenc:
                raise
            _log("⚠  NVENC thất bại, chuyển sang CPU...")
