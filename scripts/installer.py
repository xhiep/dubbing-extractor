#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dubbing Extractor - Auto Installer
Cai dat bat buoc cac thu vien can thiet (bo toan bo goi thua), FFmpeg va PyTorch CUDA.
Long tieng su dung VoiceStudio (http://127.0.0.1:3900).
"""
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

try:
    import ctypes
    ctypes.windll.kernel32.SetConsoleMode(ctypes.windll.kernel32.GetStdHandle(-11), 7)
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    RESET = "\033[0m"
except Exception:
    GREEN = YELLOW = RED = CYAN = BOLD = RESET = ""

SCRIPT_DIR = Path(__file__).parent
PROJECT_ROOT = SCRIPT_DIR.parent
VENV_DIR = PROJECT_ROOT / "venv"
VENV_PYTHON = VENV_DIR / "Scripts" / "python.exe"
BIN_DIR = PROJECT_ROOT / "bin" / "ffmpeg"
FFMPEG_EXE = BIN_DIR / "ffmpeg.exe"
CACHE_ROOT = PROJECT_ROOT / ".cache"
TMP_ROOT = PROJECT_ROOT / ".tmp"
REQ_FILE = PROJECT_ROOT / "requirements.txt"
CONFIG_FILE = PROJECT_ROOT / "config.json"
COOKIES_FILE = PROJECT_ROOT / "cookies.txt"

TORCH_INDEX_URL = "https://download.pytorch.org/whl/nightly/cu128"
TORCH_PACKAGES = ["torch", "torchvision", "torchaudio"]

REQUIRED_PACKAGES = [
    "openai-whisper==20250625",
    "yt-dlp==2026.11.23",
    "opencv-python-headless==4.13.0.92",
    "numpy>=1.26,<3.0",
    "requests>=2.32.0",
    "psutil>=6.0.0",
    "PySide6==6.8.3",
]

REQUIRED_IMPORTS = [
    ("whisper", "openai-whisper"),
    ("yt_dlp", "yt-dlp"),
    ("cv2", "opencv-python-headless"),
    ("numpy", "numpy"),
    ("requests", "requests"),
    ("psutil", "psutil"),
    ("PySide6", "PySide6"),
]

OBSOLETE_PACKAGES = [
    "vieneu",
    "lmdeploy",
    "neucodec",
    "fla-core",
    "flash-linear-attention",
    "sea-g2p",
    "gradio",
    "gradio_client",
    "ray",
    "onnxruntime",
    "onnxruntime-gpu",
]

FFMPEG_URLS = [
    ("https://github.com/BtbN/ffmpeg-builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip", "BtbN static GPL"),
    ("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", "gyan.dev essentials"),
]


def ok(msg):   print(f"  {GREEN}✓{RESET}  {msg}")
def info(msg): print(f"  {CYAN}→{RESET}  {msg}")
def warn(msg): print(f"  {YELLOW}!{RESET}  {msg}")
def err(msg):  print(f"  {RED}✗{RESET}  {msg}")


def section(title):
    print(f"\n{BOLD}{CYAN}{'─'*58}{RESET}")
    print(f"{BOLD}{CYAN}  {title}{RESET}")
    print(f"{BOLD}{CYAN}{'─'*58}{RESET}")


def build_env():
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["XDG_CACHE_HOME"] = str(CACHE_ROOT)
    env["TORCH_HOME"] = str(CACHE_ROOT / "torch")
    env["PIP_CACHE_DIR"] = str(CACHE_ROOT / "pip")
    env["TEMP"] = str(TMP_ROOT)
    env["TMP"] = str(TMP_ROOT)
    env["TMPDIR"] = str(TMP_ROOT)
    return env


def run(cmd, **kwargs):
    return subprocess.run(cmd, encoding="utf-8", errors="replace", **kwargs)


def download_file(url, dest):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            total = int(resp.headers.get("Content-Length", 0))
            done = 0
            with open(dest, "wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = min(done / total * 100, 100)
                        filled = int(40 * pct / 100)
                        bar = "█" * filled + "░" * (40 - filled)
                        print(f"\r  [{bar}] {pct:5.1f}%  {done/1048576:.1f}/{total/1048576:.1f} MB  ", end="", flush=True)
        print()
        return True
    except Exception as e:
        print()
        warn(f"Loi tai: {e}")
        return False


def ensure_project_structure():
    section("BUOC 0/4 — CAU TRUC THU MUC & FILE CAU HINH")
    for d in [CACHE_ROOT, TMP_ROOT, PROJECT_ROOT / "output", PROJECT_ROOT / "bin" / "ffmpeg", PROJECT_ROOT / "data"]:
        d.mkdir(parents=True, exist_ok=True)
        ok(f"Thu muc: {d.relative_to(PROJECT_ROOT)}")

    if not CONFIG_FILE.exists():
        default_cfg = {
            "source_input": "",
            "cover_mode": "blur",
            "whisper_model": "base",
            "burn_sub": True,
            "subtitle_offset_sec": 0.0,
            "subtitle_timing_scale": 1.0,
            "video_speed": 1.0,
            "subtitle_font_scale": 1.0,
            "subtitle_font_size": 15,
            "subtitle_margin_px": 0,
            "srt_max_chars_per_line": 44,
            "blur_padding_px": 12,
            "cover_offset_px": 0,
            "blur_power": 4,
            "enable_dub": False,
            "dub_mode": "preset",
            "dub_backend_mode": "voicestudio",
            "dub_preset_voice": "",
            "dub_voice_volume": 1.0,
            "dub_source_volume": 0.1,
            "dub_mix_mode": "nen_nho",
            "dub_remote_api_base": "http://127.0.0.1:3900",
            "tts_preview_text": "Xin chào, đây là giọng đọc mẫu.",
        }
        CONFIG_FILE.write_text(json.dumps(default_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        ok("Tao config.json mac dinh (VoiceStudio)")
    else:
        info("config.json da ton tai")

    if not COOKIES_FILE.exists():
        COOKIES_FILE.write_text(
            "# Netscape HTTP Cookie File\n"
            "# Dan cookie Bilibili/YouTube vao day neu can tai video rieng tu.\n",
            encoding="utf-8",
        )
        ok("Tao cookies.txt (placeholder)")
    else:
        info("cookies.txt da ton tai")
    return True


def create_venv():
    section("BUOC 1/4 — VIRTUAL ENVIRONMENT")
    if VENV_PYTHON.exists():
        info("venv da ton tai — kiem tra Python...")
        r = run([str(VENV_PYTHON), "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"], capture_output=True)
        if r.returncode == 0 and r.stdout.strip() == "3.11":
            ok(f"venv Python: {r.stdout.strip()}")
            return True
        if r.returncode == 0:
            err(f"venv dang dung Python {r.stdout.strip()}, can Python 3.11.")
            return False
        warn("venv hong — se tao lai...")
        shutil.rmtree(VENV_DIR, ignore_errors=True)

    info("Dang tao virtual environment tai: venv\\")
    r = run([sys.executable, "-m", "venv", str(VENV_DIR)], capture_output=True)
    if r.returncode != 0:
        err(f"Khong the tao venv: {r.stderr.strip()[:200]}")
        return False
    run([str(VENV_PYTHON), "-m", "pip", "install", "--upgrade", "pip", "-q"], capture_output=True, env=build_env())
    ok("Virtual environment da tao xong")
    return True


def install_ffmpeg():
    section("BUOC 2/4 — FFMPEG (STATIC BUILD)")
    if FFMPEG_EXE.exists():
        r = run([str(FFMPEG_EXE), "-version"], capture_output=True, timeout=10)
        if r.returncode == 0:
            ok(f"FFmpeg OK: {r.stdout.splitlines()[0] if r.stdout else '?'}")
            return True
        for f in BIN_DIR.glob("*.exe"):
            f.unlink(missing_ok=True)

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = PROJECT_ROOT / "bin" / "_ffmpeg_dl.zip"
    for url, label in FFMPEG_URLS:
        info(f"Dang tai FFmpeg ({label})...")
        if not download_file(url, zip_path):
            continue
        try:
            with zipfile.ZipFile(zip_path, "r") as z:
                targets = [n for n in z.namelist() if Path(n).name in ("ffmpeg.exe", "ffprobe.exe") and "/bin/" in n]
                if not targets:
                    targets = [n for n in z.namelist() if Path(n).name in ("ffmpeg.exe", "ffprobe.exe")]
                for name in targets:
                    data = z.read(name)
                    target = BIN_DIR / Path(name).name
                    target.write_bytes(data)
                    ok(f"  Giai nen: {target.name} ({len(data)/1048576:.1f} MB)")
        except Exception as e:
            err(f"Loi giai nen: {e}")
        finally:
            zip_path.unlink(missing_ok=True)

        if FFMPEG_EXE.exists() and run([str(FFMPEG_EXE), "-version"], capture_output=True, timeout=10).returncode == 0:
            ok("FFmpeg da san sang!")
            return True
    err("Khong the tai FFmpeg tu dong!")
    return False


def _install_required_packages(env):
    """Install mandatory core packages one-by-one if requirements.txt fails."""
    all_ok = True
    for pkg in REQUIRED_PACKAGES:
        info(f"Cai bat buoc: {pkg}")
        r = run([str(VENV_PYTHON), "-m", "pip", "install", pkg, "-q", "--no-warn-script-location"], capture_output=True, env=env)
        if r.returncode == 0:
            ok(f"{pkg} OK")
        else:
            err(f"{pkg} that bai: {(r.stderr or '').strip()[:140]}")
            all_ok = False
    return all_ok


def verify_required_imports(env) -> bool:
    """Verify every mandatory library imports cleanly in venv."""
    all_ok = True
    for mod, pkg in REQUIRED_IMPORTS:
        r = run([str(VENV_PYTHON), "-c", f"import {mod}"], capture_output=True, env=env, timeout=20)
        if r.returncode == 0:
            ok(f"Verify import {mod} ({pkg}) OK")
        else:
            err(f"Thieu thu vien bat buoc: {pkg} (import {mod} loi)")
            all_ok = False
    return all_ok


def cleanup_obsolete_packages(env) -> None:
    """Remove unused legacy TTS/web packages from venv if present."""
    present = []
    for pkg in OBSOLETE_PACKAGES:
        r = run([str(VENV_PYTHON), "-m", "pip", "show", pkg], capture_output=True, env=env)
        if r.returncode == 0:
            present.append(pkg)
    if present:
        info(f"Go bo {len(present)} goi thua khong dung: {', '.join(present)}")
        run([str(VENV_PYTHON), "-m", "pip", "uninstall", "-y", "-q", *present], capture_output=True, env=env)


def install_packages():
    section("BUOC 3/4 — THU VIEN BAT BUOC (BO GOI THUA)")
    env = build_env()
    run([str(VENV_PYTHON), "-m", "pip", "install", "--upgrade", "pip", "-q"], capture_output=True, env=env)
    cleanup_obsolete_packages(env)

    if REQ_FILE.exists():
        info("Cai dat tu requirements.txt...")
        r = run(
            [str(VENV_PYTHON), "-m", "pip", "install", "-r", str(REQ_FILE), "-q", "--no-warn-script-location"],
            env=env,
            text=True,
        )
        if r.returncode == 0:
            ok("requirements.txt da cai xong")
            return verify_required_imports(env)
        warn("requirements.txt gap loi; chuyen sang cai bat buoc tung goi...")

    ok_install = _install_required_packages(env)
    return ok_install and verify_required_imports(env)


def install_pytorch():
    section("BUOC 4/4 — PYTORCH CUDA (RTX / NVENC / Whisper)")
    env = build_env()
    r = run(
        [str(VENV_PYTHON), "-c", "import torch; print(torch.__version__, torch.cuda.is_available())"],
        capture_output=True,
        timeout=20,
        env=env,
    )
    if r.returncode == 0 and "True" in r.stdout:
        ok(f"PyTorch CUDA da san sang: {r.stdout.strip()}")
        return True

    info("Cai PyTorch Nightly CUDA 12.8...")
    r = run([str(VENV_PYTHON), "-m", "pip", "install", "--pre", *TORCH_PACKAGES, "--index-url", TORCH_INDEX_URL], env=env)
    if r.returncode != 0:
        warn("Thu fallback PyTorch CPU/cu121...")
        r2 = run([str(VENV_PYTHON), "-m", "pip", "install", *TORCH_PACKAGES], env=env)
        if r2.returncode != 0:
            err("Cai PyTorch that bai!")
            return False
    return run([str(VENV_PYTHON), "-c", "import torch; print(torch.__version__)"], capture_output=True, env=env).returncode == 0


def main():
    print(f"\n{BOLD}{CYAN}{'='*58}{RESET}")
    print(f"{BOLD}{CYAN}  DUBBING EXTRACTOR — CAI DAT MOI TRUONG TINH GON{RESET}")
    print(f"{BOLD}{CYAN}  Python: {sys.version.split()[0]}  |  TTS: VoiceStudio (3900){RESET}")
    print(f"{BOLD}{CYAN}{'='*58}{RESET}\n")

    results = {"structure": ensure_project_structure(), "venv": create_venv()}
    if not results["venv"]:
        return 1
    results["ffmpeg"] = install_ffmpeg()
    results["packages"] = install_packages()
    results["pytorch"] = install_pytorch()

    all_ok = all(results.values())
    section("KET QUA CAI DAT")
    for k, v in results.items():
        (ok if v else err)(f"{k}: {'OK' if v else 'FAILED'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
