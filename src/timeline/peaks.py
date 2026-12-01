"""Cached multi-resolution waveform peak extraction via FFmpeg + NumPy."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import numpy as np

from ..modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd

DEFAULT_BINS_PER_SEC = 100  # 10 ms per peak bin
_DECODE_RATE = 8000


def _cache_key(audio_path: Path, bins_per_sec: int) -> str:
    stat = audio_path.stat()
    raw = f"{audio_path.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{bins_per_sec}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def extract_peaks(
    audio_path: Path,
    cache_dir: Path,
    bins_per_sec: int = DEFAULT_BINS_PER_SEC,
) -> np.ndarray:
    """Return float32 array shape (N, 2) with [min, max] in [-1.0, 1.0] per bin."""
    if not audio_path.exists():
        return np.zeros((0, 2), dtype=np.float32)

    cache_dir.mkdir(parents=True, exist_ok=True)
    key = _cache_key(audio_path, bins_per_sec)
    npy_path = cache_dir / f"peaks_{audio_path.stem[:24]}_{key}.npy"
    if npy_path.exists():
        try:
            arr = np.load(npy_path)
            if arr.ndim == 2 and arr.shape[1] == 2:
                return np.asarray(arr, dtype=np.float32)
        except Exception:
            pass

    cmd = [
        ffmpeg_cmd(),
        "-v", "error",
        "-i", str(audio_path),
        "-vn",
        "-ar", str(_DECODE_RATE),
        "-ac", "1",
        "-f", "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        empty = np.zeros((0, 2), dtype=np.float32)
        np.save(npy_path, empty)
        return empty

    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    step = max(1, _DECODE_RATE // max(1, bins_per_sec))
    usable = (len(samples) // step) * step
    if usable <= 0:
        peak = np.array([[float(samples.min()), float(samples.max())]], dtype=np.float32) if len(samples) else np.zeros((0, 2), dtype=np.float32)
        np.save(npy_path, peak)
        return peak

    reshaped = samples[:usable].reshape(-1, step)
    peaks = np.stack([reshaped.min(axis=1), reshaped.max(axis=1)], axis=1).astype(np.float32)
    if len(samples) > usable:
        tail = samples[usable:]
        peaks = np.vstack([peaks, np.array([[float(tail.min()), float(tail.max())]], dtype=np.float32)])
    np.save(npy_path, peaks)
    return peaks


def slice_peaks(
    peaks: np.ndarray,
    start_ms: int,
    end_ms: int,
    target_bins: int,
    bins_per_sec: int = DEFAULT_BINS_PER_SEC,
) -> np.ndarray:
    """Downsample peaks within [start_ms, end_ms] into at most target_bins [min, max] pairs."""
    if peaks is None or len(peaks) == 0 or target_bins <= 0 or end_ms <= start_ms:
        return np.zeros((0, 2), dtype=np.float32)

    i0 = max(0, int(start_ms * bins_per_sec // 1000))
    i1 = min(len(peaks), int((end_ms * bins_per_sec + 999) // 1000))
    if i1 <= i0:
        return np.zeros((0, 2), dtype=np.float32)

    sub = peaks[i0:i1]
    if len(sub) <= target_bins:
        return sub

    stride = max(1, len(sub) // target_bins)
    usable = (len(sub) // stride) * stride
    blocks = sub[:usable].reshape(-1, stride, 2)
    return np.stack([blocks[:, :, 0].min(axis=1), blocks[:, :, 1].max(axis=1)], axis=1)
