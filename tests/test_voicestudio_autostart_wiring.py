"""Các chỗ cần VoiceStudio phải đảm bảo nó đang chạy TRƯỚC khi tạo giọng."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.config import save_app_config
from src.modules import workflow
from src.modules.tts import voicestudio_launcher


class WiringTests(unittest.TestCase):
    def test_step7_ensures_before_rendering(self):
        order = []
        result = {"dub_track": Path("a.wav"), "dub_video": Path("a.mp4")}
        with patch.object(workflow, "ensure_voicestudio_ready", side_effect=lambda *a: order.append("ensure")), \
                patch.object(workflow, "render_dubbed_outputs", side_effect=lambda *a, **k: order.append("render") or result):
            workflow.step7_dub("v.mp4", [{"text": "a"}], tempfile.gettempdir(), dub_preset_voice="x")
        self.assertEqual(order, ["ensure", "render"])

    def test_step7_does_not_render_when_voicestudio_cannot_start(self):
        with patch.object(workflow, "ensure_voicestudio_ready", side_effect=RuntimeError("khong mo duoc")), \
                patch.object(workflow, "render_dubbed_outputs") as render:
            with self.assertRaises(RuntimeError):
                workflow.step7_dub("v.mp4", [{"text": "a"}], tempfile.gettempdir())
        render.assert_not_called()

    def test_saved_settings_reach_the_launcher(self):
        save_app_config({"voicestudio_path": "D:/vs/VoiceStudio.exe", "voicestudio_autostart": False})
        self.addCleanup(save_app_config, {"voicestudio_path": "", "voicestudio_autostart": True})
        with patch.object(voicestudio_launcher, "ensure_voicestudio") as ensure:
            voicestudio_launcher.ensure_from_settings("")
        self.assertEqual(ensure.call_args.args[0], "http://127.0.0.1:3900")
        self.assertEqual(ensure.call_args.kwargs["executable"], "D:/vs/VoiceStudio.exe")
        self.assertFalse(ensure.call_args.kwargs["autostart"])


if __name__ == "__main__":
    unittest.main()
