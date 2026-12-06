"""Manual (Gemini) translation must skip junk Whisper segments exactly like step 3 does.

Video dài (2h+) gần như chắc chắn có đoạn Whisper trống / chỉ có ký hiệu. Bước 3 đã lọc
chúng (``workflow.step3_translate``), nhưng đường dịch thủ công trước đây xuất và nhập thẳng
``segs`` chưa lọc: AI ngoài trả về dòng trống nên nhập bị chặn bằng 'Dòng N: ... để trống'.
"""
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from src.modules import manual_translation as mt
from src.modules import workflow
from src.utils.translation_io import MANUAL_EXPORT_FILE_NAME


def _segs_with_junk():
    return [
        {"start": 0.0, "end": 1.0, "text": "你好"},
        {"start": 1.0, "end": 1.0, "text": ""},        # đoạn tức thời bị Whisper xoá chữ
        {"start": 1.0, "end": 2.5, "text": "再见"},
        {"start": 2.5, "end": 2.55, "text": "  "},     # khoảng trắng
        {"start": 2.55, "end": 2.6, "text": "♪"},      # chỉ ký hiệu
        {"start": 3.0, "end": 4.0, "text": "谢谢"},
    ]


class ManualTranslationJunkTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out_dir = self.root / "job"
        self.out_dir.mkdir()
        self.source = f"https://example.test/{uuid.uuid4().hex}"
        workflow._save_checkpoint(
            self.source, {"out_dir": str(self.out_dir), "current_step": 2, "segs": _segs_with_junk()}
        )
        self.addCleanup(workflow._ACTIVE_CHECKPOINTS.pop, workflow._source_key(self.source), None)

    def _answer_file(self, texts):
        rows = [{"id": i, "start": "00:00.000", "end": "00:01.000", "original": "x", "text": t}
                for i, t in enumerate(texts, start=1)]
        path = self.root / "dich.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return path

    def test_export_has_no_junk_rows_and_ids_are_continuous(self):
        json_path, _ = mt.export_source_for_translation(self.source)
        self.assertEqual(json_path, self.out_dir / MANUAL_EXPORT_FILE_NAME)
        rows = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual([r["original"] for r in rows], ["你好", "再见", "谢谢"])
        self.assertEqual([r["id"] for r in rows], [1, 2, 3])

    def test_import_accepts_one_translation_per_real_line(self):
        result = mt.import_translation_to_checkpoint(
            self.source, self._answer_file(["Xin chào", "Tạm biệt", "Cảm ơn"])
        )
        self.assertEqual([s["text"] for s in result], ["Xin chào.", "Tạm biệt.", "Cảm ơn."])
        self.assertEqual([(s["start"], s["end"]) for s in result], [(0.0, 1.0), (1.0, 2.5), (3.0, 4.0)])
        found = workflow._find_checkpoint(self.source)
        self.assertEqual(int(found[1]["current_step"]), 3)
        self.assertEqual(len(found[1]["segs_vi"]), 3)

    def test_all_junk_is_reported_as_nothing_to_translate(self):
        other = f"https://example.test/{uuid.uuid4().hex}"
        workflow._save_checkpoint(
            other, {"out_dir": str(self.out_dir), "current_step": 2,
                    "segs": [{"start": 0.0, "end": 0.0, "text": ""}]}
        )
        self.addCleanup(workflow._ACTIVE_CHECKPOINTS.pop, workflow._source_key(other), None)
        self.assertFalse(mt.has_pending_source(other))
        with self.assertRaises(ValueError):
            mt.export_source_for_translation(other)


if __name__ == "__main__":
    unittest.main()
