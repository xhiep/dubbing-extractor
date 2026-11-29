import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

print("="*70)
print("FINAL SYSTEM CHECK")
print("="*70)

VENV_PYTHON = Path("venv/Scripts/python.exe")
FFMPEG = Path("bin/ffmpeg/ffmpeg.exe")

all_ok = True
CACHE_ROOT = Path(".cache")

# 1. Check venv
print("\n[1/7] Checking virtual environment...")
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

# 2. Check FFmpeg
print("\n[2/7] Checking FFmpeg...")
if FFMPEG.exists():
    result = subprocess.run([str(FFMPEG), "-version"], capture_output=True, text=True, timeout=5)
    if result.returncode == 0:
        print("  [OK] FFmpeg working")
    else:
        print("  [FAIL] FFmpeg not working")
        all_ok = False
else:
    print("  [FAIL] FFmpeg not found")
    all_ok = False

# 3. Check NVENC
print("\n[3/7] Checking NVENC support...")
result = subprocess.run([str(FFMPEG), "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5)
if "h264_nvenc" in result.stdout:
    print("  [OK] NVENC available")
else:
    print("  [FAIL] NVENC not available")
    all_ok = False

# 4. Check PyTorch
print("\n[4/7] Checking PyTorch...")
result = subprocess.run([str(VENV_PYTHON), "-c", "import torch; print(torch.__version__); print(torch.cuda.is_available())"], capture_output=True, text=True, timeout=10)
if result.returncode == 0:
    lines = result.stdout.strip().split()
    version = lines[0] if lines else "unknown"
    cuda = lines[1] if len(lines) > 1 else "False"
    print(f"  [OK] PyTorch {version}")
    print(f"  [OK] CUDA available: {cuda}")
else:
    print("  [FAIL] PyTorch not working")
    all_ok = False

# 5. Check Whisper
print("\n[5/7] Checking Whisper...")
result = subprocess.run([str(VENV_PYTHON), "-c", "import whisper; print(whisper.__version__)"], capture_output=True, text=True, timeout=10)
if result.returncode == 0:
    version = result.stdout.strip()
    print(f"  [OK] Whisper {version}")
else:
    print("  [FAIL] Whisper not working")
    all_ok = False

print("\n[6/7] Checking VieNeu-TTS + local cache...")
if CACHE_ROOT.exists():
    print("  [OK] Project-local .cache exists")
else:
    print("  [WARN] .cache not found yet (will be created on first run)")
result = subprocess.run(
    [str(VENV_PYTHON), "-c", "import vieneu; print(vieneu.__version__ if hasattr(vieneu, '__version__') else 'installed')"],
    capture_output=True,
    text=True,
    timeout=20,
)
if result.returncode == 0:
    version = result.stdout.strip() or "installed"
    print(f"  [OK] VieNeu-TTS {version}")
else:
    print("  [FAIL] VieNeu-TTS not working")
    all_ok = False

print("\n[7/7] Checking Qt application UI...")
result = subprocess.run(
    [str(VENV_PYTHON), "-c", "from PySide6 import QtCore; print(QtCore.qVersion())"],
    capture_output=True,
    text=True,
    timeout=20,
)
if result.returncode == 0:
    print(f"  [OK] PySide6 {result.stdout.strip()}")
else:
    print("  [FAIL] PySide6 not working")
    all_ok = False

print("\n[Optional] Checking VoiceStudio local server...")
try:
    with urllib.request.urlopen("http://127.0.0.1:3900/health", timeout=3) as response:
        if response.status == 200:
            print("  [OK] VoiceStudio is running at http://127.0.0.1:3900")
        else:
            print(f"  [WARN] VoiceStudio returned HTTP {response.status}; dubbing may be unavailable")
except (urllib.error.URLError, TimeoutError):
    print("  [WARN] VoiceStudio is not running; only required for Vietnamese dubbing")

print("\n" + "="*70)
if all_ok:
    print("ALL CHECKS PASSED - SYSTEM READY!")
    print("\nYou can now run: run.bat")
else:
    print("SOME CHECKS FAILED - Please run: install.bat")
print("="*70)

sys.exit(0 if all_ok else 1)
