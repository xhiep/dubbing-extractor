"""Tests for src.modules.manual_translation (step-3 replacement via an external AI)."""
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from src.modules import manual_translation as mt
from src.modules import workflow
from src.utils.translation_io import MANUAL_EXPORT_FILE_NAME, MANUAL_PROMPT_FILE_NAME


def _segs():
    return [
        {"start": 0.0, "end": 1.0, "text": "你好"},
        {"start": 1.0, "end": 2.5, "text": "再见"},
    ]


class ManualTranslationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out_dir = self.root / "job"
        self.out_dir.mkdir()
        self.source = self._checkpoint(2, segs=_segs(), translation_progress=["Xin chào"])

    def _checkpoint(self, step, **extra):
        source = f"https://example.test/{uuid.uuid4().hex}"
        state = {"out_dir": str(self.out_dir), "current_step": step, **extra}
        workflow._save_checkpoint(source, state)
        self.addCleanup(workflow._ACTIVE_CHECKPOINTS.pop, workflow._source_key(source), None)
        return source

    def _state(self, source):
        path = workflow._ACTIVE_CHECKPOINTS[workflow._source_key(source)]
        return json.loads(path.read_text(encoding="utf-8"))

    def _file(self, texts, ids=None):
        rows = [{"id": i, "start": "00:00.000", "end": "00:01.000", "original": "x", "text": t}
                for i, t in enumerate(texts, start=1)]
        if ids is not None:
            for row, new_id in zip(rows, ids):
                row["id"] = new_id
        path = self.root / "dich.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return path

    def test_has_pending_source(self):
        self.assertTrue(mt.has_pending_source(self.source))
        self.assertFalse(mt.has_pending_source(f"https://example.test/{uuid.uuid4().hex}"))

    def test_export_writes_into_job_folder(self):
        json_path, prompt_path = mt.export_source_for_translation(self.source)
        self.assertEqual(json_path, self.out_dir / MANUAL_EXPORT_FILE_NAME)
        self.assertEqual(prompt_path, self.out_dir / MANUAL_PROMPT_FILE_NAME)
        rows = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual([r["original"] for r in rows], ["你好", "再见"])

    def test_import_moves_checkpoint_to_step_3_with_timing(self):
        result = mt.import_translation_to_checkpoint(
            self.source, self._file(["Xin chào", "Tạm biệt"]), subtitle_offset_sec=0.5
        )
        self.assertEqual((result[0]["start"], result[0]["end"]), (0.5, 1.5))
        state = self._state(self.source)
        self.assertEqual(state["current_step"], 3)
        self.assertNotIn("translation_progress", state)
        self.assertEqual([s["text"] for s in state["segs_vi"]], ["Xin chào.", "Tạm biệt."])
        pending = workflow.load_pending_segments(self.source)
        self.assertEqual(len(pending), 2)
        self.assertEqual(pending[0]["timing_source"], "manual")

    def test_import_applies_scale_and_speed_like_step_3(self):
        result = mt.import_translation_to_checkpoint(
            self.source, self._file(["Một.", "Hai."]),
            subtitle_timing_scale=2.0, video_speed=1.0,
        )
        self.assertEqual(result[1]["start"], 2.0)
        self.assertEqual(result[1]["end"], 5.0)

    def test_bad_file_keeps_checkpoint_at_step_2(self):
        with self.assertRaises(ValueError) as ctx:
            mt.import_translation_to_checkpoint(self.source, self._file(["Một.", "Hai."], ids=[1, 1]))
        self.assertIn("trùng", str(ctx.exception))
        state = self._state(self.source)
        self.assertEqual(state["current_step"], 2)
        self.assertNotIn("segs_vi", state)
        self.assertIn("translation_progress", state)

    def test_rejects_when_checkpoint_is_not_at_step_2(self):
        translated = self._checkpoint(3, segs=_segs(), segs_vi=[{"start": 0, "end": 1, "text": "a"}])
        with self.assertRaises(ValueError):
            mt.export_source_for_translation(translated)
        with self.assertRaises(ValueError):
            mt.import_translation_to_checkpoint(translated, self._file(["Một.", "Hai."]))


if __name__ == "__main__":
    unittest.main()
