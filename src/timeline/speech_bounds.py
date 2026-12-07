"""Tìm đoạn lặng / tiếng thở nhỏ ở đầu và cuối file giọng TTS để cắt (không sửa file gốc).

Đo trên 400 file VoiceStudio thật: trung vị 16% độ dài mỗi clip (có clip 34%) là phần
tiếng thở hoặc ồn nhỏ ở hai đầu. Phần này làm clip dài thêm nên bị tua nhanh oan.
Kết quả trả về là (trim_in_ms, trim_out_ms) để gán vào ``Clip.trim_in_ms/trim_out_ms``.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

import logging

logger = logging.getLogger(__name__)

_FRAME_MS = 20
_CORE_BELOW_PEAK_DB = 18.0  # khung chắc chắn là lời: không nhỏ hơn đỉnh quá 18 dB
_EDGE_BELOW_PEAK_DB = 28.0  # phụ âm nhỏ dính liền lời (s, x, ph): kéo ra tới mức này
_FLOOR_DB = -45.0  # file rất nhỏ: không coi tiếng trên -45 dBFS là lặng
_KEEP_LEAD_MS = 60  # chừa lại trước lời để không mất phụ âm đầu (s, x, ph)
_KEEP_TAIL_MS = 80  # chừa lại sau lời để không cụt hơi cuối câu
_MIN_TRIM_MS = 60  # cắt ít hơn mức này thì bỏ qua
_MIN_KEEP_MS = 200  # phần giữ lại không ngắn hơn mức này


def _read_mono(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if width == 2:
        samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        samples = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"unsupported WAV sample width {width}")
    if channels > 1:
        samples = samples[: len(samples) // channels * channels].reshape(-1, channels).mean(axis=1)
    return samples, rate


def speech_trim_ms(wav_path: str | Path) -> tuple[int, int]:
    """Return (trim_in_ms, trim_out_ms) cutting quiet lead-in / tail of a TTS WAV.

    Args:
        wav_path: PCM WAV file produced by TTS

    Returns:
        Milliseconds to cut at the start and at the end; (0, 0) when nothing is worth cutting
        or the file cannot be read as PCM WAV.
    """
    try:
        samples, rate = _read_mono(Path(wav_path))
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        logger.debug(f"speech_trim_ms: cannot read {wav_path}: {exc}")
        return 0, 0
    frame = max(1, int(rate * _FRAME_MS / 1000))
    count = len(samples) // frame
    if count < 3:
        return 0, 0
    total_ms = int(round(len(samples) * 1000 / rate))
    rms = np.sqrt((samples[: count * frame].reshape(count, frame) ** 2).mean(axis=1) + 1e-12)
    level_db = 20.0 * np.log10(rms)
    peak = float(level_db.max())
    core = np.flatnonzero(level_db > max(peak - _CORE_BELOW_PEAK_DB, _FLOOR_DB))
    if core.size == 0:
        return 0, 0
    # Tiếng thở/ồn ở đầu thường tách khỏi lời bằng một khoảng lặng: chỉ kéo biên ra qua các
    # khung LIỀN NHAU còn đủ to, nên không nuốt đoạn ồn phía trước.
    edge = max(peak - _EDGE_BELOW_PEAK_DB, _FLOOR_DB)
    first, last = int(core[0]), int(core[-1])
    while first > 0 and level_db[first - 1] > edge:
        first -= 1
    while last < count - 1 and level_db[last + 1] > edge:
        last += 1
    speech_start_ms = first * _FRAME_MS
    speech_end_ms = min(total_ms, (last + 1) * _FRAME_MS)
    trim_in = max(0, speech_start_ms - _KEEP_LEAD_MS)
    trim_out = max(0, total_ms - speech_end_ms - _KEEP_TAIL_MS)
    trim_in = trim_in if trim_in >= _MIN_TRIM_MS else 0
    trim_out = trim_out if trim_out >= _MIN_TRIM_MS else 0
    if total_ms - trim_in - trim_out < _MIN_KEEP_MS:
        return 0, 0
    return trim_in, trim_out
