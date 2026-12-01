import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

print("=" * 70)
print("FINAL SYSTEM CHECK")
print("=" * 70)

VENV_PYTHON = Path("venv/Scripts/python.exe")
FFMPEG = Path("bin/ffmpeg/ffmpeg.exe")
all_ok = True

print("\n[1/6] Checking virtual environment...")
if VENV_PYTHON.exists():
    result = subprocess.run([str(VENV_PYTHON), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"], capture_output=True, text=True, timeout=5)
    version = result.stdout.strip()
    if result.returncode == 0 and version.startswith("3.11."):
        print(f"  [OK] venv Python {version}")
    else:
        print(f"  [FAIL] Python 3.11 required, found {version or 'unavailable'}")
        all_ok = False
else:
    print("  [FAIL] venv not found")
    all_ok = False

print("\n[2/6] Checking FFmpeg...")
if FFMPEG.exists() and subprocess.run([str(FFMPEG), "-version"], capture_output=True, text=True, timeout=5).returncode == 0:
    print("  [OK] FFmpeg working")
else:
    print("  [FAIL] FFmpeg not working")
    all_ok = False

print("\n[3/6] Checking NVENC support...")
if FFMPEG.exists():
    result = subprocess.run([str(FFMPEG), "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5)
    print("  [OK] NVENC available" if "h264_nvenc" in result.stdout else "  [WARN] NVENC not available (CPU fallback)")

print("\n[4/6] Checking PyTorch...")
result = subprocess.run([str(VENV_PYTHON), "-c", "import torch; print(torch.__version__, torch.cuda.is_available())"], capture_output=True, text=True, timeout=15)
if result.returncode == 0:
    print(f"  [OK] PyTorch {result.stdout.strip()}")
else:
    print("  [FAIL] PyTorch not working")
    all_ok = False

print("\n[5/6] Checking mandatory Python libraries...")
for mod in ("whisper", "yt_dlp", "cv2", "numpy", "requests", "psutil", "PySide6"):
    r = subprocess.run([str(VENV_PYTHON), "-c", f"import {mod}"], capture_output=True, text=True, timeout=15)
    if r.returncode == 0:
        print(f"  [OK] {mod}")
    else:
        print(f"  [FAIL] Missing mandatory package: {mod}")
        all_ok = False

print("\n[6/6] Checking VoiceStudio local server (required for dubbing)...")
try:
    with urllib.request.urlopen("http://127.0.0.1:3900/health", timeout=3) as response:
        if response.status == 200:
            print("  [OK] VoiceStudio is running at http://127.0.0.1:3900")
        else:
            print(f"  [WARN] VoiceStudio returned HTTP {response.status}")
except (urllib.error.URLError, TimeoutError):
    print("  [WARN] VoiceStudio is not running at http://127.0.0.1:3900")

print("\n" + "=" * 70)
print("ALL CHECKS PASSED - SYSTEM READY!" if all_ok else "SOME CHECKS FAILED - Please run: scripts\\install.bat")
print("=" * 70)
sys.exit(0 if all_ok else 1)
