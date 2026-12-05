"""Tìm, mở ngầm và chờ VoiceStudio sẵn sàng.

VoiceStudio bản desktop nhận cờ ``--voicestudio-background``: chạy backend mà không mở
cửa sổ (chính lệnh ``voicestudio`` của họ dùng cờ này) và tự tắt khi để không lâu.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit
from urllib.request import urlopen

from ...utils.runtime_env import PROJECT_ROOT
from .voicestudio_engine import DEFAULT_API_BASE

ONLINE = "online"
BUSY = "busy"  # cổng đã mở nhưng /health chưa trả lời ok (đang nạp model hoặc đang bận đọc)
OFFLINE = "offline"

BACKGROUND_FLAG = "--voicestudio-background"
START_TIMEOUT_SECONDS = 600.0
_EXE_NAMES = ("voicestudio.exe", "omnivoice studio.exe", "omnivoice-studio.exe")
# run.bat và runtime_env trỏ các biến này vào thư mục dự án; VoiceStudio thừa hưởng sẽ
# không thấy model của nó và tải lại vào .cache của app.
_REDIRECTED_KEYS = (
    "XDG_CACHE_HOME", "HF_HOME", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE",
    "TORCH_HOME", "PIP_CACHE_DIR", "UV_CACHE_DIR", "TEMP", "TMP", "TMPDIR",
)
_PYTHON_KEYS = ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "ELECTRON_RUN_AS_NODE")

_start_lock = threading.Lock()


class VoiceStudioNotFound(RuntimeError):
    """Không tìm thấy chương trình VoiceStudio trên máy."""


def is_local_api(api_base: str) -> bool:
    return (urlsplit(api_base or DEFAULT_API_BASE).hostname or "") in ("127.0.0.1", "localhost", "::1")


def is_starting() -> bool:
    return _start_lock.locked()


def server_state(api_base: str = DEFAULT_API_BASE, timeout: float = 2.0) -> str:
    base = (api_base or DEFAULT_API_BASE).rstrip("/")
    try:
        with urlopen(f"{base}/health", timeout=timeout) as response:
            if json.loads(response.read()).get("status") == "ok":
                return ONLINE
        return BUSY
    except Exception:  # lỗi gì cũng phân biệt tiếp bằng cổng TCP
        parts = urlsplit(base)
        try:
            with socket.create_connection((parts.hostname, parts.port or 80), timeout=0.5):
                return BUSY
        except OSError:
            return OFFLINE


def _registry_install_dirs() -> list[Path]:
    try:
        import winreg
    except ImportError:
        return []
    found: list[Path] = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                                    0, winreg.KEY_READ | view) as uninstall:
                    for index in range(winreg.QueryInfoKey(uninstall)[0]):
                        try:
                            with winreg.OpenKey(uninstall, winreg.EnumKey(uninstall, index)) as entry:
                                title = str(winreg.QueryValueEx(entry, "DisplayName")[0]).lower()
                                if title.startswith(("voicestudio", "omnivoice")):
                                    location = str(winreg.QueryValueEx(entry, "InstallLocation")[0]).strip('"')
                                    if location:
                                        found.append(Path(location))
                        except OSError:
                            continue
            except OSError:
                continue
    return found


def find_voicestudio_executable(
    configured: str = "",
    env: Optional[dict] = None,
    install_dirs: Optional[list] = None,
) -> Optional[Path]:
    """Đường dẫn đã chọn → VOICESTUDIO_DESKTOP_APP → registry → thư mục cài mặc định."""
    env = os.environ if env is None else env
    for explicit in (configured, env.get("VOICESTUDIO_DESKTOP_APP", "")):
        if explicit and Path(explicit).is_file():
            return Path(explicit)
    folders = list(_registry_install_dirs() if install_dirs is None else install_dirs)
    for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if env.get(key):
            folders += [Path(env[key]) / sub for sub in
                        ("Programs/VoiceStudio", "VoiceStudio", "voicestudio-electron", "OmniVoice Studio")]
    for folder in folders:
        for name in ("VoiceStudio.exe", "OmniVoice Studio.exe", "omnivoice-studio.exe"):
            if (folder / name).is_file():
                return folder / name
    return None


def find_running_executable(processes=None) -> Optional[Path]:
    """Học đường dẫn từ VoiceStudio đang chạy, để lần sau tự mở được."""
    try:
        if processes is None:
            import psutil
            processes = psutil.process_iter(["name", "exe"])
        for process in processes:
            name = str(process.info.get("name") or "").lower()
            exe = str(process.info.get("exe") or "")
            # resources\cli\voicestudio.exe là lệnh terminal, không phải app.
            if name in _EXE_NAMES and exe and "/resources/cli/" not in exe.replace("\\", "/").lower():
                return Path(exe)
    except Exception:
        return None
    return None


def _persisted_windows_env(key: str) -> Optional[str]:
    """Giá trị biến môi trường người dùng/máy đã lưu trong Windows (chưa bị run.bat ghi đè)."""
    try:
        import winreg
    except ImportError:
        return None
    for hive, path in (
        (winreg.HKEY_CURRENT_USER, "Environment"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    ):
        try:
            with winreg.OpenKey(hive, path) as entry:
                return os.path.expandvars(str(winreg.QueryValueEx(entry, key)[0]))
        except OSError:
            continue
    return None


def clean_environment(
    env: Optional[dict] = None,
    project_root: Path = PROJECT_ROOT,
    persisted: Callable[[str], Optional[str]] = _persisted_windows_env,
) -> dict:
    """Môi trường cho VoiceStudio: bỏ những gì app này đã trỏ vào thư mục dự án."""
    cleaned = dict(os.environ if env is None else env)
    root = os.path.normcase(os.path.abspath(project_root))
    for key in list(cleaned):
        upper = key.upper()
        if upper in _PYTHON_KEYS:
            del cleaned[key]
        elif upper in _REDIRECTED_KEYS:
            value = os.path.normcase(os.path.abspath(cleaned[key]))
            if value == root or value.startswith(root + os.sep):
                del cleaned[key]
                original = persisted(upper)
                if original:
                    cleaned[key] = original
    return cleaned


def launch_voicestudio(executable: Path, popen: Callable = subprocess.Popen):
    """Mở VoiceStudio chạy ngầm, tách khỏi app (đóng app không tắt VoiceStudio)."""
    options: dict = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
        "env": clean_environment(), "cwd": str(Path(executable).parent), "close_fds": True,
    }
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    return popen([str(executable), BACKGROUND_FLAG], **options)


def backend_record(env: Optional[dict] = None) -> Optional[dict]:
    """File backend.json do VoiceStudio ghi: cổng đang dùng và giai đoạn khởi động."""
    env = os.environ if env is None else env
    base = env.get("VOICESTUDIO_USER_DATA") or (
        os.path.join(env["APPDATA"], "VoiceStudio") if env.get("APPDATA") else "")
    if not base:
        return None
    try:
        record = json.loads((Path(base) / "backend.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _other_port(url, api_base: str) -> bool:
    try:
        return bool(url) and urlsplit(str(url)).port != urlsplit(api_base or DEFAULT_API_BASE).port
    except ValueError:
        return False


def ensure_voicestudio(
    api_base: str = DEFAULT_API_BASE,
    executable: str = "",
    autostart: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
    timeout: float = START_TIMEOUT_SECONDS,
    *,
    state: Callable[[str], str] = server_state,
    find: Callable[[str], Optional[Path]] = find_voicestudio_executable,
    launch: Callable = launch_voicestudio,
    record: Callable[[], Optional[dict]] = backend_record,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Trả về khi VoiceStudio sẵn sàng; mở nó nếu đang tắt.

    Raises:
        VoiceStudioNotFound: không tìm thấy chương trình để mở.
        RuntimeError: không mở được hoặc quá thời gian chờ.
    """
    log = log_cb or (lambda _message: None)
    if state(api_base) == ONLINE:
        return
    if not is_local_api(api_base):
        raise RuntimeError(f"VoiceStudio chua san sang tai {api_base} (may khac, khong tu khoi dong duoc).")
    with _start_lock:  # nhiều nơi cùng gọi thì chỉ mở một lần
        current = state(api_base)
        if current == ONLINE:
            return
        child = None
        before = record()
        if current == OFFLINE:
            if not autostart:
                raise RuntimeError(f"VoiceStudio chua chay tai {api_base} va dang tat tu khoi dong.")
            found = find(executable)
            if not found:
                raise VoiceStudioNotFound(
                    "Khong tim thay VoiceStudio.exe. Mo VoiceStudio mot lan, hoac chon file o tab Long tieng.")
            log(f"->  VoiceStudio chua chay, dang khoi dong: {found}")
            try:
                child = launch(found)
            except OSError as exc:
                raise RuntimeError(f"Khong mo duoc VoiceStudio ({found}): {exc}") from exc
        else:
            log("->  VoiceStudio dang khoi dong hoac dang ban, cho san sang...")
        started = clock()
        next_report = started + 10
        while clock() - started < timeout:
            sleep(1.0)
            if state(api_base) == ONLINE:
                log("✓  VoiceStudio da san sang.")
                return
            # Mã 0 = đã chuyển yêu cầu cho bản đang chạy, vẫn chờ tiếp.
            code = child.poll() if child is not None else None
            if code not in (None, 0):
                raise RuntimeError(f"VoiceStudio thoat khi dang khoi dong (ma {code}). Mo VoiceStudio de xem loi.")
            latest = record()
            # code 0: bản đang mở sẵn nhận yêu cầu, bản ghi của nó (dù không đổi) là hiện tại.
            if child is not None and latest and (latest != before or code == 0):
                other = _other_port(latest.get("url"), api_base)
                if other and state(latest["url"]) == ONLINE:
                    raise RuntimeError(
                        f"VoiceStudio dang chay o {latest['url']} thay vi {api_base} (cong bi chiem). "
                        "Giai phong cong 3900 roi mo lai VoiceStudio.")
                stage = latest.get("stage")
                if stage in ("setup_required", "failed", "crashed", "port_in_use"):
                    raise RuntimeError(f"VoiceStudio khong khoi dong duoc ({stage}). Mo VoiceStudio de xem va sua.")
            if clock() >= next_report:
                log(f"->  Dang cho VoiceStudio... {clock() - started:.0f}s")
                next_report += 10
        raise RuntimeError(f"VoiceStudio khong san sang sau {timeout:.0f}s tai {api_base}.")


def ensure_from_settings(api_base: str = DEFAULT_API_BASE, log_cb: Optional[Callable[[str], None]] = None) -> None:
    """ensure_voicestudio theo thiết lập đã lưu (đường dẫn exe, bật/tắt tự khởi động)."""
    from ...config import load_app_config

    settings = load_app_config()
    ensure_voicestudio(
        api_base or DEFAULT_API_BASE,
        executable=str(settings.get("voicestudio_path", "") or ""),
        autostart=bool(settings.get("voicestudio_autostart", True)),
        log_cb=log_cb,
    )
