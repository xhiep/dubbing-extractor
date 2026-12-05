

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
