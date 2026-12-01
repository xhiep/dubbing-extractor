"""Compact fail-soft machine telemetry helper."""
from __future__ import annotations

from typing import Any


def collect_machine_status(psutil_module: Any, torch_module: Any) -> dict[str, str]:
    """Collect CPU, RAM, and CUDA GPU/VRAM telemetry safely."""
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
