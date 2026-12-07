"""VoiceStudio local API wrapper."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_API_BASE = "http://127.0.0.1:3900"
REQUEST_TIMEOUT_SECONDS = 120


class VoiceStudioUnreachable(RuntimeError):
    """Không kết nối được VoiceStudio (thường vì nó đã tự tắt sau 15 phút không dùng)."""


def _url(api_base: str, path: str) -> str:
    return f"{(api_base or DEFAULT_API_BASE).rstrip('/')}{path}"


def _request(api_base: str, path: str, data: dict | None = None) -> bytes:
    payload = json.dumps(data).encode("utf-8") if data is not None else None
    request = Request(
        _url(api_base, path),
        data=payload,
        headers={"Content-Type": "application/json"} if payload else {},
        method="POST" if payload else "GET",
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        if exc.code == 409:
            raise RuntimeError(f"VoiceStudio chua cai model hoac voice nay: {detail}") from exc
        raise RuntimeError(f"VoiceStudio HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise VoiceStudioUnreachable(f"Khong ket noi duoc VoiceStudio tai {_url(api_base, '/health')}: {exc.reason}") from exc


def _request_reopening(api_base: str, path: str, data: dict | None = None, log_cb=None) -> bytes:
    """_request; nếu VoiceStudio đã tự tắt (chạy ngầm, rảnh 15 phút) thì mở lại theo thiết lập rồi thử lại một lần.

    Chỉ mở lại khi cổng thật sự đóng: lỗi do đang bận hay quá thời gian thì không gửi lại, tránh đọc hai lần.
    """
    try:
        return _request(api_base, path, data)
    except VoiceStudioUnreachable:
        from . import voicestudio_launcher as launcher  # tránh vòng import

        if launcher.server_state(api_base) != launcher.OFFLINE:
            raise
        if log_cb:
            log_cb("->  VoiceStudio da tu tat khi ranh, dang mo lai...")
        launcher.ensure_from_settings(api_base, log_cb)
        return _request(api_base, path, data)


def get_voicestudio_error(api_base: str = DEFAULT_API_BASE) -> str:
    try:
        payload = json.loads(_request(api_base, "/health"))
        if payload.get("status") != "ok":
            return f"VoiceStudio health khong san sang: {payload}"
        return ""
    except Exception as exc:
        return str(exc)


def is_voicestudio_available(api_base: str = DEFAULT_API_BASE) -> bool:
    return not bool(get_voicestudio_error(api_base))


def list_preset_voices(api_base: str = DEFAULT_API_BASE) -> list[str]:
    payload = json.loads(_request_reopening(api_base, "/v1/audio/voices"))
    return [str(voice["name"]) for voice in payload.get("voices", []) if voice.get("name")]


def synthesize_speech(
    text: str,
    out_path: Path,
    mode: str = "preset",
    preset_voice: str = "",
    ref_audio: str = "",
    ref_text: str = "",
    prepared_voice=None,
    engine_mode: str = "",
    backbone_repo: str = "",
    backbone_device: str = "",
    remote_api_base: str = DEFAULT_API_BASE,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Synthesize WAV audio through a local VoiceStudio server."""
    del ref_audio, ref_text, prepared_voice, engine_mode, backbone_repo, backbone_device
    text = (text or "").strip()
    if not text:
        raise ValueError("Text TTS dang rong.")
    if mode == "clone":
        raise ValueError("VoiceStudio backend chi dung profile voice; hay chon Giong mau.")
    if not preset_voice:
        raise ValueError("Hay chon voice profile VoiceStudio.")

    if log_cb:
        log_cb(f"->  VoiceStudio dung voice: {preset_voice}")
    audio = _request_reopening(
        remote_api_base,
        "/v1/audio/speech",
        {"model": "omnivoice", "voice": preset_voice, "input": text,
         "response_format": "wav", "speed": 1.0, "language": "vi"},
        log_cb=log_cb,
    )
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise RuntimeError("VoiceStudio tra ve audio khong phai WAV.")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(audio)
    return out_path
