"""Dịch thử vài segment của checkpoint mới nhất bằng AI đã cấu hình trong app.

Chạy ở gốc repo: venv\\Scripts\\python.exe scripts\\check_ai_translate.py [so_segment]
"""
import glob
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import config, load_app_config  # noqa: E402
from src.modules.transcription.translator import translate  # noqa: E402


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    sys.stdout.reconfigure(encoding="utf-8")
    app_config = load_app_config()  # nơi app lưu Endpoint/Model/API key (config.json)
    for env_name, key in (
        ("AI_TRANSLATION_BASE_URL", "ai_translation_base_url"),
        ("AI_TRANSLATION_API_KEY", "ai_translation_api_key"),
        ("AI_TRANSLATION_MODEL", "ai_translation_model"),
    ):
        if app_config.get(key):
            os.environ[env_name] = str(app_config[key]).strip()
    os.environ["AI_TRANSLATION_ENABLED"] = "true"
    missing = [n for n in ("BASE_URL", "API_KEY", "MODEL") if not os.getenv(f"AI_TRANSLATION_{n}")]
    if missing:
        print(f"Thieu cau hinh AI_TRANSLATION_: {', '.join(missing)}")
        return 1

    paths = glob.glob(os.path.join(config.get("output_base_dir", "output"), "*", "pipeline_checkpoint.json"))
    if not paths:
        print("Chua co pipeline_checkpoint.json nao.")
        return 1
    path = max(paths, key=os.path.getmtime)
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    segments = json.loads(Path(path).read_text(encoding="utf-8"))["segs"][:count]
    print(path)
    result = translate(segments, log_cb=print)
    for item in result:
        print(f"{item['start']:7.2f} -> {item['end']:7.2f}  {item.get('timing_source', 'khong-tach'):14}  "
              f"{item['original']}  |  {item['text']}")
    print(f"{len(segments)} segment -> {len(result)} dong")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
