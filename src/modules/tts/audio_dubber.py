"""Audio dubbing helpers using FFmpeg + VoiceStudio."""
from __future__ import annotations

import bisect
import json
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import wave
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional, Callable, Dict, List

import requests
import cv2
import numpy as np

from ..video_processing.ffmpeg_wrapper import ffmpeg_cmd, probe_duration
from ..transcription.srt_generator import write_srt
from .voicestudio_engine import DEFAULT_API_BASE, synthesize_speech as synthesize_voicestudio_speech
from ...utils.timeline_locator import PARTIAL_FILENAME
from ...timeline.live_edits import apply_edits, load_edits
from ...timeline.speech_bounds import align_starts_to_voice, speech_trim_ms, voice_onsets_ms

_CLUSTER_MAX_GAP_SECONDS = 0.35
_CLUSTER_MAX_DURATION_SECONDS = 14.0
_CLUSTER_MAX_CHARS = 420
_AI_CLUSTER_BATCH_SIZE = 40
_AI_CLUSTER_TIMEOUT_SECONDS = 60
_DUB_GAP_SECONDS = 0.12
_NATURAL_MIN_TEMPO = 0.88
_NATURAL_MAX_TEMPO = 1.12
_DUB_SYNC_MAX_TEMPO = 1.30  # trần tua nhanh giọng lồng, khớp SPEED_MAX_SAFE của Timeline
_MIN_NATURAL_CHARS_PER_SECOND = 7.5
_SENTENCE_END_CHARS = (".", "!", "?", "…", "。", "！", "？")
_SCENE_SAMPLE_SECONDS = 0.25
_SCENE_CHANGE_THRESHOLD = 32.0
_MAX_SCENE_EXTENSION_SECONDS = 5.0
_DUPLICATE_SEGMENT_TOLERANCE_SECONDS = 0.15


def _log(log_cb, msg: str):
    if log_cb:
        log_cb(msg)


def _format_lag(seconds: float) -> str:
    return f"{seconds / 60.0:.1f} phut" if seconds >= 60.0 else f"{seconds:.1f}s"


def summarize_dub_lag(lags: list[tuple[int, float]], threshold: float = 2.0) -> str | None:
    """One-line summary of how late the voice is versus the subtitle (None when nothing is late).

    Args:
        lags: (cluster index, seconds the voice starts after its subtitle start)
        threshold: lags up to this many seconds are not counted as late
    """
    late = [(index, lag) for index, lag in lags if lag > threshold]
    if not late:
        return None
    worst_index, worst_lag = max(late, key=lambda item: item[1])
    return (
        f"! Tong ket do tre giong: {len(late)}/{len(lags)} cum tre hon {threshold:g}s so voi phu de; "
        f"tre nhat {_format_lag(worst_lag)} o cum {worst_index}. Giong khong tu tang toc nen phan tran "
        f"cong don; chinh tren Timeline (keo clip hoac rut ngan ban dich)."
    )


def _run(cmd: list[str], log_cb=None, cwd: Path | None = None):
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1200:]
        raise RuntimeError(f"FFmpeg loi:\n{tail}")
    return proc


def _atempo_chain(speed: float) -> str:
    speed = max(0.5, min(100.0, speed))
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    while speed < 0.5:
        parts.append("atempo=0.5")
        speed /= 0.5
    parts.append(f"atempo={speed:.5f}")
    return ",".join(parts)


def _fit_segment_duration(src: Path, dst: Path, target_duration: float, log_cb=None) -> Path:
    """Fit a WAV gently; never truncate spoken content to meet a video slot."""
    if target_duration <= 0.05:
        shutil.copy2(src, dst)
        return dst

    current = max(0.01, probe_duration(src))
    required_speed = current / target_duration
    speed = max(_NATURAL_MIN_TEMPO, min(_NATURAL_MAX_TEMPO, required_speed))
    filters = []
    if abs(speed - 1.0) >= 0.04:
        filters.append(_atempo_chain(speed))
    if required_speed > _NATURAL_MAX_TEMPO:
        _log(log_cb, f"! Cum TTS can {required_speed:.2f}x de vua canh; giu tron audio va day cum sau, khong cat loi.")
    output_duration = current / speed
    if output_duration < target_duration:
        filters.extend(["apad", f"atrim=0:{target_duration:.3f}"])
    if not filters:
        shutil.copy2(src, dst)
        return dst
    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(src),
        "-filter:a", ",".join(filters),
        "-ar", "24000",
        "-ac", "1",
        str(dst),
    ]
    _run(cmd, log_cb)
    return dst


def _speech_window_filter(speech_window: tuple[float, float] | None) -> str:
    """atrim filter keeping only [start, end) seconds of the raw TTS; empty when nothing is cut."""
    if not speech_window:
        return ""
    start, end = speech_window
    return f"atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS"


def _wav_duration(path: Path) -> float:
    """Độ dài WAV đọc từ header (không bật ffprobe, nhanh hơn ~100 lần); file lạ thì hỏi ffprobe."""
    try:
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            if rate > 0 and wav.getnframes() > 0:
                return wav.getnframes() / rate
    except (OSError, EOFError, wave.Error):
        pass
    return probe_duration(path)


def _trim_wav_in_memory(src: Path, dst: Path, start: float, end: float) -> bool:
    """Cắt [start, end) giây của WAV PCM 24 kHz mono bằng Python (thay ffmpeg atrim); False nếu không hợp."""
    try:
        with wave.open(str(src), "rb") as wav:
            if wav.getnchannels() != 1 or wav.getframerate() != 24000 or wav.getcomptype() != "NONE":
                return False
            params = wav.getparams()
            first = max(0, int(round(start * 24000)))
            wav.setpos(min(first, wav.getnframes()))
            data = wav.readframes(max(0, int(round(end * 24000)) - first))
        with wave.open(str(dst), "wb") as out:
            out.setparams(params)
            out.writeframes(data)
        return True
    except (OSError, EOFError, wave.Error):
        return False


def _keep_natural_segment(src: Path, dst: Path, speech_window: tuple[float, float] | None = None, log_cb=None) -> Path:
    """Keep generated speech at its native speed; cut quiet lead-in/tail when speech_window is given."""
    trim = _speech_window_filter(speech_window)
    if not trim:
        shutil.copy2(src, dst)
        return dst
    if _trim_wav_in_memory(src, dst, *speech_window):
        return dst
    _run([ffmpeg_cmd(), "-y", "-i", str(src), "-filter:a", trim, "-ar", "24000", "-ac", "1", str(dst)], log_cb)
    return dst


def _natural_read_duration(text: str) -> float:
    """Estimate a comfortable minimum duration for Vietnamese speech."""
    characters = len("".join(text.split()))
    return max(0.45, characters / _MIN_NATURAL_CHARS_PER_SECOND)


def _scene_cut_times(video_path: Path, cache_path: Path, total: float) -> list[float] | None:
    """Một lượt ffmpeg giải mã cả video (4 khung/giây, 96x54 xám) -> các mốc chuyển cảnh, lưu cache.

    Thay cho việc mở/tua video 6 giây mỗi câu: cùng ngưỡng _SCENE_CHANGE_THRESHOLD, lưới mẫu cố định.
    """
    key = [video_path.stat().st_size, _SCENE_SAMPLE_SECONDS, _SCENE_CHANGE_THRESHOLD]
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if data.get("key") == key:
            return data["cuts"]
    except (OSError, ValueError):
        pass
    w, h = 96, 54
    if total <= 0:
        return None
    # Chia video thành nhiều đoạn ~2 phút; luồng GPU (NVDEC) và luồng CPU cùng lấy đoạn kế tiếp tới khi hết,
    # nên cả GPU lẫn mọi nhân CPU đều chạy kín. Đoạn nào GPU lỗi thì làm lại bằng CPU.
    chunk = 120.0
    parts = max(1, int(total // chunk) + 1)
    pending = list(range(parts))
    lock = threading.Lock()
    results: list[list[float] | None] = [None] * parts
    failed: list[int] = []

    def scan(k: int, gpu: bool) -> list[float] | None:
        offset = k * chunk
        try:
            proc = subprocess.Popen(
                [ffmpeg_cmd(), "-v", "error", "-nostdin", *(["-hwaccel", "cuda"] if gpu else []),
                 "-threads", "2", "-ss", f"{offset:.3f}", "-t", f"{chunk:.3f}",
                 "-i", str(video_path), "-an", "-sn",
                 "-vf", f"fps={1 / _SCENE_SAMPLE_SECONDS},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except OSError:
            return None  # khong chay duoc ffmpeg: do tung cau nhu cu
        found, previous, index = [], None, 0
        data = proc.stdout.read()
        for index in range(len(data) // (w * h)):
            frame = np.frombuffer(data, np.uint8, w * h, index * w * h).astype(np.int16)
            if previous is not None and float(np.mean(np.abs(frame - previous))) >= _SCENE_CHANGE_THRESHOLD:
                found.append(round(offset + index * _SCENE_SAMPLE_SECONDS, 3))
            previous = frame
        if proc.wait() != 0 or not data:
            return scan(k, False) if gpu else None
        return found

    def worker(gpu: bool) -> None:
        while True:
            with lock:
                if not pending:
                    return
                k = pending.pop(0)
            r = scan(k, gpu)
            results[k] = r
            if r is None:
                failed.append(k)

    gpu_workers, cpu_workers = 2, max(1, (os.cpu_count() or 4) // 2)  # đo 17/12: CPU giải mã -threads 2 nhanh gấp ~5 lần -threads 1
    with ThreadPoolExecutor(max_workers=gpu_workers + cpu_workers) as ex:
        list(ex.map(worker, [True] * gpu_workers + [False] * cpu_workers))
    if failed:
        return None
    cuts = [t for r in results for t in r]
    cache_path.write_text(json.dumps({"key": key, "cuts": cuts}), encoding="utf-8")
    return cuts


def _scene_end_from_cuts(cuts: list[float], start: float, desired_end: float, video_duration: float) -> float:
    """Như _scene_safe_end nhưng tra danh sách mốc chuyển cảnh đã tính sẵn."""
    limit = min(desired_end, video_duration)
    i = bisect.bisect_right(cuts, start)
    if i < len(cuts) and cuts[i] < limit:
        return max(start + 0.1, cuts[i] - _DUB_GAP_SECONDS)
    return limit


def _scene_safe_end(video_path: Path, start: float, desired_end: float, video_duration: float,
                    cuts: list[float] | None = None) -> float:
    """Find the next visual cut, so speech never extends into another scene."""
    if cuts is not None:
        return _scene_end_from_cuts(cuts, start, desired_end, video_duration)
    cap = cv2.VideoCapture(str(video_path))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0, start) * 1000)
        ok, first = cap.read()
        if not ok:
            return min(desired_end, video_duration)
        previous = cv2.resize(cv2.cvtColor(first, cv2.COLOR_BGR2GRAY), (96, 54))
        timestamp = start + _SCENE_SAMPLE_SECONDS
        limit = min(desired_end, video_duration)
        while timestamp < limit:
            cap.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ok, frame = cap.read()
            if not ok:
                break
            current = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (96, 54))
            difference = float(np.mean(cv2.absdiff(previous, current)))
            if difference >= _SCENE_CHANGE_THRESHOLD:
                return max(start + 0.1, timestamp - _DUB_GAP_SECONDS)
            previous = current
            timestamp += _SCENE_SAMPLE_SECONDS
        return limit
    finally:
        cap.release()


def _scene_speech_slot(text: str, start: float, original_end: float, raw_duration: float, scene_end: float) -> tuple[float, float]:
    """Allocate a natural speech slot entirely inside the confirmed visual scene."""
    hard_stop = max(0.1, scene_end - start)
    subtitle_window = max(0.1, original_end - start)
    natural_duration = max(_natural_read_duration(text), raw_duration / _NATURAL_MAX_TEMPO)
    return min(hard_stop, max(subtitle_window, natural_duration)), hard_stop


def _group_dub_segments(segments: list[dict]) -> list[dict]:
    """Combine adjacent subtitle fragments into natural TTS phrases without crossing sentence endings."""
    clusters: list[dict] = []
    for segment in segments:
        text = " ".join((segment.get("text") or "").split())
        if not text:
            continue
        start = float(segment.get("start", 0.0) or 0.0)
        end = max(start + 0.1, float(segment.get("end", 0.0) or 0.0))
        current = clusters[-1] if clusters else None
        prev_ended_sentence = bool(current and current["text"].rstrip().endswith(_SENTENCE_END_CHARS))
        gap = (start - current["end"]) if current else 0.0
        can_join = current and (
            not (prev_ended_sentence and gap >= 0.18)
            and gap <= _CLUSTER_MAX_GAP_SECONDS
            and end - current["start"] <= _CLUSTER_MAX_DURATION_SECONDS
            and len(current["text"]) + len(text) + 1 <= _CLUSTER_MAX_CHARS
        )
        if can_join:
            current["end"] = end
            current["text"] = f"{current['text']} {text}"
        else:
            clusters.append({"start": start, "end": end, "text": text})
    return clusters


def _segments_as_clusters(segments: list[dict]) -> list[dict]:
    """One TTS cluster per subtitle line, so reviewed sentences are never joined."""
    clusters: list[dict] = []
    for segment in segments:
        text = " ".join((segment.get("text") or "").split())
        if not text:
            continue
        start = float(segment.get("start", 0.0) or 0.0)
        end = max(start + 0.1, float(segment.get("end", 0.0) or 0.0))
        clusters.append({"start": start, "end": end, "text": text})
    return clusters


def _remove_overlapping_duplicate_segments(segments: list[dict]) -> list[dict]:
    """Remove duplicated Whisper windows, never intentional repeats in later scenes."""
    unique: list[dict] = []
    for segment in segments:
        text = " ".join((segment.get("text") or "").lower().split())
        start = float(segment.get("start", 0.0) or 0.0)
        end = float(segment.get("end", start) or start)
        previous = unique[-1] if unique else None
        if previous:
            previous_text = " ".join((previous.get("text") or "").lower().split())
            previous_end = float(previous.get("end", 0.0) or 0.0)
            if text and text == previous_text and start <= previous_end + _DUPLICATE_SEGMENT_TOLERANCE_SECONDS:
                continue
        unique.append(segment)
    return unique


def _ai_cluster_settings() -> tuple[str, str, str] | None:
    """Read the optional process-only AI translation credentials."""
    if os.getenv("AI_TRANSLATION_ENABLED", "true").lower() in ("0", "false", "no"):
        return None
    base_url = os.getenv("AI_TRANSLATION_BASE_URL", "").strip().rstrip("/")
    api_key = os.getenv("AI_TRANSLATION_API_KEY", "").strip()
    model = os.getenv("AI_TRANSLATION_MODEL", "").strip()
    return (base_url, api_key, model) if all((base_url, api_key, model)) else None


def _validated_breaks(content: str, count: int) -> list[int]:
    """Validate AI output as end indexes, keeping subtitle ordering immutable."""
    data = json.loads(content)
    breaks = data["break_after"] if isinstance(data, dict) else data
    if not isinstance(breaks, list) or not all(isinstance(index, int) for index in breaks):
        raise ValueError("AI grouping response is not an index list")
    if (
        not breaks
        or breaks[-1] != count - 1
        or any(index < 0 or index >= count for index in breaks)
        or any(left >= right for left, right in zip(breaks, breaks[1:]))
    ):
        raise ValueError("AI grouping response has invalid indexes")
    return breaks


def _group_dub_segments_with_ai(segments: list[dict], log_cb=None) -> list[dict]:
    """Use AI to select natural sentence boundaries; retain exact subtitle text/timing."""
    settings = _ai_cluster_settings()
    if not settings:
        return _group_dub_segments(segments)

    base_url, api_key, model = settings

    def group_batch(batch: list[dict]) -> list[dict]:
        clusters: list[dict] = []
        rows = "\n".join(f"{index}: {segment.get('text', '').strip()}" for index, segment in enumerate(batch))
        try:
            response = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Group consecutive Vietnamese subtitle lines into natural spoken units for video dubbing. "
                                "Only join fragments that belong to the same incomplete sentence or continuous breath. "
                                "Always break after a complete sentence (. ! ? …), speaker turn, or clear pause so voice stays synced to video. "
                                "Return JSON only: {\"break_after\":[...]} where each number is a zero-based "
                                "line index ending a speech group. Include the final index. Do not alter, omit, or reorder text."
                            ),
                        },
                        {"role": "user", "content": rows},
                    ],
                },
                timeout=_AI_CLUSTER_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            breaks = _validated_breaks(content, len(batch))
            group_start = 0
            for end_index in breaks:
                clusters.extend(_group_dub_segments(batch[group_start:end_index + 1]))
                group_start = end_index + 1
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            _log(log_cb, f"! AI khong gom duoc cum thoai ({exc}); dung timing mac dinh cho nhom nay.")
            clusters.extend(_group_dub_segments(batch))
        return clusters

    batches = [segments[i:i + _AI_CLUSTER_BATCH_SIZE] for i in range(0, len(segments), _AI_CLUSTER_BATCH_SIZE)]
    # mỗi nhóm hỏi AI độc lập (không cần ngữ cảnh nhóm trước): 4 request song song, map giữ thứ tự
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [cluster for clusters in pool.map(group_batch, batches) for cluster in clusters]


_MAX_MIX_INPUTS = 400  # mỗi lệnh ffmpeg trộn tối đa ngần này đầu vào (Windows giới hạn ~32.7K ký tự/dòng lệnh)


def _build_dub_track(segment_files: list[tuple[Path, float]], total_duration: float, out_path: Path, log_cb=None) -> Path:
    """Trộn các đoạn thoại vào một track; nhiều đoạn thì trộn theo đợt rồi trộn các đợt lại."""
    if _mix_in_memory(segment_files, total_duration, out_path):
        return out_path
    if len(segment_files) <= _MAX_MIX_INPUTS:
        return _mix_dub_segments(segment_files, total_duration, out_path, log_cb)

    ordered = sorted(segment_files, key=lambda item: item[1])
    batches = [ordered[i:i + _MAX_MIX_INPUTS] for i in range(0, len(ordered), _MAX_MIX_INPUTS)]
    _log(log_cb, f"->  Nhieu doan ({len(ordered)}): tron theo {len(batches)} dot de khong vuot gioi han dong lenh...")
    with tempfile.TemporaryDirectory(prefix="dub_mix_", dir=ordered[0][0].parent) as tmp:
        def mix_part(number: int, batch: list[tuple[Path, float]]) -> tuple[Path, float]:
            origin_ms = max(0, int(round(batch[0][1] * 1000)))
            origin = origin_ms / 1000.0
            end = max(start + _wav_duration(path) for path, start in batch)
            part = Path(tmp) / f"part_{number:03d}.wav"
            relative = [(path, max(0.0, start - origin)) for path, start in batch]
            _mix_dub_segments(relative, max(end - origin, 0.1), part, log_cb)
            return part, origin

        # các đợt độc lập, mỗi đợt ghi part riêng: trộn song song, map giữ đúng thứ tự
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
            parts = list(pool.map(mix_part, range(1, len(batches) + 1), batches))
        return _build_dub_track(parts, total_duration, out_path, log_cb)


def _mix_in_memory(segment_files: list[tuple[Path, float]], total_duration: float, out_path: Path) -> bool:
    """Cộng thẳng các WAV 24 kHz mono 16-bit vào một mảng, giống amix normalize=0 + adelay (ms) + atrim.

    amix của ffmpeg chạy 1 luồng: phim 10 giờ 13k câu mất ~8 phút, cộng mảng chỉ vài chục giây.
    Trả False (để quay về ffmpeg) khi có file khác định dạng hoặc đọc lỗi.
    """
    rate = 24000
    total = max(1, int(round(max(total_duration, 0.1) * rate)))
    # shortcut: giữ cả track trong RAM (4 byte/mẫu, ~3,4 GB cho 10 giờ); phim dài hơn ~40 giờ thì phải cộng theo khúc
    acc = np.zeros(total, dtype=np.int32)
    try:
        for path, start in segment_files:
            with wave.open(str(path), "rb") as wav:
                if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getcomptype()) != (rate, 1, 2, "NONE"):
                    return False
                data = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            offset = max(0, int(round(start * 1000))) * rate // 1000  # adelay tính theo ms như ffmpeg
            end = min(total, offset + len(data))
            if end > offset:
                acc[offset:end] += data[:end - offset]
    except (wave.Error, EOFError, OSError):
        return False
    with wave.open(str(out_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        step = rate * 600  # ghi từng 10 phút để khỏi nhân đôi RAM khi đổi kiểu
        for i in range(0, total, step):
            wav.writeframes(np.clip(acc[i:i + step], -32768, 32767).astype("<i2").tobytes())
    return True


def _mix_dub_segments(segment_files: list[tuple[Path, float]], total_duration: float, out_path: Path, log_cb=None) -> Path:
    ff = ffmpeg_cmd()
    work_dir = segment_files[0][0].parent
    cmd = [
        ff,
        "-y",
        "-f", "lavfi",
        "-i", "anullsrc=r=24000:cl=mono",
    ]
    for path, _start in segment_files:
        # Run inside dub_segments so hundreds of inputs do not exceed Windows' command limit.
        cmd.extend(["-i", os.path.relpath(path, work_dir)])

    mix_inputs = ["[0:a]"]
    filters = []
    for idx, (_path, start_sec) in enumerate(segment_files, start=1):
        delay_ms = max(0, int(round(start_sec * 1000)))
        filters.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms}[seg{idx}]")
        mix_inputs.append(f"[seg{idx}]")
    filters.append(
        "".join(mix_inputs) +
        f"amix=inputs={len(mix_inputs)}:duration=longest:dropout_transition=0:normalize=0,"
        f"atrim=0:{max(total_duration, 0.1):.3f}[aout]"
    )
    filter_script = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", prefix="dub_filter_", dir=work_dir,
            delete=False, encoding="utf-8",
        ) as script:
            script.write(";".join(filters))
            filter_script = Path(script.name)
        cmd.extend([
            "-/filter_complex", filter_script.name,
            "-map", "[aout]",
            "-ar", "24000",
            "-ac", "1",
            str(out_path.resolve()),
        ])
        _run(cmd, log_cb, cwd=work_dir)
    finally:
        if filter_script:
            filter_script.unlink(missing_ok=True)
    return out_path


def _volume_filter(volume: float) -> str:
    volume = max(0.0, float(volume))
    if abs(volume - 1.0) < 0.001:
        return "anull"
    return f"volume={volume:.3f}"


def _mux_dubbed_video(
    video_path: Path,
    dub_track: Path,
    out_path: Path,
    source_volume: float,
    dub_volume: float,
    log_cb=None,
) -> Path:
    ff = ffmpeg_cmd()
    source_volume = max(0.0, min(1.0, float(source_volume)))
    source_filter = _volume_filter(source_volume)
    dub_filter = _volume_filter(dub_volume)
    cmd = [
        ff,
        "-y",
        "-i", str(video_path),
        "-i", str(dub_track),
        "-filter_complex",
        (
            f"[0:a]{source_filter}[orig];"
            f"[1:a]{dub_filter}[dub];"
            f"[orig][dub]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
        ),
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    _run(cmd, log_cb)
    return out_path


def render_timeline_outputs(
    video_path: Path,
    out_dir: Path,
    timeline: dict,
    source_volume: float = 0.0,
    dub_volume: float = 1.35,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Path]:
    """Rebuild dubbed media from hand-edited timeline entries (v1 or v2) without re-running TTS."""
    if int(timeline.get("version", 1)) >= 2 or "tracks" in timeline:
        from ...timeline.export import export_timeline_project
        from ...timeline.model import Project

        project = Project.from_dict(timeline)
        if "source_volume" not in timeline:
            project.source_volume = source_volume
        if "dub_volume" not in timeline:
            project.dub_volume = dub_volume
        return export_timeline_project(video_path, out_dir, project, log_cb=log_cb)

    entries = timeline.get("entries", [])
    dub_dir = out_dir / "dub_segments"
    placements: list[tuple[Path, float]] = []
    for entry in entries:
        raw_audio = dub_dir / entry["raw_audio"]
        if not raw_audio.exists():
            raise FileNotFoundError(f"Khong tim thay audio goc cua cum {entry.get('id')}: {raw_audio.name}")
        start = max(0.0, float(entry["start"]))
        end = max(start + 0.1, float(entry["end"]))
        fitted = dub_dir / f"seg_{int(entry['id']):04d}_edit.wav"
        _fit_segment_duration(raw_audio, fitted, end - start, log_cb)
        placements.append((fitted, start))
    if not placements:
        raise ValueError("Timeline long tieng khong co cum nao.")
    total_duration = probe_duration(video_path)
    dub_track = out_dir / "audio_long_tieng_chinh_sua.wav"
    dub_video = out_dir / "video_long_tieng_chinh_sua.mp4"
    _build_dub_track(placements, total_duration, dub_track, log_cb)
    _mux_dubbed_video(video_path, dub_track, dub_video, source_volume, dub_volume, log_cb)
    return {"dub_track": dub_track, "dub_video": dub_video}


def _fit_dub_segment_sync(
    src: Path,
    dst: Path,
    raw_duration: float,
    target_slot: float,
    max_speed: float = _DUB_SYNC_MAX_TEMPO,
    log_cb=None,
    allow_speedup: bool = False,
    speech_window: tuple[float, float] | None = None,
) -> tuple[Path, float]:
    """Keep native speed; with allow_speedup, speed up mildly (up to max_speed). Never trims speech.

    raw_duration is the length that will be spoken: when speech_window (start, end seconds in src)
    cuts quiet lead-in/tail, pass end - start.
    """
    if not allow_speedup or raw_duration <= target_slot + 0.03:
        _keep_natural_segment(src, dst, speech_window, log_cb)
        return dst, 1.0

    # Slot <= 0.1s nghĩa là câu đã bị đẩy trễ quá cửa sổ của nó: tua nhanh tối đa để đuổi kịp
    # (trước đây trả về 1.0x khiến độ trễ cộng dồn qua cả đoạn thoại dày).
    required = raw_duration / max(0.1, target_slot)
    speed = round(min(max_speed, max(1.0, required)), 4)
    if speed < 1.02:
        _keep_natural_segment(src, dst, speech_window, log_cb)
        return dst, 1.0

    trim = _speech_window_filter(speech_window)
    cmd = [
        ffmpeg_cmd(), "-y",
        "-i", str(src),
        "-filter:a", f"{trim},{_atempo_chain(speed)}" if trim else _atempo_chain(speed),
        "-ar", "24000",
        "-ac", "1",
        str(dst),
    ]
    _run(cmd, log_cb)
    return dst, speed


_MIN_WAV_BYTES = 44  # nhỏ hơn phần đầu file WAV thì chắc chắn hỏng


def normalize_voicestudio_api_base(remote_api_base: str) -> str:
    return remote_api_base if (remote_api_base and "3900" in remote_api_base) else DEFAULT_API_BASE


def _tts_key(text: str, mode: str, voice: str, api_base: str) -> str:
    raw = "\n".join([text, mode, voice, normalize_voicestudio_api_base(api_base)])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _tts_key_path(raw_wav: Path) -> Path:
    return raw_wav.with_suffix(".key")


def _write_tts_key(raw_wav: Path, key: str) -> None:
    try:
        _tts_key_path(raw_wav).write_text(key, encoding="utf-8")
    except OSError:
        pass  # mất dấu chỉ làm lần sau đọc lại cụm này


tts_cache_key = _tts_key
tts_key_path = _tts_key_path
write_tts_key = _write_tts_key


def _tts_reusable(raw_wav: Path, key: str) -> bool:
    """File TTS dùng lại được khi có dấu .key khớp (văn bản + giọng) và file không rỗng/hỏng.

    Dấu .key bị xoá TRƯỚC khi đọc và chỉ ghi SAU khi đọc xong, nên file dở của lần chạy
    bị ngắt (tắt máy, bấm dừng) không bao giờ có dấu khớp.
    """
    try:
        return (
            raw_wav.stat().st_size > _MIN_WAV_BYTES
            and _tts_key_path(raw_wav).read_text(encoding="utf-8").strip() == key
        )
    except OSError:
        return False


def _tts_raw_path(dub_dir: Path, key: str) -> Path:
    """Tên file giọng theo nội dung: chèn/xoá dòng không làm lệch file của các câu khác."""
    return dub_dir / f"tts_{key[:20]}_raw.wav"


tts_raw_path = _tts_raw_path


_TTS_PARALLEL = max(1, int(os.getenv("VOICESTUDIO_PARALLEL", "3")))
_TTS_BUSY_RETRIES = 400  # ~10 phút nếu server chỉ có 1 worker và luôn bận


def _synthesize_missing_first(
    clusters: list[dict],
    dub_dir: Path,
    preset_voice: str,
    remote_api_base: str,
    legacy_files: dict[str, Path],
    log_cb: Optional[Callable[[str], None]],
) -> None:
    """Tạo trước mọi câu chưa có giọng, gọn trong MỘT lượt khóa GPU; căn thời lượng (CPU) làm sau.

    Luật dùng GPU chung (9/12/2026): chỉ giữ khóa lúc GPU chạy thật, xong nhả ngay cho phiên khác.
    """
    from ...utils.gpu_lock import gpu_turn

    api_base = normalize_voicestudio_api_base(remote_api_base)
    missing: list[tuple[str, str, Path]] = []
    seen: set[str] = set()
    for seg in clusters:
        text = seg["text"]
        key = _tts_key(text, "preset", preset_voice, api_base)
        raw_wav = _tts_raw_path(dub_dir, key)
        if key in seen:
            continue
        seen.add(key)
        if not _tts_reusable(raw_wav, key) and key in legacy_files:
            _tts_key_path(raw_wav).unlink(missing_ok=True)
            shutil.copy2(legacy_files[key], raw_wav)
            _write_tts_key(raw_wav, key)
        if not _tts_reusable(raw_wav, key):
            missing.append((text, key, raw_wav))
    if not missing:
        return
    minutes = max(1, round(len(missing) * 1.2 / 60))  # ~1,2 s/câu trên RTX 5060
    try:
        with gpu_turn(f"tạo giọng {len(missing)} câu", log=lambda m: _log(log_cb, m), minutes=minutes):
            def synth(item: tuple[int, tuple[str, str, Path]]) -> None:
                n, (text, key, raw_wav) = item
                _log(log_cb, f"->  TTS truoc {n}/{len(missing)}")
                _tts_key_path(raw_wav).unlink(missing_ok=True)
                for attempt in range(_TTS_BUSY_RETRIES):
                    try:
                        synthesize_voicestudio_speech(
                            text=text, out_path=raw_wav, mode="preset", remote_api_base=api_base,
                            preset_voice=preset_voice, log_cb=log_cb,
                        )
                        break
                    except RuntimeError as exc:
                        # 429 = mọi worker GPU của VoiceStudio đang bận: chưa chạy gì, gửi lại an toàn.
                        if "429" not in str(exc) or attempt == _TTS_BUSY_RETRIES - 1:
                            raise
                        time.sleep(1.5)
                _write_tts_key(raw_wav, key)

            # Đo 17/12 (VoiceStudio OMNIVOICE_GPU_WORKERS=4): 1 câu/lần 1,77 s/câu, 3 câu cùng lúc 1,12 s/câu.
            with ThreadPoolExecutor(max_workers=_TTS_PARALLEL) as pool:
                list(pool.map(synth, enumerate(missing, start=1)))
    except Exception as exc:  # vòng chính tạo lại câu còn thiếu và báo lỗi đúng chỗ, giữ bản dở để mở xem
        _log(log_cb, f"->  Tạo giọng trước dừng giữa chừng: {exc}")


def _legacy_tts_files(dub_dir: Path) -> dict[str, Path]:
    """Giọng đã tạo theo tên seg_*_raw*.wav (bản cũ hoặc 'Tạo lại giọng'), tra theo dấu .key mới nhất."""
    found: dict[str, Path] = {}
    for key_file in sorted(dub_dir.glob("seg_*_raw*.key"), key=lambda p: p.stat().st_mtime):
        wav = key_file.with_suffix(".wav")
        try:
            key = key_file.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if _tts_reusable(wav, key):
            found[key] = wav
    return found


PARTIAL_TIMELINE_NAME = PARTIAL_FILENAME  # tab Biên tập đọc đúng tên này (utils/timeline_locator.py)
DEFAULT_PARTIAL_EVERY = 50


def _subtitle_entry(index: int, seg: dict, clip_id: Optional[int]) -> dict:
    """Một phụ đề S1 của timeline; cửa sổ thời gian lấy từ câu gốc, không phụ thuộc vị trí clip giọng."""
    target_start = float(seg.get("sub_start", seg["start"]))
    target_end = max(target_start + 0.1, float(seg["end"]))
    t_start_ms = max(0, int(round(target_start * 1000)))
    t_end_ms = max(t_start_ms + 40, int(round(target_end * 1000)))
    entry = {
        "id": index,
        "start_ms": t_start_ms,
        "end_ms": max(t_start_ms + 100, t_end_ms),
        "text": seg["text"],
    }
    if clip_id is not None:
        entry["clip_id"] = clip_id
    return entry


def _timeline_payload(
    video_name: str, dub_track_name: str, source_volume: float, dub_volume: float,
    clips: list[dict], subtitles: list[dict], scene_cuts: list[int], has_music_stem: bool,
) -> dict:
    """Nội dung ``dub_timeline.json`` (v2); dùng chung cho bản thật và bản dở để hai bản không lệch nhau."""
    return {
        "version": 2,
        "video": video_name,
        "fps": 30.0,
        "audio_track": dub_track_name,
        "source_volume": source_volume,
        "music_volume": 0.5 if has_music_stem else 0.0,
        "dub_volume": dub_volume,
        "ducking": False,
        "tracks": [{"id": "A2", "type": "dub", "mute": False, "solo": False, "clips": clips}],
        "subtitles": subtitles,
        "markers": [],
        "scene_cuts": sorted(set(scene_cuts)),
    }


def _write_partial_timeline(out_dir: Path, payload: dict, done: int, total: int) -> Path:
    """Ghi bản dở qua file tạm rồi đổi tên: người đọc (tab Biên tập) không bao giờ thấy file ghi nửa chừng.

    Luôn là file riêng, KHÔNG đụng ``dub_timeline.json`` (có thể người dùng đã chỉnh tay).
    """
    target = out_dir / PARTIAL_TIMELINE_NAME
    temp = target.with_suffix(".json.part")
    temp.write_text(json.dumps({**payload, "partial": {"done": done, "total": total}}, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, target)
    return target


def render_dubbed_outputs(
    video_path: Path,
    segments: list[dict],
    out_dir: Path,
    mode: str,
    engine_mode: str,
    remote_api_base: str,
    preset_voice: str,
    ref_audio: str,
    ref_text: str,
    dub_volume: float = 1.35,
    source_volume: float = 0.18,
    mix_mode: str = "nen_nho",
    output_video_name: str = "video_long_tieng.mp4",
    log_cb: Optional[Callable[[str], None]] = None,
    allow_speedup: bool = True,
    merge_clusters: bool = False,
    render_video: bool = True,
    partial_every: int = DEFAULT_PARTIAL_EVERY,
    partial_cb: Optional[Callable[[Path, int, int], None]] = None,
) -> Dict[str, Path]:
    """Render dubbed video with Vietnamese TTS audio mixed with original.

    Synthesizes speech for each subtitle segment, places it on the timeline, builds a complete dubbed audio track, and mixes it with the original
    video audio at specified volume levels.

    Args:
        video_path: Path to source video file
        segments: List of subtitle segments with text and timing
        out_dir: Output directory for dubbed files
        mode: Voice mode (preset or clone)
        engine_mode: TTS backend mode (v3turbo, turbo, turbo_gpu, fast, remote)
        remote_api_base: API base URL for remote mode
        preset_voice: Name of preset voice
        ref_audio: Path to reference audio for voice cloning
        ref_text: Reference text for voice cloning
        dub_volume: Dubbed voice volume multiplier
        source_volume: Original audio volume multiplier
        mix_mode: Mixing mode (nen_nho keeps original, tat_goc mutes it)
        output_video_name: Output video filename
        log_cb: Optional callback function for logging progress
        allow_speedup: Speed up TTS that overflows its slot, 1.0-1.30x per clip (False: keep native speed
            and push later clips back)
        merge_clusters: Join adjacent subtitle lines into longer spoken phrases
            (AI or timing based). Default keeps one clip per line.
        render_video: Mux the dubbed MP4. False builds only voices, dub track, SRT
            and timeline (the video is made later by the timeline export).
        partial_every: Cứ mỗi N câu (và câu đầu tiên) ghi ``dub_timeline.partial.json`` để tab
            Biên tập mở sớm chỉ-đọc; 0 = tắt. Không bao giờ ghi vào ``dub_timeline.json``.
        partial_cb: ``(đường dẫn, số câu đã xong, tổng số câu)`` gọi sau mỗi lần ghi bản dở;
            lỗi trong callback chỉ được log, không làm hỏng việc lồng tiếng.

    Returns:
        Dictionary containing:
            - dub_track: Path to dubbed audio track (WAV)
            - dub_video: Path to final dubbed video (MP4)

    Raises:
        ValueError: If no segments provided
        RuntimeError: If TTS synthesis or FFmpeg mixing fails
    """
    if not segments:
        raise ValueError("Khong co cau dich de long tieng.")

    ff = ffmpeg_cmd()
    if not ff:
        raise RuntimeError("Khong tim thay ffmpeg de long tieng.")

    dub_dir = out_dir / "dub_segments"
    dub_dir.mkdir(parents=True, exist_ok=True)
    deduplicated = _remove_overlapping_duplicate_segments(segments)
    if len(deduplicated) != len(segments):
        _log(log_cb, f"! Bo {len(segments) - len(deduplicated)} subtitle trung lap chong thoi gian truoc khi TTS.")
    if merge_clusters:
        clusters = _group_dub_segments_with_ai(deduplicated, log_cb)
        grouping_engine = "AI" if _ai_cluster_settings() else "timing"
        _log(log_cb, f"->  Gom {len(deduplicated)} phu de thanh {len(clusters)} cum thoai ({grouping_engine})...")
    else:
        clusters = _segments_as_clusters(deduplicated)
        _log(log_cb, f"->  Giu nguyen {len(clusters)} cau, khong gop khi long tieng...")
    onsets = voice_onsets_ms(out_dir / "audio_giong_noi.wav")
    clusters = align_starts_to_voice(clusters, onsets)
    moved = sum(c["start"] != c["sub_start"] for c in clusters)
    _log(log_cb, f"->  Khop dau cau theo giong goc: {moved}/{len(clusters)} cau")
    video_duration = probe_duration(video_path)
    placements: list[tuple[Path, float]] = []
    timeline_clips: list[dict] = []
    timeline_subtitles: list[dict] = []
    srt_entries: list[dict] = []
    scene_cuts: list[int] = []
    reused = 0
    legacy_files = _legacy_tts_files(dub_dir)
    cursor = 0.0
    lags: list[tuple[int, float]] = []
    source_volume_used = 0.0 if mix_mode == "tat_goc" else source_volume
    has_music_stem = (out_dir / "audio_nhac_nen.wav").exists()
    total_clusters = len(clusters)
    _synthesize_missing_first(clusters, dub_dir, preset_voice, remote_api_base, legacy_files, log_cb)

    _log(log_cb, "->  Do moc chuyen canh ca video (1 luot ffmpeg)...")
    scene_cuts_all = _scene_cut_times(video_path, dub_dir / "scene_cuts.json", video_duration)
    _log(log_cb, f"->  {len(scene_cuts_all) if scene_cuts_all is not None else 'khong'} moc chuyen canh")

    def plan_clip(index: int, start: float, raw_wav: Path, fit_wav: Path) -> dict:
        """Đo + căn một câu khi biết thời điểm bắt đầu (ffprobe/ffmpeg/OpenCV, chạy được song song)."""
        seg = clusters[index - 1]
        text = seg["text"]
        target_start = float(seg["start"])
        target_end = max(target_start + 0.1, float(seg["end"]))
        full_duration = max(0.05, _wav_duration(raw_wav))
        # Cắt tiếng thở/ồn nhỏ ở hai đầu (không sửa file gốc): clip ngắn lại nên đỡ phải tua nhanh.
        trim_in_ms, trim_out_ms = speech_trim_ms(raw_wav)
        raw_duration = max(0.05, full_duration - (trim_in_ms + trim_out_ms) / 1000.0)
        speech_window = (trim_in_ms / 1000.0, trim_in_ms / 1000.0 + raw_duration) if (trim_in_ms or trim_out_ms) else None
        next_start = float(clusters[index]["start"]) if index < len(clusters) else video_duration
        desired_end = min(video_duration, start + max(_MAX_SCENE_EXTENSION_SECONDS, raw_duration, target_end - start))
        scene_end = _scene_safe_end(video_path, start, desired_end, video_duration, cuts=scene_cuts_all)
        hard_end = min(scene_end, max(target_end, next_start - _DUB_GAP_SECONDS))
        sync_slot = max(target_end - start, hard_end - start)
        _, hard_stop = _scene_speech_slot(text, start, target_end, raw_duration, scene_end)
        _, applied_speed = _fit_dub_segment_sync(
            raw_wav, fit_wav, raw_duration, sync_slot, log_cb=log_cb, allow_speedup=allow_speedup,
            speech_window=speech_window,
        )
        return {
            "start": start, "full_duration": full_duration, "trim_in_ms": trim_in_ms, "trim_out_ms": trim_out_ms,
            "raw_duration": raw_duration, "scene_end": scene_end, "desired_end": desired_end,
            "sync_slot": sync_slot, "hard_stop": hard_stop, "applied_speed": applied_speed,
            "rendered_duration": max(0.05, _wav_duration(fit_wav)),
        }

    # Tính trước song song với giả định câu vào đúng giờ phụ đề (đa số câu); câu bị đẩy trễ thì tính lại tuần tự.
    api_base_all = normalize_voicestudio_api_base(remote_api_base)
    # shortcut: lỗi giữa vòng thì luồng nền vẫn chạy nốt việc tính trước rồi mới thoát; cần dừng gấp thì bọc try/finally.
    pool = ThreadPoolExecutor(max_workers=os.cpu_count() or 4)  # dùng hết luồng CPU (luật người dùng 17/12)

    def speculative(index: int, seg: dict):
        raw = _tts_raw_path(dub_dir, _tts_key(seg["text"], "preset", preset_voice, api_base_all))
        return pool.submit(plan_clip, index, float(seg["start"]), raw, dub_dir / f"seg_{index:04d}.wav")

    futures = {i: speculative(i, s) for i, s in enumerate(clusters, start=1)}
    for index, seg in enumerate(clusters, start=1):
        text = seg["text"]
        target_start = float(seg["start"])
        target_end = max(target_start + 0.1, float(seg["end"]))
        start = max(target_start, cursor)
        lags.append((index, start - target_start))
        fit_wav = dub_dir / f"seg_{index:04d}.wav"
        api_base = normalize_voicestudio_api_base(remote_api_base)
        tts_key = _tts_key(text, "preset", preset_voice, api_base)
        raw_wav = _tts_raw_path(dub_dir, tts_key)
        if not _tts_reusable(raw_wav, tts_key) and tts_key in legacy_files:
            _tts_key_path(raw_wav).unlink(missing_ok=True)
            shutil.copy2(legacy_files[tts_key], raw_wav)  # giữ file cũ cho timeline cũ
            _write_tts_key(raw_wav, tts_key)
        if _tts_reusable(raw_wav, tts_key):
            reused += 1
            if reused == 1 or reused % 500 == 0:
                _log(log_cb, f"->  TTS cum {index}/{len(clusters)}: dung lai ban da tao ({reused} cum da dung lai)")
        else:
            _log(log_cb, f"->  TTS cum {index}/{len(clusters)}")
            _tts_key_path(raw_wav).unlink(missing_ok=True)  # xoá dấu TRƯỚC khi đọc
            synthesize_voicestudio_speech(
                text=text,
                out_path=raw_wav,
                mode="preset",
                remote_api_base=api_base,
                preset_voice=preset_voice,
                log_cb=log_cb,
            )
            _write_tts_key(raw_wav, tts_key)  # chỉ ghi dấu SAU khi đọc xong
        try:
            plan = futures.pop(index).result()
        except Exception:  # file giọng chưa sẵn lúc tính trước (vừa đọc/chép): tính lại bên dưới
            plan = None
        if plan is None or abs(plan["start"] - start) > 1e-6:
            plan = plan_clip(index, start, raw_wav, fit_wav)
        full_duration, raw_duration = plan["full_duration"], plan["raw_duration"]
        trim_in_ms, trim_out_ms = plan["trim_in_ms"], plan["trim_out_ms"]
        scene_end, sync_slot, hard_stop = plan["scene_end"], plan["sync_slot"], plan["hard_stop"]
        applied_speed, rendered_duration = plan["applied_speed"], plan["rendered_duration"]
        if scene_end < plan["desired_end"] - 0.05:
            scene_cuts.append(int(round(scene_end * 1000)))
        placements.append((fit_wav, start))
        _log(log_cb, f"->  Cum {index}: WAV {raw_duration:.2f}s | {applied_speed:.2f}x -> {rendered_duration:.2f}s | slot {sync_slot:.2f}s")
        if rendered_duration > hard_stop:
            _log(log_cb, f"! Cum {index} vuot canh {rendered_duration - hard_stop:.2f}s; giu tron loi de chinh them tren Timeline.")
        cursor = start + rendered_duration + _DUB_GAP_SECONDS

        start_ms = max(0, int(round(start * 1000)))
        raw_ms = max(40, int(round(full_duration * 1000)))
        t_start_ms = max(0, int(round(target_start * 1000)))
        t_end_ms = max(t_start_ms + 40, int(round(target_end * 1000)))
        clip_entry = {
            "id": index,
            "raw_audio": raw_wav.name,
            "start_ms": start_ms,
            "raw_duration_ms": raw_ms,
            "speed": applied_speed,
            "volume": 1.0,
            "mute": False,
            "target": {"start_ms": t_start_ms, "end_ms": t_end_ms},
            "text": text,
            "voice_text": text,
        }
        if trim_in_ms:
            clip_entry["trim_in_ms"] = trim_in_ms
        if trim_out_ms:
            clip_entry["trim_out_ms"] = trim_out_ms
        timeline_clips.append(clip_entry)
        subtitle = _subtitle_entry(index, seg, index)
        timeline_subtitles.append(subtitle)
        srt_entries.append({
            "start": round(subtitle["start_ms"] / 1000.0, 3),
            "end": round(subtitle["end_ms"] / 1000.0, 3),
            "text": text,
        })

        # Bản dở: đủ phụ đề cả video, nhưng chỉ có clip cho các câu đã đọc xong. Câu cuối thì bỏ qua:
        # bản thật sắp được ghi ngay sau đó.
        if partial_every > 0 and index < total_clusters and (index == 1 or index % partial_every == 0):
            try:
                snapshot = _timeline_payload(
                    video_path.name, "audio_long_tieng.wav", source_volume_used, dub_volume, timeline_clips,
                    [_subtitle_entry(i, c, i if i <= index else None) for i, c in enumerate(clusters, start=1)],
                    scene_cuts, has_music_stem,
                )
                partial_path = _write_partial_timeline(out_dir, snapshot, index, total_clusters)
                if partial_cb is not None:
                    partial_cb(partial_path, index, total_clusters)
            except Exception as exc:  # bản dở chỉ để xem trước: không được làm hỏng lượt lồng tiếng
                _log(log_cb, f"! Khong ghi/bao duoc ban timeline do (bo qua): {exc}")

    pool.shutdown(wait=True, cancel_futures=True)
    if not placements:
        raise RuntimeError("TTS backend khong tao duoc doan audio nao.")

    lag_summary = summarize_dub_lag(lags)
    if lag_summary:
        _log(log_cb, lag_summary)

    total_duration = max(video_duration, max(start + _wav_duration(path) for path, start in placements))
    dub_track = out_dir / "audio_long_tieng.wav"
    dubbed_video = out_dir / output_video_name
    _log(log_cb, "->  Dang ghep track long tieng...")
    _build_dub_track(placements, total_duration, dub_track, log_cb)
    final_source_volume = 0.0 if mix_mode == "tat_goc" else source_volume
    if render_video:
        _log(log_cb, "->  Dang mux video long tieng...")
        _mux_dubbed_video(video_path, dub_track, dubbed_video, final_source_volume, dub_volume, log_cb)
    dub_srt = out_dir / "file_sub_viet_long_tieng.srt"
    write_srt(srt_entries, dub_srt)
    timeline_path = out_dir / "dub_timeline.json"
    final_payload = _timeline_payload(
        video_path.name, dub_track.name, final_source_volume, dub_volume,
        timeline_clips, timeline_subtitles, scene_cuts, has_music_stem,
    )
    # U6e: giữ chỉnh sửa người dùng làm trên bản dở. File chỉnh sửa do tab Biên tập xoá khi nạp bản thật,
    # để chỉnh sửa lưu ngay sau dòng này không bị mất.
    final_payload = apply_edits(final_payload, load_edits(out_dir))
    timeline_path.write_text(json.dumps(final_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / PARTIAL_TIMELINE_NAME).unlink(missing_ok=True)  # bản thật đã có, bản dở hết tác dụng
    _log(log_cb, f"✓  Exported: {timeline_path.name} (chinh sua long tieng)")
    _log(log_cb, f"✓  Exported: {dub_srt.name} (khop timeline long tieng)")
    result = {"dub_track": dub_track, "timeline": timeline_path, "dub_srt": dub_srt}
    if render_video:
        result["dub_video"] = dubbed_video
    return result
