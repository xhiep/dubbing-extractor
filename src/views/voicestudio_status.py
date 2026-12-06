"""Nút trạng thái VoiceStudio ở thanh bên."""
from __future__ import annotations

import threading
from collections import deque

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QFileDialog, QPushButton

from ..config import load_app_config, save_app_config
from ..modules.tts import voicestudio_launcher as launcher
from ..modules.tts.voicestudio_engine import DEFAULT_API_BASE

# Màu sáng vì nút nằm trên thanh bên nền tối.
_LABELS = {
    None: ("#b6c6dc", "Đang kiểm tra"),
    launcher.ONLINE: ("#5fdc94", "Đang chạy"),
    launcher.BUSY: ("#ffc857", "Đang bận"),
    launcher.OFFLINE: ("#ff8a80", "Chưa chạy · bấm để mở"),
    "starting": ("#ffc857", "Đang khởi động…"),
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
        self.clicked.connect(self._on_clicked)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(poll_ms)
        self.tick()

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
        color, label = _LABELS[key]
        self.setText(f"●  VoiceStudio\n{label}")
        self.setStyleSheet(f"color:{color};")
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
