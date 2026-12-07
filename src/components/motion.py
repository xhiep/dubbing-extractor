"""Chuyển động giao diện kiểu Apple: ngắn, có mục đích, tắt được.

Theo Apple Human Interface Guidelines (Motion): chỉ dùng chuyển động để cho biết điều gì vừa
đổi, giữ ngắn (~0,2-0,3 giây), không bắt người dùng chờ, và tôn trọng thiết lập giảm chuyển động.
Trên Windows thiết lập đó là "Hiệu ứng hoạt hình trong Windows" (SPI_GETCLIENTAREAANIMATION).
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import (
    QAbstractAnimation, QEasingCurve, QEvent, QObject, QParallelAnimationGroup, QPoint,
    QPropertyAnimation, QRect, QVariantAnimation, Qt,
)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractButton, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QWidget

# Thời lượng gần với spring "smooth" của Apple (không nảy) quy về đường cong OutCubic.
FAST_MS = 160
STANDARD_MS = 240
EASE = QEasingCurve.OutCubic

_SPI_GETCLIENTAREAANIMATION = 0x1042


def _windows_animations_enabled() -> bool:
    try:
        import ctypes

        value = ctypes.c_bool(True)
        ok = ctypes.windll.user32.SystemParametersInfoW(_SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(value), 0)
        return bool(value.value) if ok else True
    except (AttributeError, OSError):
        return True


def motion_enabled() -> bool:
    """False khi người dùng tắt hiệu ứng (biến DUBBING_REDUCE_MOTION=1 hoặc thiết lập Windows)."""
    if os.environ.get("DUBBING_REDUCE_MOTION", "").strip() in ("1", "true", "yes"):
        return False
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":  # test: không chạy animation
        return False
    return _windows_animations_enabled() if sys.platform == "win32" else True


def fade_slide_in(widget: QWidget, dy: int = 12, duration: int = STANDARD_MS) -> QAbstractAnimation | None:
    """Trang mới hiện ra: mờ -> rõ và trượt lên dy px. Trả animation (giữ tham chiếu) hoặc None."""
    if not motion_enabled() or not widget.isVisible():
        return None
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    group = QParallelAnimationGroup(widget)
    fade = QPropertyAnimation(effect, b"opacity", group)
    fade.setDuration(duration)
    fade.setStartValue(0.0)
    fade.setEndValue(1.0)
    fade.setEasingCurve(EASE)
    group.addAnimation(fade)
    end = widget.pos()
    slide = QPropertyAnimation(widget, b"pos", group)
    slide.setDuration(duration)
    slide.setStartValue(end + QPoint(0, dy))
    slide.setEndValue(end)
    slide.setEasingCurve(EASE)
    group.addAnimation(slide)

    def _finish() -> None:
        widget.setGraphicsEffect(None)
        widget.move(end)

    group.finished.connect(_finish)
    group.start()
    return group


class SlidingIndicator(QWidget):
    """Viên nền nằm sau các nút điều hướng, trượt tới nút đang chọn (giống sidebar macOS)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("navIndicator")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(STANDARD_MS)
        self._anim.setEasingCurve(EASE)
        self._target: QWidget | None = None
        self.hide()

    def follow(self, button: QWidget, animate: bool = True) -> None:
        self._target = button
        target = QRect(button.mapTo(self.parentWidget(), QPoint(0, 0)), button.size())
        if not self.isVisible() or not animate or not motion_enabled():
            self._anim.stop()
            self.setGeometry(target)
            self.show()
            self.lower()
            return
        self._anim.stop()
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(target)
        self._anim.start()

    def resync(self) -> None:
        """Gọi khi bố cục đổi (resize) để viên nền bám đúng nút."""
        if self._target is not None:
            self.follow(self._target, animate=False)


class HoverLift(QObject):
    """Nút nổi nhẹ khi rê chuột: bóng đổ đậm và lan hơn, chuyển mượt (hover của Apple)."""

    def __init__(self, button: QAbstractButton, color: QColor | None = None) -> None:
        super().__init__(button)
        self._button = button
        self._shadow = QGraphicsDropShadowEffect(button)
        self._shadow.setOffset(0, 2)
        self._shadow.setBlurRadius(6)
        self._shadow.setColor(color or QColor(0, 122, 255, 60))
        button.setGraphicsEffect(self._shadow)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(FAST_MS)
        self._anim.setEasingCurve(EASE)
        self._anim.valueChanged.connect(self._apply)
        self._level = 0.0
        button.installEventFilter(self)

    def _apply(self, value) -> None:
        self._level = float(value)
        self._shadow.setBlurRadius(6 + 12 * self._level)
        self._shadow.setOffset(0, 2 + 3 * self._level)

    def _go(self, target: float) -> None:
        if not motion_enabled():
            self._apply(target)
            return
        self._anim.stop()
        self._anim.setStartValue(self._level)
        self._anim.setEndValue(target)
        self._anim.start()

    def eventFilter(self, obj, event):  # noqa: N802 (tên của Qt)
        if obj is self._button:
            kind = event.type()
            if kind == QEvent.Enter and self._button.isEnabled():
                self._go(1.0)
            elif kind in (QEvent.Leave, QEvent.EnabledChange):
                self._go(0.0)
            elif kind == QEvent.MouseButtonPress:
                self._go(0.35)  # nhấn: chìm xuống
            elif kind == QEvent.MouseButtonRelease and self._button.underMouse():
                self._go(1.0)
        return False


class Pulse(QObject):
    """Đổi độ đậm một màu qua lại (chấm trạng thái 'đang khởi động')."""

    def __init__(self, parent: QObject, on_color, period_ms: int = 1400) -> None:
        super().__init__(parent)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(period_ms)
        self._anim.setStartValue(1.0)
        self._anim.setKeyValueAt(0.5, 0.35)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.InOutSine)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(lambda v: on_color(float(v)))

    def running(self) -> bool:
        return self._anim.state() == QAbstractAnimation.Running

    def start(self) -> None:
        if motion_enabled() and not self.running():
            self._anim.start()

    def stop(self) -> None:
        self._anim.stop()
