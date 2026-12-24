"""Native Qt shell for the stable video pipeline."""
from __future__ import annotations

import os
import sys
import threading
import winsound
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPalette, QPixmap, QRegion
from PySide6.QtWidgets import (
    QDialog, QFormLayout,
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
    QFileDialog, QFrame, QGraphicsDropShadowEffect, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QSlider, QSpinBox,
    QScrollArea, QStackedWidget, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTextEdit,
    QStyle, QVBoxLayout, QWidget,
)

from .components.machine_status import GpuSampler, collect_machine_status
from .components.motion import HoverLift, SlidingIndicator, fade_slide_in
from .config import config, load_app_config, save_app_config
from .modules.tts import list_voicestudio_voices, synthesize_voicestudio_speech
from .modules.tts.voicestudio_launcher import ensure_from_settings as ensure_voicestudio_ready
from .modules.manual_translation import export_source_for_translation, has_pending_source, import_translation_to_checkpoint
from .modules.workflow import LIVE_STAGE_KEYS, load_pending_segments, process_video, save_reviewed_segments
from .modules.video_processing.ffmpeg_wrapper import get_dims, probe_duration
from .utils.cover_band import DEFAULT_BAND_BOTTOM_PCT, DEFAULT_BAND_HEIGHT_PCT, DEFAULT_TOP_BOX_HEIGHT_PCT
from .utils.top_box_text import DEFAULT_TOP_BOX_TEXT
from .utils.live_options import LiveOptions
from .utils.output_folder import resolve_output_folder
from .utils.render_preview import resolve_render_preview, subtitle_time
from .utils.review_table import rows_to_segments, segments_to_rows
from .utils.translation_io import CONTEXT_FILE_NAME, export_for_translation, import_translation
from .helpers.preview_helpers import (
    load_render_meta, parse_srt_segments, render_local_preview_composite,
    resolve_latest_srt_output, wrap_preview_text,
)
from .views.timeline_editor import TimelineEditor
from .views.voicestudio_status import VoiceStudioStatusButton


def build_options(values: dict[str, Any]) -> dict[str, Any]:
    """Keep the Qt layer a thin adapter over the existing pipeline."""
    return {
        "source_input": values["source"].strip(), "cover_mode": values["cover_mode"],
        "video_speed": values["video_speed"],
        "subtitle_offset_sec": values["subtitle_offset_sec"],
        "subtitle_timing_scale": values["subtitle_timing_scale"],
        "srt_max_chars_per_line": values["srt_max_chars_per_line"],
        "subtitle_font_scale": values["subtitle_font_scale"],
        "subtitle_font_size": values["subtitle_font_size"],
        "subtitle_margin_px": values["subtitle_margin_px"],
        "band_bottom_pct": values["cover_band_bottom_pct"],
        "band_height_pct": values["cover_band_height_pct"],
        "blur_power": values["blur_power"],
        "top_box_pct": top_box_from_values(values),
        "top_box_text": values.get("top_box_text", ""),
        "auto_logo_cover": bool(values.get("auto_logo_cover", True)),
        "logo_ai_inpaint": bool(values.get("logo_ai_inpaint", True)),
        "logo_remove_ai_label": bool(values.get("logo_remove_ai_label", False)),
        "burn_sub": values["burn_sub"], "enable_dub": values["enable_dub"],
        "stop_after_translate": should_stop_for_review(values["enable_dub"], values.get("review_before_dub", False)),
        "isolate_vocals": bool(values.get("isolate_vocals", True)),
        "subtitle_source": values.get("subtitle_source", "whisper"),
        "dub_backend_mode": "voicestudio", "dub_mode": "preset",
        "dub_preset_voice": values["voice"], "dub_source_volume": 0.0,
        "dub_mix_mode": "tat_goc",
    }


def top_box_from_values(values: dict[str, Any]) -> tuple[float, float, float] | None:
    """(cách trái %, rộng %, cao %) của ô đen mép trên; None khi đang tắt."""
    if not values.get("top_box_enabled"):
        return None
    return (
        float(values.get("top_box_left_pct", 0.0)), float(values.get("top_box_width_pct", 100.0)),
        float(values.get("top_box_height_pct", DEFAULT_TOP_BOX_HEIGHT_PCT)),
    )


def should_stop_for_review(enable_dub: bool, review_before_dub: bool) -> bool:
    """Pause after translation only when a dub will follow and the user asked to review."""
    return bool(enable_dub and review_before_dub)


def configure_ai_translation(enabled: bool, base_url: str, api_key: str, model: str) -> str | None:
    """Apply AI translation credentials to this process only; never persist secrets."""
    os.environ["AI_TRANSLATION_ENABLED"] = "true" if enabled else "false"
    if not enabled:
        return None
    values = {
        "AI_TRANSLATION_BASE_URL": base_url.strip() or os.getenv("AI_TRANSLATION_BASE_URL", "").strip(),
        "AI_TRANSLATION_API_KEY": api_key.strip() or os.getenv("AI_TRANSLATION_API_KEY", "").strip(),
        "AI_TRANSLATION_MODEL": model.strip() or os.getenv("AI_TRANSLATION_MODEL", "").strip(),
    }
    if not all(values.values()):
        return "Bật dịch AI cần Endpoint, API key và Model."
    os.environ.update(values)
    return None


def set_google_translate_allowed(allowed: bool) -> None:
    """Luật kênh: mặc định cấm Google Dịch; chỉ bật khi người dùng tích ô 'đường cùng'."""
    os.environ["TRANSLATION_ALLOW_GOOGLE"] = "true" if allowed else "false"


def apply_recognition_settings(
    ai_enabled: bool, base_url: str, api_key: str, ai_model: str, whisper_model: str,
) -> tuple[str | None, str]:
    """Y3: áp ô AI + combo Whisper ĐANG HIỆN trên giao diện cho lượt 'Nhận diện lại'.

    `translate()` đọc AI từ biến môi trường và `transcribe_range()` đọc `config["whisper_model"]`;
    cả hai chỉ được đặt khi bấm Xử lý, nên không áp lại ở đây thì tab Biên tập dịch bằng Google
    dù ô AI đang tích (hoặc dùng model cũ). Trả (lỗi, nhãn); có lỗi thì KHÔNG được chạy tiếp.
    """
    error = configure_ai_translation(ai_enabled, base_url, api_key, ai_model)
    if error:
        return error, ""
    whisper = (whisper_model or "").strip()
    if whisper:
        config["whisper_model"] = whisper
    engine = f"AI {os.environ.get('AI_TRANSLATION_MODEL', '').strip()}" if ai_enabled else "Google Translate"
    return None, f"{engine} · Whisper {config.get('whisper_model', '')}"


def subtitle_at(segments: list[dict], timestamp: float) -> str:
    """Return the subtitle visible at timestamp, matching the SRT timeline."""
    for segment in segments:
        if float(segment["start"]) <= timestamp <= float(segment["end"]):
            return segment["text"]
    return ""


def format_timecode(seconds: float) -> str:
    total = max(0, int(round(seconds * 1000)))
    minutes, milliseconds = divmod(total, 60_000)
    return f"{minutes:02d}:{milliseconds // 1000:02d}.{milliseconds % 1000:03d}"


class GlassPanel(QFrame):
    def __init__(self, parent=None, prominent=False):
        super().__init__(parent)
        self.setObjectName("glassProminent" if prominent else "glassPanel")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(30 if prominent else 22)
        shadow.setOffset(0, 8 if prominent else 5)
        shadow.setColor(QColor(15, 35, 72, 24 if prominent else 16))
        self.setGraphicsEffect(shadow)


class _ComboPopupFilter(QObject):
    """Ensure QComboBox popup window stays translucent with clean rounded corners on Windows."""

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Show, QEvent.Resize):
            obj.setAttribute(Qt.WA_TranslucentBackground, True)
            pal = obj.palette()
            pal.setColor(QPalette.Window, Qt.transparent)
            obj.setPalette(pal)
            path = QPainterPath()
            path.addRoundedRect(QRectF(obj.rect()), 16, 16)
            obj.setMask(QRegion(path.toFillPolygon().toPolygon()))
        return False


def style_combo_popup(combo: QComboBox) -> QComboBox:
    """Apply rounded translucent Apple-style popup framing on Windows Qt6."""
    combo.setItemDelegate(QStyledItemDelegate(combo))
    view = combo.view()
    view.setAttribute(Qt.WA_StyledBackground, True)
    popup = view.window()
    popup.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    popup.setAttribute(Qt.WA_TranslucentBackground, True)
    popup_filter = _ComboPopupFilter(popup)
    popup.installEventFilter(popup_filter)
    return combo


class Worker(QObject):
    log = Signal(str)
    done = Signal(str)
    failed = Signal(str)
    # U6: (đường dẫn timeline dở, số câu đã có giọng, tổng số câu) — phát khi lồng tiếng ghi bản dở.
    partial = Signal(str, int, int)
    # U8: thiết lập thực tế của lượt (sau khi đọc lại giữa chừng), phát ngay trước ``done``.
    settled = Signal(object)

    def __init__(self, options, live=None, resume_after_review=False):
        super().__init__()
        self.options = options
        self.live = live
        self.resume_after_review = resume_after_review
        self.effective = dict(options)

    def _options_for(self, stage):
        """Được ``process_video`` gọi (trong luồng xử lý) ngay trước mỗi bước."""
        latest = self.live.get() if self.live else None
        if not latest or stage == "review" and self.resume_after_review:
            return {}
        if stage == "transcribe":
            config["whisper_model"] = latest["whisper_model"]
        if stage in ("translate", "dub"):
            error = configure_ai_translation(*latest["ai"])
            if error and stage == "translate":
                raise ValueError(error)
            if error:
                self.log.emit(f"[WARN] {error} Giữ cấu hình AI trước đó.")
        changes = {key: latest["options"][key] for key in LIVE_STAGE_KEYS[stage]}
        if stage == "cover" and changes["enable_dub"] and not latest["options"]["dub_preset_voice"]:
            raise ValueError("Đã bật lồng tiếng nhưng chưa chọn giọng.")
        changed = [key for key, value in changes.items() if self.effective.get(key, value) != value]
        if changed:
            self.log.emit(f"[INFO] Nhận thiết lập mới: {', '.join(changed)}")
        self.effective.update(changes)
        return changes

    def start(self):
        threading.Thread(target=self._run, name="video-processing", daemon=True).start()

    def _run(self):
        try:
            live = {"options_cb": self._options_for} if self.live else {}
            output = process_video(
                preview_cb=lambda path: self.partial.emit(str(path), 0, 0),
                **live,
                log_cb=self.log.emit,
                partial_cb=lambda path, done, total: self.partial.emit(str(path), int(done), int(total)),
                **self.options,
            )
            if output:
                self.settled.emit(dict(self.effective))
                self.done.emit(output)
            else:
                self.failed.emit("Xử lý thất bại; kiểm tra Nhật ký rồi bấm Xử lý để tiếp tục từ checkpoint.")
        except Exception as exc:
            self.failed.emit(str(exc))


class VoicePreviewWorker(QObject):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, text, voice):
        super().__init__()
        self.text = text
        self.voice = voice

    def start(self):
        threading.Thread(target=self._run, name="voice-preview", daemon=True).start()

    def _run(self):
        try:
            target = Path(__file__).resolve().parent.parent / "output" / "_preview_cache" / "qt_voice_preview.wav"
            target.parent.mkdir(parents=True, exist_ok=True)
            ensure_voicestudio_ready("http://127.0.0.1:3900")
            synthesize_voicestudio_speech(
                text=self.text, out_path=target, mode="preset", engine_mode="voicestudio",
                remote_api_base="http://127.0.0.1:3900", preset_voice=self.voice,
                ref_audio="", ref_text="", log_cb=None,
            )
            self.done.emit(str(target))
        except Exception as exc:
            self.failed.emit(str(exc))


PAGE_STUDIO, PAGE_EDITOR, PAGE_VOICE, PAGE_LOG = range(4)


class StudioWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = load_app_config()
        self.worker = None
        self._pending_options: dict[str, Any] | None = None
        self.setWindowTitle("Dubbing Extractor")
        self.resize(1360, 880)
        self.setMinimumSize(1080, 720)
        self._gpu_sampler = GpuSampler()
        self._build()
        self._refresh_machine()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_machine)
        self.timer.start(1500)

    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        sidebar = GlassPanel()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(224)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 18, 16, 16)
        brand = QLabel("Dubbing\nExtractor")
        brand.setObjectName("brand")
        side.addWidget(brand)
        eyebrow = QLabel("XƯỞNG BẢN ĐỊA HÓA VIDEO")
        eyebrow.setObjectName("eyebrow")
        side.addWidget(eyebrow)
        side.addSpacing(24)
        # Viên nền trượt theo mục đang chọn (tạo trước các nút để nằm dưới chúng).
        self.nav_indicator = SlidingIndicator(sidebar)
        self.nav = QButtonGroup(self)
        for index, label in enumerate(("Xử lý\nNguồn và xuất video", "Biên tập video\nPhụ đề, vùng che, giọng", "Lồng tiếng\nThiết lập VoiceStudio", "Nhật ký\nTiến trình trực tiếp")):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setChecked(index == 0)
            self.nav.addButton(button, index)
            button.clicked.connect(lambda _checked=False, page_index=index: self._switch_page(page_index))
            side.addWidget(button)
        side.addStretch()
        self.vs_status = VoiceStudioStatusButton()
        side.addWidget(self.vs_status)
        version = QLabel("v2.6  •  PySide6")
        version.setObjectName("muted")
        side.addWidget(version)
        layout.addWidget(sidebar)
        content = QVBoxLayout()
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Bản địa hóa video, gọn gàng.")
        title.setObjectName("pageTitle")
        title_box.addWidget(title)
        subtitle = QLabel("Tải, dịch, phụ đề, lồng tiếng. Video nguồn luôn được giữ nguyên.")
        subtitle.setObjectName("muted")
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch()
        self.machine = QLabel()
        self.machine.setObjectName("machine")
        self.machine.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        header.addWidget(self.machine)
        content.addLayout(header)
        self.pages = QStackedWidget()
        # Sidebar đi theo trang đang hiển thị, kể cả khi app tự đổi trang (không qua bấm nút).
        self.pages.currentChanged.connect(self._sync_nav)
        self.pages.addWidget(self._studio_page())
        self.timeline_editor = TimelineEditor(self.config)
        self.timeline_editor.settings_provider = self._recognition_settings
        self.timeline_editor.logMessage.connect(lambda text: self.log.append(text))  # Y3c: self.log tạo sau
        self.timeline_editor.add_inspector_section(self._preview_section())
        self._bind_cover_to_editor()
        for _w in (self.preview_font_scale, self.preview_font_size, self.preview_margin):
            _w.valueChanged.connect(self._sync_timeline_subtitle_style)
        self._sync_timeline_subtitle_style()
        self.timeline_editor.subtitleStyleEdited.connect(self._on_timeline_subtitle_style_edited)
        self.burn.toggled.connect(self.timeline_editor.set_burn_sub)
        self.timeline_editor.burnSubEdited.connect(self.burn.setChecked)
        self.pages.addWidget(self.timeline_editor)
        self.pages.addWidget(self._voice_page())
        self.pages.addWidget(self._activity_page())
        content.addWidget(self.pages, 1)
        layout.addLayout(content, 1)
        self.vs_status.online.connect(self._load_voices_if_empty)
        self.vs_status.message.connect(self._on_voicestudio_message)
        self._bind_settings_autosave()

    def _bind_cover_to_editor(self) -> None:
        """Nhóm ô che của cửa sổ chính cũng đổi project đang mở ở tab Biên tập (khung xem + video xuất)."""
        apply = self.timeline_editor.set_cover_values
        self.preview_band_bottom.valueChanged.connect(lambda v: apply(band_bottom_pct=v))
        self.preview_band_height.valueChanged.connect(lambda v: apply(band_height_pct=v))
        self.preview_power.valueChanged.connect(lambda v: apply(blur_power=v))

        def top_box(*_):
            apply(**self._top_box_values())

        for signal in (self.top_box_check.toggled, self.top_box_height.valueChanged, self.top_box_left.valueChanged,
                       self.top_box_width.valueChanged, self.top_box_text.textChanged):
            signal.connect(top_box)

    def _bind_settings_autosave(self) -> None:
        """Lưu thiết lập ngay khi đổi (trễ một nhịp), không đợi bấm 'Xử lý video'.

        Nối tín hiệu sau khi dựng xong giao diện để việc mở app không tự ghi config.
        """
        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(600)
        self._settings_timer.timeout.connect(self._save_settings)
        editor = self.timeline_editor
        signals = [w.valueChanged for w in (
            self.speed, self.preview_font_scale, self.preview_font_size, self.preview_margin,
            self.preview_chars, self.preview_band_bottom, self.preview_band_height, self.preview_power,
            self.preview_sub_offset, self.preview_timing_scale,
            self.top_box_height, self.top_box_left, self.top_box_width,
        )]
        signals += [w.toggled for w in (
            self.burn, self.isolate_vocals, self.dub, self.review_before_dub, self.ai_enabled, self.allow_google,
            self.top_box_check, self.auto_logo_check, self.logo_ai_check, self.ai_label_check, self.vs_autostart, editor.snap_chk, editor.ripple_chk, editor.show_sub_chk,
        )]
        signals += [w.currentIndexChanged for w in (self.model, self.cover, self.sub_source)]
        signals += [w.textChanged for w in (self.source, self.ai_base_url, self.ai_model, self.ai_api_key, self.voice_text, self.top_box_text)]
        for signal in signals:
            signal.connect(lambda *_: self._settings_timer.start())
        # Giọng chỉ lưu khi người dùng tự chọn/gõ: danh sách rỗng (VoiceStudio tắt) không được xóa giọng đã lưu.
        self.voice.textActivated.connect(self._on_voice_chosen)
        self.voice.lineEdit().editingFinished.connect(lambda: self._on_voice_chosen(self.voice.currentText()))

    def _on_voice_chosen(self, voice: str) -> None:
        if voice.strip() and voice != self.config.get("dub_preset_voice"):
            self.config["dub_preset_voice"] = voice
            self._settings_timer.start()

    def _save_settings(self) -> None:
        self._settings_timer.stop()
        values = {
            "source_input": self.source.text(),
            "whisper_model": self.model.currentText(),
            "cover_mode": self.cover.currentData(),
            "video_speed": self.speed.value(),
            "burn_sub": self.burn.isChecked(),
            "isolate_vocals": self.isolate_vocals.isChecked(),
            "subtitle_source": self.sub_source.currentData(),
            "enable_dub": self.dub.isChecked(),
            "voicestudio_autostart": self.vs_autostart.isChecked(),
            "review_before_dub": self.review_before_dub.isChecked(),
            "subtitle_font_scale": self.preview_font_scale.value(),
            "subtitle_font_size": self.preview_font_size.value(),
            "subtitle_margin_px": self.preview_margin.value(),
            "srt_max_chars_per_line": self.preview_chars.value(),
            "cover_band_bottom_pct": self.preview_band_bottom.value(),
            "cover_band_height_pct": self.preview_band_height.value(),
            "blur_power": self.preview_power.value(),
            "subtitle_offset_sec": self.preview_sub_offset.value(),
            "subtitle_timing_scale": self.preview_timing_scale.value(),
            "ai_translation_enabled": self.ai_enabled.isChecked(),
            "translation_allow_google": self.allow_google.isChecked(),
            "ai_translation_base_url": self.ai_base_url.text().strip(),
            "ai_translation_api_key": self.ai_api_key.text(),
            "ai_translation_model": self.ai_model.text().strip(),
            "tts_preview_text": self.voice_text.toPlainText(),
            "dub_preset_voice": self.config.get("dub_preset_voice", ""),
            "timeline_snap": self.timeline_editor.snap_chk.isChecked(),
            "timeline_ripple": self.timeline_editor.ripple_chk.isChecked(),
            "timeline_show_sub": self.timeline_editor.show_sub_chk.isChecked(),
        }
        values.update(self._top_box_values())
        values["auto_logo_cover"] = self.auto_logo_check.isChecked()
        values["logo_ai_inpaint"] = self.logo_ai_check.isChecked()
        values["logo_remove_ai_label"] = self.ai_label_check.isChecked()
        self.config.update(values)
        save_app_config(values)

    def _top_box_values(self) -> dict[str, Any]:
        return {
            "top_box_enabled": self.top_box_check.isChecked(),
            "top_box_left_pct": self.top_box_left.value(),
            "top_box_width_pct": self.top_box_width.value(),
            "top_box_height_pct": self.top_box_height.value(),
            "top_box_text": self.top_box_text.text(),
        }

    def closeEvent(self, event) -> None:
        if self._settings_timer.isActive():
            self._save_settings()
        editor = getattr(self, "timeline_editor", None)
        if editor is not None:
            editor.flush_pending()  # chỉnh sửa tab Biên tập còn chờ timer không được mất khi đóng
        super().closeEvent(event)

    def _on_timeline_subtitle_style_edited(self, font_size: int, margin_px: int) -> None:
        """Đổi lên/xuống hoặc cỡ chữ ở cột timeline -> cập nhật ô ở cửa sổ xem vùng che (và config qua valueChanged)."""
        self.preview_font_size.setValue(font_size)
        self.preview_margin.setValue(margin_px)

    def _sync_timeline_subtitle_style(self) -> None:
        if not hasattr(self, "timeline_editor"):
            return
        self.config["subtitle_font_scale"] = self.preview_font_scale.value()
        self.config["subtitle_font_size"] = self.preview_font_size.value()
        self.config["subtitle_margin_px"] = self.preview_margin.value()
        self.timeline_editor.set_subtitle_style(
            font_scale=self.preview_font_scale.value(),
            font_size=self.preview_font_size.value(),
            margin_px=self.preview_margin.value(),
        )

    def _sync_nav(self, index: int) -> None:
        """Sidebar đi theo trang đang hiển thị, kể cả khi app tự đổi trang (không qua bấm nút)."""
        button = self.nav.button(index)
        if button is None:
            return
        button.setChecked(True)
        self.nav_indicator.follow(button)

    def showEvent(self, event):  # noqa: N802 (tên của Qt)
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self._sync_nav(self.pages.currentIndex()))

    def resizeEvent(self, event):  # noqa: N802 (tên của Qt)
        super().resizeEvent(event)
        self.nav_indicator.resync()

    def _switch_page(self, index: int):
        prev_index = self.pages.currentIndex()
        self.pages.setCurrentIndex(index)
        self._sync_nav(index)
        if index == PAGE_EDITOR:
            self._sync_timeline_subtitle_style()
            if self.timeline_editor.project is None:
                self.timeline_editor.load()
        # Trang Biên tập có khung video vẽ riêng: không phủ hiệu ứng mờ lên nó.
        if prev_index == index or index == PAGE_EDITOR:
            return
        page = self.pages.widget(index)
        if page is not None:
            self._page_anim = fade_slide_in(page)

    def _title(self, title, text):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 8)
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        layout.addWidget(label)
        hint = QLabel(text)
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return box

    def _set_icon(self, button, icon_type):
        """Use platform-standard icons with clean spacing before button text."""
        button.setIcon(self.style().standardIcon(icon_type))
        button.setIconSize(QSize(15, 15))
        text = button.text().lstrip()
        if text:
            button.setText(f" {text}")

    def _studio_page(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        # Cuộn dọc: khi bảng review hiện ra, các card giữ đủ chiều cao thay vì bị nén đè lên nhau.
        self.studio_scroll = QScrollArea()
        self.studio_scroll.setObjectName("studioScroll")
        self.studio_scroll.setWidgetResizable(True)
        self.studio_scroll.setFrameShape(QFrame.NoFrame)
        canvas = QWidget()
        canvas.setObjectName("studioCanvas")
        grid = QGridLayout(canvas)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(16)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        source = GlassPanel(prominent=True)
        source_layout = QVBoxLayout(source)
        source_layout.setContentsMargins(22, 22, 22, 22)
        source_layout.addWidget(self._title("Nguồn video", "Dán liên kết hoặc chọn video trong máy."))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.source = QLineEdit(self.config.get("source_input", ""))
        self.source.setPlaceholderText("YouTube, Bilibili, Douyin hoặc đường dẫn video")
        row.addWidget(self.source, 1)
        choose = QPushButton("Chọn file")
        choose.setObjectName("secondaryButton")
        self._set_icon(choose, QStyle.SP_DialogOpenButton)
        choose.clicked.connect(self._choose_file)
        row.addWidget(choose)
        source_layout.addLayout(row)
        grid.addWidget(source, 0, 0, 1, 2)
        render = GlassPanel()
        render_layout = QVBoxLayout(render)
        render_layout.setContentsMargins(22, 22, 22, 22)
        render_layout.addWidget(self._title("Xuất video", "Thông số áp dụng sau khi tải, video nguồn không bị thay đổi."))
        form = QGridLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(8)
        self.model = style_combo_popup(QComboBox())
        self.model.addItems(["tiny", "base", "small", "medium", "large"])
        self.model.setCurrentText(self.config.get("whisper_model", "base"))
        self.cover = style_combo_popup(QComboBox())
        self.cover.addItem("Làm mờ phụ đề gốc", "blur")
        self.cover.addItem("Thanh đen", "blackbar")
        self.cover.addItem("Giữ phụ đề gốc", "none")
        self.cover.setCurrentIndex(max(0, self.cover.findData(self.config.get("cover_mode", "blur"))))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 4.0)
        self.speed.setSingleStep(0.05)
        self.speed.setValue(float(self.config.get("video_speed", 1.0)))
        self.speed.setSuffix(" x")
        self.burn = QCheckBox("Ghi phụ đề Việt vào video xuất")
        self.burn.setChecked(bool(self.config.get("burn_sub", False)))
        self.isolate_vocals = QCheckBox("Tách nhạc nền trước khi nhận dạng giọng")
        self.isolate_vocals.setChecked(bool(self.config.get("isolate_vocals", True)))
        self.sub_source = style_combo_popup(QComboBox())
        self.sub_source.addItem("Kết hợp Whisper và chữ trên hình", "both")
        self.sub_source.addItem("Chỉ Whisper", "whisper")
        self.sub_source.addItem("Chỉ chữ trên hình (OCR)", "ocr")
        self.sub_source.setCurrentIndex(max(0, self.sub_source.findData(self.config.get("subtitle_source", "both"))))
        self.sub_source.setToolTip("OCR tự dò độ cao phụ đề gốc; chỉ khi dò không ra mới quét theo dải che.")
        fields = (
            ("Mô hình Whisper", self.model),
            ("Xử lý phụ đề gốc", self.cover),
            ("Tốc độ video xuất", self.speed),
        )
        for index, (name, widget) in enumerate(fields):
            column = index % 2
            row_index = (index // 2) * 2
            form.addWidget(QLabel(name), row_index, column)
            form.addWidget(widget, row_index + 1, column)
        form.addWidget(self.burn, 3, 1)
        render_layout.addLayout(form)
        render_layout.addWidget(self.isolate_vocals)
        render_layout.addWidget(QLabel("Nguồn lời thoại"))
        render_layout.addWidget(self.sub_source)
        grid.addWidget(render, 1, 0)
        action = GlassPanel()
        action_layout = QVBoxLayout(action)
        action_layout.setContentsMargins(22, 22, 22, 22)
        action_layout.addWidget(self._title("Sẵn sàng xử lý", "Mọi bước hiển thị trực tiếp tại Nhật ký."))
        self.status = QLabel("Chờ xử lý · chưa có tác vụ")
        self.status.setObjectName("statusIdle")
        action_layout.addWidget(self.status)
        action_layout.addStretch()
        self.start_button = QPushButton("Xử lý video")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self._start)
        action_layout.addWidget(self.start_button)
        self.continue_button = QPushButton("Tiếp tục xử lý")
        self.continue_button.setObjectName("primaryButton")
        self.continue_button.clicked.connect(self._continue_after_review)
        self.continue_button.hide()
        action_layout.addWidget(self.continue_button)
        output = QPushButton("Mở thư mục output")
        output.setObjectName("secondaryButton")
        self._set_icon(output, QStyle.SP_DirOpenIcon)
        output.clicked.connect(self._open_output)
        action_layout.addWidget(output)
        grid.addWidget(action, 1, 1)
        ai = GlassPanel()
        ai_layout = QVBoxLayout(ai)
        ai_layout.setContentsMargins(22, 18, 22, 18)
        ai_layout.addWidget(self._title("Dịch AI", "Tùy chọn: nhanh hơn, theo ngữ cảnh. API key được lưu cục bộ trong config.json."))
        self.ai_enabled = QCheckBox("Dùng API AI tương thích OpenAI")
        self.ai_enabled.setChecked(bool(self.config.get("ai_translation_enabled", False)))
        ai_layout.addWidget(self.ai_enabled)
        self.allow_google = QCheckBox("Cho phép Google Dịch khi AI hỏng (đường cùng)")
        self.allow_google.setToolTip(
            "Mặc định app KHÔNG dùng Google Dịch: AI lỗi thì chờ, thử lại rồi dừng để bạn dịch bằng AI khác.\n"
            "Chỉ tích ô này khi đã hết cách.")
        self.allow_google.setChecked(bool(self.config.get("translation_allow_google", False)))
        set_google_translate_allowed(self.allow_google.isChecked())
        self.allow_google.toggled.connect(set_google_translate_allowed)
        ai_layout.addWidget(self.allow_google)
        ai_form = QGridLayout()
        ai_form.setHorizontalSpacing(16)
        ai_form.setVerticalSpacing(8)
        self.ai_base_url = QLineEdit(self.config.get("ai_translation_base_url", "http://localhost:20128/v1"))
        self.ai_base_url.setPlaceholderText("http://localhost:20128/v1")
        self.ai_model = QLineEdit(self.config.get("ai_translation_model", ""))
        self.ai_model.setPlaceholderText("Tên model trên server")
        self.ai_api_key = QLineEdit(self.config.get("ai_translation_api_key", ""))
        self.ai_api_key.setEchoMode(QLineEdit.Password)
        self.ai_api_key.setPlaceholderText("Lưu cục bộ trong config.json")
        ai_form.addWidget(QLabel("Endpoint"), 0, 0)
        ai_form.addWidget(QLabel("Model"), 0, 1)
        ai_form.addWidget(self.ai_base_url, 1, 0)
        ai_form.addWidget(self.ai_model, 1, 1)
        ai_form.addWidget(QLabel("API key"), 2, 0, 1, 2)
        ai_form.addWidget(self.ai_api_key, 3, 0, 1, 2)
        ai_layout.addLayout(ai_form)
        grid.addWidget(ai, 2, 0, 1, 2)
        manual = GlassPanel()
        manual_layout = QVBoxLayout(manual)
        manual_layout.setContentsMargins(22, 18, 22, 18)
        manual_layout.addWidget(self._title(
            "Dịch thủ công bằng AI ngoài (Gemini)",
            "Dùng khi bước dịch tự động bị dừng (ví dụ Google báo 429). Xuất file, đưa cho Gemini cùng bản hướng dẫn, rồi nhập bản đã dịch và bấm Xử lý để chạy tiếp từ bước 4.",
        ))
        manual_row = QHBoxLayout()
        manual_row.setSpacing(10)
        self.manual_export_button = QPushButton("Xuất file cho Gemini")
        self.manual_export_button.clicked.connect(self._manual_export)
        self.manual_import_button = QPushButton("Nhập bản Gemini đã dịch")
        self.manual_import_button.clicked.connect(self._manual_import)
        for button in (self.manual_export_button, self.manual_import_button):
            button.setObjectName("secondaryButton")
            manual_row.addWidget(button)
        manual_row.addStretch()
        manual_layout.addLayout(manual_row)
        manual.hide()
        self.manual_panel = manual
        grid.addWidget(manual, 3, 0, 1, 2)
        review = GlassPanel()
        review_layout = QVBoxLayout(review)
        review_layout.setContentsMargins(22, 18, 22, 18)
        review_layout.addWidget(self._title(
            "Kiểm tra bản dịch",
            "Sửa thời gian hoặc nội dung nếu cần rồi bấm Tiếp tục xử lý. Dòng tô vàng có thời gian ước lượng theo tỉ lệ ký tự, rủi ro cao hơn: nên xem kỹ.",
        ))
        self.review_table = QTableWidget(0, 3)
        self.review_table.setHorizontalHeaderLabels(["Bắt đầu", "Kết thúc", "Bản dịch"])
        self.review_table.horizontalHeader().setStretchLastSection(True)
        self.review_table.setColumnWidth(0, 110)
        self.review_table.setColumnWidth(1, 110)
        self.review_table.setMinimumHeight(280)
        review_layout.addWidget(self.review_table)
        file_row = QHBoxLayout()
        file_row.setSpacing(10)
        self.export_button = QPushButton("Xuất file để dịch")
        self.export_button.clicked.connect(self._export_translation)
        self.import_button = QPushButton("Nhập bản đã sửa")
        self.import_button.clicked.connect(self._import_translation)
        for button in (self.export_button, self.import_button):
            button.setObjectName("secondaryButton")
            file_row.addWidget(button)
        file_row.addStretch()
        review_layout.addLayout(file_row)
        review.hide()
        self.review_panel = review
        self._review_segments: list[dict] = []
        grid.addWidget(review, 4, 0, 1, 2)
        grid.setRowStretch(5, 1)  # phần cao dư dồn xuống đáy, các card vẫn neo trên cùng
        self.studio_scroll.setWidget(canvas)
        # setWidget() bật autoFillBackground, phải tắt sau đó để giữ nền của cửa sổ.
        canvas.setAutoFillBackground(False)
        self.studio_scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(self.studio_scroll)
        return page

    def _voice_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        card = GlassPanel(prominent=True)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 22, 22, 22)
        card_layout.addWidget(self._title("Lồng tiếng Việt", "Tùy chọn VoiceStudio cục bộ. Trọng số OmniVoice là CC-BY-NC."))
        self.dub = QCheckBox("Tạo video lồng tiếng Việt")
        self.dub.setChecked(bool(self.config.get("enable_dub", False)))
        card_layout.addWidget(self.dub)
        self.review_before_dub = QCheckBox("Dừng lại để kiểm tra bản dịch trước khi lồng tiếng")
        self.review_before_dub.setChecked(bool(self.config.get("review_before_dub", True)))
        self.review_before_dub.setEnabled(self.dub.isChecked())
        self.dub.toggled.connect(self.review_before_dub.setEnabled)
        card_layout.addWidget(self.review_before_dub)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(QLabel("Giọng VoiceStudio"))
        self.voice = style_combo_popup(QComboBox())
        self.voice.setEditable(True)
        row.addWidget(self.voice, 1)
        refresh = QPushButton("Tải lại giọng")
        refresh.setObjectName("secondaryButton")
        self._set_icon(refresh, QStyle.SP_BrowserReload)
        refresh.clicked.connect(self._load_voices)
        row.addWidget(refresh)
        card_layout.addLayout(row)
        service_row = QHBoxLayout()
        self.vs_autostart = QCheckBox("Tự khởi động VoiceStudio khi cần")
        self.vs_autostart.setChecked(bool(self.config.get("voicestudio_autostart", True)))
        service_row.addWidget(self.vs_autostart, 1)
        choose_vs = QPushButton("Chọn VoiceStudio.exe")
        choose_vs.setObjectName("secondaryButton")
        choose_vs.clicked.connect(lambda: self.vs_status.choose_executable())
        service_row.addWidget(choose_vs)
        card_layout.addLayout(service_row)
        card_layout.addWidget(QLabel("Nội dung nghe thử"))
        self.voice_text = QTextEdit(self.config.get("tts_preview_text", "Xin chào, đây là giọng đọc mẫu tiếng Việt."))
        self.voice_text.setObjectName("previewText")
        self.voice_text.setFixedHeight(90)
        card_layout.addWidget(self.voice_text)
        voice_actions = QHBoxLayout()
        self.voice_preview = QPushButton("Nghe thử giọng")
        self.voice_preview.setObjectName("primaryButton")
        self.voice_preview.clicked.connect(self._play_voice_preview)
        stop_voice = QPushButton("Dừng nghe")
        stop_voice.setObjectName("secondaryButton")
        stop_voice.clicked.connect(lambda: winsound.PlaySound(None, winsound.SND_PURGE))
        voice_actions.addWidget(self.voice_preview)
        voice_actions.addWidget(stop_voice)
        card_layout.addLayout(voice_actions)
        self.voice_status = QLabel("Chọn giọng rồi nghe thử qua VoiceStudio cục bộ.")
        self.voice_status.setObjectName("muted")
        card_layout.addWidget(self.voice_status)
        layout.addWidget(card)
        layout.addStretch()
        # Không hỏi VoiceStudio lúc mở app (chặn giao diện, có khi còn tự bật VoiceStudio); nạp khi nó báo online.
        saved = self.config.get("dub_preset_voice", "")
        if saved:
            self.voice.addItem(saved)
        return page

    def _preview_section(self) -> QWidget:
        """Nhóm 'Vùng che & phụ đề gốc' ở cột phải tab Biên tập video; ảnh và SRT nằm ở cửa sổ riêng."""
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(6)
        header = QLabel("Vùng che & phụ đề gốc")
        header.setStyleSheet("font-weight:700;")
        layout.addWidget(header)
        hint = QLabel("Canh dải mờ ở 'Xem vùng che' cho khít sub gốc, rồi bấm Xử lý video để áp dụng.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        def double_spin(low, high, step, key, default):
            spin = QDoubleSpinBox()
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setValue(float(self.config.get(key, default)))
            return spin

        def int_spin(low, high, key, default):
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setValue(int(self.config.get(key, default)))
            return spin

        self.preview_font_scale = double_spin(0.5, 2.5, 0.1, "subtitle_font_scale", 1.0)
        self.preview_font_size = int_spin(0, 96, "subtitle_font_size", 0)
        self.preview_chars = int_spin(20, 80, "srt_max_chars_per_line", 45)
        self.preview_band_bottom = double_spin(0.0, 95.0, 0.5, "cover_band_bottom_pct", DEFAULT_BAND_BOTTOM_PCT)
        self.preview_band_height = double_spin(2.0, 50.0, 0.5, "cover_band_height_pct", DEFAULT_BAND_HEIGHT_PCT)
        for spin in (self.preview_band_bottom, self.preview_band_height):
            spin.setDecimals(1)
            spin.setSuffix(" %")
        self.preview_power = int_spin(1, 10, "blur_power", 4)
        self.preview_sub_offset = double_spin(-30.0, 30.0, 0.1, "subtitle_offset_sec", 0.0)
        self.preview_timing_scale = double_spin(0.5, 2.0, 0.05, "subtitle_timing_scale", 1.0)
        self.preview_margin = int_spin(-240, 240, "subtitle_margin_px", 0)
        self.preview_margin.setSingleStep(4)
        self.preview_margin.setSuffix(" px")

        form = QFormLayout()
        form.setSpacing(6)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        for name, widget in (
            ("Tỷ lệ chữ", self.preview_font_scale), ("Ký tự/dòng", self.preview_chars),
            ("Dải mờ cách đáy", self.preview_band_bottom), ("Độ cao dải mờ", self.preview_band_height),
            ("Độ mờ", self.preview_power), ("Lệch giờ (s)", self.preview_sub_offset),
            ("Tỷ lệ timing", self.preview_timing_scale),
        ):
            form.addRow(name, widget)
        layout.addLayout(form)

        self.auto_logo_check = QCheckBox("Tự dò và che logo/watermark ở góc video")
        self.auto_logo_check.setToolTip(
            "Trước khi che sub, app dò logo/watermark đứng yên ở 4 góc video và xoá suốt video.\n"
            "Kết quả ghi trong Nhật ký; nếu sót logo thì bật thêm ô đen bên dưới.")
        self.auto_logo_check.setChecked(bool(self.config.get("auto_logo_cover", True)))
        self.logo_ai_check = QCheckBox("Xoá logo bằng AI (đẹp hơn, chậm hơn)")
        self.logo_ai_check.setToolTip(
            "AI vẽ lại phần nền sau logo thay vì làm nhoè, xoá cả tên kênh mờ trôi quanh khung hình.\n"
            "Chạy lúc xuất video, phim 2 tiếng có thể thêm hơn 1 giờ cho mỗi logo.\n"
            "Chỉ dùng cho video của bạn hoặc đã được chủ kênh đồng ý.\n"
            "Tắt đi thì dùng cách làm nhoè cũ (nhanh). Máy không chạy được AI thì app tự dùng cách cũ.")
        self.logo_ai_check.setChecked(bool(self.config.get("logo_ai_inpaint", True)))
        self.logo_ai_check.setEnabled(self.auto_logo_check.isChecked())
        self.auto_logo_check.toggled.connect(self.logo_ai_check.setEnabled)
        self.ai_label_check = QCheckBox("Xoá cả nhãn \"nội dung AI\" ở góc video")
        self.ai_label_check.setToolTip(
            "Mặc định app chừa lại dòng công bố nội dung AI/hư cấu của phim gốc.\n"
            "Nếu xoá, hãy bật khai báo nội dung tổng hợp/đã chỉnh sửa khi đăng YouTube, TikTok.")
        self.ai_label_check.setChecked(bool(self.config.get("logo_remove_ai_label", False)))
        self.ai_label_check.setEnabled(self.auto_logo_check.isChecked())
        self.auto_logo_check.toggled.connect(self.ai_label_check.setEnabled)
        self.top_box_check = QCheckBox("Bôi đen mép trên (che logo)")
        self.top_box_check.setToolTip(
            "Tô đen một ô sát mép trên suốt cả video. Thu hẹp 'Rộng' và tăng 'Cách trái' để chỉ che góc có logo.\n"
            "Chỉ dùng cho video của bạn hoặc đã được chủ kênh đồng ý.")
        self.top_box_check.setChecked(bool(self.config.get("top_box_enabled", False)))
        self.top_box_height = double_spin(1.0, 50.0, 0.5, "top_box_height_pct", DEFAULT_TOP_BOX_HEIGHT_PCT)
        self.top_box_left = double_spin(0.0, 99.0, 1.0, "top_box_left_pct", 0.0)
        self.top_box_width = double_spin(1.0, 100.0, 1.0, "top_box_width_pct", 100.0)
        top_form = QFormLayout()
        top_form.setSpacing(6)
        top_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        top_spins = (self.top_box_height, self.top_box_left, self.top_box_width)
        for name, spin in zip(("Ô đen cao", "Ô đen cách trái", "Ô đen rộng"), top_spins):
            spin.setDecimals(1)
            spin.setSuffix(" %")
            spin.setEnabled(self.top_box_check.isChecked())
            top_form.addRow(name, spin)
        self.top_box_text = QLineEdit(str(self.config.get("top_box_text", DEFAULT_TOP_BOX_TEXT)))
        self.top_box_text.setPlaceholderText("Để trống: chỉ tô đen")
        self.top_box_text.setToolTip("Chữ căn giữa ô đen; từ cuối cùng nằm trên nút đỏ.")
        self.top_box_text.setEnabled(self.top_box_check.isChecked())
        top_form.addRow("Chữ trên ô đen", self.top_box_text)
        self.top_box_check.toggled.connect(
            lambda on: [widget.setEnabled(on) for widget in (*top_spins, self.top_box_text)])
        layout.addWidget(self.auto_logo_check)
        layout.addWidget(self.logo_ai_check)
        layout.addWidget(self.ai_label_check)
        layout.addWidget(self.top_box_check)
        layout.addLayout(top_form)
        self.open_preview_button = QPushButton("Xem vùng che")
        self.open_preview_button.setObjectName("secondaryButton")
        self.open_preview_button.setToolTip("Khung FFmpeg kèm vùng che và SRT gốc; dùng được cả khi video không lồng tiếng.")
        self.open_preview_button.clicked.connect(self._open_preview_dialog)
        layout.addWidget(self.open_preview_button)
        self.editor_output_button = QPushButton("Mở thư mục output")
        self.editor_output_button.setObjectName("secondaryButton")
        self.editor_output_button.clicked.connect(lambda _checked=False: self._open_output())
        layout.addWidget(self.editor_output_button)

        self._build_preview_dialog()
        for widget in (self.preview_font_scale, self.preview_font_size, self.preview_chars, self.preview_band_bottom,
                       self.preview_band_height, self.preview_power, self.preview_sub_offset,
                       self.preview_timing_scale, self.preview_margin,
                       self.top_box_height, self.top_box_left, self.top_box_width):
            widget.valueChanged.connect(self._refresh_open_preview)
        self.top_box_check.toggled.connect(self._refresh_open_preview)
        self.top_box_text.textChanged.connect(self._refresh_open_preview)
        return section

    def _build_preview_dialog(self) -> None:
        self.preview_dialog = QDialog(self)
        self.preview_dialog.setWindowTitle("Xem vùng che & phụ đề gốc")
        self.preview_dialog.resize(1100, 680)
        layout = QHBoxLayout(self.preview_dialog)
        visual_layout = QVBoxLayout()
        self.preview_image = QLabel("Tải video đã render để xem trước vị trí phụ đề.")
        self.preview_image.setObjectName("previewImage")
        self.preview_image.setAlignment(Qt.AlignCenter)
        self.preview_image.setMinimumSize(520, 360)
        visual_layout.addWidget(self.preview_image, 1)
        self.preview_time = QSlider(Qt.Horizontal)
        self.preview_time.setEnabled(False)
        self.preview_time.valueChanged.connect(self._render_preview)
        visual_layout.addWidget(self.preview_time)
        self.preview_status = QLabel("Chưa tải video render")
        self.preview_status.setObjectName("muted")
        visual_layout.addWidget(self.preview_status)
        layout.addLayout(visual_layout, 2)
        side = QVBoxLayout()
        side.addWidget(QLabel("SRT phụ đề Việt"))
        self.preview_text = QTextEdit(self.config.get("preview_text", "Xem trước phụ đề"))
        self.preview_text.setObjectName("previewText")
        side.addWidget(self.preview_text, 1)
        srt_actions = QHBoxLayout()
        load_srt = QPushButton("Tải SRT")
        load_srt.setObjectName("secondaryButton")
        load_srt.setAutoDefault(False)
        self._set_icon(load_srt, QStyle.SP_DialogOpenButton)
        load_srt.clicked.connect(self._load_preview)
        save_srt = QPushButton("Lưu SRT")
        save_srt.setObjectName("secondaryButton")
        save_srt.setAutoDefault(False)
        self._set_icon(save_srt, QStyle.SP_DialogSaveButton)
        save_srt.clicked.connect(self._save_preview_srt)
        srt_actions.addWidget(load_srt)
        srt_actions.addWidget(save_srt)
        side.addLayout(srt_actions)
        form = QFormLayout()
        form.addRow("Cỡ chữ (0 tự động)", self.preview_font_size)
        form.addRow("Lệch vị trí phụ đề", self.preview_margin)
        side.addLayout(form)
        refresh = QPushButton("Cập nhật xem trước")
        refresh.setObjectName("primaryButton")
        refresh.setAutoDefault(False)
        self._set_icon(refresh, QStyle.SP_BrowserReload)
        refresh.clicked.connect(self._load_preview)
        side.addWidget(refresh)
        layout.addLayout(side, 1)
        self.preview_video = None
        self.preview_srt = None
        self.preview_meta = {}
        self.preview_duration = 0.0
        self.preview_dimensions = None

    def _refresh_open_preview(self, *_args) -> None:
        """Chỉ dựng khung FFmpeg khi cửa sổ xem vùng che đang mở; lúc mở sẽ tự vẽ lại."""
        if self.preview_dialog.isVisible():
            self._render_preview()

    def _latest_render_dir(self) -> str:
        output_root = Path(__file__).resolve().parent.parent / "output"
        return resolve_latest_srt_output(self.config.get("last_render_dir", ""), output_root)

    def _open_preview_dialog(self) -> None:
        latest = self._latest_render_dir()
        stale = not self.preview_video or (latest and Path(self.preview_video).parent != Path(latest))
        self.preview_dialog.show()
        self.preview_dialog.raise_()
        # Cùng một bản render thì chỉ vẽ lại, tránh nạp đè phần SRT đang sửa dở.
        if stale:
            self._load_preview()
        else:
            self._render_preview()

    def _activity_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        card = GlassPanel(prominent=True)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        top_row = QHBoxLayout()
        top_row.addWidget(self._title("Nhật ký", "Tiến trình xử lý trực tiếp."), 1)
        self.copy_log_btn = QPushButton("Sao chép")
        self.copy_log_btn.setObjectName("secondaryButton")
        self.copy_log_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.log.toPlainText()))
        top_row.addWidget(self.copy_log_btn)
        self.clear_log_btn = QPushButton("Xóa nhật ký")
        self.clear_log_btn.setObjectName("secondaryButton")
        self.clear_log_btn.clicked.connect(lambda: self.log.clear())
        top_row.addWidget(self.clear_log_btn)
        card_layout.addLayout(top_row)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setObjectName("log")
        card_layout.addWidget(self.log, 1)
        layout.addWidget(card, 1)
        return page

    def _load_voices(self):
        current = self.voice.currentText() or self.config.get("dub_preset_voice", "")
        self.voice.clear()
        try:
            self.voice.addItems(list_voicestudio_voices())
        except Exception:
            pass
        self.voice.setCurrentText(current)

    def _on_voicestudio_message(self, text: str) -> None:
        self.log.append(text)
        self.voice_status.setText(text.lstrip("->✓ "))

    def _load_voices_if_empty(self) -> None:
        # Gọi VoiceStudio ngay trên luồng giao diện nên chỉ làm khi thật sự cần.
        if self.voice.count() <= 1:  # mới có giọng đã lưu, chưa có danh sách thật
            self._load_voices()

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn video", "", "Video (*.mp4 *.mkv *.mov *.avi *.webm)")
        if path:
            self.source.setText(path)

    def _play_voice_preview(self):
        text = self.voice_text.toPlainText().strip()
        voice = self.voice.currentText().strip()
        if not text or not voice:
            self.voice_status.setText("Nhập nội dung và chọn giọng trước khi nghe thử.")
            return
        self.voice_preview.setEnabled(False)
        self.voice_status.setText("Đang tạo audio nghe thử…")

        self.voice_worker = VoicePreviewWorker(text, voice)
        self.voice_worker.done.connect(self._voice_preview_ready)
        self.voice_worker.failed.connect(self._voice_preview_failed)
        self.voice_worker.start()

    def _voice_preview_ready(self, path):
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        self.voice_status.setText("Đang phát audio nghe thử.")
        self.voice_preview.setEnabled(True)

    def _voice_preview_failed(self, message):
        self.voice_status.setText(f"Nghe thử lỗi: {message}")
        self.voice_preview.setEnabled(True)

    def _recognition_settings(self) -> tuple[str | None, str]:
        """Y3: thiết lập AI/Whisper đang chọn, cho 'Nhận diện lại' ở tab Biên tập (gọi ở luồng GUI)."""
        return apply_recognition_settings(
            self.ai_enabled.isChecked(), self.ai_base_url.text(), self.ai_api_key.text(),
            self.ai_model.text(), self.model.currentText(),
        )

    def _start(self):
        ai_error = configure_ai_translation(
            self.ai_enabled.isChecked(), self.ai_base_url.text(),
            self.ai_api_key.text(), self.ai_model.text(),
        )
        if ai_error:
            self.status.setText(ai_error)
            return
        values = self._run_values()
        if not values["source"].strip() or values["enable_dub"] and not values["voice"]:
            self.status.setText("Nhập nguồn video và chọn giọng khi bật lồng tiếng.")
            return
        save_app_config({
            **values, "source_input": values["source"], "dub_backend_mode": "voicestudio",
            "dub_preset_voice": values["voice"],
            "ai_translation_enabled": self.ai_enabled.isChecked(),
            "translation_allow_google": self.allow_google.isChecked(),
            "ai_translation_base_url": self.ai_base_url.text().strip(),
            "ai_translation_api_key": self.ai_api_key.text(),
            "ai_translation_model": self.ai_model.text().strip(),
        })
        config["whisper_model"] = values["whisper_model"]
        self.pages.setCurrentIndex(PAGE_LOG)
        self.status.setText("Đang xử lý · Nhật ký đang cập nhật trực tiếp")
        self.start_button.setEnabled(False)
        self.continue_button.hide()
        self.review_panel.hide()
        self.manual_panel.hide()
        self.log.clear()
        options = build_options(values)
        self._pending_options = dict(options) if options["stop_after_translate"] else None
        self._run_worker(options)

    def _run_values(self) -> dict[str, Any]:
        """Thiết lập xử lý đang hiện trên giao diện."""
        values = {
            "source": self.source.text(), "cover_mode": self.cover.currentData(), "whisper_model": self.model.currentText(), "video_speed": self.speed.value(), "burn_sub": self.burn.isChecked(), "isolate_vocals": self.isolate_vocals.isChecked(), "subtitle_source": self.sub_source.currentData(), "enable_dub": self.dub.isChecked(), "review_before_dub": self.review_before_dub.isChecked(), "voice": self.voice.currentText(),
            "subtitle_offset_sec": self.preview_sub_offset.value(), "subtitle_timing_scale": self.preview_timing_scale.value(), "srt_max_chars_per_line": self.preview_chars.value(), "subtitle_font_scale": self.preview_font_scale.value(), "subtitle_font_size": self.preview_font_size.value(), "subtitle_margin_px": self.preview_margin.value(), "cover_band_bottom_pct": self.preview_band_bottom.value(), "cover_band_height_pct": self.preview_band_height.value(), "blur_power": self.preview_power.value(),
        }
        values.update(self._top_box_values())
        values["auto_logo_cover"] = self.auto_logo_check.isChecked()
        values["logo_ai_inpaint"] = self.logo_ai_check.isChecked()
        values["logo_remove_ai_label"] = self.ai_label_check.isChecked()
        return values

    def _publish_live_options(self) -> None:
        """Chụp giao diện (ở luồng GUI) để luồng xử lý đọc; widget không được đọc từ luồng khác."""
        values = self._run_values()
        self._live.set({
            "options": build_options(values), "whisper_model": values["whisper_model"],
            "ai": (self.ai_enabled.isChecked(), self.ai_base_url.text(), self.ai_api_key.text(), self.ai_model.text()),
        })

    def _on_run_settled(self, effective) -> None:
        # Tick/bỏ tick "dừng để kiểm tra" giữa chừng phải đổi cả cách xử lý khi lượt kết thúc.
        self._pending_options = dict(effective) if effective.get("stop_after_translate") else None

    def _run_worker(self, options, resume_after_review=False):
        self._editor_auto_opened = False
        self._live = LiveOptions()
        self._publish_live_options()
        if not hasattr(self, "_live_timer"):
            self._live_timer = QTimer(self)
            self._live_timer.setInterval(300)
            self._live_timer.timeout.connect(self._publish_live_options)
        self._live_timer.start()
        self.worker = Worker(options, self._live, resume_after_review)
        self.worker.settled.connect(self._on_run_settled)
        self.worker.log.connect(self.log.append)
        self.worker.partial.connect(self._on_partial_timeline)
        self.worker.done.connect(self._complete)
        self.worker.failed.connect(self._failed)
        for signal in (self.worker.done, self.worker.failed):
            signal.connect(self._live_timer.stop)
        self.worker.start()

    def _on_partial_timeline(self, path, done, total):
        """U6: lồng tiếng ghi bản dở → cho xem ở tab Biên tập (chỉ đọc), chưa Xuất được."""
        # Nút 'Tải' ưu tiên last_render_dir: ghi ngay thư mục của lượt đang chạy, không đợi chạy xong,
        # nếu không nó kéo người dùng về video trước (kể cả sau khi lượt này dừng hoặc mở lại app).
        folder = str(Path(path).parent)
        if self.config.get("last_render_dir") != folder:
            save_app_config({"last_render_dir": folder})
            self.config["last_render_dir"] = folder
        self.status.setText(f"Đang tạo giọng {done}/{total} · có thể xem trước ở tab 'Biên tập video'" if done
                            else "Đang xử lý · video và phụ đề đang có đã hiện ở tab 'Biên tập video'")
        self.timeline_editor.on_partial_timeline(path, done, total)
        # Tự sang tab Biên tập một lần mỗi lượt, chỉ khi tab đó đã thật sự nạp bản dở của lượt này.
        if done and not self._editor_auto_opened and self.timeline_editor.path == Path(path):
            self._editor_auto_opened = True
            self._switch_page(PAGE_EDITOR)

    def _show_review_table(self, segs_vi):
        """Fill the review table; rows with ratio-fallback timing get a yellow background."""
        self._review_segments = [dict(seg) for seg in segs_vi]
        rows = segments_to_rows(self._review_segments)
        table = self.review_table
        table.setRowCount(0)
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate((format_timecode(row.start), format_timecode(row.end), row.text)):
                item = QTableWidgetItem(value)
                if row.is_risky:
                    item.setBackground(QColor("#fff3c4"))
                    item.setToolTip("Thời gian ước lượng theo tỉ lệ ký tự (ratio_fallback) — nên xem lại kỹ.")
                table.setItem(index, column, item)
        self.review_panel.show()

    def _review_rows(self):
        table = self.review_table

        def cell(row, column):
            item = table.item(row, column)
            return item.text() if item else ""

        return [[cell(row, column) for column in range(3)] for row in range(table.rowCount())]

    def _export_translation(self):
        """Write the table (including hand edits) to a folder for an external editor/AI."""
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục để xuất file dịch")
        if not folder:
            return
        try:
            current = rows_to_segments(self._review_rows(), self._review_segments)
            json_path, guide_path = export_for_translation(current, Path(folder))
        except (ValueError, OSError) as exc:
            self.status.setText(f"Chưa xuất được · {exc}")
            self.log.append(f"[ERROR] Xuất bản dịch thất bại ({folder}): {exc}")
            return
        self.status.setText(f"Đã xuất {json_path.name}, {guide_path.name} và {CONTEXT_FILE_NAME}")
        self.log.append(f"[INFO] Đã xuất bản dịch: {json_path} (hướng dẫn: {guide_path}, ngữ cảnh: {json_path.parent / CONTEXT_FILE_NAME})")

    def _import_translation(self):
        """Load a corrected file into the table; the user still has to press continue."""
        path, _filter = QFileDialog.getOpenFileName(
            self, "Chọn file bản dịch đã sửa", "", "JSON hoặc văn bản (*.json *.txt);;Tất cả (*)"
        )
        if not path:
            return
        try:
            imported = import_translation(Path(path), self._review_segments, log_cb=self.log.append)
        except ValueError as exc:
            self.status.setText(f"Chưa nhập được · {exc}")
            self.log.append(f"[ERROR] Nhập bản dịch thất bại ({path}): {exc}")
            return
        self._show_review_table(imported)
        self.status.setText(f"Đã nhập {len(imported)} dòng · xem lại rồi bấm Tiếp tục xử lý")
        self.log.append(f"[INFO] Đã nhập bản dịch từ {path}")

    def _manual_export(self):
        """Write the recognised source + Gemini prompt into the job's output folder."""
        try:
            json_path, prompt_path = export_source_for_translation(self.source.text())
        except (ValueError, OSError) as exc:
            self.status.setText(f"Chưa xuất được · {exc}")
            self.log.append(f"[ERROR] Xuất file cho Gemini thất bại: {exc}")
            return
        self.status.setText(f"Đã xuất {json_path.name}, {prompt_path.name} và {CONTEXT_FILE_NAME} · xem thư mục output của video")
        self.log.append(f"[INFO] Đã xuất file cho Gemini: {json_path} (prompt: {prompt_path}, ngữ cảnh: {json_path.parent / CONTEXT_FILE_NAME})")

    def _manual_import(self):
        """Store the Gemini file as the step-3 result; the next Xử lý resumes at step 4."""
        path, _filter = QFileDialog.getOpenFileName(
            self, "Chọn file bản dịch Gemini", "", "JSON hoặc văn bản (*.json *.txt);;Tất cả (*)"
        )
        if not path:
            return
        try:
            imported = import_translation_to_checkpoint(
                self.source.text(), Path(path),
                subtitle_timing_scale=self.preview_timing_scale.value(),
                subtitle_offset_sec=self.preview_sub_offset.value(),
                video_speed=self.speed.value(),
            )
        except ValueError as exc:
            self.status.setText(f"Chưa nhập được · {exc}")
            self.log.append(f"[ERROR] Nhập bản dịch Gemini thất bại ({path}): {exc}")
            return
        self.manual_panel.hide()
        self.status.setText(f"Đã nhập {len(imported)} dòng · bấm Xử lý để chạy tiếp từ bước 4")
        self.log.append(f"[INFO] Đã nhập bản dịch Gemini từ {path}; lần Xử lý sau chạy tiếp từ bước 4, không gọi Google.")

    def _continue_after_review(self):
        """Save the reviewed translation into the checkpoint, then resume from step 4."""
        if not self._pending_options:
            return
        try:
            reviewed = rows_to_segments(self._review_rows(), self._review_segments)
            save_reviewed_segments(self._pending_options["source_input"], reviewed)
        except ValueError as exc:
            self.status.setText(f"Chưa thể tiếp tục · {exc}")
            self.log.append(f"[ERROR] Bản dịch chưa hợp lệ: {exc}")
            return
        options = {**self._pending_options, "stop_after_translate": False}
        self._pending_options = None
        self.review_panel.hide()
        self.continue_button.hide()
        self.start_button.setEnabled(False)
        self.status.setText("Đang xử lý tiếp · Nhật ký đang cập nhật trực tiếp")
        self.pages.setCurrentIndex(PAGE_LOG)
        self._run_worker(options, resume_after_review=True)

    def _complete(self, output):
        pending = load_pending_segments(self._pending_options["source_input"]) if self._pending_options else None
        if pending is not None:
            self._show_review_table(pending)
            self.status.setText("Đã dịch xong · kiểm tra bản dịch rồi bấm Tiếp tục xử lý")
            self.log.append("[INFO] Đã dừng sau bước dịch để kiểm tra; sửa bản dịch ở tab Xử lý rồi bấm 'Tiếp tục xử lý'.")
            self.start_button.setEnabled(True)
            self.continue_button.show()
            self.pages.setCurrentIndex(PAGE_STUDIO)
            return
        self._pending_options = None
        self.review_panel.hide()
        self.status.setText(f"Hoàn tất · {output or 'Output sẵn sàng'}")
        self.start_button.setEnabled(True)
        self.log.append("[SUCCESS] Hoàn tất xử lý")
        if output:
            save_app_config({"last_render_dir": output})
            self.config["last_render_dir"] = output
            if self.timeline_editor.load_after_processing(output):
                # Lượt có lồng tiếng không tạo sẵn video: chỉ cho người dùng bước còn lại.
                self.status.setText("Đã tạo giọng · mở tab 'Biên tập video' rồi bấm Xuất để tạo video")
                self.log.append("[INFO] Timeline mới đã nạp ở tab 'Biên tập video'; video chỉ được tạo khi bấm Xuất.")

    def _failed(self, message):
        self.status.setText("Xử lý thất bại · xem Nhật ký")
        self.start_button.setEnabled(True)
        self.continue_button.hide()
        self.review_panel.hide()
        self._pending_options = None
        self.log.append(f"[ERROR] {message}")
        if has_pending_source(self.source.text()):
            self.manual_panel.show()
            self.log.append("[INFO] Có thể dịch thủ công bằng Gemini ở tab Xử lý (card \"Dịch thủ công bằng AI ngoài\").")

    def _open_output(self):
        project_dir = Path(__file__).resolve().parent.parent
        output_dir = resolve_output_folder(
            self.config.get("last_render_dir", ""),
            config["output_base_dir"],
            project_dir,
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(output_dir))

    def _load_preview(self):
        output_dir = self._latest_render_dir()
        video_path, srt_path = resolve_render_preview(output_dir)
        if not video_path:
            self.preview_status.setText("Chưa có video render. Hãy xử lý video trước.")
            return
        self.preview_video = str(video_path)
        self.preview_srt = srt_path
        self.preview_text.setPlainText(srt_path.read_text(encoding="utf-8", errors="replace"))
        self.preview_meta = load_render_meta(output_dir)
        self.preview_duration = probe_duration(video_path)
        self.preview_dimensions = get_dims(video_path)
        self.preview_time.blockSignals(True)
        self.preview_time.setRange(0, max(1, int(self.preview_duration * 10)))
        self.preview_time.setValue(0)
        self.preview_time.setEnabled(True)
        self.preview_time.blockSignals(False)
        self._render_preview()

    def _save_preview_srt(self):
        if not self.preview_srt:
            self.preview_status.setText("Hãy tải video render trước khi lưu SRT.")
            return
        self.preview_srt.write_text(self.preview_text.toPlainText().strip() + "\n", encoding="utf-8")
        self.preview_status.setText(f"Đã lưu {self.preview_srt.name}")
        self._render_preview()

    def _preview_caption(self, timestamp):
        if self.preview_srt:
            preview_dir = self.preview_srt.parent / "_preview_cache"
            preview_copy = preview_dir / "qt_preview.srt"
            preview_dir.mkdir(parents=True, exist_ok=True)
            preview_copy.write_text(self.preview_text.toPlainText().strip() + "\n", encoding="utf-8")
            segments = parse_srt_segments(preview_copy)
            return wrap_preview_text(subtitle_at(segments, timestamp), self.preview_chars.value())
        return self.preview_text.toPlainText()

    def _render_preview(self):
        if not self.preview_video:
            return
        try:
            output_dir = Path(self.preview_video).parent
            frame = render_local_preview_composite(
                self.preview_video, self.preview_time.value() / 10, output_dir,
                self.preview_meta, self.preview_font_scale.value(), self.preview_font_size.value(), self.preview_margin.value(),
                self._preview_caption(subtitle_time(self.preview_video, self.preview_time.value() / 10, self.preview_meta)),
                self.cover.currentData(),
                self.preview_band_bottom.value(), self.preview_band_height.value(), self.preview_power.value(),
                top_box_pct=top_box_from_values(self._top_box_values()),
                top_box_text=self.top_box_text.text(),
            )
            pixmap = QPixmap(str(frame))
            self.preview_image.setPixmap(pixmap.scaled(
                self.preview_image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            ))
            width, height = self.preview_dimensions or (0, 0)
            self.preview_status.setText(f"{width}x{height} · {self.preview_time.value() / 10:.1f}s / {self.preview_duration:.1f}s")
        except Exception as exc:
            self.preview_status.setText(f"Xem trước lỗi: {exc}")

    def _refresh_machine(self):
        try:
            import psutil
            import torch
            self._gpu_sampler.refresh()
            values = collect_machine_status(psutil, torch, self._gpu_sampler.latest)
            self.machine.setText(f"{values['cpu']}   {values['ram']}\n{values['gpu']} · {values['vram']}")
        except Exception:
            self.machine.setText("Machine telemetry unavailable")


STYLESHEET = """
/* Phong cách macOS 26: nền xám Apple, panel trắng viền mảnh, accent xanh hệ thống #007AFF,
   chữ đen #1d1d1f / xám #6e6e73, nút dạng viên thuốc, bo góc theo bậc 8 / 12 / 18. */
QWidget { color:#1d1d1f; font-family:'SF Pro Text','Segoe UI Variable Text','Segoe UI Variable','Segoe UI'; font-size:13px; }
#studioScroll, #studioScroll > QWidget, #studioCanvas { background:transparent; }
#root {
  background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #f7f8fa, stop:1 #eceef2);
}
#glassPanel, #glassProminent {
  background:rgba(255,255,255,232);
  border:1px solid rgba(0,0,0,14);
  border-radius:18px;
}
#glassProminent { background:rgba(255,255,255,248); }
#sidebar {
  background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(250,250,252,236), stop:1 rgba(241,242,246,236));
  border:1px solid rgba(0,0,0,16);
  border-radius:20px;
}
#navIndicator {
  background:rgba(0,122,255,30);
  border:1px solid rgba(0,122,255,46);
  border-radius:12px;
}
#brand { color:#1d1d1f; font-family:'SF Pro Display','Segoe UI Variable Display','Segoe UI'; font-size:22px; font-weight:700; letter-spacing:-0.5px; }
#eyebrow { color:#007aff; font-size:10px; font-weight:600; letter-spacing:1.2px; }
#pageTitle { font-family:'SF Pro Display','Segoe UI Variable Display','Segoe UI'; font-size:26px; font-weight:700; letter-spacing:-0.6px; color:#1d1d1f; }
#muted { color:#6e6e73; }
#machine {
  color:#3a3a3c; font-size:11px; font-family:'SF Mono',Consolas,'Segoe UI';
  background:rgba(255,255,255,220); border:1px solid rgba(0,0,0,14);
  border-radius:12px; padding:7px 12px; min-width:236px;
}
#voiceStudioStatus {
  background:rgba(255,255,255,200); border:1px solid rgba(0,0,0,14);
  border-radius:12px; text-align:left; padding:9px 12px; font-weight:600;
}
#voiceStudioStatus:hover { background:#ffffff; border-color:rgba(0,122,255,110); }
#sectionTitle { font-family:'SF Pro Display','Segoe UI Variable Display','Segoe UI'; font-size:16px; font-weight:650; color:#1d1d1f; }
#statusIdle {
  background:rgba(0,122,255,20); color:#0062cc;
  border:1px solid rgba(0,122,255,40); border-radius:14px;
  padding:7px 14px; font-weight:600;
}
#navButton {
  color:#3a3a3c; background:transparent; border:1px solid transparent;
  border-radius:12px; text-align:left; padding:10px 12px; font-weight:600;
}
#navButton:hover { background:rgba(0,0,0,10); color:#1d1d1f; }
#navButton:checked { color:#0062cc; background:transparent; }
QLineEdit, QComboBox, QAbstractSpinBox {
  background:#ffffff; border:1px solid rgba(60,60,67,46);
  border-radius:8px; padding:6px 12px; min-height:20px;
  selection-background-color:#007aff; color:#1d1d1f;
}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover { border-color:rgba(60,60,67,80); }
QComboBox { padding-right:32px; combobox-popup:0; }
QAbstractSpinBox { padding-right:28px; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {
  border:2px solid rgba(0,122,255,200); padding:5px 11px; background:#ffffff;
}
QComboBox:focus { padding-right:31px; }
QAbstractSpinBox:focus { padding-right:27px; }
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled { color:#a1a1a6; background:#f5f5f7; }
QComboBox::drop-down {
  subcontrol-origin:padding; subcontrol-position:center right;
  width:24px; margin-right:4px; border:0; border-radius:6px; background:transparent;
}
QComboBox::drop-down:hover { background:rgba(0,122,255,24); }
QComboBox::down-arrow { image:url(__ICON_DIR__/chevron-down.svg); width:10px; height:7px; }
QComboBox QLineEdit { background:transparent; border:0; border-radius:0; padding:0; }
QComboBoxPrivateContainer { background:transparent; border:0; }
QComboBox QAbstractItemView, QComboBox QListView {
  background:rgba(252,252,254,250); border:1px solid rgba(0,0,0,26); border-radius:12px;
  outline:0; padding:5px; margin-top:4px; color:#1d1d1f;
  selection-background-color:#007aff; selection-color:#ffffff;
  show-decoration-selected:1;
}
QComboBox QAbstractItemView::item, QComboBox QListView::item {
  min-height:28px; border-radius:6px; padding:3px 10px; margin:1px 0;
}
QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover { background:rgba(0,122,255,30); color:#1d1d1f; }
QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected { background:#007aff; color:#ffffff; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
  subcontrol-origin:border; width:20px; border:0; margin:2px 4px 2px 0;
  border-radius:5px; background:rgba(118,118,128,30);
}
QAbstractSpinBox::up-button { subcontrol-position:top right; image:url(__ICON_DIR__/chevron-up.svg); }
QAbstractSpinBox::down-button { subcontrol-position:bottom right; image:url(__ICON_DIR__/chevron-down.svg); }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background:rgba(0,122,255,46); }
QCheckBox { spacing:8px; font-weight:500; color:#1d1d1f; }
QCheckBox::indicator {
  width:18px; height:18px; border:1px solid rgba(60,60,67,80); border-radius:5px; background:#ffffff;
}
QCheckBox::indicator:hover { border-color:#007aff; }
QCheckBox::indicator:checked { background:#007aff; border-color:#007aff; image:url(__ICON_DIR__/check.svg); }
QCheckBox:disabled { color:#a1a1a6; }
QPushButton { border:0; border-radius:15px; padding:7px 16px; font-weight:600; }
QPushButton::icon { margin-right:6px; }
#primaryButton {
  color:#ffffff; background:#007aff; border:1px solid rgba(0,0,0,10); min-height:20px;
}
#primaryButton:hover { background:#1a87ff; }
#primaryButton:pressed { background:#0062cc; }
#primaryButton:disabled { background:rgba(0,122,255,90); color:rgba(255,255,255,210); }
#secondaryButton {
  color:#1d1d1f; background:rgba(118,118,128,26); border:1px solid transparent;
}
#secondaryButton:hover { background:rgba(118,118,128,42); }
#secondaryButton:pressed { background:rgba(118,118,128,64); }
#secondaryButton:disabled { color:#a1a1a6; background:rgba(118,118,128,16); }
QSlider::groove:horizontal { height:4px; border-radius:2px; background:rgba(60,60,67,46); }
QSlider::sub-page:horizontal { height:4px; border-radius:2px; background:#007aff; }
QSlider::handle:horizontal {
  background:#ffffff; border:1px solid rgba(0,0,0,40);
  width:18px; height:18px; margin:-7px 0; border-radius:9px;
}
QSlider::handle:horizontal:hover { border:1px solid rgba(0,122,255,160); }
QScrollBar:vertical, QScrollBar:horizontal { background:transparent; width:8px; height:8px; margin:2px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
  background:rgba(0,0,0,60); border-radius:4px; min-height:24px; min-width:24px;
}
QScrollBar::handle:hover { background:rgba(0,0,0,110); }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
  background:transparent; border:0; height:0; width:0;
}
QToolTip {
  color:#1d1d1f; background:#ffffff; border:1px solid rgba(0,0,0,26); border-radius:6px; padding:5px 8px;
}
#log {
  background:#1c1c1e; color:#e5e5ea; border:1px solid rgba(0,0,0,30);
  border-radius:14px; padding:12px; font-family:'SF Mono',Consolas; font-size:12px;
}
#previewImage {
  background:#000000; color:#8e8e93; border:1px solid rgba(0,0,0,30);
  border-radius:14px; padding:6px;
}
#previewText {
  background:#ffffff; color:#1d1d1f;
  border:1px solid rgba(60,60,67,46); border-radius:10px; padding:10px;
}
QTableWidget {
  background:#ffffff; border:1px solid rgba(0,0,0,20); border-radius:12px; alternate-background-color:#f5f5f7;
  gridline-color:rgba(60,60,67,24); selection-background-color:#007aff; selection-color:#ffffff;
}
QHeaderView::section {
  background:#f5f5f7; color:#6e6e73; border:0; border-bottom:1px solid rgba(60,60,67,36); padding:7px; font-weight:600;
}
QTableWidget::item { padding:6px; border:0; }
"""


def launch_qt():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#f5f5f7"))
    palette.setColor(QPalette.Highlight, QColor("#007aff"))
    app.setPalette(palette)
    icon_dir = (Path(__file__).parent / "assets" / "icons").resolve().as_posix()
    app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", icon_dir))
    window = StudioWindow()
    for button in window.findChildren(QPushButton):
        if button.objectName() == "primaryButton" and button.graphicsEffect() is None:
            HoverLift(button)
    window.showMaximized()
    return app.exec()
