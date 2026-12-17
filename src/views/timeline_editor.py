"""CapCut-style multi-track dubbing timeline editor (Qt shell + domain delegation)."""
from __future__ import annotations

import logging
import math
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QObject,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QImage, QKeySequence, QPainter, QPainterPath, QShortcut
from PySide6.QtMultimedia import QVideoFrame, QVideoSink
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSlider,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..modules.transcription.srt_generator import wrap_srt_text
from ..helpers.preview_helpers import load_render_meta, resolve_latest_srt_output
from ..utils.timeline_locator import PARTIAL_FILENAME, TIMELINE_FILENAME, locate_dub_timeline, plan_timeline_reload
from ..timeline.live_edits import EDITS_FILENAME, apply_edits, diff_edits, load_edits, save_edits
from ..timeline.speech_bounds import speech_trim_ms
from ..timeline.stem_speed import stretched_sources
from ..timeline.subtitle_edits import subtitle_edits_open
from ..utils.subtitle_overlay import fitted_overlay_width, overlay_edge_padding, resolve_source_video_size
from ..modules.tts.audio_dubber import (
    normalize_voicestudio_api_base,
    tts_cache_key,
    tts_key_path,
    tts_raw_path,
    write_tts_key,
)
from ..modules.tts.voicestudio_engine import (
    DEFAULT_API_BASE,
    list_preset_voices,
    synthesize_speech as synthesize_voicestudio_speech,
)
from ..modules.video_processing.ffmpeg_wrapper import get_dims, probe_duration
from ..modules.video_processing.subtitle_burner import compute_subtitle_layout, project_layout_to_frame
from ..timeline.commands import (
    CommandStack,
    make_add_marker_command,
    make_add_subtitle_command,
    make_add_subtitles_command,
    make_attach_voice_clip_command,
    make_autofit_command,
    make_pack_left_command,
    make_delete_clips_command,
    make_delete_subtitles_command,
    make_edit_clip_command,
    make_edit_subtitle_command,
    make_move_clips_command,
    make_move_subtitles_command,
    make_split_clip_command,
    make_split_subtitle_command,
    make_trim_clip_command,
    make_trim_subtitle_command,
)
from ..timeline.cover_at_export import cover_at_export_enabled
from ..timeline.cover_edit import apply_cover_edit, cover_form_state, cover_values_from_form
from ..timeline.cover_preview import cover_preview_regions, map_rect
from ..timeline.redetect import (
    format_range_summary, parse_range_text, rows_from_translated, suggest_range, timeline_ms_to_audio_s,
    timing_params, validate_range,
)
from ..timeline.export import export_timeline_project, extract_video_frame, render_export_preview_frame
from ..timeline.subtitles import pick_verify_time_ms, subtitle_at
from ..modules.tts.voicestudio_launcher import ensure_from_settings as ensure_voicestudio_ready
from ..timeline.mixer import TimelineAudioMixer, ensure_pcm_f32_memmap
from ..timeline.model import (
    MAX_MUSIC_VOLUME,
    MIN_SUBTITLE_DURATION_MS,
    SPEED_MAX_SAFE,
    SPEED_MIN_SAFE,
    Clip,
    Project,
    SubtitleItem,
    find_overlapping_clip_ids,
    find_red_clip_ids,
    format_ms_timecode,
    load_project,
    save_project,
)
from ..timeline.peaks import extract_peaks
from ..timeline.playback import SyncPlaybackEngine
from ..timeline.video_speed import (
    VideoPlan,
    clamp_video_speed,
    cuts_to_timeline,
    find_original_video,
    plan_video_source,
    resolve_video_speed,
    speed_control_state,
    timeline_duration_ms,
)
from ..timeline.proxy import detect_scene_cuts, ensure_preview_proxy, get_cached_proxy_path, get_cached_scene_cuts
from .timeline_canvas import TimelineCanvas

import threading


logger = logging.getLogger(__name__)


class VideoPreviewWidget(QWidget):
    """Software-composited video preview widget using QVideoSink so child overlays stay visible on Windows."""

    videoSizeChanged = Signal(QSize)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._sink = QVideoSink(self)
        self._frame_image = QImage()
        self._video_size = QSize()
        self._cover_regions: list[tuple[str, tuple[int, int, int, int]]] = []
        self._cover_text = ""
        self._cover_source: tuple[int, int] = (0, 0)
        self._sink.videoFrameChanged.connect(self._on_video_frame)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    @property
    def sink(self) -> QVideoSink:
        return self._sink

    def set_video_dimensions(self, width: int, height: int) -> None:
        if width > 0 and height > 0:
            new_size = QSize(int(width), int(height))
            if new_size != self._video_size:
                self._video_size = new_size
                self.videoSizeChanged.emit(new_size)
                self.update()

    def video_dimensions(self) -> tuple[int, int]:
        if self._video_size.isValid() and not self._video_size.isEmpty():
            return self._video_size.width(), self._video_size.height()
        if not self._frame_image.isNull():
            return self._frame_image.width(), self._frame_image.height()
        return max(1, self.width()), max(1, self.height())

    def set_cover_regions(self, regions, source_size, text: str = "") -> None:
        """Vùng sẽ bị che lúc Xuất (pixel video nền cỡ ``source_size``); ``[]`` để tắt lớp phủ."""
        self._cover_regions = list(regions)
        self._cover_source = tuple(source_size) if self._cover_regions else (0, 0)
        self._cover_text = text
        self.update()

    def _paint_cover_regions(self, painter: QPainter) -> None:
        """Lớp phủ XẤP XỈ: Qt không dựng lại được blur của FFmpeg; khung đúng xem bằng 'Khung thật'."""
        if not self._cover_regions:
            return
        area = self.video_rect()
        view = (area.x(), area.y(), area.width(), area.height())
        for kind, rect in self._cover_regions:
            target = QRect(*map_rect(rect, self._cover_source, view))
            painter.fillRect(target, QColor(128, 128, 128, 170) if kind == "blur" else QColor(0, 0, 0, 255))
            painter.setPen(QColor("#fbbf24"))
            painter.drawRect(target.adjusted(0, 0, -1, -1))
            if kind == "top_box" and self._cover_text:
                box_font = painter.font()
                box_font.setBold(True)
                box_font.setPixelSize(max(6, int(target.height() * 0.45)))
                width = QFontMetrics(box_font).horizontalAdvance(self._cover_text)
                if width > target.width() - 8:  # chữ dài hơn ô: thu nhỏ cho vừa
                    box_font.setPixelSize(max(6, int(box_font.pixelSize() * (target.width() - 8) / width)))
                painter.save()
                painter.setFont(box_font)
                painter.setPen(QColor("#ffffff"))
                painter.drawText(target, Qt.AlignCenter, self._cover_text)
                painter.restore()
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#fbbf24"))
        painter.drawText(area.adjusted(8, 6, -8, -6), Qt.AlignLeft | Qt.AlignVCenter, "Vùng che: xấp xỉ (xem đúng bằng 'Khung thật')")

    def clear_frame(self) -> None:
        self._frame_image = QImage()
        self._video_size = QSize()
        self.update()

    def video_rect(self) -> QRect:
        area = self.rect()
        vw, vh = self.video_dimensions()
        if vw <= 0 or vh <= 0 or area.width() <= 0 or area.height() <= 0:
            return area
        scale = min(area.width() / vw, area.height() / vh)
        draw_w = max(1, int(round(vw * scale)))
        draw_h = max(1, int(round(vh * scale)))
        x = area.x() + (area.width() - draw_w) // 2
        y = area.y() + (area.height() - draw_h) // 2
        return QRect(x, y, draw_w, draw_h)

    def _on_video_frame(self, frame: QVideoFrame) -> None:
        if not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        self._frame_image = img
        size = img.size()
        if size.isValid() and not size.isEmpty() and size != self._video_size:
            self._video_size = size
            self.videoSizeChanged.emit(size)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 14.0, 14.0)
        painter.setClipPath(path)
        painter.fillRect(self.rect(), QColor("#0b1320"))
        if not self._frame_image.isNull():
            painter.drawImage(self.video_rect(), self._frame_image)
        self._paint_cover_regions(painter)


class SubtitleOverlayLabel(QLabel):
    """Transparent subtitle label drawn over video with crisp outline."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self._text_color = QColor("#ffffff")
        self._outline_color = QColor("#000000")
        self._outline_px = 2
        self._custom_font: QFont | None = None
        self._clip_rect: QRect | None = None

    def set_colors(self, text_color: str = "#ffffff", outline_color: str = "#000000") -> None:
        self._text_color = QColor(text_color or "#ffffff")
        self._outline_color = QColor(outline_color or "#000000")
        self.update()

    def set_overlay_font(self, font: QFont) -> None:
        self._custom_font = QFont(font)
        self.setFont(font)
        family = font.family().replace("'", "")
        self.setStyleSheet(
            f"QLabel#videoSubtitle {{ background:transparent; font-family:'{family}'; "
            f"font-size:{font.pixelSize()}px; font-weight:700; }}"
        )

    def set_clip_rect(self, rect: QRect | None) -> None:
        """Chỉ vẽ trong ``rect`` (tọa độ label). Chữ bị đẩy ra ngoài video thì video xuất cũng không có."""
        if rect != self._clip_rect:
            self._clip_rect = rect
            self.update()

    def _edge_padding(self) -> int:
        return overlay_edge_padding(self._outline_px)

    def _text_rect(self) -> QRect:
        """Vùng vẽ chữ = toàn label trừ lề (để viền chữ không bị cắt ở mép)."""
        pad = self._edge_padding()
        return self.rect().adjusted(pad, pad, -pad, -pad)

    def fit_to_width(self, max_width: int) -> None:
        """Đặt kích thước label: ôm sát dòng dài nhất, chỉ chạm ``max_width`` khi dòng không vừa.

        Không dùng ``adjustSize()``: với QLabel wordWrap nó chọn bề rộng theo tỉ lệ khung
        nên câu ngắn vẫn bị chẻ dòng. Đo bằng đúng font mà ``paintEvent`` dùng để vẽ.
        """
        font = self._custom_font or self.font()
        fm = QFontMetrics(font)
        fm_f = QFontMetricsF(font)  # advance số thực; QFontMetrics cắt phần lẻ -> label hẹp hơn 1px -> ngắt oan
        txt = self.text()
        widest = max((math.ceil(fm_f.horizontalAdvance(line)) for line in txt.split("\n")), default=0)
        pad = self._edge_padding()
        width = fitted_overlay_width(widest, max_width, pad)
        inner_w = max(1, width - 2 * pad)
        flags = int(Qt.AlignCenter | Qt.TextWordWrap)
        text_h = fm.boundingRect(QRect(0, 0, inner_w, 100000), flags, txt or " ").height()
        self.setFixedSize(width, max(1, text_h + 2 * pad))

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt API)
        txt = self.text()
        if not txt:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setFont(self._custom_font or self.font())
        if self._clip_rect is not None:
            p.setClipRect(self._clip_rect)
        rect = self._text_rect()
        flags = Qt.AlignCenter | Qt.TextWordWrap
        r = max(1, self._outline_px)
        p.setPen(self._outline_color)
        for ox in range(-r, r + 1):
            for oy in range(-r, r + 1):
                if ox == 0 and oy == 0:
                    continue
                if ox * ox + oy * oy <= r * r + 1:
                    p.drawText(rect.translated(ox, oy), flags, txt)
        p.setPen(self._text_color)
        p.drawText(rect, flags, txt)


def _pixel_size_for_cell(font: QFont, cell_px: float) -> int:
    """``QFont.pixelSize`` sao cho ascent + descent = ``cell_px``.

    libass hiểu FontSize là chiều cao ô chữ (ascent + descent), còn Qt hiểu pixelSize là cỡ em
    (Arial: ô chữ ≈ 1.117 em), nên đặt thẳng pixelSize = FontSize sẽ ra chữ to hơn video xuất.
    """
    probe = QFont(font)
    probe.setPixelSize(200)
    metrics = QFontMetricsF(probe)
    ratio = (metrics.ascent() + metrics.descent()) / 200
    return max(1, int(round(cell_px / ratio)))


class ClipListModel(QAbstractListModel):
    """Virtualized model for the left clip list (handles 300+ clips without child widgets)."""

    textEdited = Signal(int, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._clips: list[Clip] = []
        self._red_ids: set[int] = set()
        self._overlap_ids: set[int] = set()

    def set_clips(self, clips: list[Clip], red_ids: set[int], overlap_ids: set[int]) -> None:
        self.beginResetModel()
        self._clips = list(clips)
        self._red_ids = set(red_ids)
        self._overlap_ids = set(overlap_ids)
        self.endResetModel()

    def clip_at(self, row: int) -> Clip | None:
        return self._clips[row] if 0 <= row < len(self._clips) else None

    def row_of_clip(self, clip_id: int) -> int:
        for idx, clip in enumerate(self._clips):
            if clip.id == clip_id:
                return idx
        return -1

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._clips)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._clips)):
            return None
        clip = self._clips[index.row()]
        if role == Qt.DisplayRole:
            tag = ""
            if clip.id in self._red_ids:
                tag = "[ĐỎ] "
            elif clip.id in self._overlap_ids:
                tag = "[CHỒNG] "
            elif clip.speed_warning:
                tag = f"[{clip.speed:.2f}x] "
            if clip.voice_stale:
                tag = f"[GIỌNG CŨ] {tag}"
            return f"#{clip.id:03d}  {format_ms_timecode(clip.start_ms)}  {tag}{clip.text[:36]}"
        if role == Qt.EditRole:
            return clip.text
        if role == Qt.ForegroundRole:
            if clip.mute:
                return QColor("#94a3b8")
            if clip.id in self._red_ids:
                return QColor("#dc2626")
            if clip.voice_stale:
                return QColor("#7c3aed")
            if clip.id in self._overlap_ids or clip.speed_warning:
                return QColor("#d97706")
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.NoItemFlags
        return super().flags(index) | Qt.ItemIsEditable

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:
        if role != Qt.EditRole or not index.isValid() or not (0 <= index.row() < len(self._clips)):
            return False
        clip = self._clips[index.row()]
        self.textEdited.emit(clip.id, str(value))
        return True


class MediaPrepWorker(QObject):
    """Background preparation: 480p proxy, waveform peaks, A1 PCM memmap, then scene cuts."""

    ready = Signal(object)       # dict payload (proxy + waveforms + A1 memmap)
    scenesReady = Signal(object) # list[int] scene cut timestamps in ms
    status = Signal(str)
    failed = Signal()

    # cancel() không dừng được FFmpeg đang chạy: các luồng cùng thư mục cache phải xếp hàng,
    # nếu không chúng ghi chồng một file tạm (Windows: WinError 5) hoặc đọc proxy đang ghi dở.
    _cache_locks: dict[str, Any] = {}

    def __init__(
        self,
        video_path: Path,
        dub_dir: Path,
        cache_dir: Path,
        raw_names: list[str],
        need_scenes: bool,
        vocals_path: Path | None = None,
        music_path: Path | None = None,
        video_speed: float | None = None,
        scene_speed: float = 1.0,
    ) -> None:
        super().__init__()
        self.scene_speed = scene_speed  # Z4: mốc cắt cảnh đo trên video gốc -> đổi sang mốc timeline
        self.video_speed = video_speed  # Z3: None/~1.0 = giữ nguyên; khác thì co giãn Giọng gốc + Nhạc nền
        self.video_path = video_path
        self.dub_dir = dub_dir
        self.cache_dir = cache_dir
        self.raw_names = raw_names
        self.need_scenes = need_scenes
        self.vocals_path = vocals_path
        self.music_path = music_path
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-media-prep", daemon=True).start()

    def _run(self) -> None:
        lock = self._cache_locks.setdefault(str(self.cache_dir.resolve()), threading.Lock())
        with lock:
            if not self._cancelled:
                self._prepare()

    def _prepare(self) -> None:
        # import tại chỗ: test_media_prep_speed dựng lớp này từ mã nguồn, không có import đầu file
        import os
        from concurrent.futures import ThreadPoolExecutor

        # `with` chờ mọi việc trong pool xong kể cả khi hủy giữa chừng: không để proxy ghi dở lúc luồng sau vào
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
            self._prepare_with(pool)

    def _prepare_with(self, pool) -> None:
        try:
            proxy_job = None
            if self.video_path.exists():
                self.status.emit("Đang chuẩn bị proxy 480p & waveform…")
                # proxy (NVENC/giải mã video) chạy song song với phần âm thanh bên dưới (CPU)
                proxy_job = pool.submit(ensure_preview_proxy, self.video_path, self.cache_dir)
            if self._cancelled:
                return

            a1_source = (
                self.vocals_path
                if (self.vocals_path and self.vocals_path.exists() and self.vocals_path.stat().st_size > 44)
                else self.video_path
            )
            music_source = (
                self.music_path
                if (self.music_path and self.music_path.exists() and self.music_path.stat().st_size > 44)
                else None
            )
            if a1_source.exists() and abs(float(self.video_speed or 1.0) - 1.0) >= 0.005:
                self.status.emit(f"Đang co giãn Giọng gốc/Nhạc nền theo tốc độ {float(self.video_speed):.2f}x…")
            stems = stretched_sources(a1_source if a1_source.exists() else None, music_source, self.cache_dir, self.video_speed)
            for warning in stems.warnings:
                self.status.emit(warning)
            a1_source, music_source = stems.a1, stems.music
            if self._cancelled:
                return
            a1_job = pool.submit(extract_peaks, a1_source, self.cache_dir) if a1_source is not None else None
            names = [name for name in sorted(set(self.raw_names)) if (self.dub_dir / name).exists()]
            # mỗi clip một lần ffmpeg độc lập (file cache riêng): chạy song song, map giữ đúng thứ tự
            peaks = list(pool.map(
                lambda name: None if self._cancelled else extract_peaks(self.dub_dir / name, self.cache_dir), names))
            if self._cancelled:
                return
            clip_peaks: dict[str, Any] = dict(zip(names, peaks))
            a1_peaks = a1_job.result() if a1_job is not None else None

            a1_mm = ensure_pcm_f32_memmap(a1_source, self.cache_dir) if a1_source is not None else None
            music_mm = ensure_pcm_f32_memmap(music_source, self.cache_dir) if music_source is not None else None
            cached_scenes = get_cached_scene_cuts(self.video_path, self.cache_dir) if self.need_scenes else []
            if cached_scenes and abs(self.scene_speed - 1.0) >= 0.005:
                cached_scenes = cuts_to_timeline(cached_scenes, self.scene_speed)
            proxy = proxy_job.result() if proxy_job is not None else self.video_path
            if not self._cancelled:
                self.ready.emit({
                    "proxy": proxy,
                    "a1_peaks": a1_peaks,
                    "clip_peaks": clip_peaks,
                    "scene_cuts": cached_scenes or [],
                    "a1_mm": a1_mm,
                    "music_mm": music_mm,
                })

            if self.need_scenes and cached_scenes is None and self.video_path.exists() and not self._cancelled:
                scenes = detect_scene_cuts(self.video_path, self.cache_dir, source_for_decode=proxy)
                if not self._cancelled and scenes:
                    if abs(self.scene_speed - 1.0) >= 0.005:
                        scenes = cuts_to_timeline(scenes, self.scene_speed)
                    self.scenesReady.emit(scenes)
        except Exception as exc:
            self.status.emit(f"Chuẩn bị media lỗi: {exc}")
            self.failed.emit()


class ExportWorker(QObject):
    """Background v2 timeline export worker."""

    log = Signal(str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        video_path: Path,
        out_dir: Path,
        project: Project,
        burn_sub: bool = False,
        cover_meta: dict | None = None,
        subtitle_font_scale: float = 1.0,
        subtitle_font_size: int = 0,
        subtitle_margin_px: int = 0,
    ) -> None:
        super().__init__()
        self.video_path = video_path
        self.out_dir = out_dir
        self.project = Project.from_dict(project.to_dict())
        self.burn_sub = burn_sub
        self.cover_meta = dict(cover_meta or {})
        self.subtitle_font_scale = subtitle_font_scale
        self.subtitle_font_size = subtitle_font_size
        self.subtitle_margin_px = subtitle_margin_px

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-v2-export", daemon=True).start()

    def _run(self) -> None:
        try:
            res = export_timeline_project(
                self.video_path,
                self.out_dir,
                self.project,
                log_cb=self.log.emit,
                burn_sub=self.burn_sub,
                cover_meta=self.cover_meta,
                subtitle_font_scale=self.subtitle_font_scale,
                subtitle_font_size=self.subtitle_font_size,
                subtitle_margin_px=self.subtitle_margin_px,
            )
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class RealFrameWorker(QObject):
    """Dựng 'khung thật' bằng FFmpeg ở luồng nền."""

    done = Signal(str)
    failed = Signal(str)

    render = staticmethod(lambda *args, **kwargs: render_export_preview_frame(*args, **kwargs))

    def __init__(self, *args, **kwargs) -> None:
        super().__init__()
        self._args, self._kwargs = args, kwargs

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-real-frame", daemon=True).start()

    def _run(self) -> None:
        try:
            self.done.emit(str(self.render(*self._args, **self._kwargs)))
        except Exception as exc:
            self.failed.emit(str(exc))


class ExportedFrameWorker(RealFrameWorker):
    """Lấy khung từ chính file đã xuất ở luồng nền."""

    render = staticmethod(lambda *args: extract_video_frame(*args))


class RegenerateVoiceWorker(QObject):
    """Synthesize replacement TTS audio for a single clip without blocking UI."""

    done = Signal(int, str, int, str)  # clip_id, raw_audio_name, raw_duration_ms, chữ đã đọc
    failed = Signal(str)

    def __init__(self, clip_id: int, text: str, dub_dir: Path, config: dict) -> None:
        super().__init__()
        self.clip_id = clip_id
        self.text = text
        self.dub_dir = dub_dir
        self.config = dict(config)

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-regen-voice", daemon=True).start()

    def _run(self) -> None:
        try:
            text = self.text.strip()
            if not text:
                raise ValueError("Lời đọc đang trống.")
            out_name = f"seg_{self.clip_id:04d}_raw_{int(time.time())}.wav"
            out_path = self.dub_dir / out_name
            api_base = normalize_voicestudio_api_base(
                str(self.config.get("remote_api_base", DEFAULT_API_BASE) or DEFAULT_API_BASE)
            )
            voice = str(self.config.get("dub_preset_voice", "") or "")
            ensure_voicestudio_ready(api_base)
            if not voice:
                voices = list_preset_voices(api_base)
                voice = voices[0] if voices else ""
            synthesize_voicestudio_speech(
                text=text,
                out_path=out_path,
                mode="preset",
                preset_voice=voice,
                remote_api_base=api_base,
            )
            key = tts_cache_key(text, "preset", voice, api_base)
            write_tts_key(out_path, key)
            canonical = tts_raw_path(self.dub_dir, key)
            if canonical != out_path:
                temp_wav = canonical.with_suffix(".wav.part")
                try:
                    tts_key_path(canonical).unlink(missing_ok=True)
                    shutil.copy2(out_path, temp_wav)
                    os.replace(temp_wav, canonical)
                    write_tts_key(canonical, key)
                except OSError:
                    temp_wav.unlink(missing_ok=True)
            dur_ms = max(40, int(round(probe_duration(out_path) * 1000.0)))
            self.done.emit(self.clip_id, out_name, dur_ms, text)
        except Exception as exc:
            self.failed.emit(str(exc))


class RedetectWorker(QObject):
    """Y2: nhận dạng lại một khoảng audio (Whisper) rồi dịch, không chặn giao diện."""

    done = Signal(list)  # các câu đã dịch, mốc = giây audio gốc (rỗng nếu không nghe thấy gì)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, audio: Path, start_s: float, end_s: float, label: str = "") -> None:
        super().__init__()
        self.audio = audio
        self.start_s = start_s
        self.end_s = end_s
        self.label = label  # Y3: engine dịch + Whisper đang dùng, chỉ để hiện cho người dùng

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-redetect", daemon=True).start()

    def _run(self) -> None:
        try:
            # nạp muộn: whisper/torch nặng, chỉ cần khi người dùng bấm nút
            from ..modules.transcription.translator import translate
            from ..modules.transcription.whisper_engine import transcribe_range
            from ..utils.segment_filter import drop_junk_segments

            segments = transcribe_range(self.audio, self.start_s, self.end_s, self.progress.emit)
            segments, _dropped = drop_junk_segments(segments)
            if not segments:
                self.done.emit([])
                return
            via = f" bằng {self.label}" if self.label else ""
            self.progress.emit(f"Đang dịch {len(segments)} câu vừa nhận dạng{via}…")
            self.done.emit(list(translate(segments, self.progress.emit)))
        except Exception as exc:
            logger.exception("Nhận diện lại khoảng lỗi")
            self.failed.emit(str(exc))


def _set_text_if_changed(box, text: str) -> None:
    """setPlainText đưa con trỏ về đầu, nên không ghi lại khi ô đã đúng nội dung (đang gõ)."""
    if box.toPlainText() != text:
        box.setPlainText(text)


class TimelineEditor(QWidget):
    """Multi-track timeline editor mounted by StudioWindow."""

    statusChanged = Signal(str)
    logMessage = Signal(str)  # Y3c: dòng cho tab Nhật ký của cửa sổ chính
    subtitleStyleEdited = Signal(int, int)  # (cỡ chữ, lề lên/xuống) do người dùng chỉnh ở tab này
    burnSubEdited = Signal(bool)  # người dùng bật/tắt ghi sub vào video ở tab này

    def __init__(self, config: dict, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.project: Optional[Project] = None
        self.path: Optional[Path] = None
        self.output_dir: Optional[Path] = None
        self.video: Optional[Path] = None
        self._video_plan: VideoPlan = VideoPlan(None, 1.0, False)  # Z4: hình thật sự phát/chuẩn bị + tốc độ
        self.duration_ms: int = 10_000
        self.commands = CommandStack()
        self.commands.on_change = self._on_command_stack_changed

        self.playback = SyncPlaybackEngine(self)
        self.mixer: Optional[TimelineAudioMixer] = None
        self._prep_worker: Optional[MediaPrepWorker] = None
        self._export_worker: Optional[ExportWorker] = None
        self._regen_worker: Optional[RegenerateVoiceWorker] = None
        self._regen_sub_id: Optional[int] = None  # Y1: đang tạo giọng cho phụ đề CHƯA có clip
        self._redetect_worker: Optional[RedetectWorker] = None  # Y2: đang nhận diện lại một khoảng
        # Y3: do cửa sổ chính gắn; trả (lỗi, nhãn) sau khi áp ô AI/Whisper đang chọn. None = dùng cấu hình sẵn có.
        self.settings_provider: Optional[Callable[[], tuple[Optional[str], str]]] = None
        self._redetect_auto_voice = False  # Y2d: tạo giọng luôn cho sub mới sau khi nhận diện
        self._voice_queue: list[int] = []  # Y2d: phụ đề chờ tạo giọng (tuần tự, mỗi lần một cái)
        self._voice_batch_total = 0
        self._voice_batch_made = 0
        self._redetect_job: tuple[int, int, tuple[float, float, float]] | None = None  # (từ ms, đến ms, mốc timeline)
        self._inspector_guard = False
        self._style_guard = False  # chặn phát lại subtitleStyleEdited khi giá trị đến từ bên ngoài
        self._dirty = False
        # U6d: bản timeline dở (đang tạo giọng) chỉ để xem + nghe thử, không ghi file.
        self._read_only = False  # đang mở bản dở: không ghi vào file đó, không Xuất
        self._live_base: dict = {}  # bản dở đúng như lượt lồng tiếng ghi, để tính chỉnh sửa
        self._subs_open = False  # U11: preview without voices and before the lock point -> subtitles editable
        self._app_sections: list[QWidget] = []
        self._render_meta: dict[str, Any] = {}
        # Kích thước video GỐC đo từ file lúc mở project; khác với khung proxy 480p đang phát.
        self._probed_video_dims: tuple[int, int] | None = None
        self._sub_font_name = str(config.get("subtitle_font_name", "Arial") or "Arial")
        self._sub_font_scale = float(config.get("subtitle_font_scale", 1.0) or 1.0)
        self._sub_font_size = int(config.get("subtitle_font_size", 0) or 0)
        self._sub_margin_px = int(config.get("subtitle_margin_px", 0) or 0)
        self._sub_color = str(config.get("subtitle_color", "#ffffff") or "#ffffff")
        self._sub_outline_color = str(config.get("subtitle_outline_color", "#000000") or "#000000")

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(1200)
        self._autosave_timer.timeout.connect(self._autosave)

        self._build()
        self._bind_shortcuts()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Header bar
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("Biên tập video · Timeline")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch()

        self.status = QLabel("Chưa tải timeline")
        self.status.setObjectName("statusIdle")
        self.status.setAccessibleName("Trạng thái timeline")
        header.addWidget(self.status)

        for label, slot, obj, name in (
            ("Tải", self._on_load_clicked, "secondaryButton", "Tải timeline"),
            ("Auto-fit", self.autofit_all, "secondaryButton", "Auto-fit toàn bộ clip"),
            ("Dồn giọng", self.pack_voices_left, "secondaryButton", "Dồn các giọng phía sau clip đang chọn về bên trái"),
            ("Lưu", self.save, "secondaryButton", "Lưu timeline"),
            ("Xuất", self.export, "primaryButton", "Xuất video lồng tiếng"),
        ):
            btn = QPushButton(label)
            btn.setObjectName(obj)
            btn.setAccessibleName(name)
            btn.clicked.connect(slot)
            header.addWidget(btn)
            if label == "Xuất":
                self.export_btn = btn
        root.addLayout(header)

        # Top 3-column workspace (left clip list | center video+transport | right inspector)
        top_split = QSplitter(Qt.Horizontal)
        top_split.setChildrenCollapsible(False)
        top_split.setHandleWidth(10)
        top_split.setStyleSheet("QSplitter::handle { background:transparent; }")

        # Left panel: clip list + filter
        left_box = QFrame()
        left_box.setObjectName("glassPanel")
        left_l = QVBoxLayout(left_box)
        left_l.setContentsMargins(12, 12, 12, 12)
        left_l.setSpacing(8)
        filter_row = QHBoxLayout()
        self.only_issues_chk = QCheckBox("Chỉ cụm lệch")
        self.only_issues_chk.setAccessibleName("Lọc chỉ cụm lệch")
        self.only_issues_chk.toggled.connect(self._refresh_clip_list)
        filter_row.addWidget(self.only_issues_chk)
        self.issue_summary = QLabel("")
        self.issue_summary.setObjectName("muted")
        filter_row.addWidget(self.issue_summary)
        left_l.addLayout(filter_row)

        self.clip_model = ClipListModel(self)
        self.clip_list = QListView()
        self.clip_list.setModel(self.clip_model)
        self.clip_list.setAccessibleName("Danh sách cụm thoại")
        self.clip_list.setUniformItemSizes(True)
        self.clip_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.clip_list.setTextElideMode(Qt.ElideRight)
        self.clip_list.setStyleSheet(
            "QListView { background:rgba(255,255,255,228); color:#0f1d32; border:1px solid rgba(188,208,233,210); "
            "border-radius:14px; padding:5px; font-family:Consolas,'Segoe UI'; font-size:11px; }"
            "QListView::item { padding:4px 8px; border-radius:8px; }"
            "QListView::item:selected { background:#d6e9ff; color:#0049ad; }"
        )
        self.clip_model.textEdited.connect(self._on_list_text_edited)
        self.clip_list.clicked.connect(self._on_list_clicked)
        left_l.addWidget(self.clip_list, 1)
        top_split.addWidget(left_box)

        # Center panel: video preview + transport + mix controls
        center_box = QFrame()
        center_box.setObjectName("glassPanel")
        center_l = QVBoxLayout(center_box)
        center_l.setContentsMargins(12, 12, 12, 12)
        center_l.setSpacing(8)

        self.video_widget = VideoPreviewWidget()
        self.video_widget.setMinimumSize(360, 180)
        self.video_widget.videoSizeChanged.connect(lambda _s: self._layout_sub_overlay())
        self.playback.set_video_output(self.video_widget.sink)
        center_l.addWidget(self.video_widget, 1)

        # Subtitle overlay drawn on top of the video preview (driven by Project.subtitles).
        self.sub_overlay = SubtitleOverlayLabel("", self.video_widget)
        self.sub_overlay.setObjectName("videoSubtitle")
        self.sub_overlay.setAlignment(Qt.AlignCenter)
        self.sub_overlay.setWordWrap(True)
        self.sub_overlay.setMargin(4)
        self.sub_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.sub_overlay.setStyleSheet("QLabel#videoSubtitle { background:transparent; }")
        self.sub_overlay.set_colors(self._sub_color, self._sub_outline_color)
        self.sub_overlay.hide()
        self.video_widget.installEventFilter(self)

        compact_btn_qss = "padding:5px 8px; border-radius:12px; font-size:11.5px; min-height:16px;"
        transport = QHBoxLayout()
        transport.setSpacing(3)
        self.play_btn = QPushButton("Phát")
        self.play_btn.setObjectName("primaryButton")
        self.play_btn.setStyleSheet(compact_btn_qss)
        self.play_btn.setAccessibleName("Phát hoặc tạm dừng")
        self.play_btn.setToolTip("Phát / Tạm dừng (Space)")
        self.play_btn.clicked.connect(self.playback.toggle)
        transport.addWidget(self.play_btn)

        for lbl, slot, a11y, tip in (
            ("◀1f", lambda: self._step_frame(-1), "Lùi 1 frame", "Lùi 1 frame (←)"),
            ("1f▶", lambda: self._step_frame(1), "Tới 1 frame", "Tới 1 frame (→)"),
            ("Tách", self.split_at_playhead, "Tách clip tại playhead", "Tách clip tại playhead (S)"),
            ("Xóa", self.delete_selected, "Xóa clip đang chọn", "Xóa clip đang chọn (Delete)"),
            ("Hoàn tác", self.undo, "Hoàn tác", "Hoàn tác (Ctrl+Z)"),
            ("Làm lại", self.redo, "Làm lại", "Làm lại (Ctrl+Y)"),
            ("+M", self.add_marker, "Thêm marker", "Thêm marker tại playhead (M)"),
            ("Thêm sub", self.add_subtitle_at_playhead, "Thêm phụ đề tại playhead", "Thêm phụ đề mới tại playhead (để sửa tay chỗ sót sub)"),
            ("Nhận diện lại", self.open_redetect_dialog, "Nhận diện lại một khoảng", "Nhận diện + dịch lại chỗ sót phụ đề. Mẹo: giữ Shift và kéo trên thước thời gian để chọn khoảng trước"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("secondaryButton")
            b.setStyleSheet(compact_btn_qss)
            b.setAccessibleName(a11y)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            transport.addWidget(b)
            if lbl == "Thêm sub":
                self.add_sub_btn = b
            elif lbl == "Nhận diện lại":
                self.redetect_btn = b
            elif lbl == "Hoàn tác":
                self.undo_btn = b
            elif lbl == "Làm lại":
                self.redo_btn = b

        transport.addStretch()
        self.timecode_lbl = QLabel("00:00.000 / 00:00.000")
        self.timecode_lbl.setStyleSheet("font-family:Consolas; font-size:11px; font-weight:700; color:#13233a;")
        self.timecode_lbl.setAccessibleName("Timecode hiện tại")
        transport.addWidget(self.timecode_lbl)
        center_l.addLayout(transport)

        # Mix & edit mode strip
        mix_bar = QHBoxLayout()
        mix_bar.setSpacing(6)
        chk_qss = "QCheckBox { font-size:11px; spacing:5px; } QCheckBox::indicator { width:16px; height:16px; border-radius:5px; }"
        self.snap_chk = QCheckBox("Snap")
        self.snap_chk.setChecked(bool(self.config.get("timeline_snap", True)))
        self.snap_chk.setStyleSheet(chk_qss)
        self.snap_chk.toggled.connect(lambda v: setattr(self.canvas, "snap_enabled", v))
        mix_bar.addWidget(self.snap_chk)

        self.ripple_chk = QCheckBox("Ripple")
        self.ripple_chk.setChecked(bool(self.config.get("timeline_ripple", False)))
        self.ripple_chk.setStyleSheet(chk_qss)
        mix_bar.addWidget(self.ripple_chk)

        self.ducking_chk = QCheckBox("Duck")
        self.ducking_chk.setToolTip("Tự động giảm âm lượng audio gốc khi có lồng tiếng")
        self.ducking_chk.setStyleSheet(chk_qss)
        self.ducking_chk.toggled.connect(self._on_mix_changed)
        mix_bar.addWidget(self.ducking_chk)

        self.track_mute_chk = QCheckBox("Mute A2")
        self.track_mute_chk.setStyleSheet(chk_qss)
        self.track_mute_chk.toggled.connect(self._on_track_flags_changed)
        mix_bar.addWidget(self.track_mute_chk)

        self.track_solo_chk = QCheckBox("Solo A2")
        self.track_solo_chk.setStyleSheet(chk_qss)
        self.track_solo_chk.toggled.connect(self._on_track_flags_changed)
        mix_bar.addWidget(self.track_solo_chk)

        mix_bar.addStretch()
        a1_lbl = QLabel("Giọng gốc")
        a1_lbl.setStyleSheet("font-size:11px; font-weight:600;")
        mix_bar.addWidget(a1_lbl)
        self.a1_vol = QSlider(Qt.Horizontal)
        self.a1_vol.setRange(0, 100)
        self.a1_vol.setValue(0)
        self.a1_vol.setFixedWidth(52)
        self.a1_vol.setAccessibleName("Âm lượng giọng gốc")
        self.a1_vol.setToolTip("Âm lượng giọng gốc (A1)")
        self.a1_vol.valueChanged.connect(self._on_mix_changed)
        mix_bar.addWidget(self.a1_vol)

        music_lbl = QLabel("Nhạc")
        music_lbl.setStyleSheet("font-size:11px; font-weight:600;")
        mix_bar.addWidget(music_lbl)
        self.music_vol = QSlider(Qt.Horizontal)
        self.music_vol.setRange(0, 100)
        self.music_vol.setValue(0)
        self.music_vol.setFixedWidth(52)
        self.music_vol.setAccessibleName("Âm lượng nhạc nền")
        self.music_vol.setToolTip("Âm lượng nhạc nền đã tách")
        self.music_vol.valueChanged.connect(self._on_mix_changed)
        mix_bar.addWidget(self.music_vol)

        a2_lbl = QLabel("A2")
        a2_lbl.setStyleSheet("font-size:11px; font-weight:600;")
        mix_bar.addWidget(a2_lbl)
        self.a2_vol = QSlider(Qt.Horizontal)
        self.a2_vol.setRange(0, 200)
        self.a2_vol.setValue(100)
        self.a2_vol.setFixedWidth(52)
        self.a2_vol.setAccessibleName("Âm lượng lồng tiếng")
        self.a2_vol.setToolTip("Âm lượng giọng lồng tiếng (A2)")
        self.a2_vol.valueChanged.connect(self._on_mix_changed)
        mix_bar.addWidget(self.a2_vol)

        vspeed_lbl = QLabel("Tốc độ video")
        vspeed_lbl.setStyleSheet("font-size:11px; font-weight:600;")
        mix_bar.addWidget(vspeed_lbl)
        self.video_speed_spin = QDoubleSpinBox()
        self.video_speed_spin.setRange(0.5, 4.0)
        self.video_speed_spin.setSingleStep(0.05)
        self.video_speed_spin.setDecimals(2)
        self.video_speed_spin.setValue(1.0)
        self.video_speed_spin.setSuffix("x")
        self.video_speed_spin.setKeyboardTracking(False)
        self.video_speed_spin.setFixedWidth(96)
        # STYLESHEET toàn app đặt padding ngang tới 44px khiến QLineEdit bên trong co về 0px ở ô hẹp.
        self.video_speed_spin.setStyleSheet(
            "QDoubleSpinBox { min-height:18px; padding:2px 24px 2px 8px; border-radius:10px; font-size:11px; font-weight:600; }"
            "QDoubleSpinBox:focus { padding:1px 23px 1px 7px; }"
            "QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width:20px; margin:1px 2px 1px 0; }"
        )
        self.video_speed_spin.setAccessibleName("Tốc độ video")
        self.video_speed_spin.setToolTip(
            "Tốc độ cả video (hình + giọng gốc + nhạc nền đổi theo). Giọng lồng tiếng và phụ đề giữ nguyên vị trí."
        )
        self.video_speed_spin.valueChanged.connect(self._on_video_speed_changed)
        mix_bar.addWidget(self.video_speed_spin)
        self._video_speed_timer = QTimer(self)  # dồn nhiều lần bấm mũi tên thành MỘT lần dựng lại hình/stem
        self._video_speed_timer.setSingleShot(True)
        self._video_speed_timer.setInterval(500)
        self._video_speed_timer.timeout.connect(self._apply_video_speed)
        center_l.addLayout(mix_bar)
        top_split.addWidget(center_box)

        # Right panel: inspector
        insp_box = QFrame()
        insp_box.setObjectName("glassPanel")
        insp_outer = QVBoxLayout(insp_box)
        insp_outer.setContentsMargins(6, 6, 6, 6)
        # Cuộn khi panel thấp, thay vì để Qt ép các ô đè lên nhau.
        self.insp_scroll = QScrollArea()
        self.insp_scroll.setWidgetResizable(True)
        self.insp_scroll.setFrameShape(QFrame.NoFrame)
        self.insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.insp_scroll.viewport().setAutoFillBackground(False)
        insp_outer.addWidget(self.insp_scroll)
        insp_body = QWidget()
        insp_body.setObjectName("inspectorBody")
        insp_body.setStyleSheet(
            "#inspectorBody { background:transparent; }"
            "QAbstractSpinBox { min-height:18px; padding:3px 30px 3px 10px; border-radius:10px; }"
            "QAbstractSpinBox:focus { padding:2px 29px 2px 9px; }"
        )
        insp_l = QVBoxLayout(insp_body)
        insp_l.setContentsMargins(6, 6, 6, 6)
        insp_l.setSpacing(6)

        self.insp_header = QLabel("Chưa chọn clip")
        self.insp_header.setStyleSheet("font-weight:700;")
        insp_l.addWidget(self.insp_header)

        self.insp_warning = QLabel("")
        self.insp_warning.setWordWrap(True)
        self.insp_warning.hide()
        insp_l.addWidget(self.insp_warning)

        self.text_edit = QTextEdit()
        self.text_edit.setFixedHeight(78)
        self.text_edit.setAccessibleName("Lời đọc clip")
        self.text_edit.setStyleSheet(
            "QTextEdit { background:rgba(255,255,255,228); color:#0f1d32; border:1px solid rgba(188,208,233,210); "
            "border-radius:14px; padding:8px 10px; }"
            "QTextEdit:focus { border:2px solid #0a84ff; background:#ffffff; }"
        )
        self.text_edit.textChanged.connect(self._on_inspector_changed)
        insp_l.addWidget(self.text_edit)

        self.regen_btn = QPushButton("Tạo lại giọng")
        self.regen_btn.setObjectName("secondaryButton")
        self.regen_btn.setAccessibleName("Tạo lại giọng cho clip đang chọn")
        self.regen_btn.clicked.connect(self.regenerate_selected_voice)
        insp_l.addWidget(self.regen_btn)

        form = QFormLayout()
        form.setSpacing(6)
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0, 99999)
        self.start_spin.setDecimals(3)
        self.start_spin.setSingleStep(0.05)
        self.start_spin.valueChanged.connect(self._on_inspector_changed)

        self.target_end_lbl = QLabel("—")
        self.target_end_lbl.setObjectName("muted")

        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.25, 4.0)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setSingleStep(0.05)
        self.speed_spin.setValue(1.0)
        self.speed_spin.valueChanged.connect(self._on_inspector_changed)

        self.vol_spin = QSpinBox()
        self.vol_spin.setRange(0, 300)
        self.vol_spin.setSuffix("%")
        self.vol_spin.setValue(100)
        self.vol_spin.valueChanged.connect(self._on_inspector_changed)

        self.mute_clip_chk = QCheckBox("Tắt tiếng clip này")
        self.mute_clip_chk.toggled.connect(self._on_inspector_changed)

        self.show_sub_chk = QCheckBox("Hiện phụ đề")
        self.show_sub_chk.setAccessibleName("Hiện phụ đề trên video")
        self.show_sub_chk.setChecked(bool(self.config.get("timeline_show_sub", True)))
        self.show_sub_chk.toggled.connect(lambda _v: self._update_sub_overlay(self.playback.playhead_ms))

        form.addRow("Bắt đầu (s)", self.start_spin)
        form.addRow("Cửa sổ mục tiêu", self.target_end_lbl)
        form.addRow("Tốc độ (x)", self.speed_spin)
        form.addRow("Âm lượng", self.vol_spin)
        form.addRow("", self.mute_clip_chk)
        insp_l.addLayout(form)

        # Dedicated Subtitle (S1) inspector — never mutates Clip.target_*
        self.sub_insp_header = QLabel("Phụ đề (S1)")
        self.sub_insp_header.setStyleSheet("font-weight:700; margin-top:4px;")
        insp_l.addWidget(self.sub_insp_header)

        sub_form = QFormLayout()
        sub_form.setSpacing(6)
        self.sub_start_spin = QDoubleSpinBox()
        self.sub_start_spin.setRange(0, 99999)
        self.sub_start_spin.setDecimals(3)
        self.sub_start_spin.setSingleStep(0.05)
        self.sub_start_spin.setAccessibleName("Bắt đầu phụ đề (giây)")
        self.sub_start_spin.valueChanged.connect(self._on_sub_inspector_changed)

        self.sub_end_spin = QDoubleSpinBox()
        self.sub_end_spin.setRange(0, 99999)
        self.sub_end_spin.setDecimals(3)
        self.sub_end_spin.setSingleStep(0.05)
        self.sub_end_spin.setAccessibleName("Kết thúc phụ đề (giây)")
        self.sub_end_spin.valueChanged.connect(self._on_sub_inspector_changed)

        sub_form.addRow("Bắt đầu (s)", self.sub_start_spin)
        sub_form.addRow("Kết thúc (s)", self.sub_end_spin)
        sub_form.addRow("", self.show_sub_chk)

        # Kiểu hiển thị sub Việt (chung cho cả video, không phải dữ liệu của từng dòng): chỉ lên/xuống + cỡ chữ.
        # Dùng chung khóa config với cửa sổ xem vùng che (subtitle_margin_px / subtitle_font_size).
        self.sub_margin_spin = QSpinBox()
        self.sub_margin_spin.setRange(-240, 240)
        self.sub_margin_spin.setSingleStep(4)
        self.sub_margin_spin.setSuffix(" px")
        self.sub_margin_spin.setValue(self._sub_margin_px)
        self.sub_margin_spin.setAccessibleName("Nâng phụ đề Việt lên (px), số âm là hạ xuống")
        self.sub_margin_spin.setToolTip("Số dương: nâng sub lên; số âm: hạ xuống; 0: vị trí mặc định. Cùng giá trị với ô 'Lệch vị trí phụ đề' ở cửa sổ xem vùng che.")
        self.sub_margin_spin.valueChanged.connect(self._on_sub_style_changed)

        self.sub_fontsize_spin = QSpinBox()
        self.sub_fontsize_spin.setRange(0, 96)
        self.sub_fontsize_spin.setSpecialValueText("Tự động")
        self.sub_fontsize_spin.setValue(self._sub_font_size)
        self.sub_fontsize_spin.setAccessibleName("Cỡ chữ phụ đề Việt (0 là tự động)")
        self.sub_fontsize_spin.setToolTip("0 = tự động theo độ phân giải video. Cùng giá trị với ô 'Cỡ chữ' ở cửa sổ xem vùng che.")
        self.sub_fontsize_spin.valueChanged.connect(self._on_sub_style_changed)

        self.sub_style_reset_btn = QPushButton("Đặt lại vị trí && cỡ chữ")
        self.sub_style_reset_btn.setAccessibleName("Đặt lại vị trí và cỡ chữ phụ đề")
        self.sub_style_reset_btn.clicked.connect(self._reset_sub_style)

        sub_form.addRow("Nâng sub lên", self.sub_margin_spin)
        sub_form.addRow("Cỡ chữ", self.sub_fontsize_spin)
        sub_form.addRow("", self.sub_style_reset_btn)
        self.burn_sub_check = QCheckBox("Ghi phụ đề Việt vào video xuất")
        self.burn_sub_check.setChecked(bool(self.config.get("burn_sub", False)))
        self.burn_sub_check.setToolTip("Tắt: video xuất không có chữ, chỉnh vị trí/cỡ sub không ảnh hưởng file video.")
        self.burn_sub_check.toggled.connect(self._on_burn_sub_toggled)
        sub_form.addRow(self.burn_sub_check)
        self.real_frame_btn = QPushButton("Khung thật")
        self.real_frame_btn.setToolTip("Dựng khung tại vị trí đang dừng bằng FFmpeg, đúng như video xuất.")
        self.real_frame_btn.clicked.connect(self.show_real_frame)
        sub_form.addRow(self.real_frame_btn)
        self._real_frame_dialog: Optional[QDialog] = None
        self._real_frame_label: Optional[QLabel] = None
        self._export_verify_ms = 0
        self._export_summary = "Đã xuất"
        insp_l.addLayout(sub_form)

        # Vùng che sub gốc (U5e-2): chỉ chỉnh được khi video nền CHƯA che (sẽ che lúc Xuất).
        # Chỉ bấm "Áp dụng" mới ghi render_meta.json, không ghi theo từng lần gõ.
        self.cover_group = QGroupBox("Vùng che sub gốc (che lúc Xuất)")
        cover_form = QFormLayout(self.cover_group)
        cover_form.setSpacing(6)
        self.cover_mode_combo = QComboBox()
        for label, mode in (("Làm mờ", "blur"), ("Bôi đen", "blackbar"), ("Không che", "none")):
            self.cover_mode_combo.addItem(label, mode)
        self.cover_mode_combo.setAccessibleName("Kiểu che sub gốc")
        self.cover_bottom_spin = self._make_percent_spin("Dải che: cách đáy video (%)")
        self.cover_height_spin = self._make_percent_spin("Dải che: độ cao (%)")
        self.cover_box_chk = QCheckBox("Ô đen che logo ở mép trên")
        self.cover_box_left_spin = self._make_percent_spin("Ô đen: cách mép trái (%)")
        self.cover_box_width_spin = self._make_percent_spin("Ô đen: độ rộng (%)")
        self.cover_box_height_spin = self._make_percent_spin("Ô đen: độ cao (%)")
        self.cover_box_text_edit = QLineEdit()
        self.cover_box_text_edit.setAccessibleName("Chữ trên ô đen")
        self.cover_apply_btn = QPushButton("Áp dụng vùng che")
        self.cover_apply_btn.setToolTip("Lưu vùng che; video chỉ được che thật khi bấm Xuất. Bấm 'Khung thật' để xem trước.")
        self.cover_apply_btn.clicked.connect(self._apply_cover_edit)
        # U9: đổi ô nào cũng cập nhật khung xem và lưu sau một nhịp ngắn, không bắt bấm nút.
        self._cover_guard = False
        self._cover_blur_power: int | None = None
        self._cover_timer = QTimer(self)
        self._cover_timer.setSingleShot(True)
        self._cover_timer.setInterval(300)
        self._cover_timer.timeout.connect(self._flush_cover_edit)
        for signal in (self.cover_mode_combo.currentIndexChanged, self.cover_bottom_spin.valueChanged,
                       self.cover_height_spin.valueChanged, self.cover_box_chk.toggled,
                       self.cover_box_left_spin.valueChanged, self.cover_box_width_spin.valueChanged,
                       self.cover_box_height_spin.valueChanged, self.cover_box_text_edit.textChanged):
            signal.connect(lambda *_: self._schedule_cover_edit())
        self.cover_note = QLabel("Tải timeline để chỉnh vùng che.")
        self.cover_note.setObjectName("muted")
        self.cover_note.setWordWrap(True)
        cover_form.addRow("Kiểu che", self.cover_mode_combo)
        cover_form.addRow("Cách đáy", self.cover_bottom_spin)
        cover_form.addRow("Độ cao dải", self.cover_height_spin)
        cover_form.addRow(self.cover_box_chk)
        cover_form.addRow("Ô đen: trái", self.cover_box_left_spin)
        cover_form.addRow("Ô đen: rộng", self.cover_box_width_spin)
        cover_form.addRow("Ô đen: cao", self.cover_box_height_spin)
        cover_form.addRow("Chữ trên ô", self.cover_box_text_edit)
        cover_form.addRow(self.cover_apply_btn)
        cover_form.addRow(self.cover_note)
        self.cover_group.setEnabled(False)
        insp_l.addWidget(self.cover_group)

        self.sub_text_edit = QPlainTextEdit()
        self.sub_text_edit.setFixedHeight(64)
        self.sub_text_edit.setAccessibleName("Nội dung phụ đề")
        self.sub_text_edit.setPlaceholderText("Nội dung phụ đề S1…")
        self.sub_text_edit.setStyleSheet(
            "QPlainTextEdit { background:rgba(255,255,255,228); color:#0f1d32; border:1px solid rgba(188,208,233,210); "
            "border-radius:14px; padding:6px 10px; }"
            "QPlainTextEdit:focus { border:2px solid #0a84ff; background:#ffffff; }"
        )
        self.sub_text_edit.textChanged.connect(self._on_sub_inspector_changed)
        insp_l.addWidget(self.sub_text_edit)
        self._insp_layout = insp_l
        insp_l.addStretch()
        self.insp_scroll.setWidget(insp_body)
        insp_body.setAutoFillBackground(False)  # setWidget() tự bật nền đục
        top_split.addWidget(insp_box)
        top_split.setSizes([205, 650, 250])

        # Bottom multi-track timeline container
        bottom_box = QFrame()
        bottom_box.setStyleSheet("background:#0d1522; border-radius:20px; border:1px solid rgba(255,255,255,36);")
        bottom_l = QVBoxLayout(bottom_box)
        bottom_l.setContentsMargins(6, 6, 6, 8)
        bottom_l.setSpacing(4)

        self.canvas = TimelineCanvas()
        self.canvas.snap_enabled = self.snap_chk.isChecked()
        self.canvas.setAccessibleName("Canvas timeline đa track")
        bottom_l.addWidget(self.canvas, 1)

        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(8, 0, 8, 0)
        self.h_scroll = QScrollBar(Qt.Horizontal)
        self.h_scroll.setRange(0, 0)
        self.h_scroll.valueChanged.connect(self.canvas.set_scroll_ms)
        nav_row.addWidget(self.h_scroll, 1)

        zoom_lbl = QLabel("Zoom:")
        zoom_lbl.setStyleSheet("color:#9eb2cb; font-size:11px;")
        nav_row.addWidget(zoom_lbl)
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(8, 800)
        self.zoom_slider.setValue(90)
        self.zoom_slider.setFixedWidth(110)
        self.zoom_slider.valueChanged.connect(lambda v: self.canvas.set_zoom(v / 1000.0))
        nav_row.addWidget(self.zoom_slider)
        bottom_l.addLayout(nav_row)

        main_split = QSplitter(Qt.Vertical)
        main_split.setChildrenCollapsible(False)
        main_split.setHandleWidth(10)
        main_split.setStyleSheet("QSplitter::handle { background:transparent; }")
        main_split.addWidget(top_split)
        main_split.addWidget(bottom_box)
        main_split.setSizes([340, 280])
        root.addWidget(main_split, 1)

        # Wire canvas & playback signals
        self.canvas.selectionChanged.connect(self._on_canvas_selection)
        self.canvas.subSelectionChanged.connect(self._on_canvas_sub_selection)
        self.canvas.playheadScrubbed.connect(self._on_canvas_scrub)
        self.canvas.rangeSelected.connect(self._on_canvas_range)
        self.canvas.zoomChanged.connect(self._sync_zoom_controls)
        self.canvas.scrollRequested.connect(self._sync_scrollbar)
        self.canvas.clipsMoveCommitted.connect(self._commit_move)
        self.canvas.clipTrimCommitted.connect(self._commit_trim)
        self.canvas.liveClipUpdated.connect(self._on_live_clip_drag)
        self.canvas.subsMoveCommitted.connect(self._commit_sub_move)
        self.canvas.subTrimCommitted.connect(self._commit_sub_trim)
        self.canvas.liveSubUpdated.connect(self._on_live_sub_drag)

        self.playback.positionChanged.connect(self._on_playback_pos)
        self.playback.stateChanged.connect(lambda playing: self.play_btn.setText("Tạm dừng" if playing else "Phát"))

        self._on_command_stack_changed()

    def add_inspector_section(self, widget: QWidget) -> None:
        """Thêm một nhóm thiết lập do cửa sổ chính quản lý vào cuối cột bên phải."""
        self._insp_layout.insertWidget(self._insp_layout.count() - 1, widget)
        self._app_sections.append(widget)

    def _bind_shortcuts(self) -> None:
        bindings = (
            ("Space", self._shortcut_play_toggle),
            ("S", self.split_at_playhead),
            ("Delete", self.delete_selected),
            ("Ctrl+Z", self.undo),
            ("Ctrl+Y", self.redo),
            ("Ctrl+Shift+Z", self.redo),
            ("M", self.add_marker),
            ("Left", lambda: self._step_frame(-1)),
            ("Right", lambda: self._step_frame(1)),
        )
        for key, fn in bindings:
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    def _shortcut_play_toggle(self) -> None:
        if isinstance(self.focusWidget(), (QTextEdit, QPlainTextEdit)):
            return
        self.playback.toggle()

    def _set_status(self, text: str) -> None:
        self.status.setText(text)
        self.statusChanged.emit(text)

    def _log_redetect(self, text: str, level: str = "INFO") -> None:
        """Y3c: ghi 'Nhận diện lại' vào Nhật ký (giao diện) và logger để biết AI/model/Whisper nào đã chạy."""
        line = f"[{level}] Nhận diện lại: {text}"
        getattr(logger, "error" if level == "ERROR" else "info")(line)
        self.logMessage.emit(line)

    def _on_redetect_progress(self, text: str) -> None:
        self._set_status(text)
        self._log_redetect(text)

    def _store_live_edits(self) -> None:
        """Bản dở: lưu NGAY chỉnh sửa ra file riêng (bản dở mới có thể tới bất kỳ lúc nào)."""
        if not self.project or not self.output_dir:
            return
        try:
            save_edits(self.output_dir, diff_edits(self._live_base, self.project.to_dict()))
        except OSError as exc:
            logger.warning("Không lưu được chỉnh sửa trong %s", self.output_dir, exc_info=True)
            self._set_status(f"Không lưu được chỉnh sửa: {exc}")

    def _mark_dirty(self) -> None:
        if self._read_only:
            self._store_live_edits()
            return
        self._dirty = True
        self._autosave_timer.start()
        self._set_status("Chưa lưu…")

    def _autosave(self) -> None:
        if self._dirty and self.project and self.path and not self._read_only:
            save_project(self.project, self.path)
            self._dirty = False
            self._set_status("Auto saved")

    def flush_pending(self) -> None:
        """Ghi NGAY mọi chỉnh sửa còn chờ timer (autosave 1,2s, vùng che 0,3s); gọi khi đóng app."""
        if self._cover_timer.isActive():
            self._flush_cover_edit()
        self._autosave_timer.stop()
        if self._dirty and self.project and self.path and not self._read_only:
            try:
                save_project(self.project, self.path)
            except OSError as exc:
                logger.warning("Không lưu được timeline khi đóng: %s", self.path, exc_info=True)
                self._set_status(f"Không lưu được chỉnh sửa: {exc}")
                return
            self._dirty = False

    def _on_command_stack_changed(self) -> None:
        self.undo_btn.setEnabled(self.commands.can_undo)
        self.redo_btn.setEnabled(self.commands.can_redo)
        self._update_sub_overlay(self.playback.playhead_ms)

    # --- Load / Save / Export ---
    def load(self) -> None:
        """Load the latest timeline (silent on failure: also called on tab switch)."""
        self._load(notify=False)

    def load_after_processing(self, output_dir: str) -> bool:
        """Nạp timeline mà lượt xử lý vừa tạo; trả False nếu lượt đó không tạo timeline."""
        target, save_first = plan_timeline_reload(output_dir, self.path)
        if target is None:
            return False
        self._autosave_timer.stop()
        if save_first and self._dirty and self.project and not self._read_only:
            try:
                save_project(self.project, self.path)
            except OSError:
                logger.warning("Không lưu được timeline đang mở: %s", self.path, exc_info=True)
        self._dirty = False
        self.playback.pause()
        self.load_path(target)
        return True

    def on_partial_timeline(self, path: str, done: int, total: int) -> None:
        """Có bản timeline dở mới (đang tạo giọng): nạp để xem + nghe thử.

        Lượt xử lý đang chạy là việc người dùng vừa yêu cầu nên nó thay timeline đang mở (giống
        ``load_after_processing``): chỉnh sửa chưa lưu của timeline cũ được lưu vào đúng file cũ trước.
        Không nạp lại khi đang phát (sẽ ngắt tiếng); lần báo kế tiếp sẽ bắt kịp.
        """
        target = Path(path)
        if not target.exists():
            return
        if not self.playback.playing and not self.canvas.is_dragging:
            position = int(self.playback.playhead_ms)
            same_run = self._read_only and self.path is not None and Path(self.path) == target
            selected = set(self.canvas.selected_ids) if same_run else set()
            self._autosave_timer.stop()
            # Cùng thư mục = chính timeline mà lượt này đang ghi lại: bản trong bộ nhớ đã cũ, lưu sẽ đè kết quả mới.
            same_folder = self.path is not None and Path(self.path).resolve().parent == target.resolve().parent
            if self._dirty and self.project and self.path and not self._read_only and not same_folder:
                try:
                    save_project(self.project, self.path)
                except OSError:
                    logger.warning("Không lưu được timeline đang mở: %s", self.path, exc_info=True)
            self._dirty = False
            self.load_path(target)
            if self.project is not None:
                self.playback.seek(min(position, self.duration_ms))
                kept = [cid for cid in selected if self.project.dub_track.clip_by_id(cid)]
                if kept:
                    self.canvas.selected_ids = set(kept)
                    self._populate_inspector(self.project.dub_track.clip_by_id(kept[0]))
        if self._read_only and self._subs_open:
            self._set_status("Đang xử lý · sửa được phụ đề; chỉnh sửa áp dụng khi chạy tới bước xuất SRT")
        elif self._read_only:
            self._set_status(f"Đang tạo giọng {done}/{total} · chỉnh được câu đã có giọng" if done
                             else "Đang xử lý · xem trước video và phụ đề, chưa chỉnh được")

    def _on_load_clicked(self) -> None:
        """Handler of the "Tải" button: same as load() but tells the user why it failed."""
        self._load(notify=True)

    def _load(self, notify: bool) -> None:
        root = Path(__file__).resolve().parents[2] / "output"
        output_dir = resolve_latest_srt_output(self.config.get("last_render_dir", ""), root)
        lookup = locate_dub_timeline(output_dir, root)
        if not lookup.found:
            self._report_missing_timeline(lookup.short, lookup.message, lookup.searched, notify)
            return
        self.load_path(lookup.path)

    def _report_missing_timeline(self, short: str, message: str, searched: Path | None, notify: bool) -> None:
        # Header has little room: keep the status short, full text goes to tooltip/dialog/log.
        logger.warning("Không tải được timeline: %s (đường dẫn đã tìm: %s)", message.splitlines()[0], searched)
        self._set_status(short)
        self.status.setToolTip(message)
        if notify:
            QMessageBox.information(self, "Chưa có timeline lồng tiếng", message)

    def load_path(self, path: Path) -> None:
        if self._cover_timer.isActive():  # còn chỉnh vùng che chưa lưu của project đang mở
            self._flush_cover_edit()
        try:
            if self._prep_worker:
                self._prep_worker.cancel()
            project, migrated = load_project(path, backup_v1=True)
            read_only = path.name == PARTIAL_FILENAME
            live_base: dict = {}
            locked_subs: set[int] = set()
            edits = load_edits(path.parent)
            subs_open = read_only and subtitle_edits_open(path.parent, bool(project.dub_track.clips))
            if read_only:
                live_base = project.to_dict()
                if not subs_open:  # U11: bản xem trước thì phụ đề sửa được; có giọng/đã khoá thì khoá phụ đề chưa có giọng
                    locked_subs = {s.id for s in project.subtitles if s.clip_id is None}
                if edits:
                    project = Project.from_dict(apply_edits(live_base, edits))
                project.dub_track.id_floor = 1_000_000
            elif edits and path.name == TIMELINE_FILENAME and not (path.parent / PARTIAL_FILENAME).exists():
                # Lượt lồng tiếng đã xong: nhập nốt chỉnh sửa vào bản thật rồi bỏ file chỉnh sửa.
                project = Project.from_dict(apply_edits(project.to_dict(), edits))
                save_project(project, path)
                (path.parent / EDITS_FILENAME).unlink(missing_ok=True)
            self.project = project
            self.path = path
            self._read_only = read_only
            self._live_base = live_base
            self._subs_open = subs_open
            self.canvas.locked_sub_ids = locked_subs
            self.commands.guard = (
                (lambda: [s.to_dict() for s in project.subtitles if s.id in locked_subs]) if locked_subs else None
            )
            self.output_dir = path.parent
            self.video = self.output_dir / project.video if project.video else None
            # Z4: có chỉnh tốc độ tay -> phát/chuẩn bị `video_goc.*` ở tốc độ đó (video nền đã nướng tốc độ cũ).
            self._video_plan = plan_video_source(self.output_dir, self.video, project.video_speed)
            play_video = self._video_plan.path
            video_dur_ms = int(round(probe_duration(play_video) * 1000)) if play_video and play_video.exists() else 0
            if self._video_plan.overridden:
                video_dur_ms = timeline_duration_ms(video_dur_ms, self._video_plan.speed)
            self.duration_ms = project.duration_ms(video_dur_ms)
            self.commands.clear()
            self._dirty = False

            self._render_meta = load_render_meta(str(self.output_dir))
            self._probed_video_dims = None
            self.video_widget.clear_frame()
            if play_video and play_video.exists():
                try:
                    vw, vh = get_dims(play_video)
                    self._probed_video_dims = (vw, vh)
                    self.video_widget.set_video_dimensions(vw, vh)
                except Exception:
                    pass
            else:
                meta_size = resolve_source_video_size(self._render_meta, None)
                if meta_size:
                    self.video_widget.set_video_dimensions(*meta_size)
            self.video_widget.set_cover_regions(
                cover_preview_regions(self._render_meta, self._probed_video_dims), self._probed_video_dims or (0, 0),
                str(self._render_meta.get("top_box_text") or ""),
            )
            self._sync_cover_form()

            vocals_wav = self.output_dir / "audio_giong_noi.wav"
            music_wav = self.output_dir / "audio_nhac_nen.wav"
            has_music = music_wav.exists() and music_wav.stat().st_size > 44
            self.music_vol.setToolTip(
                "Âm lượng nhạc nền đã tách (audio_nhac_nen.wav)"
                if has_music
                else "Chưa có file nhạc nền tách riêng (audio_nhac_nen.wav)"
            )

            # Sync mix sliders without triggering dirty
            self._inspector_guard = True
            self.a1_vol.setValue(int(round(project.source_volume * 100)))
            self.music_vol.setValue(int(round(project.music_volume * 100)))
            self.a2_vol.setValue(int(round(project.dub_volume * 100)))
            self.ducking_chk.setChecked(project.ducking)
            self.track_mute_chk.setChecked(project.dub_track.mute)
            self.track_solo_chk.setChecked(project.dub_track.solo)
            self.video_speed_spin.setValue(resolve_video_speed(project.video_speed, self._render_meta))
            self._inspector_guard = False
            self._video_speed_timer.stop()
            self._refresh_video_speed_enabled()

            cache_dir = self.output_dir / "_timeline_cache"
            dub_dir = self.output_dir / "dub_segments"
            self.mixer = TimelineAudioMixer(
                project,
                dub_dir,
                cache_dir,
                sample_rate=self.playback.sample_rate,
                channels=self.playback.channels,
            )
            initial_video = get_cached_proxy_path(play_video, cache_dir) or play_video
            self.playback.load_media(initial_video, self.mixer, self.duration_ms, self._video_plan.speed)
            self.canvas.clear_range()  # vùng chọn thuộc timeline cũ
            self.canvas.set_project(project, self.duration_ms)
            self._sync_zoom_controls(self.canvas.zoom)
            self._refresh_clip_list()

            clips = project.dub_track.clips
            if clips:
                self.canvas.selected_ids = {clips[0].id}
                self._populate_inspector(clips[0])
                self.playback.seek(clips[0].start_ms)
            elif project.subtitles:
                self.canvas.selected_sub_ids = {project.subtitles[0].id}
                self._populate_inspector(None, project.subtitles[0])
                self.playback.seek(project.subtitles[0].start_ms)
            self._update_sub_overlay(self.playback.playhead_ms)

            note = " (đã migrate v1→v2 & sao lưu .bak)" if migrated else ""
            self._apply_read_only_state()
            if self._subs_open:
                self._set_status("Bản xem trước · sửa được phụ đề; lồng tiếng sẽ dùng bản đã sửa")
            elif self._read_only:
                self._set_status(f"Bản đang tạo giọng · chỉnh được {len(clips)} câu đã có giọng")
            else:
                self._set_status(f"Đã tải {len(clips)} clip{note}")

            self._start_prep_worker()
        except Exception as exc:
            self._set_status(f"Lỗi tải: {exc}")

    def _start_prep_worker(self, need_scenes: bool | None = None) -> None:
        """Chuẩn bị proxy/sóng/stem cho ``self._video_plan`` (dùng khi nạp và khi đổi tốc độ video)."""
        project, out = self.project, self.output_dir
        if project is None or out is None:
            return
        plan = self._video_plan
        raw_names = [c.raw_audio for c in project.dub_track.clips if c.raw_audio]
        self._prep_worker = MediaPrepWorker(
            plan.path or Path(""),
            out / "dub_segments",
            out / "_timeline_cache",
            raw_names,
            need_scenes=(not bool(project.scene_cuts)) if need_scenes is None else need_scenes,
            vocals_path=out / "audio_giong_noi.wav",
            music_path=out / "audio_nhac_nen.wav",
            # Thiếu video_goc thì không co giãn stem (hình giữ nguyên) để âm thanh không lệch hình.
            video_speed=project.video_speed if plan.overridden else None,
            scene_speed=plan.speed,
        )
        self._prep_worker.status.connect(self._set_status)
        self._prep_worker.ready.connect(self._on_media_ready)
        self._prep_worker.scenesReady.connect(self._on_scenes_ready)
        self._prep_worker.failed.connect(self._on_media_failed)
        self._prep_worker.start()

    def _refresh_video_speed_enabled(self) -> None:
        """Bật/tắt ô tốc độ video theo điều kiện dựng lại từ video gốc (xem ``speed_control_state``)."""
        enabled, reason = speed_control_state(
            find_original_video(self.output_dir) is not None,
            cover_at_export_enabled(self._render_meta),
        )
        self.video_speed_spin.setEnabled(enabled)
        self.video_speed_spin.setToolTip(
            "Tốc độ cả video (hình + giọng gốc + nhạc nền đổi theo). Giọng lồng tiếng và phụ đề giữ nguyên vị trí."
            if enabled
            else reason
        )

    def _on_video_speed_changed(self, value: float) -> None:
        if self._inspector_guard or not self.project:
            return
        self.project.video_speed = clamp_video_speed(value)
        self._mark_dirty()  # bản dở/xem trước: lưu chênh lệch ra file riêng (live_edits)
        self._video_speed_timer.start()

    def _apply_video_speed(self) -> None:
        """Dựng lại hình + stem theo ``project.video_speed`` mà KHÔNG nạp lại file (giữ undo, chọn, vị trí)."""
        project, out = self.project, self.output_dir
        if project is None or out is None or self.mixer is None:
            return
        if self._prep_worker is not None:
            self._prep_worker.cancel()
        position = int(self.playback.playhead_ms)
        self.playback.pause()
        plan = plan_video_source(out, self.video, project.video_speed)
        self._video_plan = plan
        play_video = plan.path
        video_dur_ms = int(round(probe_duration(play_video) * 1000)) if play_video and play_video.exists() else 0
        if plan.overridden:
            video_dur_ms = timeline_duration_ms(video_dur_ms, plan.speed)
        self.duration_ms = project.duration_ms(video_dur_ms)
        project.scene_cuts = []  # mốc cắt cảnh cũ ở trục thời gian của tốc độ trước: tính lại
        self.canvas.a1_peaks = None
        self.canvas.peaks_loading = True
        self.mixer.source_audio = None  # tới khi stem co giãn xong, tránh phát giọng gốc lệch tốc độ
        self.mixer.music_audio = None
        cache_dir = out / "_timeline_cache"
        initial_video = get_cached_proxy_path(play_video, cache_dir) or play_video
        self.playback.load_media(initial_video, self.mixer, self.duration_ms, plan.speed)
        self.canvas.set_project(project, self.duration_ms)
        self.playback.seek(min(position, self.duration_ms))
        self._update_sub_overlay(self.playback.playhead_ms)
        if plan.reason == "missing_original":
            self._set_status("Không có video_goc.*: giữ nguyên hình, không đổi tốc độ được")
        self._start_prep_worker(need_scenes=True)
        self.canvas.update()

    def _on_media_ready(self, payload: dict[str, Any]) -> None:
        if not self.project:
            return
        self.canvas.a1_peaks = payload.get("a1_peaks")
        self.canvas.peaks_loading = False
        self.canvas.clip_peaks = payload.get("clip_peaks") or {}
        cuts = payload.get("scene_cuts") or []
        if cuts and not self.project.scene_cuts:
            self.project.scene_cuts = cuts
            if self.path and not self._read_only:
                save_project(self.project, self.path)
        if self.mixer is not None:
            self.mixer.source_audio = payload.get("a1_mm")
            self.mixer.music_audio = payload.get("music_mm")
        proxy = payload.get("proxy")
        if (
            proxy
            and Path(proxy).exists()
            and self.mixer is not None
            and not self.playback.playing
            and self.playback.current_source != Path(proxy).resolve()
        ):
            cur_pos = self.playback.playhead_ms
            self.playback.load_media(proxy, self.mixer, self.duration_ms, self._video_plan.speed)
            self.playback.seek(cur_pos)
        self.canvas.update()
        self._set_status("Sẵn sàng phát đồng bộ")

    def _on_media_failed(self) -> None:
        self.canvas.peaks_loading = False
        self.canvas.update()

    def _on_scenes_ready(self, scenes: list[int]) -> None:
        if not self.project or not scenes or self.project.scene_cuts:
            return
        self.project.scene_cuts = scenes
        if self.path and not self._read_only:
            save_project(self.project, self.path)
        self.canvas.update()

    def save(self) -> None:
        if not self.project or not self.path:
            return self._set_status("Hãy tải timeline")
        if self._read_only:
            self._store_live_edits()
            return self._set_status("Đã lưu chỉnh sửa; sẽ gộp khi tạo giọng xong")
        save_project(self.project, self.path)
        self._dirty = False
        self._autosave_timer.stop()
        self._set_status("Auto saved")

    def export(self) -> None:
        if self._cover_timer.isActive():
            self._flush_cover_edit()
        if self._read_only:
            return self._set_status("Chờ tạo giọng xong mới Xuất được")
        if not self.project or not self.output_dir or not self.video or not self.video.exists():
            return self._set_status("Hãy tải timeline có video nguồn")
        self.save()
        self.export_btn.setEnabled(False)
        self._set_status("Đang xuất video & SRT khớp timeline…")
        cover_meta = load_render_meta(str(self.output_dir))
        self._export_verify_ms = pick_verify_time_ms(self.project.subtitles, int(self.playback.playhead_ms))
        self._export_worker = ExportWorker(
            self.video,
            self.output_dir,
            self.project,
            burn_sub=self.burn_sub_check.isChecked(),
            cover_meta=cover_meta,
            subtitle_font_scale=self._sub_font_scale,
            subtitle_font_size=self._sub_font_size,
            subtitle_margin_px=self._sub_margin_px,
        )
        self._export_worker.log.connect(self._set_status)
        self._export_worker.done.connect(self._on_export_done)
        self._export_worker.failed.connect(self._on_export_failed)
        self._export_worker.start()

    def show_real_frame(self) -> None:
        if not self.project or not self.output_dir or not self.video or not self.video.exists():
            return self._set_status("Hãy tải timeline có video nguồn")
        self.playback.pause()
        ms = int(self.playback.playhead_ms)
        self.real_frame_btn.setEnabled(False)
        self._set_status("Đang dựng khung thật…")
        self._real_frame_worker = RealFrameWorker(
            self.video,
            ms / 1000.0,
            subtitle_at(self.project.subtitles, ms) or "",
            self.output_dir / "_timeline_cache",
            self.burn_sub_check.isChecked(),
            load_render_meta(str(self.output_dir)),
            font_scale=self._sub_font_scale,
            font_size_override=self._sub_font_size,
            margin_offset=self._sub_margin_px,
        )
        self._real_frame_worker.done.connect(self._on_real_frame_done)
        self._real_frame_worker.failed.connect(self._on_real_frame_failed)
        self._real_frame_worker.start()

    def _on_real_frame_done(self, path: str) -> None:
        self.real_frame_btn.setEnabled(True)
        self._show_frame_dialog(path, "Khung thật (như video xuất)")
        self._set_status("Đã dựng khung thật")

    def _show_frame_dialog(self, path: str, title: str) -> None:
        if self._real_frame_dialog is None:
            self._real_frame_dialog = QDialog(self)
            self._real_frame_label = QLabel()
            self._real_frame_label.setAlignment(Qt.AlignCenter)
            QVBoxLayout(self._real_frame_dialog).addWidget(self._real_frame_label)
        self._real_frame_dialog.setWindowTitle(title)
        pixmap = QPixmap(path)
        self._real_frame_label.setPixmap(pixmap.scaled(960, 720, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self._real_frame_dialog.adjustSize()
        self._real_frame_dialog.show()
        self._real_frame_dialog.raise_()

    def _on_real_frame_failed(self, err: str) -> None:
        self.real_frame_btn.setEnabled(True)
        self._set_status(f"Không dựng được khung thật: {err}")

    def _on_export_done(self, result: dict) -> None:
        self.export_btn.setEnabled(not self._read_only)
        vid = result.get("dub_video")
        srt = result.get("dub_srt")
        burned = result.get("burned_video")
        names = " + ".join(p.name for p in (vid, srt, burned) if p)
        self._export_summary = f"Đã xuất {names}"
        self._set_status(self._export_summary)
        if burned and self.output_dir:
            self._exported_frame_worker = ExportedFrameWorker(
                burned, self._export_verify_ms / 1000.0, self.output_dir / "_timeline_cache"
            )
            self._exported_frame_worker.done.connect(self._on_exported_frame_done)
            self._exported_frame_worker.failed.connect(self._on_exported_frame_failed)
            self._exported_frame_worker.start()

    def _on_exported_frame_done(self, path: str) -> None:
        seconds = self._export_verify_ms / 1000.0
        self._show_frame_dialog(path, f"Khung từ file đã xuất (giây {seconds:.2f})")

    def _on_exported_frame_failed(self, err: str) -> None:
        self._set_status(f"{self._export_summary}. Không lấy được khung để soi lại: {err}")

    def _on_export_failed(self, err: str) -> None:
        self.export_btn.setEnabled(not self._read_only)
        self._set_status(f"Xuất lỗi: {err}")

    # --- Editing Actions (all through CommandStack) ---
    def _selected_clips(self) -> list[Clip]:
        if not self.project:
            return []
        return [c for c in self.project.dub_track.clips if c.id in self.canvas.selected_ids]

    def _primary_selected(self) -> Clip | None:
        sel = self._selected_clips()
        return sel[0] if sel else None

    def _selected_subtitles(self) -> list[SubtitleItem]:
        if not self.project:
            return []
        return [s for s in self.project.subtitles if s.id in self.canvas.selected_sub_ids]

    def _active_subtitle(self) -> SubtitleItem | None:
        subs = self._selected_subtitles()
        if subs:
            return subs[0]
        clip = self._primary_selected()
        if clip and self.project:
            return self.project.subtitle_for_clip(clip.id)
        return None

    def _commit_move(self, clip_ids: list[int], delta_ms: int) -> None:
        if not self.project or delta_ms == 0:
            return
        cmd = make_move_clips_command(self.project.dub_track, clip_ids, delta_ms, ripple=self.ripple_chk.isChecked())
        self.commands.execute(cmd)
        self._after_model_edit()

    def _commit_trim(self, cid: int, s0: int, ti0: int, to0: int, ns: int, nti: int, nto: int) -> None:
        if not self.project:
            return
        clip = self.project.dub_track.clip_by_id(cid)
        if not clip:
            return
        cmd = make_trim_clip_command(clip, s0, ti0, to0, ns, nti, nto)
        self.commands.execute(cmd)
        self._after_model_edit()

    def _commit_sub_move(self, sub_ids: list[int], delta_ms: int) -> None:
        if not self.project or delta_ms == 0:
            return
        cmd = make_move_subtitles_command(self.project, sub_ids, delta_ms, ripple=self.ripple_chk.isChecked())
        self.commands.execute(cmd)
        self._after_model_edit()

    def _commit_sub_trim(self, sid: int, s0: int, e0: int, ns: int, ne: int) -> None:
        if not self.project:
            return
        sub = self.project.subtitle_by_id(sid)
        if not sub:
            return
        cmd = make_trim_subtitle_command(self.project, sub, ns, ne)
        self.commands.execute(cmd)
        self._after_model_edit()

    def split_at_playhead(self) -> None:
        if not self.project:
            return
        if self.canvas.selected_sub_ids:
            sub = self._selected_subtitles()[0]
            cmd = make_split_subtitle_command(self.project, sub.id, self.playback.playhead_ms)
            if not cmd:
                return self._set_status("Playhead quá sát mép phụ đề")
            self.commands.execute(cmd)
            self._after_model_edit()
            return self._set_status(f"Đã tách phụ đề #{sub.id}")
        target = self._primary_selected()
        if not target:
            for c in self.project.dub_track.clips:
                if c.start_ms < self.playback.playhead_ms < c.end_ms:
                    target = c
                    break
        if not target:
            return self._set_status("Đặt playhead vào giữa clip để tách")
        cmd = make_split_clip_command(self.project.dub_track, target.id, self.playback.playhead_ms)
        if not cmd:
            return self._set_status("Playhead quá sát mép clip")
        self.commands.execute(cmd)
        self._after_model_edit()
        self._set_status(f"Đã tách clip #{target.id}")

    def delete_selected(self) -> None:
        if not self.project:
            return
        if self.canvas.selected_sub_ids:
            cmd = make_delete_subtitles_command(self.project, self.canvas.selected_sub_ids)
            if not cmd:
                return
            self.commands.execute(cmd)
            self.canvas.selected_sub_ids.clear()
            self._after_model_edit()
            return
        if not self.canvas.selected_ids:
            return
        cmd = make_delete_clips_command(self.project.dub_track, self.canvas.selected_ids)
        if not cmd:
            return
        self.commands.execute(cmd)
        self.canvas.selected_ids.clear()
        self._after_model_edit()

    def autofit_all(self) -> None:
        if not self.project:
            return
        res_holder = []
        cmd = make_autofit_command(self.project.dub_track, max_speed=SPEED_MAX_SAFE, borrow_gap=True, result_out=res_holder)
        self.commands.execute(cmd)
        self._after_model_edit()
        res = res_holder[0]
        red_str = ", ".join(f"#{cid}" for cid in res.red_clip_ids[:8])
        extra = f" · còn {len(res.red_clip_ids)} clip đỏ ({red_str})" if res.red_clip_ids else " · tất cả đã vừa!"
        self._set_status(f"Auto-fit xong ({res.fitted_count} vừa, {res.borrowed_count} mượn khoảng trống{extra})")

    def _pack_anchor_id(self) -> int | None:
        """Clip làm mốc cho 'Dồn giọng': clip đang chọn (nhiều clip thì clip đứng cuối); không chọn thì clip ngay trước playhead."""
        if not self.project:
            return None
        selected = self._selected_clips()
        if selected:
            return max(selected, key=lambda c: (c.start_ms, c.id)).id
        before = [c for c in self.project.dub_track.clips if c.start_ms <= self.playback.playhead_ms]
        if before:
            return max(before, key=lambda c: (c.start_ms, c.id)).id
        return None

    def pack_voices_left(self) -> None:
        if not self.project or not self.project.dub_track.clips:
            return
        anchor_id = self._pack_anchor_id()
        res_holder = []
        cmd = make_pack_left_command(self.project.dub_track, anchor_id, result_out=res_holder)
        self.commands.execute(cmd)
        self._after_model_edit()
        res = res_holder[0] if res_holder else None
        where = f"sau clip #{anchor_id}" if anchor_id is not None else "từ đầu timeline"
        if res is None or res.moved_count == 0:
            return self._set_status(f"Dồn giọng: không có clip nào {where} cần dời sang trái")
        lag = f" · clip trễ nhất còn {res.max_lag_after_ms / 1000:.1f}s so với sub" if res.max_lag_after_ms > 500 else ""
        self._set_status(f"Đã dồn {res.moved_count} clip {where}, thu về {res.recovered_ms / 1000:.1f}s{lag}")

    def add_subtitle_at_playhead(self) -> None:
        """Y1: thêm phụ đề trống tại playhead (chỗ sót sub); gõ chữ rồi 'Tạo lại giọng' để có lồng tiếng."""
        if self._read_only:
            return self._set_status("Chờ tạo giọng xong mới thêm phụ đề được")
        if not self.project:
            return
        start = int(self.playback.playhead_ms)
        end = start + 2000
        later = [s.start_ms for s in self.project.subtitles if s.start_ms > start]
        if later and min(later) - start >= MIN_SUBTITLE_DURATION_MS:
            end = min(end, min(later))
        holder: list[SubtitleItem] = []
        self.commands.execute(make_add_subtitle_command(self.project, start, end, "", out=holder))
        sub = holder[0]
        self.canvas.selected_ids.clear()
        self.canvas.selected_sub_ids = {sub.id}
        self._after_model_edit()
        self.sub_text_edit.setFocus()
        self._set_status(
            f"Đã thêm phụ đề #{sub.id} ({format_ms_timecode(sub.start_ms)}): gõ chữ ở ô Phụ đề, "
            "bấm 'Tạo lại giọng' để tạo lồng tiếng"
        )

    # --- Y2: nhận diện lại một khoảng ---
    def _redetect_audio(self) -> Path | None:
        """Audio để nhận dạng: giọng đã tách nếu có (như lúc chạy lần đầu), không thì audio gốc."""
        if not self.output_dir:
            return None
        for name in ("audio_giong_noi.wav", "audio_goc.mp3"):
            path = self.output_dir / name
            if path.exists() and path.stat().st_size > 44:
                return path
        return None

    def _build_redetect_dialog(self, start_ms: int, end_ms: int) -> QDialog:
        dlg = QDialog(self)
        dlg.setWindowTitle("Nhận diện lại một khoảng")
        layout = QVBoxLayout(dlg)
        note = QLabel(
            "Chọn khoảng bị sót phụ đề, viết theo phút:giây như đồng hồ timeline (vd 08:09.491; gõ giây thuần "
            "như 489.491 cũng được). Mẹo: đóng hộp này, giữ Shift và kéo trên thước thời gian để chọn khoảng "
            "bằng chuột, rồi bấm lại 'Nhận diện lại'. App nghe lại + dịch đúng khoảng này rồi thêm phụ đề "
            "mới vào S1; phụ đề đã có không bị đổi."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        dlg.start_edit = QLineEdit(format_ms_timecode(start_ms))
        dlg.end_edit = QLineEdit(format_ms_timecode(end_ms))
        for label, edit in (("Từ (phút:giây)", dlg.start_edit), ("Đến (phút:giây)", dlg.end_edit)):
            edit.setPlaceholderText("08:09.491")
            edit.setStyleSheet("font-family:Consolas; font-size:13px;")
            edit.setAccessibleName(label)
            form.addRow(label, edit)
        layout.addLayout(form)
        dlg.len_lbl = QLabel()
        dlg.len_lbl.setWordWrap(True)
        layout.addWidget(dlg.len_lbl)
        dlg.voice_chk = QCheckBox("Tạo giọng luôn cho các phụ đề mới")
        dlg.voice_chk.setChecked(True)
        layout.addWidget(dlg.voice_chk)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        dlg.ok_btn = buttons.button(QDialogButtonBox.Ok)
        dlg.ok_btn.setText("Nhận diện")
        buttons.button(QDialogButtonBox.Cancel).setText("Huỷ")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        def range_ms() -> tuple[int, int]:
            return parse_range_text(dlg.start_edit.text(), dlg.end_edit.text())

        def refresh() -> None:
            try:
                s, e = range_ms()
            except ValueError as exc:
                dlg.len_lbl.setText(str(exc))
                dlg.len_lbl.setStyleSheet("color:#b3261e;")
                dlg.ok_btn.setEnabled(False)
            else:
                dlg.len_lbl.setText(f"Dài {format_range_summary(s, e)}")
                dlg.len_lbl.setStyleSheet("color:#13233a; font-weight:700;")
                dlg.ok_btn.setEnabled(True)

        dlg.range_ms = range_ms
        dlg.start_edit.textChanged.connect(lambda _text: refresh())
        dlg.end_edit.textChanged.connect(lambda _text: refresh())
        refresh()
        return dlg

    def _redetect_suggestion(self) -> tuple[int, int]:
        """Khoảng điền sẵn: vùng đã Shift+kéo trên thước nếu có, không thì khoảng trống quanh con trỏ."""
        sel = self.canvas.range_sel
        if sel is not None:
            return sel
        return suggest_range(self.project.subtitles, self.playback.playhead_ms)

    def _on_canvas_range(self, start_ms: int, end_ms: int) -> None:
        self._set_status(
            f"Đã chọn {format_ms_timecode(start_ms)} → {format_ms_timecode(end_ms)} "
            f"({format_range_summary(start_ms, end_ms)}): bấm 'Nhận diện lại' để nghe + dịch khoảng này "
            "(Esc để bỏ chọn)"
        )

    def open_redetect_dialog(self) -> None:
        if self._read_only:
            return self._set_status("Chờ tạo giọng xong mới nhận diện lại được")
        if not self.project or not self.output_dir:
            return self._set_status("Chưa mở timeline")
        if self._redetect_worker is not None:
            return self._set_status("Đang nhận diện lại một khoảng, chờ xong đã")
        start, end = self._redetect_suggestion()
        dlg = self._build_redetect_dialog(start, end)
        if dlg.exec() == QDialog.Accepted:
            try:
                start, end = dlg.range_ms()
            except ValueError as exc:
                return self._set_status(str(exc))
            self.redetect_range(start, end, auto_voice=dlg.voice_chk.isChecked())

    def redetect_range(self, start_ms: int, end_ms: int, auto_voice: bool = False) -> None:
        """Nhận dạng + dịch lại ``[start_ms, end_ms]`` (ms timeline), kết quả thành phụ đề mới ở S1."""
        if self._read_only or not self.project or not self.output_dir or self._redetect_worker is not None:
            return
        try:
            start_ms, end_ms = validate_range(start_ms, end_ms)
        except ValueError as exc:
            return self._set_status(str(exc))
        audio = self._redetect_audio()
        if audio is None:
            return self._set_status("Không thấy audio gốc (audio_giong_noi.wav / audio_goc.mp3) trong thư mục kết quả")
        label = ""
        if self.settings_provider is not None:  # Y3: dùng đúng AI/model/Whisper đang chọn, lỗi thì dừng hẳn
            error, label = self.settings_provider()
            if error:
                self._log_redetect(error, "ERROR")
                return self._set_status(error)
        scale, offset, speed = timing_params(self._render_meta)
        self._redetect_job = (start_ms, end_ms, (scale, offset, speed))
        self._redetect_auto_voice = bool(auto_voice)
        worker = RedetectWorker(
            audio,
            timeline_ms_to_audio_s(start_ms, scale, offset, speed),
            timeline_ms_to_audio_s(end_ms, scale, offset, speed),
            label,
        )
        self._redetect_worker = worker
        self.redetect_btn.setEnabled(False)
        via = f" · {label}" if label else ""
        self._set_status(f"Đang nhận diện lại {format_ms_timecode(start_ms)} → {format_ms_timecode(end_ms)}{via}…")
        self._log_redetect(
            f"bắt đầu {format_ms_timecode(start_ms)} → {format_ms_timecode(end_ms)} (audio {audio.name}) · "
            f"{label or 'dùng cấu hình sẵn có'}"
        )
        worker.progress.connect(self._on_redetect_progress)
        worker.done.connect(self._on_redetect_done)
        worker.failed.connect(self._on_redetect_failed)
        worker.start()

    def _finish_redetect(self) -> tuple[int, int, tuple[float, float, float]] | None:
        job, self._redetect_job, self._redetect_worker = self._redetect_job, None, None
        self.redetect_btn.setEnabled(not self._read_only)
        return job

    def _on_redetect_failed(self, err: str) -> None:
        self._finish_redetect()
        self._log_redetect(f"lỗi: {err}", "ERROR")
        self._set_status(f"Nhận diện lại lỗi: {err}")

    def _on_redetect_done(self, segments: list) -> None:
        job = self._finish_redetect()
        if job is None or not self.project:
            return
        start_ms, end_ms, (scale, offset, speed) = job
        self.canvas.clear_range()  # khoảng này đã được xử lý
        rows, skipped = rows_from_translated(segments, start_ms, end_ms, self.project.subtitles, scale, offset, speed)
        span = f"{format_ms_timecode(start_ms)} → {format_ms_timecode(end_ms)}"
        if not rows:
            why = "không nghe thấy lời nào" if not segments else "các câu tìm được đều đã có phụ đề"
            self._log_redetect(f"{span}: {why}")
            return self._set_status(f"Nhận diện lại {span}: {why}")
        holder: list[SubtitleItem] = []
        self.commands.execute(make_add_subtitles_command(self.project, rows, out=holder))
        self.canvas.selected_ids.clear()
        self.canvas.selected_sub_ids = {sub.id for sub in holder}
        self._after_model_edit()
        extra = f", bỏ {skipped} câu trùng/rỗng" if skipped else ""
        self._log_redetect(f"xong {span}: nghe được {len(segments)} câu, thêm {len(holder)} phụ đề{extra}")
        if self._redetect_auto_voice and self.start_voice_queue([sub.id for sub in holder]):
            return
        self._set_status(
            f"Đã thêm {len(holder)} phụ đề trong {span}{extra}: chọn từng phụ đề rồi bấm 'Tạo lại giọng' để có lồng tiếng"
        )

    def add_marker(self) -> None:
        if self._read_only:
            return self._set_status("Chờ tạo giọng xong mới thêm marker được")
        if not self.project:
            return
        cmd = make_add_marker_command(self.project, self.playback.playhead_ms, label="M")
        self.commands.execute(cmd)
        self.canvas.update()
        self._mark_dirty()

    def undo(self) -> None:
        cmd = self.commands.undo()
        if cmd:
            self._after_model_edit()
            self._set_status(f"Hoàn tác: {cmd.description}")

    def redo(self) -> None:
        cmd = self.commands.redo()
        if cmd:
            self._after_model_edit()
            self._set_status(f"Làm lại: {cmd.description}")

    def _after_model_edit(self) -> None:
        if self.project:
            self.duration_ms = self.project.duration_ms(self.duration_ms)
            self.canvas.set_project(self.project, self.duration_ms)
            self._refresh_clip_list()
            self._populate_inspector(self._primary_selected(), self._active_subtitle())
            self._update_sub_overlay(self.playback.playhead_ms)
            self._mark_dirty()

    # --- UI Sync & Inspector ---
    def _refresh_clip_list(self) -> None:
        if not self.project:
            self.clip_model.set_clips([], set(), set())
            return
        clips = self.project.dub_track.sorted_clips()
        red_ids = find_red_clip_ids(clips)
        overlap_ids = find_overlapping_clip_ids(clips)
        stale = sum(1 for c in clips if c.voice_stale)
        stale_note = f" · {stale} giọng cũ" if stale else ""
        self.issue_summary.setText(f"{len(red_ids)} đỏ · {len(overlap_ids)} chồng{stale_note}")
        if self.only_issues_chk.isChecked():
            clips = [c for c in clips if c.id in red_ids or c.id in overlap_ids or c.speed_warning or c.voice_stale]
        self.clip_model.set_clips(clips, red_ids, overlap_ids)

    def _on_list_clicked(self, index: QModelIndex) -> None:
        clip = self.clip_model.clip_at(index.row())
        if not clip:
            return
        self.canvas.selected_ids = {clip.id}
        self.canvas.selected_sub_ids.clear()
        self.canvas.update()
        self._populate_inspector(clip, self._active_subtitle())
        self.playback.seek(clip.start_ms)
        self._ensure_visible_ms(clip.start_ms)

    def _on_list_text_edited(self, clip_id: int, new_text: str) -> None:
        if not self.project:
            return
        clip = self.project.dub_track.clip_by_id(clip_id)
        if not clip or clip.text == new_text:
            return
        linked_sub = self.project.subtitle_for_clip(clip.id)
        cmd = make_edit_clip_command(clip, linked_sub=linked_sub, text=new_text)
        self.commands.execute(cmd)
        self._after_model_edit()

    def _on_canvas_selection(self, ids: list[int]) -> None:
        clip = self.project.dub_track.clip_by_id(ids[0]) if (self.project and ids) else None
        self._populate_inspector(clip, self._active_subtitle())
        if clip:
            row = self.clip_model.row_of_clip(clip.id)
            if row >= 0:
                self.clip_list.setCurrentIndex(self.clip_model.index(row, 0))

    def _on_canvas_sub_selection(self, ids: list[int]) -> None:
        sub = self.project.subtitle_by_id(ids[0]) if (self.project and ids) else None
        linked_clip = (
            self.project.dub_track.clip_by_id(sub.clip_id)
            if (self.project and sub and sub.clip_id is not None)
            else self._primary_selected()
        )
        self._populate_inspector(linked_clip, sub)

    def _on_live_clip_drag(self, clip_id: int) -> None:
        if not self.project:
            return
        clip = self.project.dub_track.clip_by_id(clip_id)
        if clip:
            self._populate_inspector(clip, self._active_subtitle())

    def _on_live_sub_drag(self, sub_id: int) -> None:
        if not self.project:
            return
        sub = self.project.subtitle_by_id(sub_id)
        if sub:
            self._populate_inspector(self._primary_selected(), sub)
            self._update_sub_overlay(self.playback.playhead_ms)

    def _populate_inspector(self, clip: Clip | None, sub: SubtitleItem | None = None) -> None:
        self._inspector_guard = True
        if not clip:
            self.insp_header.setText("Chưa chọn clip")
            self.insp_warning.hide()
            _set_text_if_changed(self.text_edit, "")
            self.target_end_lbl.setText("—")
        else:
            self.insp_header.setText(f"Clip #{clip.id:03d} · {clip.raw_audio}")
            warnings = []
            if clip.voice_stale:
                warnings.append("Giọng cũ: chữ đã đổi, bấm 'Tạo lại giọng'")
            if clip.overflows_target:
                warnings.append("Tràn cửa sổ subtitle (đỏ)")
            if clip.speed < SPEED_MIN_SAFE or clip.speed > SPEED_MAX_SAFE:
                warnings.append(f"Tốc độ {clip.speed:.2f}x ngoài ngưỡng 0.85x–1.30x")
            if warnings:
                self.insp_warning.setText(" · ".join(warnings))
                self.insp_warning.setStyleSheet(
                    "color:#b91c1c; background:#fee2e2; border-radius:8px; padding:4px 8px; font-size:11px;"
                )
                self.insp_warning.show()
            else:
                self.insp_warning.hide()

            _set_text_if_changed(self.text_edit, clip.text)
            self.start_spin.setValue(clip.start_ms / 1000.0)
            ts = int(clip.target_start_ms or 0)
            te = int(clip.target_end_ms or clip.end_ms)
            self.target_end_lbl.setText(f"{format_ms_timecode(ts)} → {format_ms_timecode(te)} ({(te - ts) / 1000.0:.2f}s)")
            self.speed_spin.setValue(clip.speed)
            self.vol_spin.setValue(int(round(clip.volume * 100)))
            self.mute_clip_chk.setChecked(clip.mute)

        if sub is None and clip is not None and self.project is not None:
            sub = self.project.subtitle_for_clip(clip.id)
        if not sub:
            self.sub_insp_header.setText("Phụ đề (S1): Chưa chọn")
            self.sub_start_spin.setValue(0.0)
            self.sub_end_spin.setValue(0.0)
            _set_text_if_changed(self.sub_text_edit, "")
        else:
            link_tag = f" · gắn Clip #{sub.clip_id:03d}" if sub.clip_id is not None else ""
            self.sub_insp_header.setText(f"Phụ đề #{sub.id:03d}{link_tag}")
            self.sub_start_spin.setValue(sub.start_ms / 1000.0)
            self.sub_end_spin.setValue(sub.end_ms / 1000.0)
            _set_text_if_changed(self.sub_text_edit, sub.text)
        editable_sub = not (sub and sub.id in self.canvas.locked_sub_ids)
        for widget in (self.sub_start_spin, self.sub_end_spin, self.sub_text_edit):
            widget.setEnabled(editable_sub)
        self._inspector_guard = False

    def _on_inspector_changed(self) -> None:
        if self._inspector_guard or not self.project:
            return
        clip = self._primary_selected()
        if not clip:
            return
        new_start = int(round(self.start_spin.value() * 1000))
        new_speed = float(self.speed_spin.value())
        new_vol = float(self.vol_spin.value()) / 100.0
        new_mute = self.mute_clip_chk.isChecked()
        new_text = self.text_edit.toPlainText()
        linked_sub = self.project.subtitle_for_clip(clip.id)
        cmd = make_edit_clip_command(
            clip,
            linked_sub=linked_sub,
            start_ms=new_start,
            speed=new_speed,
            volume=new_vol,
            mute=new_mute,
            text=new_text,
        )
        self.commands.execute(cmd)
        if self.mixer:
            self.mixer.invalidate_clip_cache(clip.raw_audio)
        self.canvas.update()
        self._refresh_clip_list()
        self._populate_inspector(clip, self._active_subtitle())
        self._update_sub_overlay(self.playback.playhead_ms)
        self._mark_dirty()

    def _on_sub_inspector_changed(self) -> None:
        if self._inspector_guard or not self.project:
            return
        sub = self._active_subtitle()
        if not sub:
            return
        new_start = max(0, int(round(self.sub_start_spin.value() * 1000)))
        new_end = max(new_start + 100, int(round(self.sub_end_spin.value() * 1000)))
        new_text = self.sub_text_edit.toPlainText()
        cmd = make_edit_subtitle_command(
            self.project,
            sub,
            start_ms=new_start,
            end_ms=new_end,
            text=new_text,
        )
        self.commands.execute(cmd)
        self.duration_ms = self.project.duration_ms(self.duration_ms)
        self.canvas.set_project(self.project, self.duration_ms)
        self._refresh_clip_list()
        self._populate_inspector(self._primary_selected(), sub)
        self._update_sub_overlay(self.playback.playhead_ms)
        self._mark_dirty()

    def _on_mix_changed(self) -> None:
        # U12: mức trộn tiếng chỉnh được cả ở bản dở/xem trước (``_mark_dirty`` lưu chênh lệch ra file riêng).
        if self._inspector_guard or not self.project:
            return
        self.project.source_volume = self.a1_vol.value() / 100.0
        self.project.music_volume = self.music_vol.value() / 100.0
        self.project.dub_volume = self.a2_vol.value() / 100.0
        self.project.ducking = self.ducking_chk.isChecked()
        self.canvas.update()
        self._mark_dirty()

    def _on_track_flags_changed(self) -> None:
        if self._inspector_guard or not self.project:
            return
        self.project.dub_track.mute = self.track_mute_chk.isChecked()
        self.project.dub_track.solo = self.track_solo_chk.isChecked()
        self.canvas.update()
        self._mark_dirty()

    # --- Subtitle overlay on the video preview ---
    def _on_sub_style_changed(self, _value: int = 0) -> None:
        """Người dùng đổi ô lên/xuống hoặc cỡ chữ: cập nhật overlay + báo cửa sổ chính/config."""
        if self._style_guard:
            return
        self._sub_font_size = int(self.sub_fontsize_spin.value())
        self._sub_margin_px = int(self.sub_margin_spin.value())
        self._layout_sub_overlay()
        self.subtitleStyleEdited.emit(self._sub_font_size, self._sub_margin_px)

    def _reset_sub_style(self) -> None:
        self._style_guard = True
        try:
            self.sub_margin_spin.setValue(0)
            self.sub_fontsize_spin.setValue(0)
        finally:
            self._style_guard = False
        self._on_sub_style_changed()

    @staticmethod
    def _make_percent_spin(accessible_name: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 100.0)
        spin.setDecimals(1)
        spin.setSingleStep(1.0)
        spin.setSuffix(" %")
        spin.setAccessibleName(accessible_name)
        return spin

    def _apply_read_only_state(self) -> None:
        """Bật/tắt các nút ghi theo cờ chỉ đọc (bản dở); gọi sau mỗi lần nạp timeline."""
        locked = self._read_only
        self.export_btn.setEnabled(not locked)
        self.regen_btn.setEnabled(True)
        self.add_sub_btn.setEnabled(not locked)
        self.redetect_btn.setEnabled(not locked and self._redetect_worker is None)
        self.undo_btn.setEnabled(self.commands.can_undo)
        self.redo_btn.setEnabled(self.commands.can_redo)
        # Thiết lập cho cả video thì chờ bản thật. Mức trộn tiếng (giọng gốc, nhạc, A2, duck, mute/solo A2)
        # KHÔNG nằm trong số này: nó không cần render nên chỉnh được ở mọi giai đoạn (U12).
        for widget in self._app_sections:
            widget.setEnabled(not locked)
        for widget in (self.a1_vol, self.music_vol, self.a2_vol, self.ducking_chk,
                       self.track_mute_chk, self.track_solo_chk):
            widget.setEnabled(True)
        self._refresh_video_speed_enabled()  # Z5: chỉ phụ thuộc video_goc + che lúc Xuất, không phụ thuộc bản dở

    def _schedule_cover_edit(self) -> None:
        if not self._cover_guard and self.cover_group.isEnabled():
            self._cover_timer.start()

    def _flush_cover_edit(self) -> None:
        self._cover_timer.stop()
        self._apply_cover_edit()

    def set_cover_values(self, **values: Any) -> None:
        """Nhận thông số che từ nhóm ô của cửa sổ chính (chỉ những ô người dùng vừa đổi)."""
        if self.project is None:
            return
        if not self.cover_group.isEnabled():
            return self._set_status(self.cover_note.text())
        setters = {
            "band_bottom_pct": self.cover_bottom_spin.setValue,
            "band_height_pct": self.cover_height_spin.setValue,
            "top_box_enabled": self.cover_box_chk.setChecked,
            "top_box_left_pct": self.cover_box_left_spin.setValue,
            "top_box_width_pct": self.cover_box_width_spin.setValue,
            "top_box_height_pct": self.cover_box_height_spin.setValue,
            "top_box_text": self.cover_box_text_edit.setText,
        }
        for key, value in values.items():
            if key == "blur_power":
                self._cover_blur_power = int(value)
            else:
                setters[key](value)
        self._schedule_cover_edit()

    def _sync_cover_form(self) -> None:
        """Nạp các ô vùng che từ ``render_meta``; chỉ cho sửa khi video nền chưa che (che lúc Xuất)."""
        self._cover_timer.stop()
        self._cover_blur_power = None
        self._cover_guard = True
        state = cover_form_state(self._render_meta)
        self.cover_mode_combo.setCurrentIndex(max(0, self.cover_mode_combo.findData(state["mode"])))
        self.cover_bottom_spin.setValue(state["band_bottom_pct"])
        self.cover_height_spin.setValue(state["band_height_pct"])
        self.cover_box_chk.setChecked(state["top_box_enabled"])
        self.cover_box_left_spin.setValue(state["top_box_left_pct"])
        self.cover_box_width_spin.setValue(state["top_box_width_pct"])
        self.cover_box_height_spin.setValue(state["top_box_height_pct"])
        self.cover_box_text_edit.setText(state["top_box_text"])
        self._cover_guard = False
        editable = (
            bool(self.video) and bool(self._probed_video_dims) and cover_at_export_enabled(self._render_meta)
            and not self._read_only
        )
        self.cover_group.setEnabled(editable)
        self.cover_note.setText(
            "Đang tạo giọng: chỉ xem, chưa chỉnh được vùng che." if self._read_only
            else "" if editable
            else "Video này đã che sub sẵn (hoặc chưa biết cỡ video); muốn đổi vùng che phải xử lý lại."
        )

    def _apply_cover_edit(self) -> None:
        """Lưu vùng che vào ``render_meta.json``; cập nhật lớp phủ + vị trí sub Việt (đi theo dải che)."""
        if self._read_only:
            return
        if not self.project or not self.output_dir or not self._probed_video_dims:
            return self._set_status("Hãy tải timeline có video nguồn")
        values = cover_values_from_form(
            mode=self.cover_mode_combo.currentData(),
            band_bottom_pct=self.cover_bottom_spin.value(),
            band_height_pct=self.cover_height_spin.value(),
            top_box_enabled=self.cover_box_chk.isChecked(),
            top_box_left_pct=self.cover_box_left_spin.value(),
            top_box_width_pct=self.cover_box_width_spin.value(),
            top_box_height_pct=self.cover_box_height_spin.value(),
            top_box_text=self.cover_box_text_edit.text(),
        )
        if self._cover_blur_power is not None:
            values["blur_power"] = self._cover_blur_power
        try:
            new_meta = apply_cover_edit(self.output_dir, self._render_meta, values, self._probed_video_dims)
        except ValueError as exc:
            return self._set_status(str(exc))
        except OSError as exc:
            logger.warning("Không lưu được render_meta.json trong %s", self.output_dir, exc_info=True)
            return self._set_status(f"Không lưu được vùng che: {exc}")
        self._render_meta = new_meta
        self.video_widget.set_cover_regions(
            cover_preview_regions(new_meta, self._probed_video_dims), self._probed_video_dims,
            str(new_meta.get("top_box_text") or ""),
        )
        self._layout_sub_overlay()
        self._set_status("Đã lưu vùng che. Video chỉ được che thật khi bấm Xuất ('Khung thật' để xem trước).")

    def _on_burn_sub_toggled(self, checked: bool) -> None:
        self.config["burn_sub"] = checked
        self.burnSubEdited.emit(checked)

    def set_burn_sub(self, checked: bool) -> None:
        """Nhận trạng thái từ tab Xử lý; không phát lại burnSubEdited."""
        self.burn_sub_check.blockSignals(True)
        self.burn_sub_check.setChecked(checked)
        self.burn_sub_check.blockSignals(False)
        self.config["burn_sub"] = checked

    def set_subtitle_style(
        self,
        font_scale: float | None = None,
        font_size: int | None = None,
        margin_px: int | None = None,
        font_name: str | None = None,
        color: str | None = None,
        outline_color: str | None = None,
    ) -> None:
        if font_scale is not None:
            self._sub_font_scale = max(0.5, float(font_scale))
        if font_size is not None:
            self._sub_font_size = max(0, int(font_size))
        if margin_px is not None:
            self._sub_margin_px = int(margin_px)
        if font_name is not None and font_name.strip():
            self._sub_font_name = font_name.strip()
        if color is not None:
            self._sub_color = color
        if outline_color is not None:
            self._sub_outline_color = outline_color
        # Đồng bộ ô điều khiển với giá trị đến từ bên ngoài mà KHÔNG phát lại tín hiệu.
        self._style_guard = True
        try:
            self.sub_margin_spin.setValue(self._sub_margin_px)
            self.sub_fontsize_spin.setValue(self._sub_font_size)
        finally:
            self._style_guard = False
        self.sub_overlay.set_colors(self._sub_color, self._sub_outline_color)
        self._layout_sub_overlay()

    def eventFilter(self, obj, event):  # noqa: N802 (Qt API)
        if obj is self.video_widget and event.type() in (QEvent.Resize, QEvent.Show):
            self._layout_sub_overlay()
        return super().eventFilter(obj, event)

    def _layout_sub_overlay(self) -> None:
        vr = self.video_widget.video_rect()
        w = max(1, vr.width())
        h = max(1, vr.height())
        meta = self._render_meta or {}
        source = resolve_source_video_size(meta, self._probed_video_dims)
        # Chiều cao video GỐC (subtitle_*_y đo trên đó), không phải khung proxy đang phát (K-b).
        src_h = source[1] if source else int(self.video_widget.video_dimensions()[1] or 720)
        # Cùng công thức với video xuất (burn_subtitle), rồi đổi đơn vị libass ra pixel khung đang xem.
        layout = compute_subtitle_layout(
            src_h,
            meta.get("subtitle_top_y"),
            meta.get("subtitle_bottom_y"),
            font_scale=self._sub_font_scale,
            font_size_override=self._sub_font_size,
            margin_offset=self._sub_margin_px,
        )
        view = project_layout_to_frame(layout, w, h)

        font = QFont(self._sub_font_name)
        font.setBold(True)
        font.setPixelSize(_pixel_size_for_cell(font, view["font_cell_px"]))
        self.sub_overlay.set_overlay_font(font)
        self.sub_overlay._outline_px = max(1, min(6, int(round(view["outline_px"]))))

        pad = overlay_edge_padding(self.sub_overlay._outline_px)
        self.sub_overlay.fit_to_width(int(view["wrap_width_px"]) + 2 * pad)

        x = vr.x() + (w - self.sub_overlay.width()) // 2
        # MarginV tính tới đáy ô chữ, nên label thấp hơn thêm đúng phần lề chừa cho viền.
        y = vr.y() + h - int(round(view["margin_bottom_px"])) - self.sub_overlay.height() + pad
        frame = QRect(vr.x() - x, vr.y() - y, w, h)
        self.sub_overlay.set_clip_rect(frame)
        self.sub_overlay.move(x, y)
        self.sub_overlay.raise_()

    def _update_sub_overlay(self, ms: int) -> None:
        text = ""
        if self.project and self.show_sub_chk.isChecked():
            text = wrap_srt_text(subtitle_at(self.project.subtitles, int(ms)) or "")
        if text == self.sub_overlay.text() and self.sub_overlay.isVisible() == bool(text):
            return
        self.sub_overlay.setText(text)
        self.sub_overlay.setVisible(bool(text))
        if text:
            self._layout_sub_overlay()

    # --- Playback, Scrubbing, Zoom, Frame Step ---
    def _on_canvas_scrub(self, ms: int) -> None:
        self.playback.seek(ms)

    def _on_playback_pos(self, ms: int) -> None:
        self.canvas.set_playhead(ms)
        self.timecode_lbl.setText(f"{format_ms_timecode(ms)} / {format_ms_timecode(self.duration_ms)}")
        self._update_sub_overlay(ms)
        if self.playback.playing:
            vis_s, vis_e = self.canvas.viewport_ms_span()
            if ms > vis_e - 300 or ms < vis_s:
                self._ensure_visible_ms(ms)

    def _step_frame(self, direction: int) -> None:
        if not self.project:
            return
        frame_ms = max(16, int(round(1000.0 / max(1.0, self.project.fps))))
        self.playback.seek(self.playback.playhead_ms + direction * frame_ms)

    def _ensure_visible_ms(self, ms: int) -> None:
        vis_s, vis_e = self.canvas.viewport_ms_span()
        span = max(500, vis_e - vis_s)
        if ms < vis_s or ms > vis_e - 100:
            target = max(0, ms - span // 4)
            self.canvas.set_scroll_ms(target)
            self._sync_scrollbar(target)

    def _sync_zoom_controls(self, zoom: float) -> None:
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(int(round(zoom * 1000)))
        self.zoom_slider.blockSignals(False)
        self._sync_scrollbar(self.canvas.scroll_ms)

    def _sync_scrollbar(self, scroll_ms: int) -> None:
        vis_s, vis_e = self.canvas.viewport_ms_span()
        page = max(500, vis_e - vis_s)
        max_scroll = max(0, self.duration_ms - page // 2)
        self.h_scroll.blockSignals(True)
        self.h_scroll.setRange(0, max_scroll)
        self.h_scroll.setPageStep(page)
        self.h_scroll.setValue(min(max_scroll, max(0, scroll_ms)))
        self.h_scroll.blockSignals(False)

    # --- P1 Regenerate One Voice ---
    def regenerate_selected_voice(self) -> None:
        clip = self._primary_selected()
        sub_id: Optional[int] = None
        text = self.text_edit.toPlainText()
        clip_id = clip.id if clip else 0
        if not clip:
            # Y1: chọn phụ đề (S1) chưa có giọng -> tạo giọng mới và clip A2 gắn vào phụ đề đó.
            sub = self._active_subtitle() if self.project else None
            if sub is not None and not self._read_only:
                linked = self.project.dub_track.clip_by_id(sub.clip_id) if sub.clip_id is not None else None
                if linked is not None:
                    clip, clip_id, text = linked, linked.id, sub.text
                else:
                    sub_id, clip_id, text = sub.id, self.project.dub_track.next_clip_id(), sub.text
        if (not clip and sub_id is None) or not self.output_dir:
            return self._set_status("Chọn clip (hoặc phụ đề) trước khi tạo lại giọng")
        if sub_id is not None and not text.strip():
            return self._set_status("Phụ đề đang trống: gõ chữ vào ô Phụ đề trước khi tạo giọng")
        self.regen_btn.setEnabled(False)
        self._regen_sub_id = sub_id
        self._set_status(f"Đang tạo giọng cho phụ đề #{sub_id}…" if sub_id is not None else f"Đang tạo lại giọng cho clip #{clip_id}…")
        self._regen_worker = RegenerateVoiceWorker(
            clip_id,
            text,
            self.output_dir / "dub_segments",
            self.config,
        )
        self._regen_worker.done.connect(self._on_regen_done)
        self._regen_worker.failed.connect(self._on_regen_failed)
        self._regen_worker.start()

    def start_voice_queue(self, sub_ids: list[int]) -> bool:
        """Y2d: tạo giọng tuần tự cho các phụ đề chưa có clip (mỗi lần một cái); False nếu không bắt đầu được."""
        if self._read_only or not self.project or not self.output_dir:
            return False
        if not self.regen_btn.isEnabled():
            self._set_status("Đang tạo giọng cho clip khác, chờ xong rồi bấm 'Tạo lại giọng' cho các phụ đề mới")
            return False
        self._voice_queue = list(sub_ids)
        self._voice_batch_total = len(sub_ids)
        self._voice_batch_made = 0
        return self._advance_voice_queue()

    def _advance_voice_queue(self) -> bool:
        """Bắt đầu phụ đề kế tiếp trong hàng đợi; hết hàng thì báo kết quả. True nếu vừa bắt đầu một cái."""
        while self._voice_queue and self.project and self.output_dir:
            sub = self.project.subtitle_by_id(self._voice_queue.pop(0))
            if sub is None or not sub.text.strip():
                continue
            if sub.clip_id is not None and self.project.dub_track.clip_by_id(sub.clip_id) is not None:
                continue
            remaining = len(self._voice_queue)
            self.regen_btn.setEnabled(False)
            self._regen_sub_id = sub.id
            self._set_status(f"Đang tạo giọng cho phụ đề #{sub.id} (còn {remaining} phụ đề sau đó)…")
            self._regen_worker = RegenerateVoiceWorker(
                self.project.dub_track.next_clip_id(), sub.text, self.output_dir / "dub_segments", self.config,
            )
            self._regen_worker.done.connect(self._on_regen_done)
            self._regen_worker.failed.connect(self._on_regen_failed)
            self._regen_worker.start()
            return True
        if self._voice_batch_total:
            self._set_status(f"Đã tạo giọng cho {self._voice_batch_made}/{self._voice_batch_total} phụ đề mới")
        self._voice_batch_total = self._voice_batch_made = 0
        return False

    def _attach_new_voice(self, sub_id: int, raw_name: str, raw_dur_ms: int, spoken_text: str) -> None:
        """Y1: giọng vừa tạo cho phụ đề chưa có clip -> thêm clip A2 gắn vào phụ đề đó."""
        holder: list[Clip] = []
        trim_in, trim_out = speech_trim_ms(self.output_dir / "dub_segments" / raw_name)
        cmd = make_attach_voice_clip_command(
            self.project, sub_id, raw_name, raw_dur_ms, spoken_text, out=holder,
            trim_in_ms=trim_in, trim_out_ms=trim_out,
        )
        if cmd is None:
            return self._set_status("Phụ đề đã bị xoá hoặc đã có giọng: bỏ qua giọng vừa tạo")
        self.commands.execute(cmd)
        self._voice_batch_made += 1
        if self.mixer:
            self.mixer.invalidate_clip_cache()
        wav_path = self.output_dir / "dub_segments" / raw_name
        self.canvas.clip_peaks[raw_name] = extract_peaks(wav_path, self.output_dir / "_timeline_cache")
        self.canvas.selected_sub_ids.clear()
        self.canvas.selected_ids = {holder[0].id}
        self._after_model_edit()
        self._set_status(f"Đã tạo giọng cho phụ đề #{sub_id} (clip #{holder[0].id})")

    def _on_regen_done(self, clip_id: int, raw_name: str, raw_dur_ms: int, spoken_text: str) -> None:
        self.regen_btn.setEnabled(True)
        sub_id, self._regen_sub_id = self._regen_sub_id, None
        if not self.project or not self.output_dir:
            return
        if sub_id is not None:
            self._attach_new_voice(sub_id, raw_name, raw_dur_ms, spoken_text)
            self._advance_voice_queue()
            return
        clip = self.project.dub_track.clip_by_id(clip_id)
        if not clip:
            return
        clip.raw_audio = raw_name
        clip.voice_text = spoken_text
        clip.raw_duration_ms = raw_dur_ms
        # Giọng mới: bỏ tiếng thở/ồn nhỏ ở hai đầu (cắt mềm, kéo mép clip để lấy lại được).
        clip.trim_in_ms, clip.trim_out_ms = speech_trim_ms(self.output_dir / "dub_segments" / raw_name)
        # Không ghi lại chữ ở đây: ô nhập đã ghi thẳng vào clip/phụ đề khi gõ, và lúc này
        # ô nhập có thể đang hiện một clip khác (người dùng đổi clip trong lúc chờ).
        if self.mixer:
            self.mixer.invalidate_clip_cache()
        cache_dir = self.output_dir / "_timeline_cache"
        wav_path = self.output_dir / "dub_segments" / raw_name
        self.canvas.clip_peaks[raw_name] = extract_peaks(wav_path, cache_dir)
        self._after_model_edit()
        self._set_status(f"Đã tạo lại giọng clip #{clip_id}")

    def _on_regen_failed(self, err: str) -> None:
        self.regen_btn.setEnabled(True)
        self._regen_sub_id = None
        left = len(self._voice_queue)
        self._voice_queue = []
        self._voice_batch_total = self._voice_batch_made = 0
        tail = f" (dừng hàng đợi, còn {left} phụ đề chưa có giọng)" if left else ""
        self._set_status(f"Tạo lại giọng lỗi: {err}{tail}")
