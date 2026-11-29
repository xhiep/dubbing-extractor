"""Regression tests for the installable VieNeu v3 default."""
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.tts import vieneu_engine


INSTALLER_PATH = Path(__file__).parents[1] / "scripts" / "installer.py"
INSTALLER_SPEC = importlib.util.spec_from_file_location("installer", INSTALLER_PATH)
installer = importlib.util.module_from_spec(INSTALLER_SPEC)
INSTALLER_SPEC.loader.exec_module(installer)


class TtsInstallerTests(unittest.TestCase):
    def test_v3turbo_is_the_default_without_legacy_kwargs(self):
        self.assertEqual(vieneu_engine.DEFAULT_ENGINE_MODE, "v3turbo")
        self.assertEqual(
            vieneu_engine._build_engine_kwargs("v3turbo", "", "", ""),
            {"mode": "v3turbo"},
        )

    def test_fallback_installs_pinned_vieneu_from_pypi(self):
        commands = []

        def fake_run(command, **_kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            patch.object(installer, "run", side_effect=fake_run),
            patch.object(installer, "info"),
            patch.object(installer, "ok"),
            patch.object(installer, "warn"),
        ):
            self.assertTrue(installer._install_fallback({}))

        vieneu_command = commands[-1]
        self.assertIn(installer.VIENEU_PACKAGE, vieneu_command)
        self.assertNotIn("--extra-index-url", vieneu_command)


if __name__ == "__main__":
    unittest.main()
