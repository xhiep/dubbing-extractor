"""Checkpoint phải được ghi nguyên tử: ghi hỏng giữa chừng không được làm mất checkpoint cũ.

Video 2h+ mất ~3 giờ ở bước Whisper; checkpoint là bản duy nhất của kết quả đó.
"""
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from src.modules import workflow


class CheckpointAtomicTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out_dir = Path(self._tmp.name)
        self.source = f"https://example.test/{uuid.uuid4().hex}"
        self.addCleanup(workflow._ACTIVE_CHECKPOINTS.pop, workflow._source_key(self.source), None)
        self.path = self.out_dir / workflow._CHECKPOINT_NAME

    def _state(self, step, **extra):
        return {"out_dir": str(self.out_dir), "current_step": step, **extra}

    def test_normal_save_roundtrip_and_no_leftover_temp_files(self):
        workflow._save_checkpoint(self.source, self._state(2, segs=[{"text": "你好"}]))
        workflow._save_checkpoint(self.source, self._state(3, segs_vi=[{"text": "Xin chào."}]))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["current_step"], 3)
        self.assertEqual([p.name for p in self.out_dir.iterdir()], [workflow._CHECKPOINT_NAME])

    def test_failed_replace_keeps_previous_checkpoint_readable(self):
        workflow._save_checkpoint(self.source, self._state(2, segs=[{"text": "你好"}]))
        before = self.path.read_text(encoding="utf-8")

        with mock.patch.object(workflow.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                workflow._save_checkpoint(self.source, self._state(3, segs_vi=[{"text": "x"}]))

        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.out_dir.iterdir()], [workflow._CHECKPOINT_NAME])
        found = workflow._find_checkpoint(self.source)
        self.assertIsNotNone(found)
        self.assertEqual(int(found[1]["current_step"]), 2)

    def test_temp_file_is_never_picked_up_as_a_checkpoint(self):
        workflow._save_checkpoint(self.source, self._state(2, segs=[{"text": "你好"}]))
        (self.out_dir / (workflow._CHECKPOINT_NAME + ".tmp")).write_text("{ nua chung", encoding="utf-8")
        found = workflow._find_checkpoint(self.source)
        self.assertIsNotNone(found)
        self.assertEqual(found[0], self.path)


if __name__ == "__main__":
    unittest.main()
