import unittest

from src.utils.text_utils import ensure_sentence_end


class EnsureSentenceEndTests(unittest.TestCase):
    def test_cases(self):
        cases = {
            "Xin chào": "Xin chào.",
            "  Xin   chào  ": "Xin chào.",
            "Dòng một\ndòng hai": "Dòng một dòng hai.",
            "Xin chào.": "Xin chào.",
            "Đi đâu ?": "Đi đâu?",
            "Tuyệt!": "Tuyệt!",
            "Thế thì…": "Thế thì…",
            "Thế thì...": "Thế thì...",
            "你好。": "你好。",
            "真的？": "真的？",
            "Rồi,": "Rồi.",
            "Gồm:": "Gồm.",
            "Anh ấy nói \"đi.\"": "Anh ấy nói \"đi.\"",
            "Anh ấy nói \"đi\"": "Anh ấy nói \"đi\".",
            "(xem thêm!)": "(xem thêm!)",
            "(xem thêm)": "(xem thêm).",
            "“Đi nhé?”": "“Đi nhé?”",
            "Anh ấy nói \"đi.\",": "Anh ấy nói \"đi.\"",
            "": "",
            "   ": "",
            ",": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(ensure_sentence_end(raw), expected)

    def test_is_idempotent(self):
        once = ensure_sentence_end("Một câu,")
        self.assertEqual(ensure_sentence_end(once), once)


if __name__ == "__main__":
    unittest.main()
