import json
import tempfile
import unittest
from pathlib import Path

from src.utils.translation_io import export_for_translation, import_translation

SEGS = [
    {"start": 0.0, "end": 1.23456, "text": "Xin chào.", "original": "你好", "timing_source": "word_map"},
    {"start": 1.23456, "end": 3.0, "text": "Tạm biệt.", "original": "再见", "timing_source": "ratio_fallback"},
    {"start": 65.5, "end": 70.0004, "text": "Google dịch.", "original": "谷歌"},
]


class TranslationIOTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.json_path, self.guide_path = export_for_translation(SEGS, self.dir)

    def _rows(self):
        return json.loads(self.json_path.read_text(encoding="utf-8"))

    def _import(self, rows, originals=SEGS, logs=None):
        path = self.dir / "edited.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return import_translation(path, originals, logs.append if logs is not None else None)

    def _assert_rejected(self, rows, *fragments):
        with self.assertRaises(ValueError) as ctx:
            self._import(rows)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))

    def test_export_writes_rows_and_guide(self):
        self.assertEqual(self.json_path.name, "ban_dich_can_sua.json")
        self.assertEqual(self.guide_path.name, "huong_dan_cho_AI.txt")
        self.assertEqual(self._rows()[2], {
            "id": 3, "start": "01:05.500", "end": "01:10.000", "original": "谷歌", "text": "Google dịch.",
        })
        guide = self.guide_path.read_text(encoding="utf-8")
        for fragment in ("KHÔNG gộp câu", "KHÔNG xóa dòng", "dấu chấm", "CHỈ trả về JSON", "đúng 3 dòng", "ngu_canh_ai.txt"):
            self.assertIn(fragment, guide)
        context_text = (self.dir / "ngu_canh_ai.txt").read_text(encoding="utf-8")
        self.assertIn("1: 你好", context_text)
        self.assertIn("3: 谷歌", context_text)
        self.assertNotIn("01:05.500", context_text)

    def test_export_nothing_is_an_error(self):
        with self.assertRaises(ValueError):
            export_for_translation([], self.dir)

    def test_untouched_roundtrip_is_exact_and_logs_nothing(self):
        logs = []
        self.assertEqual(self._import(self._rows(), logs=logs), SEGS)
        self.assertEqual(logs, [])

    def test_edits_keep_original_fields_and_add_period(self):
        rows = self._rows()
        rows[1].update(text="Hẹn gặp lại", original="AI sửa bậy", timing_source="x")
        result = self._import(list(reversed(rows)))
        self.assertEqual(result[1]["text"], "Hẹn gặp lại.")
        self.assertEqual(result[1]["original"], "再见")
        self.assertEqual(result[1]["timing_source"], "ratio_fallback")
        self.assertNotIn("id", result[1])
        self.assertEqual([seg["start"] for seg in result], [seg["start"] for seg in SEGS])

    def test_changed_time_is_accepted_and_logged(self):
        rows = self._rows()
        rows[2]["start"] = "01:06.000"
        logs = []
        self.assertEqual(self._import(rows, logs=logs)[2]["start"], 66.0)
        self.assertEqual(len(logs), 1)
        self.assertIn("Dòng 3", logs[0])

    def test_missing_line(self):
        rows = self._rows()
        del rows[1]
        self._assert_rejected(rows, "Dòng 2", "thiếu")

    def test_duplicate_and_unknown_id(self):
        rows = self._rows()
        self._assert_rejected(rows + [rows[0]], "Dòng 1", "trùng")
        self._assert_rejected(rows + [{**rows[0], "id": 4}], "Dòng 4")
        self._assert_rejected([{**rows[0], "id": "1"}] + rows[1:], "id")

    def test_bad_time_overlap_and_empty_text(self):
        for change, fragments in (
            ({"end": "00:01.000"}, ("Dòng 2", "kết thúc")),
            ({"start": "00:00.500"}, ("Dòng 2", "chồng")),
            ({"end": "01:06.000"}, ("Dòng 3", "chồng")),
            ({"text": "  "}, ("Dòng 2", "trống")),
            ({"text": None}, ("Dòng 2",)),
            ({"start": "abc"}, ("Dòng 2",)),
        ):
            rows = self._rows()
            rows[1].update(change)
            with self.subTest(change=change):
                self._assert_rejected(rows, *fragments)

    def test_missing_key(self):
        rows = self._rows()
        del rows[0]["end"]
        self._assert_rejected(rows, "Dòng 1", "end")

    def test_overlap_already_in_original_is_allowed(self):
        originals = [
            {"start": 0.0, "end": 2.0, "text": "a."},
            {"start": 1.5, "end": 3.0, "text": "b."},
        ]
        export_for_translation(originals, self.dir)
        self.assertEqual(self._import(self._rows(), originals), originals)

    def test_accepts_bom_and_code_fence(self):
        path = self.dir / "fenced.json"
        path.write_text("```json\n" + self.json_path.read_text(encoding="utf-8") + "\n```\n", encoding="utf-8-sig")
        self.assertEqual(import_translation(path, SEGS), SEGS)

    def test_unreadable_files(self):
        path = self.dir / "bad.json"
        for content in (b"not json", b'{"id": 1}', "Xin chào".encode("utf-16")):
            path.write_bytes(content)
            with self.subTest(content=content), self.assertRaises(ValueError):
                import_translation(path, SEGS)
        with self.assertRaises(ValueError):
            import_translation(self.dir / "none.json", SEGS)


if __name__ == "__main__":
    unittest.main()
