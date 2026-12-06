"""[J0b] Dung video gia co sub goc o khoang thoi gian BIET TRUOC de do detector.

Dap an thoi gian = thoi gian cue trong SRT. Dap an dai doc KHONG doan theo font:
render cung video hai lan (co sub / khong sub), so khung giua cue, lay cac hang pixel
khac nhau -> top_y/bottom_y that cua chu (ke ca vien). Vi vay chay duoc tren moi font.
Dai detector tra ve co them le (top-6, bottom+10) nen IoU toi da < 1 ngay ca khi detect dung;
dung de SO SANH giua cac phien ban detector, khong phai de doi IoU = 1.
"""
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import numpy as np

from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd

DURATION = 10.0
FPS = 10
CUES = [(2.0, 4.0), (7.0, 9.0)]

# top/bottom: vi tri sub; lines: so dong; bg: (mau dau, mau cuoi) cua gradient doc
CASE_SPECS: Dict[str, dict] = {
    "bottom_1line_dark": dict(w=640, h=360, position="bottom", lines=1, bg=("0x182838", "0x304860")),
    "bottom_2lines_dark": dict(w=640, h=360, position="bottom", lines=2, bg=("0x182838", "0x304860")),
    "top_1line_dark": dict(w=640, h=360, position="top", lines=1, bg=("0x182838", "0x304860")),
    "bottom_1line_bright": dict(w=640, h=360, position="bottom", lines=1, bg=("0xc8d0d8", "0xf0f0f0")),
    "portrait_bottom_dark": dict(w=360, h=640, position="bottom", lines=1, font_size=10, bg=("0x182838", "0x304860")),
}

_TEXT = ["Hello world this is a sample", "second line of the subtitle"]


@dataclass
class SubVideoCase:
    name: str
    w: int
    h: int
    position: str
    path: Path
    truth: List[Dict[str, float]] = field(default_factory=list)


def _srt(lines: int) -> str:
    text = "\n".join(_TEXT[:lines])
    parts = []
    for i, (a, b) in enumerate(CUES, 1):
        parts.append(f"{i}\n{_ts(a)} --> {_ts(b)}\n{text}\n")
    return "\n".join(parts)


def _ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _render(out_dir: Path, name: str, spec: dict, with_sub: bool) -> Path:
    w, h = spec["w"], spec["h"]
    out = out_dir / (f"{name}.mp4" if with_sub else f"{name}_clean.mp4")
    c0, c1 = spec["bg"]
    src = f"gradients=s={w}x{h}:c0={c0}:c1={c1}:x0=0:y0=0:x1=0:y1={h}:speed=0.00001:d={DURATION}:r={FPS}"
    cmd = [ffmpeg_cmd(), "-y", "-v", "error", "-f", "lavfi", "-i", src]
    if with_sub:
        (out_dir / f"{name}.srt").write_text(_srt(spec["lines"]), encoding="utf-8")
        # Alignment trong force_style theo he SSA cu cua ffmpeg: 2 = duoi giua, 6 = tren giua
        # (do thuc te: 8 ra giua khung, KHONG phai tren dinh)
        align = 2 if spec["position"] == "bottom" else 6
        size = spec.get("font_size", 20)
        style = (f"FontSize={size},Outline=2,Shadow=0,Alignment={align},MarginV=20,"
                 "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000")
        # chay voi cwd=out_dir va ten file tuong doi de tranh loi escape 'C:\' trong filter
        cmd += ["-vf", f"subtitles={name}.srt:force_style='{style}'"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-t", f"{DURATION}", out.name]
    ret = subprocess.run(cmd, capture_output=True, text=True, cwd=str(out_dir), timeout=120)
    if ret.returncode != 0 or not out.exists():
        raise RuntimeError(f"ffmpeg dung video that bai ({name}):\n{ret.stderr[-600:]}")
    return out


def _gray_frame(video: Path, t: float, w: int, h: int) -> np.ndarray:
    cmd = [ffmpeg_cmd(), "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
           "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"]
    ret = subprocess.run(cmd, capture_output=True, timeout=60)
    if ret.returncode != 0 or len(ret.stdout) != w * h:
        raise RuntimeError(f"khong lay duoc khung t={t} cua {video.name}")
    return np.frombuffer(ret.stdout, dtype=np.uint8).reshape(h, w)


def measure_text_band(with_sub: Path, clean: Path, t: float, w: int, h: int,
                      diff_thresh: int = 40, min_px: int = 2):
    """Tra ve (top_y, bottom_y) cua cac hang co chu, hoac None neu khong thay chu."""
    a = _gray_frame(with_sub, t, w, h).astype(np.int16)
    b = _gray_frame(clean, t, w, h).astype(np.int16)
    rows = (np.abs(a - b) > diff_thresh).sum(axis=1) >= min_px
    idx = np.flatnonzero(rows)
    if idx.size == 0:
        return None
    return int(idx[0]), int(idx[-1])


def build_case(name: str, out_dir: Path) -> SubVideoCase:
    spec = CASE_SPECS[name]
    out_dir = Path(out_dir)
    video = _render(out_dir, name, spec, True)
    clean = _render(out_dir, name, spec, False)
    truth = []
    for start, end in CUES:
        band = measure_text_band(video, clean, (start + end) / 2, spec["w"], spec["h"])
        if band is None:
            raise RuntimeError(f"{name}: khong do duoc dai chu giua cue {start}-{end}")
        truth.append({"start": start, "end": end, "top_y": band[0], "bottom_y": band[1]})
    # Chan dap an sai vi tri / chu bi ngat nhieu dong ngoai y muon
    mid = spec["h"] / 2
    ok_pos = band[0] > mid if spec["position"] == "bottom" else band[1] < mid
    max_h = spec["h"] * (0.08 if spec["lines"] == 1 else 0.16)
    if not ok_pos or (band[1] - band[0] + 1) > max_h:
        raise RuntimeError(f"{name}: dai chu do duoc {band} khong dung vi tri '{spec['position']}' / so dong {spec['lines']}")
    return SubVideoCase(name, spec["w"], spec["h"], spec["position"], video, truth)
