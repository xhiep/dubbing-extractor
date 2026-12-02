"""Pure-Python helpers shared by the Qt shell and the Tauri sidecar (no Qt imports)."""
from __future__ import annotations

import os
from typing import Any

# Giá trị mặc định cho các thông số xuất/phụ đề. Khi UI không gửi (hoặc gửi sai kiểu)
# thì dùng mặc định thay vì làm hỏng cả tác vụ bằng KeyError.
RENDER_DEFAULTS: dict[str, float | int] = {
    "subtitle_offset_sec": 0.0,
    "subtitle_timing_scale": 1.0,
    "srt_max_chars_per_line": 45,
    "subtitle_font_scale": 1.0,
    "subtitle_font_size": 0,
    "subtitle_margin_px": 0,
    "blur_padding_px": 12,
    "cover_offset_px": 0,
    "blur_power": 4,
}


def render_settings(values: dict[str, Any]) -> dict[str, float | int]:
    """Normalize render/subtitle settings, falling back to defaults for missing or invalid values."""
    out: dict[str, float | int] = {}
    for key, default in RENDER_DEFAULTS.items():
        raw = values.get(key, default)
        try:
            out[key] = float(raw) if isinstance(default, float) else int(float(raw))
        except (TypeError, ValueError):
            out[key] = default
    return out


def build_options(values: dict[str, Any]) -> dict[str, Any]:
    """Keep the UI layers a thin adapter over the existing pipeline."""
    return {
        "source_input": str(values.get("source", "")).strip(),
        "cover_mode": values.get("cover_mode", "blur"),
        "video_speed": float(values.get("video_speed", 1.0)),
        **render_settings(values),
        "burn_sub": bool(values.get("burn_sub", False)),
        "enable_dub": bool(values.get("enable_dub", False)),
        "dub_backend_mode": "voicestudio", "dub_mode": "preset",
        "dub_preset_voice": values.get("voice", ""), "dub_source_volume": 0.0,
        "dub_mix_mode": "tat_goc",
    }


def configure_ai_translation(enabled: bool, base_url: str, api_key: str, model: str) -> str | None:
    """Apply AI translation credentials to this process only; never persist secrets."""
    os.environ["AI_TRANSLATION_ENABLED"] = "true" if enabled else "false"
    if not enabled:
        return None
    values = {
        "AI_TRANSLATION_BASE_URL": base_url.strip() or os.getenv("AI_TRANSLATION_BASE_URL", "").strip(),
        "AI_TRANSLATION_API_KEY": api_key.strip() or os.getenv("AI_TRANSLATION_API_KEY", "").strip(),
        "AI_TRANSLATION_MODEL": model.strip() or os.getenv("AI_TRANSLATION_MODEL", "").strip(),
    }
    if not all(values.values()):
        return "Bật dịch AI cần Endpoint, API key và Model."
    os.environ.update(values)
    return None


def subtitle_at(segments: list[dict], timestamp: float) -> str:
    """Return the subtitle visible at timestamp, matching the SRT timeline."""
    for segment in segments:
        if float(segment["start"]) <= timestamp <= float(segment["end"]):
            return segment["text"]
    return ""
