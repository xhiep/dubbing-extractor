"""Configuration management for Dubbing Extractor."""
import os
import json
import logging
import threading
import time
from pathlib import Path
from .utils.runtime_env import ensure_local_runtime_env

HERE = Path(__file__).parent.parent
CONFIG_FILE = HERE / "config.json"
ENV_FILE = HERE / ".env"
RUNTIME_DIRS = ensure_local_runtime_env()
logger = logging.getLogger(__name__)

# Default configuration
DEFAULTS = {
    "whisper_model": "base",
    "isolate_vocals": True,
    "source_language": None,
    "target_language": "vi",
    "output_base_dir": "output",
    "video_speed": 1.0,
    "srt_max_chars_per_line": 45,
    "cover_band_bottom_pct": 5.0,
    "cover_band_height_pct": 14.0,
    "blur_power": 4,
    "ffmpeg_path": "",
    "ffprobe_path": "",
    "cookies_file": "cookies.txt",
    "debug": False,
    "enable_dub": False,
    "review_before_dub": True,
    "dub_mode": "preset",
    "dub_backend_mode": "voicestudio",
    "dub_remote_api_base": "http://127.0.0.1:3900",
    "dub_preset_voice": "",
    "dub_ref_audio": "",
    "dub_ref_text": "",
    "dub_voice_volume": 1.35,
    "dub_source_volume": 0.18,
    "dub_mix_mode": "nen_nho",
    "tts_preview_text": "Xin chao, day la mau thu giong tieng Viet de kiem tra long tieng.",
}

# App-specific config (GUI state)
APP_CONFIG_DEFAULTS = {
    "source_input": "",
    "cover_mode": "blur",
    "whisper_model": "base",
    "isolate_vocals": True,
    "subtitle_source": "both",
    "burn_sub": False,
    "subtitle_offset_sec": 0.0,
    "subtitle_timing_scale": 1.0,
    "video_speed": 1.0,
    "subtitle_font_scale": 1.0,
    "subtitle_font_size": 0,
    "subtitle_margin_px": 0,
    # 2: sub Việt tự nằm giữa dải che (subtitle_margin_px chỉ còn là tinh chỉnh quanh tâm dải).
    "subtitle_layout_version": 2,
    "srt_max_chars_per_line": 45,
    "cover_band_bottom_pct": 5.0,
    "cover_band_height_pct": 14.0,
    "auto_logo_cover": True,
    "logo_ai_inpaint": True,
    "logo_remove_ai_label": False,
    "top_box_enabled": False,
    "top_box_left_pct": 0.0,
    "top_box_width_pct": 100.0,
    "top_box_height_pct": 8.0,
    "top_box_text": "LIKE AND SUBSCRIBE",
    "blur_power": 4,
    "subtitle_preset": "Custom",
    "preview_text": "Xem trước phụ đề dòng 1\nDòng 2 sau khi xuống dòng theo cài đặt hiện tại",
    "last_render_dir": "",
    "enable_dub": False,
    "review_before_dub": True,
    "timeline_snap": True,
    "timeline_ripple": False,
    "timeline_show_sub": True,
    "dub_mode": "preset",
    "dub_backend_mode": "voicestudio",
    "dub_remote_api_base": "http://127.0.0.1:3900",
    "voicestudio_autostart": True,
    "voicestudio_path": "",
    "dub_preset_voice": "",
    "dub_ref_audio": "",
    "dub_ref_text": "Day la mau giong de clone.",
    "dub_voice_volume": 1.35,
    "dub_source_volume": 0.18,
    "dub_mix_mode": "nen_nho",
    "tts_preview_text": "Xin chao, day la mau thu giong tieng Viet de kiem tra long tieng.",
    "ai_translation_enabled": False,
    # Luật kênh: không dịch bằng Google; chỉ bật khi đường cùng.
    "translation_allow_google": False,
    "ai_translation_base_url": "http://localhost:20128/v1",
    "ai_translation_api_key": "",
    "ai_translation_model": "",
}

class Config:
    """Configuration singleton."""
    _instance = None
    _config = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load_config()
        return cls._instance
    
    def _load_env(self):
        """Load .env file if exists."""
        if ENV_FILE.exists():
            with open(ENV_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, value = line.split("=", 1)
                        os.environ[key.strip()] = value.strip()
    
    def _load_config(self):
        """Load configuration from .env and config.json."""
        self._load_env()
        
        # Start with defaults
        self._config = DEFAULTS.copy()
        
        # Override with environment variables
        if os.getenv("WHISPER_MODEL"):
            self._config["whisper_model"] = os.getenv("WHISPER_MODEL")
        if os.getenv("SOURCE_LANGUAGE"):
            self._config["source_language"] = os.getenv("SOURCE_LANGUAGE")
        if os.getenv("TARGET_LANGUAGE"):
            self._config["target_language"] = os.getenv("TARGET_LANGUAGE")
        if os.getenv("OUTPUT_DIR"):
            self._config["output_base_dir"] = os.getenv("OUTPUT_DIR")
        if os.getenv("VIDEO_SPEED"):
            try:
                self._config["video_speed"] = float(os.getenv("VIDEO_SPEED"))
            except Exception:
                pass
        if os.getenv("FFMPEG_PATH"):
            self._config["ffmpeg_path"] = os.getenv("FFMPEG_PATH")
        if os.getenv("FFPROBE_PATH"):
            self._config["ffprobe_path"] = os.getenv("FFPROBE_PATH")
        if os.getenv("BLUR_POWER"):
            try:
                self._config["blur_power"] = int(os.getenv("BLUR_POWER"))
            except Exception:
                pass
        if os.getenv("COOKIES_FILE"):
            self._config["cookies_file"] = os.getenv("COOKIES_FILE")
        if os.getenv("DEBUG", "").lower() in ("true", "1", "yes"):
            self._config["debug"] = True
        if os.getenv("ENABLE_DUB", "").lower() in ("true", "1", "yes"):
            self._config["enable_dub"] = True
        if os.getenv("DUB_MODE"):
            self._config["dub_mode"] = os.getenv("DUB_MODE")
        if os.getenv("DUB_BACKEND_MODE"):
            self._config["dub_backend_mode"] = os.getenv("DUB_BACKEND_MODE")
        if os.getenv("DUB_REMOTE_API_BASE"):
            self._config["dub_remote_api_base"] = os.getenv("DUB_REMOTE_API_BASE")
        if os.getenv("DUB_PRESET_VOICE"):
            self._config["dub_preset_voice"] = os.getenv("DUB_PRESET_VOICE")
        if os.getenv("DUB_REF_AUDIO"):
            self._config["dub_ref_audio"] = os.getenv("DUB_REF_AUDIO")
        if os.getenv("DUB_REF_TEXT"):
            self._config["dub_ref_text"] = os.getenv("DUB_REF_TEXT")
        if os.getenv("DUB_VOICE_VOLUME"):
            try:
                self._config["dub_voice_volume"] = float(os.getenv("DUB_VOICE_VOLUME"))
            except Exception:
                pass
        if os.getenv("DUB_SOURCE_VOLUME"):
            try:
                self._config["dub_source_volume"] = float(os.getenv("DUB_SOURCE_VOLUME"))
            except Exception:
                pass
        if os.getenv("DUB_MIX_MODE"):
            self._config["dub_mix_mode"] = os.getenv("DUB_MIX_MODE")
        if os.getenv("TTS_PREVIEW_TEXT"):
            self._config["tts_preview_text"] = os.getenv("TTS_PREVIEW_TEXT")
    
    def get(self, key: str, default=None):
        """Get configuration value."""
        return self._config.get(key, default)
    
    def set(self, key: str, value):
        """Set configuration value (runtime only)."""
        self._config[key] = value
    
    def __getitem__(self, key: str):
        return self._config[key]
    
    def __setitem__(self, key: str, value):
        self._config[key] = value

def load_app_config() -> dict:
    """Load app-specific config from config.json."""
    if not CONFIG_FILE.exists():
        return APP_CONFIG_DEFAULTS.copy()
    
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        # Sanitize and merge with defaults
        result = APP_CONFIG_DEFAULTS.copy()
        for key in APP_CONFIG_DEFAULTS:
            if key in data:
                result[key] = data[key]
        return migrate_app_config(data, result)
    except Exception:
        return APP_CONFIG_DEFAULTS.copy()

def migrate_app_config(stored: dict, result: dict) -> dict:
    """Nâng thiết lập cũ lên cách tính mới.

    Bản cũ (chưa có ``subtitle_layout_version``) dùng ``subtitle_margin_px`` để bù công thức đặt sub
    lệch khỏi dải che; nay sub tự nằm giữa dải nên độ bù cũ phải về 0, nếu không sub bị đẩy lệch.
    """
    try:
        version = int(stored.get("subtitle_layout_version", 1))
    except (TypeError, ValueError):
        version = 1
    if version < 2:
        if result.get("subtitle_margin_px"):
            logger.info("Dat lai subtitle_margin_px=%s ve 0: sub nay tu can giua dai che", result["subtitle_margin_px"])
        result["subtitle_margin_px"] = 0
        result["subtitle_layout_version"] = 2
    return result


_save_lock = threading.Lock()


def _read_config_strict() -> dict:
    """Current config.json; {} if missing. Raises ValueError/OSError if it cannot be read."""
    if not CONFIG_FILE.exists():
        return {}
    with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else {}


def save_app_config(data: dict) -> dict:
    """Save app-specific config to config.json atomically.

    Ghi ra file tạm rồi thay thế, nên tắt app giữa chừng không làm hỏng config.json.
    Nếu không đọc được file cũ (đang bị ghi dở, hỏng) thì KHÔNG ghi đè bằng giá trị mặc định,
    tránh mất hết thiết lập của người dùng.
    """
    with _save_lock:
        current = APP_CONFIG_DEFAULTS.copy()
        try:
            stored = _read_config_strict()
        except (OSError, ValueError) as exc:
            logger.error(f"Khong doc duoc {CONFIG_FILE.name}, bo qua lan luu de khong mat thiet lap: {exc}")
            current.update(data or {})
            return current
        current.update({key: stored[key] for key in APP_CONFIG_DEFAULTS if key in stored})
        current.update(data or {})
        merged = {**stored, **current}  # giữ cả khoá lạ do bản khác của app ghi
        tmp = CONFIG_FILE.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
            for attempt in range(10):
                try:
                    os.replace(tmp, CONFIG_FILE)
                    break
                except PermissionError:  # Windows: luồng khác đang mở đọc config.json
                    if attempt == 9:
                        raise
                    time.sleep(0.05)
        except OSError as exc:
            logger.error(f"Khong luu duoc {CONFIG_FILE.name}: {exc}")
            tmp.unlink(missing_ok=True)
        return current

# Global config instance
config = Config()
