"""Khóa GPU dùng chung giữa các phiên Claude (file C:\\Users\\xhiep\\gpu-lock.md).

Chỉ bật khi có biến môi trường ``GPU_LOCK_NAME`` (tên phiên/việc). Luật (người dùng đặt 9/12/2026):
thay nhau dùng, chỉ giữ dòng ``ĐANG DÙNG`` trong lúc GPU chạy thật, xong là nhả ngay;
việc gấp hoặc ngắn được ưu tiên — script hàng loạt (dài) nhường mọi phiên đang ``CHỜ``.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional

LOCK_FILE = Path(os.getenv("GPU_LOCK_FILE", r"C:\Users\xhiep\gpu-lock.md"))
_USING = "ĐANG DÙNG:"
_WAITING = "CHỜ:"
# Phiên khác nằm ở CHỜ quá lâu mà không nhận lượt (bỏ quên) thì thôi không nhường nữa.
_STALE_WAIT_S = float(os.getenv("GPU_LOCK_STALE_S", "1200"))


def _read() -> str:
    return LOCK_FILE.read_text(encoding="utf-8")


def _field(text: str, key: str) -> str:
    m = re.search(rf"^{re.escape(key)}(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _set_field(key: str, value: str) -> None:
    text = _read()
    text = re.sub(rf"^{re.escape(key)}.*$", f"{key} {value}".rstrip(), text, count=1, flags=re.M)
    LOCK_FILE.write_text(text, encoding="utf-8")


def _waiting_entries(text: str) -> list[str]:
    return [e.strip() for e in _field(text, _WAITING).split(" | ") if e.strip()]


def _set_waiting(entries: list[str]) -> None:
    _set_field(_WAITING, " | ".join(entries))


def _unload_models(log: Callable[[str], None]) -> None:
    try:
        subprocess.run(["voicestudio", "models", "unload", "tts"], capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"! Khong go duoc model VoiceStudio: {exc}")


@contextmanager
def gpu_turn(task: str, log: Optional[Callable[[str], None]] = None, minutes: int = 10) -> Iterator[None]:
    """Chờ tới lượt, giữ khóa trong khối ``with``, ra khỏi khối thì gỡ model và nhả khóa.

    Không có ``GPU_LOCK_NAME`` hoặc không có file khóa thì chạy thẳng (app dùng tay không bị ảnh hưởng).
    """
    log = log or (lambda _m: None)
    name = os.getenv("GPU_LOCK_NAME", "").strip()
    if not name or not LOCK_FILE.exists():
        yield
        return
    me = f"{name} — {task} (~{minutes} phút)"
    entries = [e for e in _waiting_entries(_read()) if not e.startswith(name)]
    _set_waiting(entries + [me])
    first_seen: dict[str, float] = {}
    announced = False
    while True:
        text = _read()
        using = _field(text, _USING)
        others = [e for e in _waiting_entries(text) if not e.startswith(name)]
        now = time.time()
        for e in others:
            first_seen.setdefault(e, now)
        # Nhường: phiên khác đang dùng, hoặc đang CHỜ (việc tay/gấp/ngắn đi trước script hàng loạt).
        blockers = [e for e in others if now - first_seen[e] < _STALE_WAIT_S]
        if not using and not blockers:
            break
        if not announced:
            log(f"GPU: cho luot (dang dung: {using or '-'}; nhuong {len(blockers)} phien dang CHO)")
            announced = True
        time.sleep(20)
    _set_field(_USING, f"{me}, bắt đầu {time.strftime('%H:%M %d/%m')}")
    _set_waiting([e for e in _waiting_entries(_read()) if not e.startswith(name)])
    log(f"GPU: nhan luot cho '{task}'")
    try:
        yield
    finally:
        _unload_models(log)
        if _field(_read(), _USING).startswith(name):
            _set_field(_USING, "")
        log("GPU: da go model va nha khoa")
