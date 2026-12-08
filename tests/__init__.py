

# Test không được ghi đè config.json thật của người dùng (giao diện tự lưu thiết lập khi đổi).
import atexit as _atexit
import shutil as _shutil
import tempfile as _tempfile
from pathlib import Path as _Path

from src import config as _app_config

_config_dir = _Path(_tempfile.mkdtemp(prefix="dubbing-test-config-"))
if _app_config.CONFIG_FILE.exists():
    _shutil.copy2(_app_config.CONFIG_FILE, _config_dir / "config.json")
_app_config.CONFIG_FILE = _config_dir / "config.json"
_atexit.register(_shutil.rmtree, _config_dir, True)

# Test cũ của đường Google Dịch cần bật Google (app mặc định cấm); test chính sách cấm tự đặt lại biến này.
# Cửa sổ app đặt lại biến môi trường theo config khi mở, nên config test cũng phải bật Google.
import json as _json
import os as _os

_os.environ.setdefault("TRANSLATION_ALLOW_GOOGLE", "true")
_app_config.APP_CONFIG_DEFAULTS["translation_allow_google"] = True
try:
    _test_cfg = _json.loads(_app_config.CONFIG_FILE.read_text(encoding="utf-8")) if _app_config.CONFIG_FILE.exists() else {}
except ValueError:
    _test_cfg = {}
_test_cfg["translation_allow_google"] = True
_app_config.CONFIG_FILE.write_text(_json.dumps(_test_cfg, ensure_ascii=False), encoding="utf-8")

# Test không được ngủ thật khi AI lỗi (chờ 30/60/120s giữa các lần thử lại).
from src.modules.transcription import translator as _translator
_translator._sleep = lambda _seconds: None
