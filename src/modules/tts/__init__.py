"""Text-to-speech modules (VoiceStudio only)."""
from .audio_dubber import render_dubbed_outputs, render_timeline_outputs
from .voicestudio_engine import (
    DEFAULT_API_BASE,
    get_voicestudio_error,
    is_voicestudio_available,
    list_preset_voices as list_voicestudio_voices,
    synthesize_speech as synthesize_voicestudio_speech,
)

__all__ = [
    "DEFAULT_API_BASE",
    "get_voicestudio_error",
    "is_voicestudio_available",
    "list_voicestudio_voices",
    "render_dubbed_outputs",
    "render_timeline_outputs",
    "synthesize_voicestudio_speech",
]
