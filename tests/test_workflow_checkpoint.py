import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow


class WorkflowCheckpointTests(unittest.TestCase):
    def test_loads_matching_checkpoint_without_falling_back_to_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            render = output / "video"
            render.mkdir(parents=True)
            checkpoint = render / "pipeline_checkpoint.json"
            checkpoint.write_text(json.dumps({
                "source_input": "https://example.test/video", "out_dir": str(render),
                "final_video": str(render / "video_ready.mp4"), "current_step": 4,
            }), encoding="utf-8")
            with patch.object(workflow.config, "get", return_value=str(output)):
                state = workflow._load_checkpoint("https://example.test/video", enable_dub=True)

            self.assertEqual(state["current_step"], 4)
            self.assertEqual(state["out_dir"], str(render))

    def test_ignores_checkpoint_for_another_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            render = output / "other"
            render.mkdir(parents=True)
            (render / "pipeline_checkpoint.json").write_text(json.dumps({
                "source_input": "https://example.test/other", "current_step": 4,
            }), encoding="utf-8")
            with patch.object(workflow.config, "get", return_value=str(output)):
                self.assertIsNone(workflow._load_checkpoint("https://example.test/video", enable_dub=False))

    def test_does_not_resume_a_completed_matching_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            render = output / "complete"
            render.mkdir(parents=True)
            (render / "pipeline_checkpoint.json").write_text(json.dumps({
                "source_input": "https://example.test/video", "current_step": 5,
            }), encoding="utf-8")
            with patch.object(workflow.config, "get", return_value=str(output)):
                self.assertIsNone(workflow._load_checkpoint("https://example.test/video", enable_dub=True))


class ReviewCheckpointTests(unittest.TestCase):
    SOURCE = "https://example.test/video"

    def _render_with_step3(self, root, segs_vi, current_step=3):
        output = Path(root) / "output"
        render = output / "video"
        render.mkdir(parents=True)
        (render / "pipeline_checkpoint.json").write_text(json.dumps({
            "source_input": self.SOURCE, "out_dir": str(render),
            "segs_vi": segs_vi, "current_step": current_step,
        }), encoding="utf-8")
        return output, render

    def test_load_pending_segments_returns_translated_segments_at_step_3(self):
        segs = [{"start": 0.0, "end": 1.0, "text": "Xin chào.", "timing_source": "ratio_fallback"}]
        with tempfile.TemporaryDirectory() as temporary:
            output, _ = self._render_with_step3(temporary, segs)
            with patch.object(workflow.config, "get", return_value=str(output)):
                self.assertEqual(workflow.load_pending_segments(self.SOURCE), segs)

    def test_load_pending_segments_is_none_after_step_3(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, _ = self._render_with_step3(temporary, [{"start": 0, "end": 1, "text": "a"}], current_step=4)
            with patch.object(workflow.config, "get", return_value=str(output)):
                self.assertIsNone(workflow.load_pending_segments(self.SOURCE))

    def test_save_reviewed_segments_overwrites_segs_and_keeps_other_state(self):
        old = [{"start": 0.0, "end": 1.0, "text": "cũ"}]
        new = [{"start": 0.2, "end": 1.5, "text": "mới", "timing_source": "word_map"}]
        with tempfile.TemporaryDirectory() as temporary:
            output, render = self._render_with_step3(temporary, old)
            with patch.object(workflow.config, "get", return_value=str(output)):
                workflow.save_reviewed_segments(self.SOURCE, new)
                self.assertEqual(workflow.load_pending_segments(self.SOURCE), new)
            state = json.loads((render / "pipeline_checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(state["current_step"], 3)
            self.assertEqual(state["out_dir"], str(render))

    def test_save_reviewed_segments_rejects_bad_input_without_touching_file(self):
        old = [{"start": 0.0, "end": 1.0, "text": "cũ"}]
        with tempfile.TemporaryDirectory() as temporary:
            output, render = self._render_with_step3(temporary, old)
            before = (render / "pipeline_checkpoint.json").read_text(encoding="utf-8")
            with patch.object(workflow.config, "get", return_value=str(output)):
                for bad in ([], [{"start": 0, "end": 1}], [{"start": 2, "end": 1, "text": "x"}]):
                    with self.assertRaises(ValueError):
                        workflow.save_reviewed_segments(self.SOURCE, bad)
            self.assertEqual((render / "pipeline_checkpoint.json").read_text(encoding="utf-8"), before)

    def test_save_reviewed_segments_requires_pending_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            output.mkdir()
            with patch.object(workflow.config, "get", return_value=str(output)):
                with self.assertRaises(ValueError):
                    workflow.save_reviewed_segments(self.SOURCE, [{"start": 0, "end": 1, "text": "a"}])


class StopAfterTranslateTests(unittest.TestCase):
    SOURCE = "https://example.test/video"

    def _run(self, temporary, **kwargs):
        output = Path(temporary) / "output"
        render = output / "video"
        render.mkdir(parents=True)
        temp = Path(temporary) / "tmp"
        temp.mkdir()
        segs_vi = [{"start": 0.0, "end": 1.0, "text": "Xin chào."}]
        prepared = {"raw_video": "v.mp4", "raw_audio": "a.wav", "title": "t",
                    "out_dir": str(render), "temp_dir": str(temp)}
        cover = {"final_video": str(render / "v.mp4"), "cover_meta": {}}
        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(output) if k == "output_base_dir" else d), \
             patch.object(workflow, "_log_runtime_memory"), \
             patch.object(workflow, "release_tts_resources"), \
             patch.object(workflow, "step1_prepare", return_value=prepared), \
             patch.object(workflow, "step2_transcribe", return_value=[{"start": 0, "end": 1, "text": "你好"}]), \
             patch.object(workflow, "step3_translate", return_value=segs_vi), \
             patch.object(workflow, "step4_cover", return_value=cover) as step4, \
             patch.object(workflow, "step5_export", return_value=str(render / "file_sub_viet.srt")) as step5:
            result = workflow.process_video(self.SOURCE, **kwargs)
            return result, render, temp, step4, step5

    def test_stops_after_step_3_and_keeps_checkpoint_and_temp_dir(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, render, temp, step4, step5 = self._run(temporary, stop_after_translate=True)
            self.assertEqual(Path(result), render.resolve())
            step4.assert_not_called()
            step5.assert_not_called()
            self.assertTrue(temp.exists())
            state = json.loads((render / "pipeline_checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(state["current_step"], 3)
            self.assertEqual(state["segs_vi"][0]["text"], "Xin chào.")

    def test_default_runs_past_step_3(self):
        with tempfile.TemporaryDirectory() as temporary:
            _, _, _, step4, step5 = self._run(temporary)
            step4.assert_called_once()
            step5.assert_called_once()


if __name__ == "__main__":
    unittest.main()
