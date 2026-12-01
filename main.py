#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dubbing Extractor entry point (launches Tauri desktop shell when built, or Qt fallback)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from src.utils.suppress_warnings import install_stderr_filter

install_stderr_filter()

from src.qt_app import launch_qt
from src.utils.logger import setup_logging
from src.utils.runtime_env import ensure_local_runtime_env

ensure_local_runtime_env()


def _tauri_binary() -> Path | None:
    candidates = [
        HERE / "src-tauri" / "target" / "release" / "dubbing-extractor.exe",
        HERE / "src-tauri" / "target" / "debug" / "dubbing-extractor.exe",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def main() -> int:
    logger = setup_logging()
    logger.info("Application started")
    force_qt = "--qt" in sys.argv or os.getenv("DUBBING_USE_QT") == "1"
    tauri_exe = None if force_qt else _tauri_binary()
    if tauri_exe is not None:
        return subprocess.call([str(tauri_exe)], cwd=str(HERE))
    return launch_qt()


if __name__ == "__main__":
    raise SystemExit(main())
