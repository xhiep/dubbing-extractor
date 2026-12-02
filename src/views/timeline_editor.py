"""CapCut-style multi-track dubbing timeline editor (Qt shell + domain delegation)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QObject,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QPushButton,
    QScrollBar,
    QSlider,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..helpers.preview_helpers import resolve_latest_srt_output
from ..modules.tts.voicestudio_engine import (
    DEFAULT_API_BASE,
    is_voicestudio_available,
    list_preset_voices,
    synthesize_speech as synthesize_voicestudio_speech,
)
from ..modules.tts.vieneu_engine import synthesize_speech as synthesize_vieneu_speech
from ..modules.video_processing.ffmpeg_wrapper import probe_duration
from ..timeline.commands import (
    CommandStack,
    make_add_marker_command,
    make_autofit_command,
    make_delete_clips_command,
    make_edit_clip_command,
    make_move_clips_command,
    make_split_clip_command,
    make_trim_clip_command,
)
from ..timeline.export import export_timeline_project
from ..timeline.subtitles import subtitle_at
from ..timeline.mixer import TimelineAudioMixer, ensure_pcm_f32_memmap
from ..timeline.model import (
    SPEED_MAX_SAFE,
    SPEED_MIN_SAFE,
    Clip,
    Project,
    find_overlapping_clip_ids,
    find_red_clip_ids,
    format_ms_timecode,
    load_project,
    save_project,
)
from ..timeline.peaks import extract_peaks
from ..timeline.playback import SyncPlaybackEngine
from ..timeline.proxy import detect_scene_cuts, ensure_preview_proxy, get_cached_proxy_path, get_cached_scene_cuts
from .timeline_canvas import TimelineCanvas

import threading


class ClipListModel(QAbstractListModel):
    """Virtualized model for the left clip list (handles 300+ clips without child widgets)."""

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
            return f"#{clip.id:03d}  {format_ms_timecode(clip.start_ms)}  {tag}{clip.text[:36]}"
        if role == Qt.ForegroundRole:
            if clip.mute:
                return QColor("#94a3b8")
            if clip.id in self._red_ids:
                return QColor("#dc2626")
            if clip.id in self._overlap_ids or clip.speed_warning:
                return QColor("#d97706")
        return None


class MediaPrepWorker(QObject):
    """Background preparation: 480p proxy, waveform peaks, A1 PCM memmap, then scene cuts."""

    ready = Signal(object)       # dict payload (proxy + waveforms + A1 memmap)
    scenesReady = Signal(object) # list[int] scene cut timestamps in ms
    status = Signal(str)

    def __init__(self, video_path: Path, dub_dir: Path, cache_dir: Path, raw_names: list[str], need_scenes: bool) -> None:
        super().__init__()
        self.video_path = video_path
        self.dub_dir = dub_dir
        self.cache_dir = cache_dir
        self.raw_names = raw_names
        self.need_scenes = need_scenes
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-media-prep", daemon=True).start()

    def _run(self) -> None:
        try:
            proxy = self.video_path
            if self.video_path.exists():
                self.status.emit("Đang chuẩn bị proxy 480p & waveform…")
                proxy = ensure_preview_proxy(self.video_path, self.cache_dir)
            if self._cancelled:
                return

            a1_peaks = extract_peaks(self.video_path, self.cache_dir) if self.video_path.exists() else None
            clip_peaks: dict[str, Any] = {}
            for name in sorted(set(self.raw_names)):
                if self._cancelled:
                    return
                wav_path = self.dub_dir / name
                if wav_path.exists():
                    clip_peaks[name] = extract_peaks(wav_path, self.cache_dir)

            a1_mm = ensure_pcm_f32_memmap(self.video_path, self.cache_dir) if self.video_path.exists() else None
            cached_scenes = get_cached_scene_cuts(self.video_path, self.cache_dir) if self.need_scenes else []
            if not self._cancelled:
                self.ready.emit({
                    "proxy": proxy,
                    "a1_peaks": a1_peaks,
                    "clip_peaks": clip_peaks,
                    "scene_cuts": cached_scenes or [],
                    "a1_mm": a1_mm,
                })

            if self.need_scenes and cached_scenes is None and self.video_path.exists() and not self._cancelled:
                scenes = detect_scene_cuts(self.video_path, self.cache_dir, source_for_decode=proxy)
                if not self._cancelled and scenes:
                    self.scenesReady.emit(scenes)
        except Exception as exc:
            self.status.emit(f"Chuẩn bị media lỗi: {exc}")


class ExportWorker(QObject):
    """Background v2 timeline export worker."""

    log = Signal(str)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, video_path: Path, out_dir: Path, project: Project) -> None:
        super().__init__()
        self.video_path = video_path
        self.out_dir = out_dir
        self.project = Project.from_dict(project.to_dict())

    def start(self) -> None:
        threading.Thread(target=self._run, name="timeline-v2-export", daemon=True).start()

    def _run(self) -> None:
        try:
            res = export_timeline_project(self.video_path, self.out_dir, self.project, log_cb=self.log.emit)
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class RegenerateVoiceWorker(QObject):
    """Synthesize replacement TTS audio for a single clip without blocking UI."""

    done = Signal(int, str, int)  # clip_id, raw_audio_name, raw_duration_ms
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
            api_base = str(self.config.get("remote_api_base", DEFAULT_API_BASE) or DEFAULT_API_BASE)
            voice = str(self.config.get("dub_preset_voice", "") or "")
            if is_voicestudio_available(api_base):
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
            else:
                synthesize_vieneu_speech(
                    text=text,
                    out_path=out_path,
                    mode=str(self.config.get("dub_mode", "preset") or "preset"),
                    preset_voice=voice,
                    ref_audio=str(self.config.get("dub_ref_audio", "") or ""),
                    ref_text=str(self.config.get("dub_ref_text", "") or ""),
                )
            dur_ms = max(40, int(round(probe_duration(out_path) * 1000.0)))
            self.done.emit(self.clip_id, out_name, dur_ms)
        except Exception as exc:
            self.failed.emit(str(exc))


class TimelineEditor(QWidget):
    """Multi-track timeline editor mounted by StudioWindow."""

    statusChanged = Signal(str)

    def __init__(self, config: dict, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.project: Optional[Project] = None
        self.path: Optional[Path] = None
        self.output_dir: Optional[Path] = None
        self.video: Optional[Path] = None
        self.duration_ms: int = 10_000
        self.commands = CommandStack()
        self.commands.on_change = self._on_command_stack_changed

        self.playback = SyncPlaybackEngine(self)
        self.mixer: Optional[TimelineAudioMixer] = None
        self._prep_worker: Optional[MediaPrepWorker] = None
        self._export_worker: Optional[ExportWorker] = None
        self._regen_worker: Optional[RegenerateVoiceWorker] = None
        self._inspector_guard = False
        self._dirty = False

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
        title = QLabel("Chỉnh lồng tiếng · Timeline")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch()

        self.status = QLabel("Chưa tải timeline")
        self.status.setObjectName("statusIdle")
        self.status.setAccessibleName("Trạng thái timeline")
        header.addWidget(self.status)

        for label, slot, obj, name in (
            ("Tải", self.load, "secondaryButton", "Tải timeline"),
            ("Auto-fit", self.autofit_all, "secondaryButton", "Auto-fit toàn bộ clip"),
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
        self.clip_list.clicked.connect(self._on_list_clicked)
        left_l.addWidget(self.clip_list, 1)
        top_split.addWidget(left_box)

        # Center panel: video preview + transport + mix controls
        center_box = QFrame()
        center_box.setObjectName("glassPanel")
        center_l = QVBoxLayout(center_box)
        center_l.setContentsMargins(12, 12, 12, 12)
        center_l.setSpacing(8)

        self.video_widget = QVideoWidget()
        self.video_widget.setMinimumSize(360, 180)
        self.video_widget.setStyleSheet("background:#0b1320; border-radius:14px;")
        self.playback.set_video_output(self.video_widget)
        center_l.addWidget(self.video_widget, 1)

        # Subtitle overlay drawn on top of the video preview (follows each clip's target window).
        self.sub_overlay = QLabel("", self.video_widget)
        self.sub_overlay.setObjectName("videoSubtitle")
        self.sub_overlay.setAlignment(Qt.AlignCenter)
        self.sub_overlay.setWordWrap(True)
        self.sub_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.sub_overlay.setStyleSheet(
            "QLabel#videoSubtitle { background:rgba(0,0,0,170); color:#ffffff; border-radius:8px; "
            "padding:4px 12px; font-size:16px; font-weight:700; }"
        )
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
        ):
            b = QPushButton(lbl)
            b.setObjectName("secondaryButton")
            b.setStyleSheet(compact_btn_qss)
            b.setAccessibleName(a11y)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            transport.addWidget(b)
            if lbl == "Hoàn tác":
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
        self.snap_chk.setChecked(True)
        self.snap_chk.setStyleSheet(chk_qss)
        self.snap_chk.toggled.connect(lambda v: setattr(self.canvas, "snap_enabled", v))
        mix_bar.addWidget(self.snap_chk)

        self.ripple_chk = QCheckBox("Ripple")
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
        a1_lbl = QLabel("A1")
        a1_lbl.setStyleSheet("font-size:11px; font-weight:600;")
        mix_bar.addWidget(a1_lbl)
        self.a1_vol = QSlider(Qt.Horizontal)
        self.a1_vol.setRange(0, 100)
        self.a1_vol.setValue(0)
        self.a1_vol.setFixedWidth(56)
        self.a1_vol.valueChanged.connect(self._on_mix_changed)
        mix_bar.addWidget(self.a1_vol)

        a2_lbl = QLabel("A2")
        a2_lbl.setStyleSheet("font-size:11px; font-weight:600;")
        mix_bar.addWidget(a2_lbl)
        self.a2_vol = QSlider(Qt.Horizontal)
        self.a2_vol.setRange(0, 200)
        self.a2_vol.setValue(100)
        self.a2_vol.setFixedWidth(56)
        self.a2_vol.valueChanged.connect(self._on_mix_changed)
        mix_bar.addWidget(self.a2_vol)
        center_l.addLayout(mix_bar)
        top_split.addWidget(center_box)

        # Right panel: inspector
        insp_box = QFrame()
        insp_box.setObjectName("glassPanel")
        insp_l = QVBoxLayout(insp_box)
        insp_l.setContentsMargins(12, 12, 12, 12)
        insp_l.setSpacing(8)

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

        # Subtitle display window on the video (independent from the dub audio start).
        self.sub_start_spin = QDoubleSpinBox()
        self.sub_start_spin.setRange(0, 99999)
        self.sub_start_spin.setDecimals(3)
        self.sub_start_spin.setSingleStep(0.05)
        self.sub_start_spin.setAccessibleName("Sub hiện lúc (giây)")
        self.sub_start_spin.valueChanged.connect(self._on_inspector_changed)

        self.sub_end_spin = QDoubleSpinBox()
        self.sub_end_spin.setRange(0, 99999)
        self.sub_end_spin.setDecimals(3)
        self.sub_end_spin.setSingleStep(0.05)
        self.sub_end_spin.setAccessibleName("Sub ẩn lúc (giây)")
        self.sub_end_spin.valueChanged.connect(self._on_inspector_changed)

        self.show_sub_chk = QCheckBox("Hiện sub trên video")
        self.show_sub_chk.setChecked(True)
        self.show_sub_chk.toggled.connect(lambda _v: self._update_sub_overlay(self.playback.playhead_ms))

        form.addRow("Bắt đầu (s)", self.start_spin)
        form.addRow("Sub hiện (s)", self.sub_start_spin)
        form.addRow("Sub ẩn (s)", self.sub_end_spin)
        form.addRow("Cửa sổ mục tiêu", self.target_end_lbl)
        form.addRow("", self.show_sub_chk)
        form.addRow("Tốc độ (x)", self.speed_spin)
        form.addRow("Âm lượng", self.vol_spin)
        form.addRow("", self.mute_clip_chk)
        insp_l.addLayout(form)
        insp_l.addStretch()
        top_split.addWidget(insp_box)
        top_split.setSizes([205, 650, 250])

        # Bottom multi-track timeline container
        bottom_box = QFrame()
        bottom_box.setStyleSheet("background:#0d1522; border-radius:20px; border:1px solid rgba(255,255,255,36);")
        bottom_l = QVBoxLayout(bottom_box)
        bottom_l.setContentsMargins(6, 6, 6, 8)
        bottom_l.setSpacing(4)

        self.canvas = TimelineCanvas()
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
        self.canvas.playheadScrubbed.connect(self._on_canvas_scrub)
        self.canvas.zoomChanged.connect(self._sync_zoom_controls)
        self.canvas.scrollRequested.connect(self._sync_scrollbar)
        self.canvas.clipsMoveCommitted.connect(self._commit_move)
        self.canvas.clipTrimCommitted.connect(self._commit_trim)
        self.canvas.liveClipUpdated.connect(self._on_live_clip_drag)

        self.playback.positionChanged.connect(self._on_playback_pos)
        self.playback.stateChanged.connect(lambda playing: self.play_btn.setText("Tạm dừng" if playing else "Phát"))

        self._on_command_stack_changed()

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
        if isinstance(self.focusWidget(), QTextEdit):
            return
        self.playback.toggle()

    def _set_status(self, text: str) -> None:
        self.status.setText(text)
        self.statusChanged.emit(text)

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._autosave_timer.start()
        self._set_status("Chưa lưu…")

    def _autosave(self) -> None:
        if self._dirty and self.project and self.path:
            save_project(self.project, self.path)
            self._dirty = False
            self._set_status("Auto saved")

    def _on_command_stack_changed(self) -> None:
        self.undo_btn.setEnabled(self.commands.can_undo)
        self.redo_btn.setEnabled(self.commands.can_redo)
        self._update_sub_overlay(self.playback.playhead_ms)

    # --- Load / Save / Export ---
    def load(self) -> None:
        root = Path(__file__).resolve().parents[2] / "output"
        output_dir = resolve_latest_srt_output(self.config.get("last_render_dir", ""), root)
        if not output_dir:
            return self._set_status("Chưa có output")
        path = Path(output_dir) / "dub_timeline.json"
        if not path.exists():
            return self._set_status("Thiếu dub_timeline.json")
        self.load_path(path)

    def load_path(self, path: Path) -> None:
        try:
            if self._prep_worker:
                self._prep_worker.cancel()
            project, migrated = load_project(path, backup_v1=True)
            self.project = project
            self.path = path
            self.output_dir = path.parent
            self.video = self.output_dir / project.video if project.video else None
            video_dur_ms = int(round(probe_duration(self.video) * 1000)) if self.video and self.video.exists() else 0
            self.duration_ms = project.duration_ms(video_dur_ms)
            self.commands.clear()
            self._dirty = False

            # Sync mix sliders without triggering dirty
            self._inspector_guard = True
            self.a1_vol.setValue(int(round(project.source_volume * 100)))
            self.a2_vol.setValue(int(round(project.dub_volume * 100)))
            self.ducking_chk.setChecked(project.ducking)
            self.track_mute_chk.setChecked(project.dub_track.mute)
            self.track_solo_chk.setChecked(project.dub_track.solo)
            self._inspector_guard = False

            cache_dir = self.output_dir / "_timeline_cache"
            dub_dir = self.output_dir / "dub_segments"
            self.mixer = TimelineAudioMixer(
                project,
                dub_dir,
                cache_dir,
                sample_rate=self.playback.sample_rate,
                channels=self.playback.channels,
            )
            initial_video = get_cached_proxy_path(self.video, cache_dir) or self.video
            self.playback.load_media(initial_video, self.mixer, self.duration_ms)
            self.canvas.set_project(project, self.duration_ms)
            self._sync_zoom_controls(self.canvas.zoom)
            self._refresh_clip_list()

            clips = project.dub_track.clips
            if clips:
                self.canvas.selected_ids = {clips[0].id}
                self._populate_inspector(clips[0])
                self.playback.seek(clips[0].start_ms)

            note = " (đã migrate v1→v2 & sao lưu .bak)" if migrated else ""
            self._set_status(f"Đã tải {len(clips)} clip{note}")

            raw_names = [c.raw_audio for c in clips if c.raw_audio]
            self._prep_worker = MediaPrepWorker(
                self.video or Path(""),
                dub_dir,
                cache_dir,
                raw_names,
                need_scenes=not bool(project.scene_cuts),
            )
            self._prep_worker.status.connect(self._set_status)
            self._prep_worker.ready.connect(self._on_media_ready)
            self._prep_worker.scenesReady.connect(self._on_scenes_ready)
            self._prep_worker.start()
        except Exception as exc:
            self._set_status(f"Lỗi tải: {exc}")

    def _on_media_ready(self, payload: dict[str, Any]) -> None:
        if not self.project:
            return
        self.canvas.a1_peaks = payload.get("a1_peaks")
        self.canvas.clip_peaks = payload.get("clip_peaks") or {}
        cuts = payload.get("scene_cuts") or []
        if cuts and not self.project.scene_cuts:
            self.project.scene_cuts = cuts
            if self.path:
                save_project(self.project, self.path)
        if self.mixer is not None:
            self.mixer.source_audio = payload.get("a1_mm")
        proxy = payload.get("proxy")
        if (
            proxy
            and Path(proxy).exists()
            and self.mixer is not None
            and not self.playback.playing
            and self.playback.current_source != Path(proxy).resolve()
        ):
            cur_pos = self.playback.playhead_ms
            self.playback.load_media(proxy, self.mixer, self.duration_ms)
            self.playback.seek(cur_pos)
        self.canvas.update()
        self._set_status("Sẵn sàng phát đồng bộ")

    def _on_scenes_ready(self, scenes: list[int]) -> None:
        if not self.project or not scenes or self.project.scene_cuts:
            return
        self.project.scene_cuts = scenes
        if self.path:
            save_project(self.project, self.path)
        self.canvas.update()

    def save(self) -> None:
        if not self.project or not self.path:
            return self._set_status("Hãy tải timeline")
        save_project(self.project, self.path)
        self._dirty = False
        self._autosave_timer.stop()
        self._set_status("Auto saved")

    def export(self) -> None:
        if not self.project or not self.output_dir or not self.video or not self.video.exists():
            return self._set_status("Hãy tải timeline có video nguồn")
        self.save()
        self.export_btn.setEnabled(False)
        self._set_status("Đang xuất video & SRT khớp timeline…")
        self._export_worker = ExportWorker(self.video, self.output_dir, self.project)
        self._export_worker.log.connect(self._set_status)
        self._export_worker.done.connect(self._on_export_done)
        self._export_worker.failed.connect(self._on_export_failed)
        self._export_worker.start()

    def _on_export_done(self, result: dict) -> None:
        self.export_btn.setEnabled(True)
        vid = result.get("dub_video")
        srt = result.get("dub_srt")
        self._set_status(f"Đã xuất {vid.name if vid else ''} + {srt.name if srt else ''}")

    def _on_export_failed(self, err: str) -> None:
        self.export_btn.setEnabled(True)
        self._set_status(f"Xuất lỗi: {err}")

    # --- Editing Actions (all through CommandStack) ---
    def _selected_clips(self) -> list[Clip]:
        if not self.project:
            return []
        return [c for c in self.project.dub_track.clips if c.id in self.canvas.selected_ids]

    def _primary_selected(self) -> Clip | None:
        sel = self._selected_clips()
        return sel[0] if sel else None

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

    def split_at_playhead(self) -> None:
        if not self.project:
            return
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
        if not self.project or not self.canvas.selected_ids:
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

    def add_marker(self) -> None:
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
            self._populate_inspector(self._primary_selected())
            self._mark_dirty()

    # --- UI Sync & Inspector ---
    def _refresh_clip_list(self) -> None:
        if not self.project:
            self.clip_model.set_clips([], set(), set())
            return
        clips = self.project.dub_track.sorted_clips()
        red_ids = find_red_clip_ids(clips)
        overlap_ids = find_overlapping_clip_ids(clips)
        self.issue_summary.setText(f"{len(red_ids)} đỏ · {len(overlap_ids)} chồng")
        if self.only_issues_chk.isChecked():
            clips = [c for c in clips if c.id in red_ids or c.id in overlap_ids or c.speed_warning]
        self.clip_model.set_clips(clips, red_ids, overlap_ids)

    def _on_list_clicked(self, index: QModelIndex) -> None:
        clip = self.clip_model.clip_at(index.row())
        if not clip:
            return
        self.canvas.selected_ids = {clip.id}
        self.canvas.update()
        self._populate_inspector(clip)
        self.playback.seek(clip.start_ms)
        self._ensure_visible_ms(clip.start_ms)

    def _on_canvas_selection(self, ids: list[int]) -> None:
        clip = self.project.dub_track.clip_by_id(ids[0]) if (self.project and ids) else None
        self._populate_inspector(clip)
        if clip:
            row = self.clip_model.row_of_clip(clip.id)
            if row >= 0:
                self.clip_list.setCurrentIndex(self.clip_model.index(row, 0))

    def _on_live_clip_drag(self, clip_id: int) -> None:
        if not self.project:
            return
        clip = self.project.dub_track.clip_by_id(clip_id)
        if clip:
            self._populate_inspector(clip)

    def _populate_inspector(self, clip: Clip | None) -> None:
        self._inspector_guard = True
        if not clip:
            self.insp_header.setText("Chưa chọn clip")
            self.insp_warning.hide()
            self.text_edit.setPlainText("")
            self.target_end_lbl.setText("—")
            self.sub_start_spin.setValue(0.0)
            self.sub_end_spin.setValue(0.0)
            self._inspector_guard = False
            return

        self.insp_header.setText(f"Clip #{clip.id:03d} · {clip.raw_audio}")
        warnings = []
        if clip.overflows_target:
            warnings.append("Tràn cửa sổ subtitle (đỏ)")
        if clip.speed < SPEED_MIN_SAFE or clip.speed > SPEED_MAX_SAFE:
            warnings.append(f"Tốc độ {clip.speed:.2f}x ngoài ngưỡng 0.85x–1.30x")
        if warnings:
            self.insp_warning.setText(" · ".join(warnings))
            self.insp_warning.setStyleSheet("color:#b91c1c; background:#fee2e2; border-radius:8px; padding:4px 8px; font-size:11px;")
            self.insp_warning.show()
        else:
            self.insp_warning.hide()

        self.text_edit.setPlainText(clip.text)
        self.start_spin.setValue(clip.start_ms / 1000.0)
        ts = int(clip.target_start_ms or 0)
        te = int(clip.target_end_ms or clip.end_ms)
        self.target_end_lbl.setText(f"{format_ms_timecode(ts)} → {format_ms_timecode(te)} ({(te - ts) / 1000.0:.2f}s)")
        self.sub_start_spin.setValue(ts / 1000.0)
        self.sub_end_spin.setValue(te / 1000.0)
        self.speed_spin.setValue(clip.speed)
        self.vol_spin.setValue(int(round(clip.volume * 100)))
        self.mute_clip_chk.setChecked(clip.mute)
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
        new_sub_start = int(round(self.sub_start_spin.value() * 1000))
        new_sub_end = int(round(self.sub_end_spin.value() * 1000))
        if new_sub_end <= new_sub_start:
            # Keep the window valid: hide time must stay after show time.
            new_sub_end = new_sub_start + 1
        cmd = make_edit_clip_command(
            clip,
            start_ms=new_start,
            speed=new_speed,
            volume=new_vol,
            mute=new_mute,
            text=new_text,
            target_start_ms=new_sub_start,
            target_end_ms=new_sub_end,
        )
        self.commands.execute(cmd)
        if self.mixer:
            self.mixer.invalidate_clip_cache(clip.raw_audio)
        self.canvas.update()
        self._refresh_clip_list()
        self._populate_inspector(clip)
        self._mark_dirty()

    def _on_mix_changed(self) -> None:
        if self._inspector_guard or not self.project:
            return
        self.project.source_volume = self.a1_vol.value() / 100.0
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
    def eventFilter(self, obj, event):  # noqa: N802 (Qt API)
        if obj is self.video_widget and event.type() in (QEvent.Resize, QEvent.Show):
            self._layout_sub_overlay()
        return super().eventFilter(obj, event)

    def _layout_sub_overlay(self) -> None:
        w = self.video_widget.width()
        h = self.video_widget.height()
        max_w = max(120, int(w * 0.86))
        self.sub_overlay.setMaximumWidth(max_w)
        self.sub_overlay.adjustSize()
        x = max(0, (w - self.sub_overlay.width()) // 2)
        y = max(0, h - self.sub_overlay.height() - max(12, int(h * 0.06)))
        self.sub_overlay.move(x, y)
        self.sub_overlay.raise_()

    def _update_sub_overlay(self, ms: int) -> None:
        text = ""
        if self.project and self.show_sub_chk.isChecked():
            text = subtitle_at(self.project.dub_track.clips, int(ms))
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
        if not clip or not self.output_dir:
            return self._set_status("Chọn clip trước khi tạo lại giọng")
        self.regen_btn.setEnabled(False)
        self._set_status(f"Đang tạo lại giọng cho clip #{clip.id}…")
        self._regen_worker = RegenerateVoiceWorker(
            clip.id,
            self.text_edit.toPlainText(),
            self.output_dir / "dub_segments",
            self.config,
        )
        self._regen_worker.done.connect(self._on_regen_done)
        self._regen_worker.failed.connect(self._on_regen_failed)
        self._regen_worker.start()

    def _on_regen_done(self, clip_id: int, raw_name: str, raw_dur_ms: int) -> None:
        self.regen_btn.setEnabled(True)
        if not self.project or not self.output_dir:
            return
        clip = self.project.dub_track.clip_by_id(clip_id)
        if not clip:
            return
        clip.raw_audio = raw_name
        clip.raw_duration_ms = raw_dur_ms
        clip.trim_in_ms = 0
        clip.trim_out_ms = 0
        clip.text = self.text_edit.toPlainText()
        if self.mixer:
            self.mixer.invalidate_clip_cache()
        cache_dir = self.output_dir / "_timeline_cache"
        wav_path = self.output_dir / "dub_segments" / raw_name
        self.canvas.clip_peaks[raw_name] = extract_peaks(wav_path, cache_dir)
        self._after_model_edit()
        self._set_status(f"Đã tạo lại giọng clip #{clip_id}")

    def _on_regen_failed(self, err: str) -> None:
        self.regen_btn.setEnabled(True)
        self._set_status(f"Tạo lại giọng lỗi: {err}")
