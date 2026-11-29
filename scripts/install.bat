@echo off
chcp 65001 >nul
title Dubbing Extractor - Cai dat moi truong
color 0A
set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%.."

echo.
echo ================================================================
echo   DUBBING EXTRACTOR -- CAI DAT TU DONG
echo.
echo   Yeu cau he thong:
echo     - Windows 10/11 (64-bit)
echo     - Python 3.11 (tested: 3.11.9)  (https://www.python.org/downloads/)
echo     - NVIDIA GPU co CUDA (RTX series khuyen nghi)
echo     - Internet de tai FFmpeg + PyTorch CUDA (~3 GB)
echo     - VoiceStudio (tuy chon, cai rieng neu can long tieng)
echo.
echo   Se cai:
echo     [0] Virtual environment (venv\)
echo     [1] FFmpeg static (bin\ffmpeg\)
echo     [2] Python packages: yt-dlp, openai-whisper, requests, vieneu
echo     [3] PyTorch Nightly CUDA 12.8 (ho tro RTX 5060 / Blackwell)
echo ================================================================
echo.

:: ── Kiem tra Python ────────────────────────────────────────────────
py -3.11 --version >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay Python!
    echo.
    echo   Hay cai Python 3.11 tai: https://www.python.org/downloads/
    echo   Sau do chay: py -3.11 scripts\installer.py
    echo.
    pause
    exit /b 1
)
for /f "tokens=*" %%v in ('py -3.11 --version 2^>^&1') do set PYVER=%%v
echo [OK] %PYVER%
echo.

:: ── Chay installer.py ──────────────────────────────────────────────
echo [1/2] Chay bo cai dat chinh (installer.py)...
echo.
py -3.11 "%SCRIPT_DIR%installer.py"

if errorlevel 1 (
    echo.
    echo ================================================================
    echo   [LOI] Cai dat that bai. Xem log ben tren de biet chi tiet.
    echo ================================================================
    pause
    popd
    exit /b 1
)

:: ── Chay system_check.py ───────────────────────────────────────────
echo.
echo [2/2] Kiem tra lai toan bo moi truong...
echo.
venv\Scripts\python.exe "%SCRIPT_DIR%system_check.py"

echo.
echo ================================================================
echo   CAI DAT HOAN TAT!
echo.
echo   Cac buoc tiep theo:
echo     1. (Neu can) Copy cookies.txt vao thu muc goc (cho Bilibili)
echo     2. (Neu long tieng) Mo VoiceStudio va cai voice profile truoc
echo     3. Double-click  run.bat  de khoi dong ung dung
echo ================================================================
echo.
pause
popd
