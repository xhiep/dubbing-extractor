@echo off
chcp 65001 >nul
title Dubbing Extractor - Cai dat moi truong
color 0A
set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%.."

echo.
echo ================================================================
echo   DUBBING EXTRACTOR -- CAI DAT TU DONG (VOICESTUDIO ONLY)
echo.
echo   Yeu cau he thong:
echo     - Windows 10/11 (64-bit) + WebView2
echo     - Python 3.11 (https://www.python.org/downloads/)
echo     - VoiceStudio local (http://127.0.0.1:3900) cho long tieng
echo.
echo   Se cai bat buoc:
echo     [0] Virtual environment (venv\)
echo     [1] FFmpeg static (bin\ffmpeg\)
echo     [2] Goi bat buoc: openai-whisper, yt-dlp, opencv-python-headless,
echo                       numpy, requests, psutil, PySide6
echo     [3] PyTorch CUDA 12.8
echo ================================================================
echo.

py -3.11 --version >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay Python 3.11!
    pause
    popd
    exit /b 1
)

py -3.11 "%SCRIPT_DIR%installer.py"
if errorlevel 1 (
    echo.
    echo [LOI] Cai dat that bai. Xem log ben tren de biet chi tiet.
    pause
    popd
    exit /b 1
)

venv\Scripts\python.exe "%SCRIPT_DIR%system_check.py"
pause
popd
