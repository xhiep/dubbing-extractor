#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dubbing Extractor v2 - Main Entry Point.

Khởi chạy giao diện PySide6 (src/qt_app.py).
"""

import sys
from pathlib import Path

# Add project root to path
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from src.utils.suppress_warnings import install_stderr_filter
install_stderr_filter()

from src.utils.logger import setup_logging
from src.utils.runtime_env import ensure_local_runtime_env
from src.qt_app import launch_qt

ensure_local_runtime_env()

if __name__ == "__main__":
    # Initialize logging
    logger = setup_logging()
    logger.info("Application started")

    raise SystemExit(launch_qt())
