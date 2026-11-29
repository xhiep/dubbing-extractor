"""Text-to-speech modules."""
from .vieneu_engine import (
    is_vieneu_available,
    get_vieneu_error,
    list_preset_voices,
    release_tts_resources,
    synthesize_speech,
)
from .audio_dubber import render_dubbed_outputs, render_timeline_outputs
from .voicestudio_engine import (
    get_voicestudio_error,
    is_voicestudio_available,
    list_preset_voices as list_voicestudio_voices,
    synthesize_speech as synthesize_voicestudio_speech,
)

__all__ = [
    "is_vieneu_available",
    "get_vieneu_error",
    "list_preset_voices",
    "release_tts_resources",
    "synthesize_speech",
    "render_dubbed_outputs",
    "render_timeline_outputs",
    "get_voicestudio_error",
    "is_voicestudio_available",
    "list_voicestudio_voices",
    "synthesize_voicestudio_speech",
]
