"""Regression tests for VoiceStudio-only TTS and installer fallback."""
import unittest
from unittest.mock import MagicMock, patch

from scripts import installer
from src.config import DEFAULTS
from src.modules import tts


class TtsInstallerTests(unittest.TestCase):
    def test_voicestudio_is_only_tts_backend(self):
        self.assertEqual(DEFAULTS["dub_backend_mode"], "voicestudio")
        self.assertEqual(DEFAULTS["dub_remote_api_base"], "http://127.0.0.1:3900")
        self.assertFalse(hasattr(tts, "is_vieneu_available"))

    def test_fallback_installs_core_packages_without_vieneu(self):
        commands = []

        def fake_run(cmd, **_kwargs):
            commands.append(cmd)
            return MagicMock(returncode=0, stderr="")

        with (
            patch.object(installer, "run", side_effect=fake_run),
            patch.object(installer, "info"),
            patch.object(installer, "ok"),
            patch.object(installer, "warn"),
        ):
            self.assertTrue(installer._install_fallback({}))

        joined = " ".join(" ".join(cmd) for cmd in commands)
        self.assertIn("openai-whisper", joined)
        self.assertNotIn("vieneu", joined)


if __name__ == "__main__":
    unittest.main()
