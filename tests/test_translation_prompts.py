"""Every AI translation prompt must carry the shared Vietnamese pronoun/style rules."""
import tempfile
import unittest
from pathlib import Path

from src.modules.transcription import translator
from src.utils import translation_io as tio
from src.utils.translation_style import DUBBING_FIT_RULES, VIETNAMESE_STYLE_RULES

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
        self.assertIn(DUBBING_FIT_RULES, self.guide)
        for fragment in ("BỐI CẢNH VIDEO", "Xưng hô muốn dùng", "KHÔNG in ra", "tiếp tục từ id N"):
            self.assertIn(fragment, self.guide)

    def test_exported_guide_is_fully_filled_in(self):
        for placeholder in ("{count}", "{file_name}", "{style_rules}", "{fit_rules}"):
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
        self.assertIn(DUBBING_FIT_RULES, prompt)
        for fragment in ("BỐI CẢNH VIDEO", "Xưng hô muốn dùng", "KHÔNG in ra", "tiếp tục từ id N",
                         "Đúng 2 dòng, id từ 1 đến 2"):
            self.assertIn(fragment, prompt)
        for placeholder in ("{count}", "{file_name}", "{style_rules}", "{fit_rules}"):
            self.assertNotIn(placeholder, prompt)


class ApiSystemPromptTests(unittest.TestCase):
    def test_vietnamese_target_gets_shared_rules_before_output_format(self):
        for lang in ("vi", "VI", "vi-VN"):
            prompt = translator._build_ai_system_prompt(lang)
            self.assertIn(VIETNAMESE_STYLE_RULES, prompt, lang)
        self.assertIn("tiếp tục đúng cặp xưng hô", prompt)
        # Định dạng JSON phải vẫn là chỉ dẫn cuối cùng để app đọc được câu trả lời.
        self.assertLess(prompt.index(VIETNAMESE_STYLE_RULES), prompt.index("ĐỊNH DẠNG ĐẦU RA"))
        self.assertTrue(prompt.endswith('{"segments":[{"id":0,"sentences":[{"text":"...",'
                                        '"src_word_start":0,"src_word_end":3}]}]}'))

    def test_other_target_language_has_no_vietnamese_style_block(self):
        self.assertNotIn(VIETNAMESE_STYLE_RULES, translator._build_ai_system_prompt("en"))


class ShortNoEllipsisTests(unittest.TestCase):
    """Yêu cầu 2026-12-06: dịch ngắn gọn và tuyệt đối không dùng dấu ba chấm, ở mọi prompt."""

    def _prompts(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        _j, guide = tio.export_for_translation(SEGS, Path(temp.name))
        return {
            "guide": guide.read_text(encoding="utf-8"),
            "gemini": tio.manual_prompt_text(2),
            "api": translator._build_ai_system_prompt("vi"),
        }

    def test_shared_rules_forbid_ellipsis_and_ask_for_short_wording(self):
        self.assertIn("NGẮN GỌN, KHÔNG DẤU BA CHẤM", VIETNAMESE_STYLE_RULES)
        self.assertIn("KHÔNG dùng dấu ba chấm", VIETNAMESE_STYLE_RULES)
        self.assertIn("ngắn gọn", VIETNAMESE_STYLE_RULES)

    def test_every_prompt_carries_the_rule(self):
        prompts = self._prompts()
        self.assertEqual(set(prompts), {"guide", "gemini", "api"})
        for name, text in prompts.items():
            self.assertIn("KHÔNG DẤU BA CHẤM", text, name)

    def test_no_prompt_tells_the_model_to_end_a_sentence_with_ellipsis(self):
        for name, text in self._prompts().items():
            self.assertNotIn("! ? …", text, name)
            self.assertNotIn("! ? hoặc …", text, name)

    def test_style_rules_do_not_model_ellipsis_in_their_own_examples(self):
        # Mọi lần xuất hiện của '...' hoặc '…' trong luật chỉ được nằm ở dòng cấm.
        lines = [ln for ln in VIETNAMESE_STYLE_RULES.splitlines() if "..." in ln or "…" in ln]
        self.assertEqual(len(lines), 1)
        self.assertIn("Tuyệt đối KHÔNG dùng dấu ba chấm", lines[0])


if __name__ == "__main__":
    unittest.main()
