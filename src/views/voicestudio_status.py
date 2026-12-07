"""Nút trạng thái VoiceStudio ở thanh bên."""
from __future__ import annotations

import threading
from collections import deque

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFileDialog, QPushButton

from ..components.motion import Pulse
from ..config import load_app_config, save_app_config
from ..modules.tts import voicestudio_launcher as launcher
from ..modules.tts.voicestudio_engine import DEFAULT_API_BASE

# Màu trạng thái hệ thống của Apple, đủ tương phản trên thanh bên nền sáng.
_LABELS = {
    None: ("#8e8e93", "Đang kiểm tra"),
    launcher.ONLINE: ("#248a3d", "Đang chạy"),
    launcher.BUSY: ("#c93400", "Đang bận"),
    launcher.OFFLINE: ("#d70015", "Chưa chạy · bấm để mở"),
    "starting": ("#c93400", "Đang khởi động…"),
    # Bật tự khởi động: VoiceStudio chạy ngầm tự tắt khi rảnh 15 phút, sẽ tự mở lại khi cần đọc.
    "resting": ("#6e6e73", "Đang nghỉ · tự mở khi cần"),
}


class VoiceStudioStatusButton(QPushButton):
    """Hiện trạng thái; bấm để mở VoiceStudio hoặc tải lại giọng.

    Luồng nền chỉ ghi vào thuộc tính/hàng đợi, giao diện đọc theo nhịp timer.
    """

    online = Signal()  # vừa sẵn sàng, hoặc bấm khi đang chạy
    message = Signal(str)

    def __init__(self, parent=None, api_base: str = DEFAULT_API_BASE, poll_ms: int = 2000):
        super().__init__(parent)
        self.setObjectName("voiceStudioStatus")
        self.setCursor(Qt.PointingHandCursor)
        self.api_base = api_base
        self.state: str | None = None
        self._shown_state: str | None = None
        self._poll_thread: threading.Thread | None = None
        self._start_thread: threading.Thread | None = None
        self._messages: deque[str] = deque()
        self._learned_path = ""
        self._error = ""
        self._path_learned = False
        self._autostart = True
        self._color = _LABELS[None][0]
        self._pulse = Pulse(self, self._tint)
        self.clicked.connect(self._on_clicked)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(poll_ms)
        self.tick()

    def _tint(self, strength: float) -> None:
        """Tô chữ theo màu trạng thái; strength < 1 làm nhạt dần (dùng cho nhấp nháy)."""
        color = QColor(self._color)
        color.setAlphaF(max(0.25, min(1.0, strength)))
        self.setStyleSheet(f"color:rgba({color.red()},{color.green()},{color.blue()},{color.alpha()});")

    def is_starting(self) -> bool:
        return launcher.is_starting() or bool(self._start_thread and self._start_thread.is_alive())

    def tick(self) -> None:
        """Một nhịp trên luồng giao diện: hiển thị kết quả cũ rồi hỏi lại ở nền."""
        self._render()
        if not (self._poll_thread and self._poll_thread.is_alive()):
            self._poll_thread = threading.Thread(target=self._poll, name="voicestudio-status", daemon=True)
            self._poll_thread.start()

    def _poll(self) -> None:
        state = launcher.server_state(self.api_base)
        self._autostart = bool(load_app_config().get("voicestudio_autostart", True))
        if state == launcher.ONLINE and not self._path_learned:
            self._learn_path()
        self.state = state

    def _learn_path(self) -> None:
        self._path_learned = True
        if launcher.find_voicestudio_executable(str(load_app_config().get("voicestudio_path", ""))):
            return
        running = launcher.find_running_executable()
        if running:
            self._learned_path = str(running)  # luồng giao diện ghi config

    def _render(self) -> None:
        if self._learned_path:
            path, self._learned_path = self._learned_path, ""
            save_app_config({"voicestudio_path": path})
            self._messages.append(f"->  Da nho duong dan VoiceStudio: {path}")
        while self._messages:
            self.message.emit(self._messages.popleft())
        key = self.state
        if key != launcher.ONLINE and self.is_starting():
            key = "starting"
        elif key == launcher.OFFLINE and self._autostart:
            key = "resting"
        self._color, label = _LABELS[key]
        self.setText(f"●  VoiceStudio\n{label}")
        if key == "starting":
            self._pulse.start()  # nhấp nháy nhẹ: đang làm, chưa xong
        else:
            self._pulse.stop()
            self._tint(1.0)
        self.setToolTip(self._error or f"{self.api_base}\nChuột phải: chọn VoiceStudio.exe")
        previous, self._shown_state = self._shown_state, self.state
        if self.state == launcher.ONLINE and previous != launcher.ONLINE:
            self._error = ""
            self.online.emit()

    def _on_clicked(self) -> None:
        if self.state == launcher.ONLINE:
            self.online.emit()
        elif not self.is_starting():
            self.start_service()

    def start_service(self) -> None:
        configured = str(load_app_config().get("voicestudio_path", ""))
        if self.state != launcher.BUSY and not launcher.find_voicestudio_executable(configured):
            configured = self.choose_executable()
            if not configured:
                return
        self._error = ""
        self._start_thread = threading.Thread(
            target=self._start, args=(configured,), name="voicestudio-start", daemon=True)
        self._start_thread.start()
        self._render()

    def _start(self, configured: str) -> None:
        try:
            # Người dùng tự bấm nên mở kể cả khi tắt "tự khởi động".
            launcher.ensure_voicestudio(self.api_base, executable=configured, log_cb=self._messages.append)
        except Exception as exc:
            self._error = str(exc)
            self._messages.append(f"[ERROR] {exc}")

    def choose_executable(self) -> str:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn VoiceStudio.exe", "", "Chương trình (*.exe);;Tất cả (*)")
        if path:
            save_app_config({"voicestudio_path": path})
            self._messages.append(f"->  Da chon VoiceStudio: {path}")
        return path

    def contextMenuEvent(self, event) -> None:
        self.choose_executable()
