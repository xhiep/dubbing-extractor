"""Native Qt shell for the stable video pipeline."""
from __future__ import annotations

import os
import sys
import threading
from typing import Any

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from .components.machine_status import collect_machine_status
from .config import config, load_app_config, save_app_config
from .modules.tts import list_voicestudio_voices
from .modules.workflow import process_video
from .utils.output_folder import resolve_output_folder


def build_options(values: dict[str, Any]) -> dict[str, Any]:
    """Keep the Qt layer a thin adapter over the existing pipeline."""
    return {
        "source_input": values["source"].strip(), "cover_mode": values["cover_mode"],
        "video_speed": values["video_speed"],
        "burn_sub": values["burn_sub"], "enable_dub": values["enable_dub"],
        "dub_backend_mode": "voicestudio", "dub_mode": "preset",
        "dub_preset_voice": values["voice"], "dub_source_volume": 0.10,
        "dub_mix_mode": "nen_nho",
    }


class GlassPanel(QFrame):
    def __init__(self, parent=None, prominent=False):
        super().__init__(parent)
        self.setObjectName("glassProminent" if prominent else "glassPanel")


class Worker(QObject):
    log = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, options):
        super().__init__()
        self.options = options

    def start(self):
        threading.Thread(target=self._run, name="video-processing", daemon=True).start()

    def _run(self):
        try:
            self.done.emit(process_video(log_cb=self.log.emit, **self.options) or "")
        except Exception as exc:
            self.failed.emit(str(exc))


class StudioWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = load_app_config()
        self.worker = None
        self.setWindowTitle("Dubbing Extractor")
        self.resize(1360, 880)
        self.setMinimumSize(1080, 720)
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
        eyebrow = QLabel("LOCALIZATION STUDIO")
        eyebrow.setObjectName("eyebrow")
        side.addWidget(eyebrow)
        side.addSpacing(24)
        self.nav = QButtonGroup(self)
        for index, label in enumerate(("Studio\nSource and render", "Voice\nVoiceStudio settings", "Activity\nLive pipeline log")):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setChecked(index == 0)
            self.nav.addButton(button, index)
            side.addWidget(button)
        side.addStretch()
        version = QLabel("v2.6  •  PySide6")
        version.setObjectName("muted")
        side.addWidget(version)
        layout.addWidget(sidebar)
        content = QVBoxLayout()
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Video localization, simplified.")
        title.setObjectName("pageTitle")
        title_box.addWidget(title)
        subtitle = QLabel("Download, translate, subtitle, dub. Your source stays untouched.")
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
        self.pages.addWidget(self._studio_page())
        self.pages.addWidget(self._voice_page())
        self.pages.addWidget(self._activity_page())
        content.addWidget(self.pages, 1)
        self.nav.idClicked.connect(self.pages.setCurrentIndex)
        layout.addLayout(content, 1)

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

    def _studio_page(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        canvas = QWidget()
        grid = QGridLayout(canvas)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(14)
        source = GlassPanel(prominent=True)
        source_layout = QVBoxLayout(source)
        source_layout.setContentsMargins(22, 22, 22, 22)
        source_layout.addWidget(self._title("Source", "Paste a link or select a local video."))
        row = QHBoxLayout()
        self.source = QLineEdit(self.config.get("source_input", ""))
        self.source.setPlaceholderText("YouTube, Bilibili, Douyin, or local file path")
        row.addWidget(self.source, 1)
        choose = QPushButton("Choose file")
        choose.setObjectName("secondaryButton")
        choose.clicked.connect(self._choose_file)
        row.addWidget(choose)
        source_layout.addLayout(row)
        grid.addWidget(source, 0, 0, 1, 2)
        render = GlassPanel()
        render_layout = QVBoxLayout(render)
        render_layout.setContentsMargins(22, 22, 22, 22)
        render_layout.addWidget(self._title("Render", "Output settings apply after download."))
        form = QGridLayout()
        self.model = QComboBox()
        self.model.addItems(["tiny", "base", "small", "medium", "large"])
        self.model.setCurrentText(self.config.get("whisper_model", "base"))
        self.cover = QComboBox()
        self.cover.addItem("Blur original subtitles", "blur")
        self.cover.addItem("Black bar", "blackbar")
        self.cover.addItem("Keep original subtitles", "none")
        self.cover.setCurrentIndex(max(0, self.cover.findData(self.config.get("cover_mode", "blur"))))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 4.0)
        self.speed.setSingleStep(0.05)
        self.speed.setValue(float(self.config.get("video_speed", 1.0)))
        self.speed.setSuffix(" x")
        self.burn = QCheckBox("Burn Vietnamese subtitles into output")
        self.burn.setChecked(bool(self.config.get("burn_sub", False)))
        fields = (
            ("Whisper model", self.model),
            ("Original subtitle treatment", self.cover),
            ("Output playback speed", self.speed),
        )
        for index, (name, widget) in enumerate(fields):
            column = index % 2
            row_index = (index // 2) * 2
            form.addWidget(QLabel(name), row_index, column)
            form.addWidget(widget, row_index + 1, column)
        form.addWidget(self.burn, 3, 1)
        render_layout.addLayout(form)
        grid.addWidget(render, 1, 0)
        action = GlassPanel()
        action_layout = QVBoxLayout(action)
        action_layout.setContentsMargins(22, 22, 22, 22)
        action_layout.addWidget(self._title("Ready when you are", "Every step streams to Activity."))
        self.status = QLabel("Idle · no job running")
        self.status.setObjectName("statusIdle")
        action_layout.addWidget(self.status)
        action_layout.addStretch()
        self.start_button = QPushButton("Process video")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self._start)
        action_layout.addWidget(self.start_button)
        output = QPushButton("Open output folder")
        output.setObjectName("secondaryButton")
        output.clicked.connect(self._open_output)
        action_layout.addWidget(output)
        grid.addWidget(action, 1, 1)
        outer.addWidget(canvas, 0, Qt.AlignTop)
        outer.addStretch(1)
        return page

    def _voice_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        card = GlassPanel(prominent=True)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 22, 22, 22)
        card_layout.addWidget(self._title("Vietnamese voice", "Optional VoiceStudio dubbing. OmniVoice weights are CC-BY-NC."))
        self.dub = QCheckBox("Create a Vietnamese dubbed video")
        self.dub.setChecked(bool(self.config.get("enable_dub", False)))
        card_layout.addWidget(self.dub)
        row = QHBoxLayout()
        row.addWidget(QLabel("VoiceStudio voice"))
        self.voice = QComboBox()
        self.voice.setEditable(True)
        row.addWidget(self.voice, 1)
        refresh = QPushButton("Refresh voices")
        refresh.setObjectName("secondaryButton")
        refresh.clicked.connect(self._load_voices)
        row.addWidget(refresh)
        card_layout.addLayout(row)
        layout.addWidget(card)
        layout.addStretch()
        self._load_voices()
        return page

    def _activity_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        card = GlassPanel()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.addWidget(self._title("Activity", "Live processing log."))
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

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose video", "", "Videos (*.mp4 *.mkv *.mov *.avi *.webm)")
        if path:
            self.source.setText(path)

    def _start(self):
        values = {"source": self.source.text(), "cover_mode": self.cover.currentData(), "whisper_model": self.model.currentText(), "video_speed": self.speed.value(), "burn_sub": self.burn.isChecked(), "enable_dub": self.dub.isChecked(), "voice": self.voice.currentText()}
        if not values["source"].strip() or values["enable_dub"] and not values["voice"]:
            self.status.setText("Enter a source and select a voice when dubbing.")
            return
        save_app_config({"source_input": values["source"], "cover_mode": values["cover_mode"], "whisper_model": values["whisper_model"], "video_speed": values["video_speed"], "burn_sub": values["burn_sub"], "enable_dub": values["enable_dub"], "dub_backend_mode": "voicestudio", "dub_preset_voice": values["voice"]})
        config["whisper_model"] = values["whisper_model"]
        self.pages.setCurrentIndex(2)
        self.status.setText("Processing · Activity is streaming live")
        self.start_button.setEnabled(False)
        self.log.clear()
        self.worker = Worker(build_options(values))
        self.worker.log.connect(self.log.append)
        self.worker.done.connect(self._complete)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _complete(self, output):
        self.status.setText(f"Complete · {output or 'Output ready'}")
        self.start_button.setEnabled(True)
        self.log.append("[SUCCESS] Processing complete")

    def _failed(self, message):
        self.status.setText("Processing failed · see Activity")
        self.start_button.setEnabled(True)
        self.log.append(f"[ERROR] {message}")

    def _open_output(self):
        os.startfile(resolve_output_folder(None))

    def _refresh_machine(self):
        try:
            import psutil
            import torch
            values = collect_machine_status(psutil, torch)
            self.machine.setText(f"{values['cpu']}   {values['ram']}\n{values['gpu']} · {values['vram']}")
        except Exception:
            self.machine.setText("Machine telemetry unavailable")


STYLESHEET = """
QWidget { color:#13233a; font-family:'Segoe UI Variable','Segoe UI'; font-size:13px; }
#root { background:qradialgradient(cx:0.88,cy:0.05,radius:1.1,fx:0.88,fy:0.05,stop:0 #d8e8ff,stop:.45 #edf4fc,stop:1 #c8d6e8); }
#glassPanel,#glassProminent,#sidebar { background:rgba(250,253,255,220); border:1px solid rgba(255,255,255,235); border-radius:22px; }
#glassProminent { background:rgba(255,255,255,238); } #sidebar { background:rgba(20,33,53,228); border-color:rgba(255,255,255,45); }
#brand { color:white; font-size:25px; font-weight:700; letter-spacing:-1px; } #eyebrow { color:#8eb9f8; font-size:10px; font-weight:700; letter-spacing:1.6px; }
#pageTitle { font-size:28px; font-weight:700; letter-spacing:-1.1px; } #muted { color:#62738a; } #machine { color:#52647e; font-size:11px; min-width:240px; } #sectionTitle { font-size:17px; font-weight:650; }
#navButton { color:#aebdd3; background:transparent; border:0; border-radius:14px; text-align:left; padding:12px; font-weight:600; } #navButton:checked { color:white; background:rgba(114,164,233,70); } #navButton:hover { background:rgba(255,255,255,22); color:white; }
QLineEdit,QComboBox,QDoubleSpinBox { background:rgba(238,245,253,210); border:1px solid #c3d2e5; border-radius:12px; padding:9px 11px; min-height:20px; selection-background-color:#1677ff; } QLineEdit:focus,QComboBox:focus,QDoubleSpinBox:focus { border:2px solid #1976f3; padding:8px 10px; }
QCheckBox { spacing:8px; font-weight:500; } QCheckBox::indicator { width:19px; height:19px; border:1px solid #aebfd4; border-radius:6px; background:#f7fbff; } QCheckBox::indicator:checked { background:#1677ff; border-color:#1677ff; }
QPushButton { border:0; border-radius:12px; padding:10px 15px; font-weight:650; } #primaryButton { color:white; background:#1376ef; min-height:24px; } #primaryButton:hover { background:#0569df; } #primaryButton:disabled { background:#9ebce0; } #secondaryButton { color:#174477; background:rgba(213,228,247,210); } #secondaryButton:hover { background:#c4dcf6; }
#log { background:#111c2c; color:#d7e8ff; border:1px solid #2c4059; border-radius:15px; padding:12px; font-family:Consolas; font-size:12px; }
"""


def launch_qt():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#edf4fc"))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)
    window = StudioWindow()
    window.show()
    return app.exec()
