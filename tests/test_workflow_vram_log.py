import unittest
from unittest.mock import patch

from src.modules import workflow


class VramLogTests(unittest.TestCase):
    def test_whisper_check_uses_model_need(self):
        with patch.object(workflow, "log_vram") as lv, patch.object(workflow, "config", {"whisper_model": "large"}):
            workflow._log_vram_before_whisper(None)
        kwargs = lv.call_args.kwargs
        self.assertEqual(kwargs["need_mb"], 7700)
        self.assertIn("CPU", kwargs["hint"])

    def test_voicestudio_check_releases_own_cache_and_warns_when_offline(self):
        with patch.object(workflow, "log_vram") as lv, patch.object(workflow, "_voicestudio_state", return_value="offline"):
            workflow._log_vram_before_voicestudio("http://127.0.0.1:3900", None)
        kwargs = lv.call_args.kwargs
        self.assertTrue(kwargs["release_own"])
        self.assertEqual(kwargs["need_mb"], workflow.VOICESTUDIO_WARN_FREE_MB)

    def test_voicestudio_online_skips_threshold(self):
        with patch.object(workflow, "log_vram") as lv, \
                patch.object(workflow, "_voicestudio_state", return_value=workflow._VOICESTUDIO_ONLINE):
            workflow._log_vram_before_voicestudio("", None)
        self.assertIsNone(lv.call_args.kwargs["need_mb"])

    def test_state_probe_failure_does_not_raise(self):
        with patch.object(workflow, "log_vram") as lv, patch.object(workflow, "_voicestudio_state", side_effect=OSError("x")):
            workflow._log_vram_before_voicestudio("http://127.0.0.1:3900", None)
        self.assertEqual(lv.call_args.kwargs["need_mb"], workflow.VOICESTUDIO_WARN_FREE_MB)


class WiringOrderTests(unittest.TestCase):
    """Kiểm VRAM phải chạy TRƯỚC bước tốn VRAM, không phải sau."""

    def test_step2_checks_vram_before_whisper(self):
        order = []
        with patch.object(workflow, "_log_vram_before_whisper", side_effect=lambda cb: order.append("vram")), \
                patch.object(workflow, "transcribe", side_effect=lambda *a, **k: order.append("whisper") or []):
            workflow.step2_transcribe("khong_ton_tai.mp3", None, isolate_vocals=False)
        self.assertEqual(order, ["vram", "whisper"])

    def test_step7_checks_vram_before_starting_voicestudio(self):
        order = []
        with patch.object(workflow, "_log_vram_before_voicestudio", side_effect=lambda b, cb: order.append("vram")), \
                patch.object(workflow, "ensure_voicestudio_ready", side_effect=lambda *a, **k: order.append("ensure")), \
                patch.object(workflow, "render_dubbed_outputs", side_effect=lambda *a, **k: order.append("render") or {}):
            try:
                workflow.step7_dub("v.mp4", [{"start": 0, "end": 1, "text": "x"}], "out")
            except Exception:
                pass  # phần sau render không phải đối tượng test
        self.assertEqual(order[:3], ["vram", "ensure", "render"])


if __name__ == "__main__":
    unittest.main()
