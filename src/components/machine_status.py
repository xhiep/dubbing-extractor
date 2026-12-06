"""Small, fail-soft machine telemetry panel for the desktop shell."""
from __future__ import annotations

import subprocess
import threading
import tkinter as tk
from typing import Any, Callable

from .theme import T


def _short_gpu_name(name: str) -> str:
    return name.replace("NVIDIA GeForce ", "").strip()


def query_nvidia_smi(run: Callable[..., Any] = subprocess.run) -> dict[str, Any] | None:
    """VRAM của TOÀN MÁY (gồm VoiceStudio, FFmpeg...), None nếu không đọc được.

    torch.cuda.memory_reserved chỉ đếm VRAM của chính app nên luôn ra gần 0.
    """
    try:
        result = run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return None
        name, used, total, load = [part.strip() for part in result.stdout.strip().splitlines()[0].split(",")]
        info: dict[str, Any] = {"name": _short_gpu_name(name), "used_mb": float(used), "total_mb": float(total)}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    try:
        info["load"] = float(load)
    except ValueError:
        info["load"] = None  # một số GPU trả "[N/A]"
    return info


class GpuSampler:
    """Gọi nvidia-smi ở luồng nền để giao diện không khựng; giữ số đo gần nhất."""

    def __init__(self, query: Callable[[], dict[str, Any] | None] = query_nvidia_smi):
        self._query = query
        self._thread: threading.Thread | None = None
        self.latest: dict[str, Any] | None = None

    def refresh(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._sample, name="gpu-sampler", daemon=True)
        self._thread.start()

    def _sample(self) -> None:
        self.latest = self._query()

    def wait(self, timeout: float = 5.0) -> None:
        if self._thread:
            self._thread.join(timeout)


def collect_machine_status(
    psutil_module: Any, torch_module: Any, gpu_info: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Collect values without making the UI depend on optional telemetry APIs."""
    memory = psutil_module.virtual_memory()
    status = {
        "cpu": f"CPU {psutil_module.cpu_percent():.0f}%",
        "ram": f"RAM {memory.percent:.0f}%",
        "gpu": "GPU unavailable",
        "vram": "VRAM --",
    }
    if gpu_info:
        load = gpu_info.get("load")
        status["gpu"] = f"GPU {gpu_info['name']}" + ("" if load is None else f" {load:.0f}%")
        status["vram"] = f"VRAM {gpu_info['used_mb']:.0f}/{gpu_info['total_mb']:.0f} MB"
        return status
    try:
        if torch_module.cuda.is_available():
            name = _short_gpu_name(torch_module.cuda.get_device_name(0))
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
