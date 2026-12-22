"""Tìm đoạn lặng / tiếng thở nhỏ ở đầu và cuối file giọng TTS để cắt (không sửa file gốc).

Đo trên 400 file VoiceStudio thật: trung vị 16% độ dài mỗi clip (có clip 34%) là phần
tiếng thở hoặc ồn nhỏ ở hai đầu. Phần này làm clip dài thêm nên bị tua nhanh oan.
Kết quả trả về là (trim_in_ms, trim_out_ms) để gán vào ``Clip.trim_in_ms/trim_out_ms``.

``voice_onsets_ms`` tìm đầu các đoạn tiếng nói trong giọng gốc để đặt clip lồng tiếng khớp sóng âm.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

import logging

logger = logging.getLogger(__name__)

_FRAME_MS = 10
_CORE_BELOW_PEAK_DB = 18.0  # khung chắc chắn là lời: không nhỏ hơn đỉnh quá 18 dB
_EDGE_BELOW_PEAK_DB = 28.0  # phụ âm nhỏ dính liền lời (s, x, ph): kéo ra tới mức này
_FLOOR_DB = -45.0  # file rất nhỏ: không coi tiếng trên -45 dBFS là lặng
_KEEP_LEAD_MS = 30  # chừa lại trước lời để không mất phụ âm đầu (s, x, ph)
_KEEP_TAIL_MS = 50  # chừa lại sau lời để không cụt hơi cuối câu
_MIN_TRIM_MS = 10  # cắt ít hơn mức này thì bỏ qua
_MIN_KEEP_MS = 200  # phần giữ lại không ngắn hơn mức này

# VoiceStudio hay mở đầu file bằng một tiếng "ư" thừa (40-150 ms, ở mốc 50 ms) rồi im 100-450 ms mới vào lời.
_BLIP_START_MS = 100  # tiếng thừa bắt đầu trong khoảng này
_BLIP_MAX_MS = 200
_BLIP_BELOW_PEAK_DB = 4.0  # và nhỏ hơn đỉnh lời ít nhất mức này
_BLIP_GAP_MS = 60  # sau nó phải có khoảng im ít nhất chừng này

_ONSET_BELOW_LOUD_DB = 20.0  # giọng gốc: khung là tiếng nói khi không nhỏ hơn mức to (bách phân vị 95) quá 20 dB
_ONSET_QUIET_FRAMES = 8  # trước đầu câu phải lặng ít nhất 80 ms
_ONSET_VOICED_FRAMES = 7  # và trong 100 ms sau đó phải có tiếng ít nhất 70 ms
_ONSET_MAX_SHIFT = 0.25  # mốc phụ đề OCR theo lưới 0,25 s: chỉ dời trong một ô lưới, xa hơn dễ là câu khác


def _to_mono(frames: bytes, width: int, channels: int) -> np.ndarray:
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
    return samples


def _read_mono(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
        return _to_mono(frames, handle.getsampwidth(), handle.getnchannels()), handle.getframerate()


def _level_db(samples: np.ndarray, frame: int) -> np.ndarray:
    count = len(samples) // frame
    return 20.0 * np.log10(np.sqrt((samples[: count * frame].reshape(count, frame) ** 2).mean(axis=1) + 1e-12))


def _after_leading_blip(level_db: np.ndarray, peak: float) -> int | None:
    """Khung bắt đầu lời thật khi file mở đầu bằng tiếng thừa; None khi không có tiếng thừa."""
    loud = np.flatnonzero(level_db > peak - _EDGE_BELOW_PEAK_DB)
    begin = int(loud[0])
    if begin * _FRAME_MS > _BLIP_START_MS:
        return None
    limit = begin + _BLIP_MAX_MS // _FRAME_MS
    top = begin + int(level_db[begin:limit].argmax())
    blip_peak = float(level_db[top])
    quiet = np.flatnonzero(level_db[top:limit + 1] < blip_peak - 10.0)
    if blip_peak > peak - _BLIP_BELOW_PEAK_DB or quiet.size == 0:
        return None
    end = top + int(quiet[0])
    strong = end + int(np.flatnonzero(level_db[end:] > peak - 15.0)[0])
    # Kéo ngược từ nguyên âm to đầu tiên để giữ phụ âm đầu, dừng ở khoảng im.
    edge = max(peak - _EDGE_BELOW_PEAK_DB, float(level_db[end:strong + 1].min()) + 6.0)
    first = strong
    while first > end and level_db[first - 1] > edge:
        first -= 1
    return first if (first - end) * _FRAME_MS >= _BLIP_GAP_MS else None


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
    level_db = _level_db(samples, frame)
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
    after_blip = _after_leading_blip(level_db, peak)
    if after_blip is not None:
        first = max(first, after_blip)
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


def voice_onsets_ms(wav_path: str | Path) -> list[int]:
    """Đầu các đoạn tiếng nói (ms) trong giọng gốc đã tách nhạc; [] khi không đọc được file."""
    levels: list[np.ndarray] = []
    try:
        with wave.open(str(wav_path), "rb") as handle:
            frame = max(1, handle.getframerate() * _FRAME_MS // 1000)
            # Đọc từng phút: phim 2 tiếng đọc một lần tốn vài GB RAM.
            while frames := handle.readframes(frame * 6000):
                levels.append(_level_db(_to_mono(frames, handle.getsampwidth(), handle.getnchannels()), frame))
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        logger.debug(f"voice_onsets_ms: cannot read {wav_path}: {exc}")
        return []
    level_db = np.concatenate(levels) if levels else np.zeros(0)
    if level_db.size == 0:
        return []
    voiced = level_db > max(float(np.percentile(level_db, 95)) - _ONSET_BELOW_LOUD_DB, _FLOOR_DB)
    starts = np.flatnonzero(voiced & ~np.concatenate(([False], voiced[:-1])))
    return [
        int(i) * _FRAME_MS for i in starts
        if not voiced[max(0, i - _ONSET_QUIET_FRAMES):i].any() and voiced[i:i + 10].sum() >= _ONSET_VOICED_FRAMES
    ]


def align_starts_to_voice(segments: list[dict], onsets_ms: list[int]) -> list[dict]:
    """Dời ``start`` của mỗi câu tới đầu tiếng nói gốc gần nhất; mốc phụ đề cũ giữ ở ``sub_start``.

    Câu không có đầu tiếng nói trong tầm (nói liền mạch, có nhạc đè) giữ nguyên mốc phụ đề.
    """
    onsets = np.asarray(onsets_ms, dtype=float) / 1000.0
    aligned: list[dict] = []
    previous = -1.0
    for segment in segments:
        start = float(segment["start"])
        near = onsets[np.abs(onsets - start) <= _ONSET_MAX_SHIFT]
        near = near[(near > previous) & (near < float(segment["end"]) - 0.1)]
        previous = float(near[np.abs(near - start).argmin()]) if near.size else start
        aligned.append({**segment, "start": previous, "sub_start": start})
    return aligned
