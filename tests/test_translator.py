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

    def test_packs_subtitles_into_one_request_and_preserves_timing(self):
        segments = [
            {"start": 0.0, "end": 1.0, "text": "one"},
            {"start": 1.0, "end": 2.0, "text": "two"},
        ]
        payload = [[[f"mot{translator._SEGMENT_SEPARATOR}hai"]]]
        with patch.object(translator.requests, "get", return_value=_Response(payload=payload)) as get, \
                patch.object(translator.time, "sleep"):
            result = translator.translate(segments)

        self.assertEqual(get.call_count, 1)
        self.assertEqual([segment["text"] for segment in result], ["mot", "hai"])
        self.assertEqual([segment["start"] for segment in result], [0.0, 1.0])

    def test_falls_back_to_individual_requests_when_marker_is_missing(self):
        responses = [
            _Response(payload=[[["marker lost"]]]),
            _Response(payload=[[["mot"]]]),
            _Response(payload=[[["hai"]]]),
        ]
        with patch.object(translator.requests, "get", side_effect=responses) as get, \
                patch.object(translator.time, "sleep"):
            result = translator.translate([
                {"start": 0.0, "end": 1.0, "text": "one"},
                {"start": 1.0, "end": 2.0, "text": "two"},
            ])

        self.assertEqual(get.call_count, 3)
        self.assertEqual([segment["text"] for segment in result], ["mot", "hai"])


if __name__ == "__main__":
    unittest.main()
