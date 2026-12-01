"""Regression tests for VoiceStudio-only lean installer & required packages."""
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch


INSTALLER_PATH = Path(__file__).parents[1] / "scripts" / "installer.py"
INSTALLER_SPEC = importlib.util.spec_from_file_location("installer", INSTALLER_PATH)
installer = importlib.util.module_from_spec(INSTALLER_SPEC)
INSTALLER_SPEC.loader.exec_module(installer)


class TtsInstallerTests(unittest.TestCase):
    def test_requirements_exclude_legacy_vieneu_and_web_bloat(self):
        req_text = Path("requirements.txt").read_text(encoding="utf-8")
        for banned in ("vieneu", "lmdeploy", "gradio", "fastapi", "ray", "librosa"):
            self.assertNotIn(banned, req_text)
        for required in ("openai-whisper", "yt-dlp", "opencv-python-headless", "numpy", "requests", "psutil", "PySide6"):
            self.assertIn(required, req_text)

    def test_installer_enforces_required_packages_and_imports(self):
        commands = []

        def fake_run(command, **_kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            patch.object(installer, "run", side_effect=fake_run),
            patch.object(installer, "info"),
            patch.object(installer, "ok"),
            patch.object(installer, "warn"),
            patch.object(installer, "err"),
        ):
            self.assertTrue(installer._install_required_packages({}))
            self.assertTrue(installer.verify_required_imports({}))

        installed = " ".join(" ".join(c) for c in commands)
        for pkg in ("openai-whisper", "yt-dlp", "opencv-python-headless", "numpy", "requests", "psutil", "PySide6"):
            self.assertIn(pkg, installed)
        self.assertNotIn("vieneu", installed)


if __name__ == "__main__":
    unittest.main()
