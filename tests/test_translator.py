"""Rate-limit regression tests for Google translation."""
import unittest
from unittest.mock import patch

import requests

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

    def test_packs_fifty_short_subtitles_per_ai_request(self):
        batches = translator._packed_batches(["line"] * 51)

        self.assertEqual([len(batch) for batch in batches], [50, 1])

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

    def test_google_outage_fails_without_per_segment_retries(self):
        segments = [
            {"start": float(index), "end": float(index + 1), "text": f"line {index}"}
            for index in range(60)
        ]
        with patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "get", side_effect=requests.ConnectionError) as get:
            with self.assertRaisesRegex(RuntimeError, "Dich khong ket noi"):
                translator.translate(segments)

        self.assertLessEqual(get.call_count, 2)

    def test_resumes_from_saved_translations_and_reports_progress(self):
        progress = []
        with patch.object(translator.requests, "get", return_value=_Response(payload=[[["hai"]]])) as get, \
                patch.object(translator.time, "sleep"):
            result = translator.translate(
                [{"start": 0, "end": 1, "text": "one"}, {"start": 1, "end": 2, "text": "two"}],
                initial_translations=["mot"], progress_cb=lambda items: progress.append(list(items)),
            )

        self.assertEqual(get.call_count, 1)
        self.assertEqual([item["text"] for item in result], ["mot", "hai"])
        self.assertEqual(progress, [["mot", "hai"]])

    def test_drops_saved_chinese_text_and_retries_from_that_cue(self):
        with patch.object(translator.requests, "get", return_value=_Response(payload=[[["mot"]]])), \
                patch.object(translator.time, "sleep"):
            result = translator.translate(
                [{"start": 0, "end": 1, "text": "你好"}], initial_translations=["你好"],
            )

        self.assertEqual(result[0]["text"], "mot")

    def test_ai_uses_openai_compatible_endpoint_and_preserves_segments(self):
        response = unittest.mock.Mock()
        response.json.return_value = {
            "choices": [{"message": {"content": f"mot{translator._SEGMENT_SEPARATOR}hai"}}]
        }
        with patch.dict("os.environ", {
            "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1/",
            "AI_TRANSLATION_API_KEY": "test-key",
            "AI_TRANSLATION_MODEL": "test-model",
        }, clear=False), patch.object(translator.requests, "post", return_value=response) as post, \
                patch.object(translator.time, "sleep"):
            result = translator.translate([
                {"start": 0.0, "end": 1.0, "text": "one"},
                {"start": 1.0, "end": 2.0, "text": "two"},
            ])

        self.assertEqual(post.call_args.args[0], "http://localhost:20128/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual([segment["text"] for segment in result], ["mot", "hai"])

    def test_ai_retries_transient_completion_failure(self):
        response = unittest.mock.Mock()
        response.json.return_value = {"choices": [{"message": {"content": "mot"}}]}
        with patch.object(translator.requests, "post", side_effect=[requests.ConnectionError, response]) as post, \
                patch.object(translator.time, "sleep") as sleep:
            self.assertEqual(translator._translate_with_ai("one", "vi", ("http://api", "key", "model")), "mot")

        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_ai_failure_falls_back_to_google(self):
        google = _Response(payload=[[[f"mot{translator._SEGMENT_SEPARATOR}hai"]]])
        with patch.dict("os.environ", {
            "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
            "AI_TRANSLATION_API_KEY": "test-key",
            "AI_TRANSLATION_MODEL": "test-model",
        }, clear=False), patch.object(translator.requests, "post", side_effect=requests.ConnectionError), \
                patch.object(translator.requests, "get", return_value=google), patch.object(translator.time, "sleep"):
            result = translator.translate([
                {"start": 0.0, "end": 1.0, "text": "one"},
                {"start": 1.0, "end": 2.0, "text": "two"},
            ])

        self.assertEqual([segment["text"] for segment in result], ["mot", "hai"])

    def test_ai_prompt_covers_pronouns_punctuation_and_batch_context(self):
        prompt = translator._build_ai_system_prompt("vi", "[[[DUBBING_SEGMENT_SPLIT]]]")
        self.assertIn("XƯNG HÔ", prompt)
        self.assertIn("NGẮT NGHỈ", prompt)
        self.assertIn("dấu phẩy", prompt)
        self.assertEqual(translator._clean_translated_line("Xin chào ,   anh ơi !"), "Xin chào, anh ơi!")

        seen_users = []

        def fake_post(_url, headers=None, json=None, timeout=None):
            user_msg = json["messages"][1]["content"]
            seen_users.append(user_msg)
            body = user_msg.split("[NỘI DUNG CẦN DỊCH — TRẢ VỀ ĐÚNG CÁC ĐOẠN NÀY]\n")[-1]
            count = len(body.split(translator._SEGMENT_SEPARATOR))
            resp = unittest.mock.Mock()
            resp.json.return_value = {
                "choices": [{"message": {"content": translator._SEGMENT_SEPARATOR.join(f"vi_{i}" for i in range(count))}}]
            }
            return resp

        segs = [{"start": float(i), "end": float(i + 0.8), "text": f"line_{i}"} for i in range(52)]
        with patch.dict("os.environ", {
            "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
            "AI_TRANSLATION_API_KEY": "test-key",
            "AI_TRANSLATION_MODEL": "test-model",
        }, clear=False), patch.object(translator.requests, "post", side_effect=fake_post), \
                patch.object(translator.time, "sleep"):
            result = translator.translate(segs)

        self.assertEqual(len(result), 52)
        self.assertEqual(len(seen_users), 2)
        self.assertIn("[NGỮ CẢNH CÁC CÂU TRƯỚC", seen_users[1])
        self.assertIn("vi_49", seen_users[1])

    def test_end_punctuation_is_added_only_when_requested(self):
        clean = translator._clean_translated_line
        self.assertEqual(clean("Xin chào"), "Xin chào")
        self.assertEqual(clean("Xin chào", ensure_end_punct=True), "Xin chào.")
        self.assertEqual(clean("Xin chào ,", ensure_end_punct=True), "Xin chào.")
        for done in ("Đi đi!", "Ai đó?", "Thôi…", "Rồi.", 'Anh bảo "đi."'):
            self.assertEqual(clean(done, ensure_end_punct=True), done)
        self.assertEqual(clean("  ", ensure_end_punct=True), "")
        self.assertEqual(clean(" , ", ensure_end_punct=True), "")


if __name__ == "__main__":
    unittest.main()
