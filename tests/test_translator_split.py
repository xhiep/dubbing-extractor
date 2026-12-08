"""V8: split an AI group when its JSON reply is unusable, and honour Retry-After."""
import json as jsonlib
import re
import unittest
from unittest.mock import Mock, patch

import requests

from src.modules.transcription import translator


# Các test ở đây kiểm tra đường Google Dịch cũ (chỉ chạy khi người dùng bật "đường cùng").
_google_switch = patch.dict("os.environ", {"TRANSLATION_ALLOW_GOOGLE": "true"})


def setUpModule():
    _google_switch.start()


def tearDownModule():
    _google_switch.stop()

_AI_ENV = {
    "AI_TRANSLATION_ENABLED": "true",
    "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
    "AI_TRANSLATION_API_KEY": "test-key",
    "AI_TRANSLATION_MODEL": "test-model",
}
_SEP = translator._SEGMENT_SEPARATOR


def _chat_response(content, finish_reason=None):
    choice = {"message": {"content": content}}
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    response = Mock()
    response.json.return_value = {"choices": [choice]}
    return response


class _Google:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def _google_for(count):
    return _Google([[[_SEP.join(f"g{i}" for i in range(count))]]])


def _segments(count):
    return [{"start": float(i), "end": float(i) + 1.0, "text": f"s{i}"} for i in range(count)]


class _FakeAI:
    """Chat endpoint that answers every '### SEGMENT n' block it receives.

    ``broken_when(block_count)`` decides whether this request gets a reply cut in the middle
    of the JSON (the way an output-token limit cuts it).
    """

    def __init__(self, broken_when=lambda _count: False, garbage=False):
        self.broken_when = broken_when
        self.garbage = garbage
        self.user_contents: list[str] = []
        self.block_counts: list[int] = []

    def __call__(self, url, **kwargs):
        user = kwargs["json"]["messages"][1]["content"]
        blocks = re.findall(r"### SEGMENT (\d+)[^\n]*\n(.*)", user.split("[NỘI DUNG CẦN DỊCH]\n")[-1])
        self.user_contents.append(user)
        self.block_counts.append(len(blocks))
        if self.garbage:
            return _chat_response("not json")
        reply = jsonlib.dumps({"segments": [
            {"id": int(number), "sentences": [{"text": f"vi-{text}", "src_word_start": 0, "src_word_end": 0}]}
            for number, text in blocks
        ]}, ensure_ascii=False)
        if self.broken_when(len(blocks)):
            reply = reply[: len(reply) * 2 // 3]
        return _chat_response(reply)


def _run(segments, ai, google=None):
    """translate() with the fake AI; Google must stay unused unless a response is given."""
    if google is None:
        get = patch.object(translator.requests, "get", side_effect=AssertionError("Google must not be used"))
    else:
        get = patch.object(translator.requests, "get", return_value=google)
    with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
            patch.object(translator.requests, "post", side_effect=ai) as post, get:
        result = translator.translate(segments)
    return result, post


class SplitOnUnusableReplyTests(unittest.TestCase):
    def test_truncated_reply_is_split_in_two_halves_and_stays_ai(self):
        ai = _FakeAI(broken_when=lambda count: count > 2)
        result, post = _run(_segments(4), ai)

        self.assertEqual([item["text"] for item in result], ["vi-s0.", "vi-s1.", "vi-s2.", "vi-s3."])
        self.assertEqual(ai.block_counts, [4, 2, 2])
        self.assertEqual(post.call_count, 3)
        self.assertEqual([(item["start"], item["end"], item["original"]) for item in result],
                         [(float(i), float(i) + 1.0, f"s{i}") for i in range(4)])

    def test_second_half_gets_first_half_translation_as_context(self):
        ai = _FakeAI(broken_when=lambda count: count > 2)
        _run(_segments(4), ai)

        second_half = ai.user_contents[2]
        self.assertIn("Gốc: s1 => Đã dịch: vi-s1.", second_half)
        self.assertNotIn("Gốc: s2", second_half.split("[NỘI DUNG CẦN DỊCH]")[0])

    def test_halves_split_again_until_the_reply_fits(self):
        ai = _FakeAI(broken_when=lambda count: count > 2)
        result, post = _run(_segments(8), ai)

        self.assertEqual([item["text"] for item in result], [f"vi-s{i}." for i in range(8)])
        self.assertEqual(ai.block_counts, [8, 4, 2, 2, 4, 2, 2])

    def test_split_depth_is_bounded_when_ai_keeps_failing(self):
        ai = _FakeAI(garbage=True)
        result, post = _run(_segments(50), ai, google=_google_for(50))

        self.assertEqual(post.call_count, 1 + translator._AI_SPLIT_MAX_DEPTH)
        self.assertEqual([item["text"] for item in result], [f"g{i}" for i in range(50)])

    def test_single_segment_is_never_split(self):
        ai = _FakeAI(garbage=True)
        result, post = _run(_segments(1), ai, google=_google_for(1))

        self.assertEqual(post.call_count, 1)
        self.assertEqual([item["text"] for item in result], ["g0"])

    def test_network_error_is_not_split(self):
        ai = Mock(side_effect=requests.ConnectionError)
        result, post = _run(_segments(4), ai, google=_google_for(4))

        self.assertEqual(post.call_count, translator._AI_REQUEST_RETRIES + 1)
        self.assertEqual([item["text"] for item in result], [f"g{i}" for i in range(4)])

    def test_google_failure_inside_ai_path_is_not_split(self):
        def only_first(url, **kwargs):
            return _chat_response(jsonlib.dumps({"segments": [
                {"id": 0, "sentences": [{"text": "vi-s0", "src_word_start": 0, "src_word_end": 0}]},
            ]}))

        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", side_effect=only_first) as post, \
                patch.object(translator.requests, "get", side_effect=requests.ConnectionError):
            with self.assertRaises(RuntimeError):
                translator.translate(_segments(2))

        self.assertEqual(post.call_count, 1)


class RetryAfterTests(unittest.TestCase):
    @staticmethod
    def _http_error(status, retry_after=None):
        response = Mock()
        response.status_code = status
        response.headers = {} if retry_after is None else {"Retry-After": retry_after}
        return requests.HTTPError(f"{status}", response=response)

    def test_uses_retry_after_seconds_for_429_and_503(self):
        for status in (429, 503):
            with self.subTest(status):
                self.assertEqual(translator._retry_delay_seconds(self._http_error(status, "7"), 0), 7)

    def test_never_waits_less_than_own_backoff_nor_more_than_cap(self):
        self.assertEqual(translator._retry_delay_seconds(self._http_error(429, "0"), 1), 2)
        self.assertEqual(translator._retry_delay_seconds(self._http_error(429, "999"), 0),
                         translator._AI_RETRY_AFTER_MAX_SECONDS)

    def test_falls_back_to_exponential_backoff_without_a_usable_header(self):
        for exc in (
            self._http_error(429),
            self._http_error(429, "soon"),
            self._http_error(429, "-5"),
            self._http_error(500, "30"),
            requests.ConnectionError(),
            ValueError("no text"),
        ):
            with self.subTest(repr(exc)):
                self.assertEqual(translator._retry_delay_seconds(exc, 2), 4)

    def test_request_waits_as_long_as_the_server_asked(self):
        limited = Mock()
        limited.status_code = 429
        limited.headers = {"Retry-After": "5"}
        limited.raise_for_status.side_effect = requests.HTTPError("429", response=limited)
        with patch.object(translator.requests, "post", side_effect=[limited, _chat_response("mot")]) as post, \
                patch.object(translator.time, "sleep") as sleep:
            self.assertEqual(translator._post_ai_chat("system", "user", ("http://api", "key", "model")), "mot")

        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(5)


class FinishReasonTests(unittest.TestCase):
    def test_cut_reply_is_logged_and_still_returned(self):
        response = _chat_response('{"segments": [', finish_reason="length")
        with patch.object(translator.requests, "post", return_value=response):
            with self.assertLogs(translator.logger, "WARNING") as logs:
                content = translator._post_ai_chat("system", "user", ("http://api", "key", "model"))

        self.assertEqual(content, '{"segments": [')
        self.assertTrue(any("finish_reason" in line for line in logs.output))

    def test_normal_reply_logs_nothing(self):
        response = _chat_response("mot", finish_reason="stop")
        with patch.object(translator.requests, "post", return_value=response):
            with self.assertNoLogs(translator.logger, "WARNING"):
                translator._post_ai_chat("system", "user", ("http://api", "key", "model"))


if __name__ == "__main__":
    unittest.main()
