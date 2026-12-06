"""Tests for the manual (external AI) translation export/import in translation_io."""
import json
import tempfile
import unittest
from pathlib import Path

from src.utils import translation_io as tio


def _source():
    return [
        {"start": 0.0, "end": 1.0, "text": "你好", "words": [{"word": "你好", "start": 0.0, "end": 1.0}]},
        {"start": 1.0, "end": 2.5, "text": " 再见 "},
        {"start": 3.0, "end": 4.0, "text": "谢谢"},
    ]


class ManualTranslationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def _write(self, content, name="dich.json"):
        path = self.dir / name
        path.write_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
                        encoding="utf-8")
        return path

    def _rows(self, texts):
        return [{"id": i, "start": "00:00.000", "end": "00:01.000", "original": "x", "text": t}
                for i, t in enumerate(texts, start=1)]

    def test_export_writes_json_and_prompt(self):
        json_path, prompt_path = tio.export_for_manual_translation(_source(), self.dir / "out")
        self.assertEqual(json_path.name, tio.MANUAL_EXPORT_FILE_NAME)
        self.assertEqual(prompt_path.name, tio.MANUAL_PROMPT_FILE_NAME)
        rows = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual([r["id"] for r in rows], [1, 2, 3])
        self.assertEqual([r["original"] for r in rows], ["你好", "再见", "谢谢"])
        self.assertTrue(all(r["text"] == "" for r in rows))
        self.assertEqual(rows[1]["start"], "00:01.000")
        self.assertNotIn("words", rows[0])
        prompt = prompt_path.read_text(encoding="utf-8")
        self.assertIn(tio.MANUAL_EXPORT_FILE_NAME, prompt)
        self.assertIn("3 dòng", prompt)
        self.assertIn("Xưng hô", prompt)
        context_text = (self.dir / "out" / tio.CONTEXT_FILE_NAME).read_text(encoding="utf-8")
        self.assertIn("1: 你好", context_text)
        self.assertIn("3: 谢谢", context_text)
        self.assertNotIn("00:01.000", context_text)

    def test_export_empty_raises(self):
        with self.assertRaises(ValueError):
            tio.export_for_manual_translation([], self.dir)

    def test_prompt_text_has_no_unfilled_placeholder(self):
        prompt = tio.manual_prompt_text(7)
        self.assertNotIn("{count}", prompt)
        self.assertNotIn("{file_name}", prompt)
        self.assertIn("7 dòng", prompt)

    def test_import_roundtrip_locks_timing_and_adds_period(self):
        rows = self._rows(["Xin chào", "Tạm biệt!", "Cảm ơn bạn"])
        rows[0]["start"], rows[0]["end"] = "09:00.000", "09:01.000"  # file sửa giờ: bị bỏ qua
        result = tio.import_manual_translation(self._write(rows), _source())
        self.assertEqual(len(result), 3)
        self.assertEqual((result[0]["start"], result[0]["end"]), (0.0, 1.0))
        self.assertEqual((result[2]["start"], result[2]["end"]), (3.0, 4.0))
        self.assertEqual(result[1]["original"], "再见")
        self.assertEqual({r["timing_source"] for r in result}, {"manual"})
        for item in result:
            self.assertIn(item["text"][-1], ".!?…")
        self.assertEqual(result[1]["text"], "Tạm biệt!")

    def test_import_accepts_fenced_json_and_unordered_ids(self):
        rows = self._rows(["Một.", "Hai.", "Ba."])
        rows.reverse()
        fenced = "```json\n" + json.dumps(rows, ensure_ascii=False) + "\n```"
        result = tio.import_manual_translation(self._write(fenced), _source())
        self.assertEqual([r["text"] for r in result], ["Một.", "Hai.", "Ba."])

    def test_import_missing_id_names_the_line(self):
        rows = self._rows(["Một.", "Hai.", "Ba."])
        del rows[1]
        with self.assertRaises(ValueError) as ctx:
            tio.import_manual_translation(self._write(rows), _source())
        self.assertIn("Dòng 2", str(ctx.exception))

    def test_import_duplicate_id(self):
        rows = self._rows(["Một.", "Hai.", "Ba."])
        rows[2]["id"] = 2
        with self.assertRaises(ValueError) as ctx:
            tio.import_manual_translation(self._write(rows), _source())
        self.assertIn("trùng", str(ctx.exception))

    def test_import_empty_text_rejected(self):
        rows = self._rows(["Một.", "   ", "Ba."])
        with self.assertRaises(ValueError) as ctx:
            tio.import_manual_translation(self._write(rows), _source())
        self.assertIn("Dòng 2", str(ctx.exception))

    def test_import_leftover_chinese_rejected(self):
        rows = self._rows(["Một.", "Hai.", "Cảm ơn 谢谢."])
        with self.assertRaises(ValueError) as ctx:
            tio.import_manual_translation(self._write(rows), _source())
        self.assertIn("Dòng 3", str(ctx.exception))

    def test_import_invalid_json(self):
        with self.assertRaises(ValueError):
            tio.import_manual_translation(self._write("không phải json"), _source())

    def test_import_too_many_rows_rejected(self):
        rows = self._rows(["Một.", "Hai.", "Ba.", "Bốn."])
        with self.assertRaises(ValueError):
            tio.import_manual_translation(self._write(rows), _source())


if __name__ == "__main__":
    unittest.main()
