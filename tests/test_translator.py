"""Rate-limit regression tests for Google translation."""
import unittest
from unittest.mock import patch

from deep_translator.exceptions import TooManyRequests

from src.modules.transcription import translator


class _Translator:
    def __init__(self, *_args, **_kwargs):
        self.calls = 0

    def translate(self, text):
        self.calls += 1
        if self.calls == 1:
            raise TooManyRequests()
        return f"vi:{text}"


class TranslatorTests(unittest.TestCase):
    def test_retries_rate_limit_and_preserves_segment_fields(self):
        segments = [{"start": 0.0, "end": 1.0, "text": "hello"}]
        with patch.object(translator, "GoogleTranslator", _Translator), patch.object(translator.time, "sleep") as sleep:
            result = translator.translate(segments)

        self.assertEqual(result, [{"start": 0.0, "end": 1.0, "original": "hello", "text": "vi:hello"}])
        self.assertIn(unittest.mock.call(1), sleep.call_args_list)
        self.assertIn(unittest.mock.call(translator._REQUEST_INTERVAL_SECONDS), sleep.call_args_list)


if __name__ == "__main__":
    unittest.main()
