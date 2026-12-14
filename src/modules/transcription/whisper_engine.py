"""Whisper transcription engine with explicit resource cleanup between runs."""
import gc
import importlib
import logging
import os
from pathlib import Path
from typing import Optional, Callable, List, Dict, Any
from contextlib import contextmanager
from types import SimpleNamespace



class _LazyModule:
    """Nạp module ở lần dùng đầu: torch + whisper mất ~1,4 s, không nên chặn lúc mở app."""

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, attr: str):
        module = importlib.import_module(self._name)
        return getattr(module, attr)


torch = _LazyModule("torch")
whisper = _LazyModule("whisper")

logger = logging.getLogger(__name__)

from ...config import config
from ..video_processing.ffmpeg_wrapper import LOCAL_FFMPEG
from ...utils.progress import ProgressReporter
from . import whisper_chunks

_active_model = None
_WHISPER_FRAMES_PER_SEC = 100  # thanh tiến độ của Whisper đếm frame mel 10ms


@contextmanager
def _whisper_progress(log_cb: Optional[Callable[[str], None]]):
    """Chuyển thanh tiến độ nội bộ của Whisper vào Nhật ký trong lúc nhận dạng.

    Với ``verbose=False`` Whisper chỉ vẽ thanh tqdm ra console, nên tạm thay ``tqdm`` của riêng
    module ``whisper.transcribe``. Không tìm thấy thì bỏ qua, việc nhận dạng vẫn chạy.
    """
    try:
        module = importlib.import_module("whisper.transcribe")
        original = module.tqdm
    except (ImportError, AttributeError):
        yield
        return

    class _Bar:
        def __init__(self, *_args, total=0, **_kwargs):
            self.done = 0
            self.reporter = ProgressReporter("Nhan dang giong noi", total / _WHISPER_FRAMES_PER_SEC, log_cb)

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def update(self, frames=1):
            self.done += frames
            self.reporter.update(self.done / _WHISPER_FRAMES_PER_SEC)

    module.tqdm = SimpleNamespace(tqdm=_Bar)
    try:
        yield
    finally:
        module.tqdm = original


@contextmanager
def managed_whisper_model(model_name: str, device: str):
    """Load and automatically cleanup Whisper model.

    Ensures model is properly unloaded even if transcription fails.
    Moves model to CPU, deletes reference, and clears caches on exit.

    Args:
        model_name: Whisper model size (tiny/base/small/medium/large)
        device: Device to load on (cpu/cuda)

    Yields:
        Loaded Whisper model instance

    Example:
        with managed_whisper_model("base", "cuda") as model:
            result = model.transcribe("audio.wav")
    """
    model = None
    try:
        logger.info(f"Loading Whisper {model_name} on {device}")
        model = whisper.load_model(model_name, device=device)
        yield model
    finally:
        if model is not None:
            logger.info("Cleaning up Whisper model")
            try:
                model.cpu()
            except Exception as e:
                logger.warning(f"Error moving model to CPU: {e}")
            del model
            gc.collect()
            if device == "cuda":
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass


def _get_device() -> tuple[str, bool, str | None]:
    """Prefer CUDA whenever the installed PyTorch runtime exposes it."""
    if torch.cuda.is_available():
        return "cuda", True, None
    return "cpu", False


def _unload_model():
    """Explicitly free the active Whisper model from RAM/VRAM."""
    global _active_model
    if _active_model is not None:
        try:
            _active_model.cpu()
        except Exception:
            pass
        _active_model = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _is_oom_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return (
        "out of memory" in text
        or "not enough memory" in text
        or "defaultcpuallocator" in text
        or "cuda out of memory" in text
    )


def _tighten_segment_timing(seg: dict) -> dict:
    """Trim leading/trailing silence from Whisper segments using word timestamps when available."""
    words = seg.get("words") or []
    valid_words = [
        w for w in words
        if isinstance(w, dict) and w.get("start") is not None and w.get("end") is not None
        and (w.get("word") or "").strip()
    ]
    if not valid_words:
        return seg
    orig_start = float(seg.get("start", 0.0) or 0.0)
    orig_end = float(seg.get("end", orig_start) or orig_start)
    word_start = max(orig_start, float(valid_words[0]["start"]) - 0.04)
    word_end = min(orig_end, float(valid_words[-1]["end"]) + 0.08)
    if word_end <= word_start + 0.08:
        return seg
    updated = dict(seg)
    updated["start"] = round(word_start, 3)
    updated["end"] = round(word_end, 3)
    return updated


def _transcribe_once(model, audio_input, kwargs: dict) -> dict:
    """Một lần gọi Whisper; bản whisper cũ không nhận một số tham số thì bỏ đi và thử lại."""
    try:
        return model.transcribe(audio_input, **kwargs)
    except TypeError:
        kwargs.pop("word_timestamps", None)
        kwargs.pop("condition_on_previous_text", None)
        return model.transcribe(audio_input, **kwargs)


def _load_samples(audio: Path):
    """Nạp audio 16 kHz mono để cắt đoạn; không nạp được (file lạ, thiếu ffmpeg) -> None."""
    try:
        samples = whisper.load_audio(str(audio))
        return samples if len(samples) > 0 else None
    except Exception:
        return None


def _quiet_cut_points(samples, hop_sec: float = 0.5) -> list[float]:
    """Điểm lặng (giây) từ năng lượng RMS mỗi nửa giây; không tính được thì không có điểm nào."""
    try:
        import numpy as np

        hop = int(whisper_chunks.SAMPLE_RATE * hop_sec)
        usable = (len(samples) // hop) * hop
        if usable <= 0:
            return []
        frames = np.asarray(samples[:usable], dtype=np.float32).reshape(-1, hop)
        energies = np.sqrt((frames * frames).mean(axis=1)).tolist()
        return whisper_chunks.quiet_points(energies, hop_sec)
    except Exception:
        return []


def _run_chunked(model, audio: Path, samples, plan, model_name: str, kwargs: dict, log_cb=None) -> tuple[list, str]:
    """Nhận dạng từng đoạn, ghi tiến độ sau mỗi đoạn; chạy lại thì bỏ qua đoạn đã xong."""
    def _log(message):
        if log_cb:
            log_cb(message)

    progress_path = audio.with_name("whisper_progress.json")
    key = whisper_chunks.make_progress_key(audio, model_name, kwargs.get("language"), plan)  # ngôn ngữ do người dùng đặt
    done = whisper_chunks.load_progress(progress_path, key)
    if done:
        _log(f"->  Tiep tuc Whisper: da co {len(done)}/{len(plan)} doan tu lan chay truoc")
    language = kwargs.get("language") or "?"
    rate = whisper_chunks.SAMPLE_RATE
    for index, (start, end) in enumerate(plan):
        if index in done:
            continue
        _log(f"->  Whisper doan {index + 1}/{len(plan)} ({start / 60:.1f}-{end / 60:.1f} phut)")
        result = _transcribe_once(model, samples[int(start * rate):int(end * rate)], kwargs)
        done[index] = [_tighten_segment_timing(seg) for seg in result.get("segments", [])]
        if result.get("language") and not kwargs.get("language"):
            kwargs["language"] = result["language"]  # cố định ngôn ngữ từ đoạn đầu cho mọi đoạn sau
            language = result["language"]
        try:
            whisper_chunks.save_progress(progress_path, key, done)
        except Exception as exc:  # không lưu được tiến độ thì vẫn nhận dạng tiếp
            _log(f"! Khong luu duoc tien do Whisper ({exc})")
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    merged = whisper_chunks.merge_chunk_results((plan[i][0], done[i]) for i in range(len(plan)))
    try:
        progress_path.unlink()
    except OSError:
        pass
    return merged, language


def _run_transcription(audio: Path, model_name: str, device: str, use_fp16: bool, log_cb=None) -> list:
    def _log(message):
        if log_cb:
            log_cb(message)

    if device == "cuda":
        gpu_name = torch.cuda.get_device_name(0)
        _log(f"->  GPU detected: {gpu_name}")
        torch.cuda.empty_cache()
    else:
        _log("->  Chay Whisper tren CPU")

    _log(f"->  Tai Whisper [{model_name}] tren {device.upper()}...")

    with managed_whisper_model(model_name, device) as model:
        _log("->  Model san sang. Dang nhan dang...")

        kwargs = {
            "verbose": False,
            "task": "transcribe",
            "fp16": use_fp16,
            "word_timestamps": True,
            "condition_on_previous_text": False,
        }
        if config["source_language"]:
            kwargs["language"] = config["source_language"]

        samples = _load_samples(audio)
        plan = []
        if samples is not None:
            seconds = len(samples) / whisper_chunks.SAMPLE_RATE
            plan = whisper_chunks.plan_chunks(seconds)
            if len(plan) > 1:
                plan = whisper_chunks.plan_chunks(seconds, cut_points=_quiet_cut_points(samples))

        with _whisper_progress(log_cb):
            if len(plan) > 1:
                segments, language = _run_chunked(model, audio, samples, plan, model_name, kwargs, log_cb)
            else:
                result = _transcribe_once(model, str(audio), kwargs)
                segments = [_tighten_segment_timing(seg) for seg in result.get("segments", [])]
                language = result.get("language", "?")
        _log(f"->  {len(segments)} cau | ngon ngu: {language}")
        return segments


def transcribe(audio: Path, log_cb: Optional[Callable[[str], None]] = None) -> List[Dict[str, Any]]:
    """Transcribe audio file using Whisper speech recognition.

    Automatically selects optimal device (CUDA or CPU) based on hardware compatibility.
    Falls back to CPU if CUDA runs out of memory. Cleans up model resources after completion.

    Args:
        audio: Path to audio file (MP3, WAV, etc.)
        log_cb: Optional callback function for logging progress

    Returns:
        List of transcription segments, each containing:
            - start: Start time in seconds
            - end: End time in seconds
            - text: Transcribed text
            - id: Segment ID

    Raises:
        RuntimeError: If transcription fails on both CUDA and CPU
    """
    def _log(message):
        if log_cb:
            log_cb(message)

    if LOCAL_FFMPEG.exists():
        ffmpeg_dir = str(LOCAL_FFMPEG.parent)
        path_parts = os.environ.get("PATH", "").split(os.pathsep)
        if ffmpeg_dir not in path_parts:
            os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")

    model_name = config["whisper_model"]
    device_info = _get_device()
    if len(device_info) == 3:
        device, use_fp16, fallback_reason = device_info
    else:
        device, use_fp16 = device_info
        fallback_reason = None

    if fallback_reason:
        _log(f"->  Bo qua CUDA: {fallback_reason}")

    try:
        return _run_transcription(audio, model_name, device, use_fp16, log_cb)
    except RuntimeError as exc:
        if device == "cuda" and _is_oom_error(exc):
            _log("! Whisper het bo nho tren CUDA. Thu lai tren CPU de tranh vo ung dung...")
            _unload_model()
            return _run_transcription(audio, model_name, "cpu", False, log_cb)
        raise
    finally:
        _unload_model()


def _run_range(audio: Path, start_s: float, end_s: float, model_name: str, device: str, use_fp16: bool, log_cb=None) -> list:
    """Y2b: nhận dạng RIÊNG đoạn ``[start_s, end_s]`` của ``audio``; mốc trả về là giây của audio gốc."""
    def _log(message):
        if log_cb:
            log_cb(message)

    samples = _load_samples(audio)
    if samples is None:
        raise RuntimeError(f"Khong doc duoc audio de nhan dang lai: {audio}")
    rate = whisper_chunks.SAMPLE_RATE
    total_s = len(samples) / rate
    start_s = max(0.0, float(start_s))
    end_s = min(float(end_s), total_s)
    if end_s - start_s < 0.5:
        raise ValueError("Khoang nhan dang qua ngan (can it nhat 0,5 giay).")
    if device == "cuda":
        torch.cuda.empty_cache()
    _log(f"->  Tai Whisper [{model_name}] tren {device.upper()} (nhan dang lai {start_s:.1f}-{end_s:.1f}s)...")
    with managed_whisper_model(model_name, device) as model:
        kwargs = {
            "verbose": False,
            "task": "transcribe",
            "fp16": use_fp16,
            "word_timestamps": True,
            "condition_on_previous_text": False,
        }
        if config["source_language"]:
            kwargs["language"] = config["source_language"]
        result = _transcribe_once(model, samples[int(start_s * rate):int(end_s * rate)], kwargs)
    local = [_tighten_segment_timing(seg) for seg in result.get("segments", [])]
    shifted = whisper_chunks.shift_segments(local, start_s)
    for index, seg in enumerate(shifted):
        seg["id"] = index
    _log(f"->  {len(shifted)} cau trong khoang nhan dang lai")
    return shifted


def transcribe_range(
    audio: Path,
    start_s: float,
    end_s: float,
    log_cb: Optional[Callable[[str], None]] = None,
) -> List[Dict[str, Any]]:
    """Nhận dạng lại MỘT KHOẢNG của audio (chỗ Whisper bỏ sót câu). Mốc start/end là giây của audio gốc.

    Cùng cách chọn thiết bị và dự phòng CPU khi hết VRAM như :func:`transcribe`.
    """
    if LOCAL_FFMPEG.exists():
        ffmpeg_dir = str(LOCAL_FFMPEG.parent)
        path_parts = os.environ.get("PATH", "").split(os.pathsep)
        if ffmpeg_dir not in path_parts:
            os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")

    model_name = config["whisper_model"]
    device_info = _get_device()
    device, use_fp16 = device_info[0], device_info[1]
    try:
        return _run_range(audio, start_s, end_s, model_name, device, use_fp16, log_cb)
    except RuntimeError as exc:
        if device == "cuda" and _is_oom_error(exc):
            if log_cb:
                log_cb("! Whisper het bo nho tren CUDA. Thu lai tren CPU...")
            _unload_model()
            return _run_range(audio, start_s, end_s, model_name, "cpu", False, log_cb)
        raise
    finally:
        _unload_model()
