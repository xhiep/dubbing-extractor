"""Rate-limit regression tests for Google translation."""
import unittest
from unittest.mock import patch

from src.modules.transcription import translator


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload or [[["vi:hello"]]]

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class TranslatorTests(unittest.TestCase):
    def test_retries_rate_limit_and_preserves_segment_fields(self):
        self.calls = 0

        segments = [{"start": 0.0, "end": 1.0, "text": "hello"}]
        def get(*_args, **_kwargs):
            self.calls += 1
            return _Response(status_code=429 if self.calls == 1 else 200)

        with patch.object(translator.requests, "get", side_effect=get), patch.object(translator.time, "sleep") as sleep:
            result = translator.translate(segments)

        self.assertEqual(result, [{"start": 0.0, "end": 1.0, "original": "hello", "text": "vi:hello"}])
        self.assertIn(unittest.mock.call(1), sleep.call_args_list)
        self.assertIn(unittest.mock.call(translator._REQUEST_INTERVAL_SECONDS), sleep.call_args_list)

    def test_request_uses_finite_timeout(self):
        with patch.object(translator.requests, "get", return_value=_Response()) as get:
            self.assertEqual(translator._translate_text("hello", "vi"), "vi:hello")

        self.assertEqual(get.call_args.kwargs["timeout"], translator._REQUEST_TIMEOUT_SECONDS)


if __name__ == "__main__":
    unittest.main()
