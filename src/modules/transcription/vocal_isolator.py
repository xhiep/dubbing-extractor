"""Vocal & background-music stem separation for cleaner Whisper ASR and Timeline mixing."""
from __future__ import annotations

import gc
import logging
import subprocess
import wave
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from ...utils.progress import ProgressReporter
from ...utils.runtime_env import ensure_local_runtime_env
from ..video_processing.ffmpeg_wrapper import ffmpeg_cmd, ffprobe_cmd

logger = logging.getLogger(__name__)

_DEMUCS_SAMPLE_RATE = 44100
_CHUNK_SECONDS = 10.0
_OVERLAP_SECONDS = 1.0
_BATCH_CHUNKS = 4  # số đoạn 10 s gộp mỗi lần chạy model; hết VRAM thì tự giảm một nửa tới 1


def _log(log_cb: Optional[Callable[[str], None]], msg: str) -> None:
    if log_cb:
        log_cb(msg)


def _probe_channels(audio_path: Path) -> int:
    cmd = [
        ffprobe_cmd(),
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=channels",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return max(1, int((proc.stdout or "2").strip().splitlines()[0]))
    except Exception:
        return 2


def _decode_stereo_f32(audio_path: Path, sample_rate: int = _DEMUCS_SAMPLE_RATE) -> np.ndarray:
    """Decode any audio/video stream to float32 array of shape (2, N) via FFmpeg."""
    cmd = [
        ffmpeg_cmd(),
        "-v", "error",
        "-i", str(audio_path),
        "-vn",
        "-ar", str(sample_rate),
        "-ac", "2",
        "-f", "f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"FFmpeg decode failed: {(proc.stderr or b'').decode('utf-8', errors='replace')[-300:]}")
    pcm = np.frombuffer(proc.stdout, dtype=np.float32)
    usable = (len(pcm) // 2) * 2
    if usable <= 0:
        raise RuntimeError("Decoded audio is empty.")
    return pcm[:usable].reshape(-1, 2).T.copy()


def _write_wav_pcm16(path: Path, audio_ch_first: np.ndarray, sample_rate: int = _DEMUCS_SAMPLE_RATE) -> Path:
    """Write float32 tensor/ndarray (C, N) to 16-bit PCM WAV without extra audio libs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(audio_ch_first, -1.0, 1.0)
    pcm16 = (clipped.T * 32767.0).astype(np.int16)
    tmp = path.with_suffix(".tmp.wav")
    try:
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(int(audio_ch_first.shape[0]))
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(pcm16.tobytes())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _separate_with_hdemucs(
    waveform_np: np.ndarray,
    log_cb: Optional[Callable[[str], None]] = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Run Torchaudio HDEMUCS_HIGH_MUSDB_PLUS in crossfaded chunks on CUDA (CPU fallback)."""
    ensure_local_runtime_env()
    import torch
    import torchaudio

    bundle = torchaudio.pipelines.HDEMUCS_HIGH_MUSDB_PLUS
    sample_rate = int(bundle.sample_rate)
    chunk_len = int(_CHUNK_SECONDS * sample_rate)
    overlap = int(_OVERLAP_SECONDS * sample_rate)

    def _run_on_device(device: str) -> tuple[np.ndarray, np.ndarray]:
        model = bundle.get_model().to(device)
        model.eval()
        try:
            total = waveform_np.shape[1]
            vocals_idx = model.sources.index("vocals")
            other_idxs = [i for i in range(len(model.sources)) if i != vocals_idx]

            # Short clips run in a single pass.
            if total <= chunk_len:
                x = torch.from_numpy(waveform_np).unsqueeze(0).to(device)
                ref = x.mean(dim=(1, 2), keepdim=True).abs().clamp_min(1e-6)
                with torch.no_grad():
                    est = model(x / ref) * ref
                vocals = est[0, vocals_idx].detach().cpu().numpy()
                music = est[0, other_idxs].sum(dim=0).detach().cpu().numpy()
                del x, est
                return vocals, music

            vocals_out = np.zeros_like(waveform_np, dtype=np.float32)
            music_out = np.zeros_like(waveform_np, dtype=np.float32)
            weights = np.zeros(total, dtype=np.float32)

            stride = max(sample_rate, chunk_len - overlap)
            spans: list[tuple[int, int]] = []
            start = 0
            while start < total:
                end = min(total, start + chunk_len)
                spans.append((start, end))
                if end >= total:
                    break
                start += stride

            def separate(group: list[tuple[int, int]]) -> tuple[np.ndarray, np.ndarray]:
                segs = []
                for s, e in group:
                    seg = waveform_np[:, s:e]
                    pad = max(0, sample_rate // 2 - seg.shape[1])
                    segs.append(np.pad(seg, ((0, 0), (0, pad))) if pad > 0 else seg)
                x = torch.from_numpy(np.stack(segs)).to(device)
                ref = x.mean(dim=(1, 2), keepdim=True).abs().clamp_min(1e-6)  # chuẩn hóa riêng từng đoạn như cũ
                with torch.no_grad():
                    est = model(x / ref) * ref.unsqueeze(1)  # est (B, nguồn, kênh, mẫu): ref phải theo trục B
                vocals = est[:, vocals_idx].detach().cpu().numpy()
                music = est[:, other_idxs].sum(dim=1).detach().cpu().numpy()
                del x, est
                return vocals, music

            progress = ProgressReporter("Tach nhac nen", total / sample_rate, log_cb)
            batch = _BATCH_CHUNKS
            done = 0
            while done < len(spans):
                # chỉ đoạn cuối có thể ngắn hơn: gộp các đoạn cùng độ dài, đoạn lẻ cuối chạy riêng
                length = spans[done][1] - spans[done][0]
                group = [span for span in spans[done:done + batch] if span[1] - span[0] == length]
                try:
                    v_batch, m_batch = separate(group)
                except RuntimeError as exc:
                    if batch > 1 and "out of memory" in str(exc).lower():
                        batch //= 2
                        if device == "cuda":
                            torch.cuda.empty_cache()
                        _log(log_cb, f"! HDemucs het VRAM; giam xuong {batch} doan moi lan...")
                        continue
                    raise
                for k, (start, end) in enumerate(group):
                    v_chunk = v_batch[k, :, : end - start]
                    m_chunk = m_batch[k, :, : end - start]

                    w = np.ones(end - start, dtype=np.float32)
                    if start > 0:
                        fade_in = min(overlap, end - start)
                        w[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
                    if end < total:
                        fade_out = min(overlap, end - start)
                        w[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)

                    vocals_out[:, start:end] += v_chunk * w[None, :]
                    music_out[:, start:end] += m_chunk * w[None, :]
                    weights[start:end] += w
                    progress.update(end / sample_rate)
                done += len(group)

            weights = np.maximum(weights, 1e-6)
            return vocals_out / weights[None, :], music_out / weights[None, :]
        finally:
            try:
                model.cpu()
            except Exception:
                pass
            del model
            gc.collect()
            if device == "cuda" and torch.cuda.is_available():
                torch.cuda.empty_cache()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    _log(log_cb, f"->  Tach nhac nen & giong goc (HDemucs, {device.upper()})...")
    try:
        return _run_on_device(device)
    except RuntimeError as exc:
        if device == "cuda" and "out of memory" in str(exc).lower():
            _log(log_cb, "! HDemucs CUDA het VRAM; chuyen sang CPU...")
            return _run_on_device("cpu")
        raise


def _ffmpeg_separate_stems(
    audio_path: Path,
    vocals_out: Path,
    music_out: Path | None,
    log_cb: Optional[Callable[[str], None]] = None,
) -> tuple[Path, Path | None]:
    """Channel-aware FFmpeg fallback when HDemucs is unavailable."""
    channels = _probe_channels(audio_path)
    ff = ffmpeg_cmd()
    vocals_out.parent.mkdir(parents=True, exist_ok=True)

    if channels >= 2:
        _log(log_cb, "->  Loc giong noi & tach nhac bang FFmpeg (stereo)...")
        v_filter = "dialoguenhance=original=0:enhance=2.5:voice=4,pan=mono|c0=c2,highpass=f=85,speechnorm"
    else:
        # Note: FFmpeg dialoguenhance outputs 0 samples on mono input.
        _log(log_cb, "->  Loc giong noi bang FFmpeg (mono bandpass + afftdn)...")
        v_filter = "highpass=f=100,lowpass=f=7500,afftdn=nf=-25,speechnorm"

    v_cmd = [
        ff, "-y",
        "-i", str(audio_path),
        "-vn",
        "-filter:a", v_filter,
        "-ar", "16000",
        "-ac", "1",
        str(vocals_out),
    ]
    proc = subprocess.run(v_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not vocals_out.exists() or vocals_out.stat().st_size <= 44:
        raise RuntimeError(f"FFmpeg vocal fallback failed: {(proc.stderr or '')[-400:]}")

    resolved_music: Path | None = None
    if music_out is not None and channels >= 2:
        music_out.parent.mkdir(parents=True, exist_ok=True)
        # Center-vocal cancellation for stereo music bed fallback.
        m_cmd = [
            ff, "-y",
            "-i", str(audio_path),
            "-vn",
            "-filter:a", "pan=stereo|c0=0.5*c0-0.5*c1|c1=0.5*c1-0.5*c0",
            "-ar", str(_DEMUCS_SAMPLE_RATE),
            "-ac", "2",
            str(music_out),
        ]
        m_proc = subprocess.run(m_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if m_proc.returncode == 0 and music_out.exists() and music_out.stat().st_size > 44:
            resolved_music = music_out

    return vocals_out, resolved_music


def separate_audio_stems(
    audio_path: Path,
    vocals_out: Path,
    music_out: Path | None = None,
    log_cb: Optional[Callable[[str], None]] = None,
) -> tuple[Path, Path | None]:
    """Separate audio_path into vocals WAV and optional music-bed WAV."""
    try:
        waveform = _decode_stereo_f32(audio_path, sample_rate=_DEMUCS_SAMPLE_RATE)
        vocals_np, music_np = _separate_with_hdemucs(waveform, log_cb=log_cb)
        _write_wav_pcm16(vocals_out, vocals_np, sample_rate=_DEMUCS_SAMPLE_RATE)
        resolved_music: Path | None = None
        if music_out is not None:
            _write_wav_pcm16(music_out, music_np, sample_rate=_DEMUCS_SAMPLE_RATE)
            resolved_music = music_out
        _log(log_cb, f"OK  Da tach giong ({vocals_out.name})" + (f" + nhac nen ({music_out.name})" if resolved_music else ""))
        return vocals_out, resolved_music
    except Exception as exc:
        logger.warning("HDemucs stem separation failed (%s); falling back to FFmpeg", exc)
        _log(log_cb, f"! HDemucs khong kha dung ({exc}); dung bo loc FFmpeg...")
        return _ffmpeg_separate_stems(audio_path, vocals_out, music_out, log_cb=log_cb)


