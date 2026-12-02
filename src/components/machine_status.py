"""Small, fail-soft machine telemetry panel for the desktop shell."""
from __future__ import annotations

import tkinter as tk
from typing import Any

from .theme import T


def collect_machine_status(psutil_module: Any, torch_module: Any) -> dict[str, str]:
    """Collect values without making the UI depend on optional telemetry APIs."""
    memory = psutil_module.virtual_memory()
    status = {
        "cpu": f"CPU {psutil_module.cpu_percent():.0f}%",
        "ram": f"RAM {memory.percent:.0f}%",
        "gpu": "GPU unavailable",
        "vram": "VRAM --",
    }
    try:
        if torch_module.cuda.is_available():
            name = torch_module.cuda.get_device_name(0).replace("NVIDIA GeForce ", "")
            used_mb = torch_module.cuda.memory_reserved(0) / 1024 / 1024
            total_mb = torch_module.cuda.get_device_properties(0).total_memory / 1024 / 1024
            status["gpu"] = f"GPU {name}"
            status["vram"] = f"VRAM {used_mb:.0f}/{total_mb:.0f} MB"
    except Exception:
        pass
    return status


class MachineStatusPanel(tk.Frame):
    """Compact live system status used in the application header."""

    def __init__(self, parent: tk.Misc, refresh_ms: int = 1500):
        super().__init__(parent, bg=T.BG_DARK)
        self.refresh_ms = refresh_ms
        self._after_id: str | None = None
        self._values = {key: tk.StringVar(value=value) for key, value in {
            "cpu": "CPU --", "ram": "RAM --", "gpu": "GPU checking", "vram": "VRAM --",
        }.items()}
        for key in ("cpu", "ram", "gpu", "vram"):
            tk.Label(self, textvariable=self._values[key], bg=T.BG_DARK,
                     fg=T.TEXT_ON_DARK_SEC, font=T.FONT_CAPTION).pack(side=tk.LEFT, padx=(0, 12))

    def start(self) -> None:
        self._refresh()

    def stop(self) -> None:
        if self._after_id:
            self.after_cancel(self._after_id)
            self._after_id = None

    def _refresh(self) -> None:
        try:
            import psutil
            import torch
            for key, value in collect_machine_status(psutil, torch).items():
                self._values[key].set(value)
        except Exception:
            self._values["gpu"].set("GPU telemetry unavailable")
        self._after_id = self.after(self.refresh_ms, self._refresh)
