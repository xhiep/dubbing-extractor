"""CapCut-like dubbing timeline editor (Qt shell, no business pipeline logic)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSlider, QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

from ..modules.tts.audio_dubber import render_timeline_outputs
from ..modules.video_processing.ffmpeg_wrapper import probe_duration
from ..utils.output_folder import resolve_output_folder
from ..helpers.preview_helpers import resolve_latest_srt_output


def _ms(value: Any) -> int:
    return max(0, int(round(float(value) * 1000)))


def _timecode(ms: int) -> str:
    ms = max(0, int(ms))
    return f"{ms // 60000:02d}:{(ms % 60000) // 1000:02d}.{ms % 1000:03d}"


def migrate_timeline(data: dict) -> dict:
    """Read v1 or v2 JSON; keep editor time in integer milliseconds."""
    if int(data.get("version", 1)) >= 2:
        return data
    clips = []
    for entry in data.get("entries", []):
        start, end = _ms(entry.get("start", 0)), _ms(entry.get("end", 0))
        raw_ms = max(1, _ms(entry.get("raw_duration", entry.get("duration", 0))))
        clips.append({
            "id": entry.get("id", len(clips) + 1),
            "raw_audio": entry.get("raw_audio", entry.get("audio", "")),
            "start_ms": start,
            "raw_duration_ms": raw_ms,
            "speed": round(raw_ms / max(1, end - start), 4),
            "volume": 1.0,
            "mute": False,
            "target": {"start_ms": start, "end_ms": end},
            "text": entry.get("text", ""),
        })
    return {
        "version": 2, "video": data.get("video", ""), "fps": data.get("fps", 30),
        "audio_track": data.get("audio_track", ""),
        "tracks": [{"id": "A2", "type": "dub", "clips": clips}],
    }


class TimelineCanvas(QWidget):
    clipSelected = Signal(int)
    clipMoved = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clips: list[dict] = []
        self.duration_ms = 1
        self.zoom = 0.12
        self.selected = -1
        self.drag_id = -1
        self.drag_x = 0
        self.setMinimumHeight(220)
        self.setMouseTracking(True)

    def set_data(self, clips: list[dict], duration_ms: int):
        self.clips, self.duration_ms = clips, max(1, duration_ms)
        self.update()

    def _x(self, ms: int) -> float:
        return 126 + ms * self.zoom

    def _clip_rect(self, clip: dict) -> QRectF:
        target = clip.get("target", {})
        start, end = int(target.get("start_ms", 0)), int(target.get("end_ms", start + 100))
        return QRectF(self._x(start), 86, max(10, (end - start) * self.zoom), 58)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101a28"))
        painter.setPen(QPen(QColor("#40516b"), 1))
        for ms in range(0, self.duration_ms + 1, 1000):
            x = self._x(ms)
            painter.drawLine(int(x), 28, int(x), self.height())
            painter.setPen(QColor("#a9b7cb"))
            painter.drawText(int(x) + 3, 20, _timecode(ms))
            painter.setPen(QPen(QColor("#40516b"), 1))
        labels = (("V1", 48), ("S1", 108), ("A1", 168), ("A2", 228))
        for label, y in labels:
            painter.setPen(QColor("#8e9db2")); painter.drawText(18, y, label)
            painter.setPen(QPen(QColor("#27364c"), 1)); painter.drawLine(0, y + 10, self.width(), y + 10)
        for index, clip in enumerate(self.clips):
            rect = self._clip_rect(clip)
            color = QColor("#ed7b5f") if clip.get("mute") else QColor("#3f91b5")
            if index == self.selected: color = QColor("#f0b35a")
            painter.setBrush(color); painter.setPen(QPen(QColor("#f4f7fb"), 1)); painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor("#102033")); painter.drawText(rect.adjusted(7, 5, -5, -5), Qt.TextWordWrap, str(clip.get("text", "")))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton: return
        for index, clip in enumerate(self.clips):
            if self._clip_rect(clip).contains(event.position()):
                self.selected, self.drag_id, self.drag_x = index, index, int(event.position().x())
                self.clipSelected.emit(index); self.update(); return

    def mouseMoveEvent(self, event):
        if self.drag_id < 0 or not (event.buttons() & Qt.LeftButton): return
        delta_ms = int((event.position().x() - self.drag_x) / max(self.zoom, 0.001))
        clip = self.clips[self.drag_id]
        target = clip.setdefault("target", {})
        start = max(0, int(target.get("start_ms", 0)) + delta_ms)
        end = max(start + 80, int(target.get("end_ms", start + 100)) + delta_ms)
        target.update(start_ms=start, end_ms=end)
        self.drag_x = int(event.position().x()); self.clipMoved.emit(self.drag_id, start); self.update()

    def mouseReleaseEvent(self, _event): self.drag_id = -1

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom = max(0.02, min(1.0, self.zoom * (1.15 if event.angleDelta().y() > 0 else 0.87)))
            self.update(); event.accept(); return
        super().wheelEvent(event)


class TimelineEditor(QWidget):
    """Editor widget mounted by StudioWindow."""
    statusChanged = Signal(str)

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.config, self.timeline, self.path = config, {}, None
        self.output_dir, self.video = None, None
        self._build()

    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(10)
        header = QHBoxLayout(); title = QLabel("Chỉnh lồng tiếng · Timeline"); title.setObjectName("sectionTitle")
        header.addWidget(title); header.addStretch(); self.status = QLabel("Chưa tải timeline"); self.status.setObjectName("muted"); header.addWidget(self.status)
        for text, slot, obj in (("Tải", self.load, "secondaryButton"), ("Lưu", self.save, "secondaryButton"), ("Xuất", self.export, "primaryButton")):
            button = QPushButton(text); button.setObjectName(obj); button.clicked.connect(slot); header.addWidget(button)
        root.addLayout(header)
        split = QSplitter(Qt.Horizontal); root.addWidget(split, 1)
        self.clip_list = QListWidget(); self.clip_list.currentRowChanged.connect(self.select_clip); split.addWidget(self.clip_list)
        center = QWidget(); center_layout = QVBoxLayout(center); self.preview = QLabel("Video preview"); self.preview.setObjectName("previewImage"); self.preview.setMinimumHeight(180); self.preview.setAlignment(Qt.AlignCenter); center_layout.addWidget(self.preview)
        self.canvas = TimelineCanvas(); self.canvas.clipSelected.connect(self.select_clip); self.canvas.clipMoved.connect(self.clip_moved); center_layout.addWidget(self.canvas, 1); split.addWidget(center)
        inspector = QWidget(); form = QFormLayout(inspector); self.text = QTextEdit(); self.text.setFixedHeight(88); self.text.textChanged.connect(self.text_changed); form.addRow("Lời đọc", self.text)
        self.start = QDoubleSpinBox(); self.start.setRange(0, 99999); self.start.setDecimals(3); self.start.valueChanged.connect(self.time_changed)
        self.end = QDoubleSpinBox(); self.end.setRange(0, 99999); self.end.setDecimals(3); self.end.valueChanged.connect(self.time_changed)
        self.speed = QDoubleSpinBox(); self.speed.setRange(0.1, 10); self.speed.setSingleStep(.01); self.speed.setValue(1); self.speed.valueChanged.connect(self.time_changed)
        form.addRow("Bắt đầu (s)", self.start); form.addRow("Kết thúc (s)", self.end); form.addRow("Tốc độ", self.speed); split.addWidget(inspector); split.setSizes([180, 760, 260])

    def _clips(self): return self.timeline.get("tracks", [{}])[0].get("clips", []) if self.timeline else []

    def load(self):
        root = Path(__file__).resolve().parents[2] / "output"
        output_dir = resolve_latest_srt_output(self.config.get("last_render_dir", ""), root)
        if not output_dir: return self._set_status("Chưa có output")
        path = Path(output_dir) / "dub_timeline.json"
        if not path.exists(): return self._set_status("Thiếu dub_timeline.json")
        try:
            raw = json.loads(path.read_text(encoding="utf-8")); self.timeline = migrate_timeline(raw); self.path = path; self.output_dir = Path(output_dir); self.video = self.output_dir / self.timeline.get("video", "")
            if raw.get("version", 1) < 2: path.with_suffix(path.suffix + ".bak").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            clips = self._clips(); self.clip_list.clear(); self.clip_list.addItems([f"{i + 1:03d}  {_timecode(c['target']['start_ms'])}  {c.get('text', '')[:32]}" for i, c in enumerate(clips)])
            self.canvas.set_data(clips, _ms(probe_duration(self.video)) if self.video.exists() else 1); self._set_status(f"Đã tải {len(clips)} clip")
            if clips: self.clip_list.setCurrentRow(0)
        except Exception as exc: self._set_status(f"Lỗi tải: {exc}")

    def save(self):
        if not self.path: return self._set_status("Hãy tải timeline")
        self.path.write_text(json.dumps(self.timeline, ensure_ascii=False, indent=2), encoding="utf-8"); self._set_status("Đã lưu · Auto saved")

    def export(self):
        if not self.output_dir or not self.video: return self._set_status("Hãy tải timeline")
        self.save()
        try: result = render_timeline_outputs(self.video, self.output_dir, self.timeline); self._set_status(f"Đã xuất {result['dub_video'].name}")
        except Exception as exc: self._set_status(f"Xuất lỗi: {exc}")

    def _set_status(self, text): self.status.setText(text); self.statusChanged.emit(text)
    def _selected(self):
        row = self.clip_list.currentRow(); clips = self._clips(); return clips[row] if 0 <= row < len(clips) else None
    def select_clip(self, row):
        clip = self._selected();
        if not clip: return
        target = clip["target"]; self.text.blockSignals(True); self.text.setPlainText(clip.get("text", "")); self.text.blockSignals(False)
        for box, value in ((self.start, target["start_ms"] / 1000), (self.end, target["end_ms"] / 1000), (self.speed, clip.get("speed", 1))): box.blockSignals(True); box.setValue(value); box.blockSignals(False)
    def text_changed(self):
        clip = self._selected();
        if clip: clip["text"] = self.text.toPlainText(); self._set_status("Đã sửa · chưa lưu")
    def time_changed(self):
        clip = self._selected();
        if not clip: return
        clip["target"] = {"start_ms": _ms(self.start.value()), "end_ms": max(_ms(self.start.value()) + 80, _ms(self.end.value()))}; clip["speed"] = self.speed.value(); self.canvas.update(); self._set_status("Đã sửa · chưa lưu")
    def clip_moved(self, row, start_ms):
        if row == self.clip_list.currentRow(): self.start.blockSignals(True); self.start.setValue(start_ms / 1000); self.start.blockSignals(False)
        self.clip_list.item(row).setText(f"{row + 1:03d}  {_timecode(start_ms)}  {self._clips()[row].get('text', '')[:32]}"); self._set_status("Đã kéo clip · chưa lưu")
