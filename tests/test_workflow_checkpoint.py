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


if __name__ == "__main__":
    unittest.main()
