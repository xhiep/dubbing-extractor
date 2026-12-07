import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import config as config_module


class AppConfigTests(unittest.TestCase):
    def test_persists_ai_settings_in_local_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            config_file = Path(temporary) / "config.json"
            with patch.object(config_module, "CONFIG_FILE", config_file):
                config_module.save_app_config({
                    "ai_translation_enabled": True,
                    "ai_translation_base_url": "http://localhost:20128/v1",
                    "ai_translation_api_key": "saved-key",
                    "ai_translation_model": "model-a",
                })
                saved = config_module.load_app_config()

            self.assertTrue(saved["ai_translation_enabled"])
            self.assertEqual(saved["ai_translation_api_key"], "saved-key")
            self.assertEqual(saved["ai_translation_model"], "model-a")


    def test_unreadable_config_is_not_overwritten_with_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            config_file = Path(temporary) / "config.json"
            config_file.write_text('{"voicestudio_path": "D:/vs.exe", "ai_trans', encoding="utf-8")  # ghi dở
            with patch.object(config_module, "CONFIG_FILE", config_file), self.assertLogs(level="ERROR"):
                config_module.save_app_config({"voicestudio_autostart": False})
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"voicestudio_path": "D:/vs.exe", "ai_trans')

    def test_save_keeps_other_keys_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            config_file = Path(temporary) / "config.json"
            config_file.write_text('{"whisper_model": "small", "voicestudio_path": "D:/vs.exe"}', encoding="utf-8")
            with patch.object(config_module, "CONFIG_FILE", config_file):
                config_module.save_app_config({"voicestudio_autostart": False})
                saved = config_module.load_app_config()
            self.assertEqual(saved["voicestudio_path"], "D:/vs.exe")
            self.assertFalse(saved["voicestudio_autostart"])
            self.assertIn('"whisper_model": "small"', config_file.read_text(encoding="utf-8"))
            self.assertEqual(sorted(x.name for x in Path(temporary).iterdir()), ["config.json"])


if __name__ == "__main__":
    unittest.main()
