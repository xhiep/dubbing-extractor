"""Ảnh chụp thiết lập mới nhất, luồng GUI ghi và luồng xử lý đọc (U8)."""
from __future__ import annotations

import threading
from typing import Any, Optional


class LiveOptions:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value: Optional[dict[str, Any]] = None

    def set(self, value: dict[str, Any]) -> None:
        with self._lock:
            self._value = dict(value)

    def get(self) -> Optional[dict[str, Any]]:
        with self._lock:
            return dict(self._value) if self._value is not None else None
