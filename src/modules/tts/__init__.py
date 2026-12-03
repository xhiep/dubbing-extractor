"""Text-to-speech modules (VoiceStudio only)."""
import gc

from .audio_dubber import render_dubbed_outputs, render_timeline_outputs
from .voicestudio_engine import (
    DEFAULT_API_BASE,
    get_voicestudio_error,
    is_voicestudio_available,
    list_preset_voices,
    list_preset_voices as list_voicestudio_voices,
    synthesize_speech,
    synthesize_speech as synthesize_voicestudio_speech,
)


def release_tts_resources() -> None:
    """Release transient memory after dubbing runs (VoiceStudio runs out-of-process)."""
    gc.collect()


__all__ = [
    "DEFAULT_API_BASE",
    "get_voicestudio_error",
    "is_voicestudio_available",
    "list_preset_voices",
    "list_voicestudio_voices",
    "release_tts_resources",
    "render_dubbed_outputs",
    "render_timeline_outputs",
    "synthesize_speech",
    "synthesize_voicestudio_speech",
]
