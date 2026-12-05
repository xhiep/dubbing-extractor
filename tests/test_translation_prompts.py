"""Every AI translation prompt must carry the shared Vietnamese pronoun/style rules."""
import tempfile
import unittest
from pathlib import Path

from src.utils import translation_io as tio
from src.utils.translation_style import VIETNAMESE_STYLE_RULES

SEGS = [
    {"start": 0.0, "end": 1.0, "text": "Xin chào.", "original": "你好"},
    {"start": 1.0, "end": 2.0, "text": "Tạm biệt.", "original": "再见"},
]


class SharedRulesTests(unittest.TestCase):
    def test_rules_cover_pronouns_and_vietnamese_style(self):
        for fragment in ("XƯNG HÔ ĐÚNG NGỮ CẢNH", "VĂN PHONG TIẾNG VIỆT", "không dịch từng chữ",
                         "Giữ nguyên cặp xưng hô", "không đoán bừa", "âm Hán Việt"):
            self.assertIn(fragment, VIETNAMESE_STYLE_RULES)


class EditingGuideTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        _json_path, guide_path = tio.export_for_translation(SEGS, Path(temp.name))
        self.guide = guide_path.read_text(encoding="utf-8")

    def test_exported_guide_contains_shared_rules_and_context_form(self):
        self.assertIn(VIETNAMESE_STYLE_RULES, self.guide)
        for fragment in ("BỐI CẢNH VIDEO", "Xưng hô muốn dùng", "KHÔNG in ra", "tiếp tục từ id N"):
            self.assertIn(fragment, self.guide)

    def test_exported_guide_is_fully_filled_in(self):
        for placeholder in ("{count}", "{file_name}", "{style_rules}"):
            self.assertNotIn(placeholder, self.guide)
        self.assertIn(tio.EXPORT_FILE_NAME, self.guide)
        self.assertIn("đúng 2 dòng, id từ 1 đến 2", self.guide)


class ManualGeminiPromptTests(unittest.TestCase):
    def test_exported_prompt_contains_shared_rules_and_context_form(self):
        source = [{"start": seg["start"], "end": seg["end"], "text": seg["original"]} for seg in SEGS]
        with tempfile.TemporaryDirectory() as temp:
            _json_path, prompt_path = tio.export_for_manual_translation(source, Path(temp))
            prompt = prompt_path.read_text(encoding="utf-8")
        self.assertIn(VIETNAMESE_STYLE_RULES, prompt)
        for fragment in ("BỐI CẢNH VIDEO", "Xưng hô muốn dùng", "KHÔNG in ra", "tiếp tục từ id N",
                         "Đúng 2 dòng, id từ 1 đến 2"):
            self.assertIn(fragment, prompt)
        for placeholder in ("{count}", "{file_name}", "{style_rules}"):
            self.assertNotIn(placeholder, prompt)


if __name__ == "__main__":
    unittest.main()
