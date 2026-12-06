"""Synchronized audio-master playback engine (QAudioSink + muted QMediaPlayer)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import (
    QAudioFormat,
    QAudioOutput,
    QAudioSink,
    QMediaDevices,
    QMediaPlayer,
)

from .mixer import TimelineAudioMixer
from .video_speed import clamp_video_speed, next_playback_rate, timeline_ms_to_media_ms, media_ms_to_timeline_ms

_BUFFER_MS = 60
_LATENCY_COMP_MS = 100.0
_CHUNK_INTERVAL_MS = 20


class SyncPlaybackEngine(QObject):
    """Drives QAudioSink as master clock and keeps a muted QMediaPlayer synced."""

    positionChanged = Signal(int)
    stateChanged = Signal(bool)  # True = playing, False = paused/stopped

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.mixer: Optional[TimelineAudioMixer] = None
        self.duration_ms: int = 0
        self.playing: bool = False
        self.playhead_ms: int = 0
        self.video_speed: float = 1.0  # Z4: hình = video_goc phát ở tốc độ này; 1.0 = video đã nướng sẵn (như cũ)
        self._origin_ms: int = 0
        self._cursor_frame: int = 0
        self._ema_drift: float = 0.0
        self._play_ticks: int = 0

        self._audio_device = QMediaDevices.defaultAudioOutput()
        self._audio_format = self._resolve_format()
        self._sink: Optional[QAudioSink] = None
        self._sink_io = None

        self.video_player = QMediaPlayer(self)
        self._muted_out = QAudioOutput(self)
        self._muted_out.setVolume(0.0)
        self.video_player.setAudioOutput(self._muted_out)
        self._primed = False
        self._current_source: Optional[Path] = None
        self.video_player.mediaStatusChanged.connect(self._on_media_status)

        self._timer = QTimer(self)
        self._timer.setInterval(_CHUNK_INTERVAL_MS)
        self._timer.timeout.connect(self._on_tick)

    def _resolve_format(self) -> QAudioFormat:
        if not self._audio_device.isNull():
            fmt = self._audio_device.preferredFormat()
            if fmt.sampleRate() > 0 and fmt.channelCount() > 0:
                return fmt
        fmt = QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Float)
        return fmt

    @property
    def sample_rate(self) -> int:
        return max(8000, int(self._audio_format.sampleRate() or 48000))

    @property
    def channels(self) -> int:
        return max(1, int(self._audio_format.channelCount() or 2))

    @property
    def current_source(self) -> Optional[Path]:
        return self._current_source

    def set_video_output(self, widget) -> None:
        self.video_player.setVideoOutput(widget)

    def _media_ms(self, timeline_ms: int) -> int:
        """Mốc timeline -> mốc trong file hình đang nạp (video_speed=1.0 thì giữ nguyên)."""
        return timeline_ms_to_media_ms(timeline_ms, self.video_speed)

    def load_media(
        self,
        video_path: Path | None,
        mixer: TimelineAudioMixer,
        duration_ms: int,
        video_speed: float = 1.0,
    ) -> None:
        self.pause()
        self.video_speed = clamp_video_speed(video_speed)
        self.mixer = mixer
        self.duration_ms = max(1, int(duration_ms))
        self.playhead_ms = 0

        target = video_path.resolve() if (video_path and video_path.exists()) else None
        if target != self._current_source:
            self._primed = False
            self._current_source = target
            # Replace source directly without synchronous QMediaPlayer.stop() to avoid Qt6 FFmpeg decoder deadlock.
            self.video_player.setSource(QUrl.fromLocalFile(str(target)) if target else QUrl())
        elif self._current_source is not None:
            self.video_player.setPosition(0)
        self.positionChanged.emit(0)

    def _on_media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        # Defer priming out of mediaStatusChanged signal so Qt6 FFmpeg backend never re-enters deadlocks.
        if (
            not self._primed
            and not self.playing
            and status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia)
        ):
            QTimer.singleShot(20, self._prime_preview_frame)

    def _prime_preview_frame(self) -> None:
        if self._primed or self.playing or not self.video_player.source().isValid():
            return
        self._primed = True
        self.video_player.setPlaybackRate(self.video_speed)
        self.video_player.play()
        self.video_player.pause()
        self.video_player.setPosition(self._media_ms(self.playhead_ms))

    def toggle(self) -> None:
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if self.playing or self.mixer is None:
            return
        if self.playhead_ms >= self.duration_ms:
            self.playhead_ms = 0
        self._start_audio_at(self.playhead_ms)
        self.video_player.setPlaybackRate(self.video_speed)
        self.video_player.setPosition(self._media_ms(self.playhead_ms))
        self.video_player.play()
        self.playing = True
        self._ema_drift = 0.0
        self._play_ticks = 0
        self._timer.start()
        self.stateChanged.emit(True)

    def pause(self) -> None:
        if not self.playing:
            return
        self._timer.stop()
        self.video_player.pause()
        self.video_player.setPlaybackRate(self.video_speed)
        self._stop_audio_sink()
        self.playing = False
        self.stateChanged.emit(False)

    def stop(self) -> None:
        self.pause()
        if self.video_player.playbackState() != QMediaPlayer.StoppedState:
            self.video_player.pause()
            self.video_player.setPosition(0)
        self.playhead_ms = 0
        self.positionChanged.emit(0)

    def unload(self) -> None:
        self.pause()
        self.mixer = None
        self._primed = False
        self._current_source = None
        self.video_player.setSource(QUrl())

    def seek(self, ms: int) -> None:
        ms = max(0, min(self.duration_ms, int(ms)))
        self.playhead_ms = ms
        if self.playing:
            self._start_audio_at(ms)
            self.video_player.setPlaybackRate(self.video_speed)
            self.video_player.setPosition(self._media_ms(ms))
            self._ema_drift = 0.0
            self._play_ticks = 0
        else:
            if (
                self._primed
                and self.video_player.source().isValid()
                and self.video_player.playbackState() == QMediaPlayer.StoppedState
            ):
                self.video_player.play()
                self.video_player.pause()
            self.video_player.setPosition(self._media_ms(ms))
        self.positionChanged.emit(ms)

    def _start_audio_at(self, ms: int) -> None:
        self._stop_audio_sink()
        self._origin_ms = max(0, int(ms))
        self._cursor_frame = int(round(self._origin_ms * self.sample_rate / 1000.0))
        if self._audio_device.isNull():
            return
        bps = self._bytes_per_sample()
        self._sink = QAudioSink(self._audio_device, self._audio_format, self)
        self._sink.setBufferSize(int(self.sample_rate * self.channels * bps * _BUFFER_MS / 1000))
        self._sink_io = self._sink.start()

    def _stop_audio_sink(self) -> None:
        if self._sink is not None:
            try:
                self._sink.stop()
            except Exception:
                pass
            self._sink.deleteLater()
            self._sink = None
            self._sink_io = None

    def _bytes_per_sample(self) -> int:
        fmt = self._audio_format.sampleFormat()
        if fmt == QAudioFormat.Int16:
            return 2
        if fmt == QAudioFormat.UInt8:
            return 1
        return 4

    def _encode_samples(self, chunk: np.ndarray) -> bytes:
        fmt = self._audio_format.sampleFormat()
        if fmt == QAudioFormat.Int16:
            return (np.clip(chunk, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        if fmt == QAudioFormat.Int32:
            return (np.clip(chunk, -1.0, 1.0) * 2147483647.0).astype(np.int32).tobytes()
        if fmt == QAudioFormat.UInt8:
            return ((np.clip(chunk, -1.0, 1.0) + 1.0) * 127.5).astype(np.uint8).tobytes()
        return chunk.astype(np.float32).tobytes()

    def _on_tick(self) -> None:
        if not self.playing or self.mixer is None:
            return
        self._play_ticks += 1
        frame_bytes = self.channels * self._bytes_per_sample()

        if self._sink is not None and self._sink_io is not None:
            free_bytes = self._sink.bytesFree()
            frames = free_bytes // frame_bytes
            if frames > 0:
                chunk = self.mixer.render_chunk(self._cursor_frame, frames)
                self._sink_io.write(self._encode_samples(chunk))
                self._cursor_frame += frames
            audio_ms = self._origin_ms + max(0.0, self._sink.processedUSecs() / 1000.0 - _LATENCY_COMP_MS)
        else:
            audio_ms = float(self.playhead_ms + _CHUNK_INTERVAL_MS)

        self.playhead_ms = min(self.duration_ms, int(round(audio_ms)))
        self.positionChanged.emit(self.playhead_ms)

        if self.playhead_ms >= self.duration_ms:
            self.pause()
            return

        # Smooth drift correction on muted video player (from 5-min spike)
        if self._play_ticks > 25 and self.video_player.source().isValid():
            # Độ lệch đo trên trục timeline: vị trí hình (mốc media) đổi về timeline rồi trừ vị trí âm thanh.
            drift = media_ms_to_timeline_ms(self.video_player.position(), self.video_speed) - audio_ms
            self._ema_drift = 0.85 * self._ema_drift + 0.15 * drift
            if abs(self._ema_drift) > 150.0:
                self.video_player.setPlaybackRate(self.video_speed)
                self.video_player.setPosition(self._media_ms(int(audio_ms)))
                self._ema_drift = 0.0
            else:
                current = float(self.video_player.playbackRate())
                wanted = next_playback_rate(self.video_speed, self._ema_drift, current)
                if abs(wanted - current) > 0.001:
                    self.video_player.setPlaybackRate(wanted)
