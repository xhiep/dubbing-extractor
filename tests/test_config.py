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


if __name__ == "__main__":
    unittest.main()
