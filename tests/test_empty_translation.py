"""U3: video không có lời -> báo rõ và dừng, không đi tiếp tới 'HOÀN TẤT'."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow


class EmptyTranslationTests(unittest.TestCase):
    SOURCE = "https://example.test/video"

    def _run(self, temporary, segs_vi, segs=None):
        output = Path(temporary) / "output"
        render = output / "video"
        render.mkdir(parents=True)
        temp = Path(temporary) / "tmp"
        temp.mkdir()
        prepared = {"raw_video": "v.mp4", "raw_audio": "a.wav", "title": "t",
                    "out_dir": str(render), "temp_dir": str(temp)}
        cover = {"final_video": str(render / "v.mp4"), "cover_meta": {}}
        logs = []
        workflow._ACTIVE_CHECKPOINTS.clear()
        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(output) if k == "output_base_dir" else d), \
             patch.object(workflow, "_log_runtime_memory"), \
             patch.object(workflow, "release_tts_resources"), \
             patch.object(workflow, "step1_prepare", return_value=prepared), \
             patch.object(workflow, "step2_transcribe", return_value=segs if segs is not None else []) as s2, \
             patch.object(workflow, "step3_translate", return_value=segs_vi), \
             patch.object(workflow, "step4_cover", return_value=cover) as s4, \
             patch.object(workflow, "step5_export", return_value=str(render / "x.srt")) as s5:
            result = workflow.process_video(self.SOURCE, log_cb=logs.append)
        return result, logs, render, temp, s2, s4, s5

    def test_no_speech_stops_with_clear_message_and_does_not_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, logs, render, temp, s2, s4, s5 = self._run(tmp, [])
            self.assertIsNone(result)
            s4.assert_not_called()
            s5.assert_not_called()
            self.assertTrue(any("Không có lời" in line for line in logs), logs)
            self.assertFalse(any("HOÀN TẤT" in line for line in logs), logs)
            self.assertTrue(temp.exists(), "phải giữ thư mục tạm để chạy lại")

    def test_checkpoint_goes_back_so_next_run_recognises_speech_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            _r, _l, render, *_ = self._run(tmp, [])
            state = json.loads((render / "pipeline_checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(state["current_step"], 1)
            self.assertNotIn("segs", state)
            self.assertNotIn("segs_vi", state)

    def test_speech_present_still_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, logs, _render, _t, _s2, s4, s5 = self._run(
                tmp, [{"start": 0.0, "end": 1.0, "text": "Xin chào."}], segs=[{"start": 0, "end": 1, "text": "你好"}])
            self.assertIsNotNone(result)
            s4.assert_called_once()
            s5.assert_called_once()


if __name__ == "__main__":
    unittest.main()
