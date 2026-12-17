"""Rate-limit regression tests for Google translation."""
import json
import unittest
from unittest.mock import patch

import requests

from src.modules.transcription import translator


# Các test ở đây kiểm tra đường Google Dịch cũ (chỉ chạy khi người dùng bật "đường cùng").
_google_switch = patch.dict("os.environ", {"TRANSLATION_ALLOW_GOOGLE": "true"})


def setUpModule():
    _google_switch.start()


def tearDownModule():
    _google_switch.stop()


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload or [[["vi:hello"]]]

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def _three_sentence_segment():
    times = [(10.0, 10.5), (10.5, 11.0), (11.2, 11.6), (11.6, 12.0), (12.5, 12.8), (12.8, 13.0)]
    return {
        "start": 10.0, "end": 13.0, "text": "abcdef",
        "words": [{"word": char, "start": a, "end": b} for char, (a, b) in zip("abcdef", times)],
    }


def _ai_reply(*texts):
    """AI JSON reply with one sentence per segment, in order."""
    return json.dumps({"segments": [
        {"id": number, "sentences": [{"text": text, "src_word_start": 0, "src_word_end": 0}]}
        for number, text in enumerate(texts)
    ]}, ensure_ascii=False)


_AI_ENV = {
    "AI_TRANSLATION_ENABLED": "true",
    "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
    "AI_TRANSLATION_API_KEY": "test-key",
    "AI_TRANSLATION_MODEL": "test-model",
}


def _ai_response(content):
    response = unittest.mock.Mock()
    response.json.return_value = {"choices": [{"message": {"content": content}}]}
    return response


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
        response = _ai_response(_ai_reply("mot", "hai"))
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
        self.assertEqual([segment["text"] for segment in result], ["mot.", "hai."])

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
        prompt = translator._build_ai_system_prompt("vi")
        self.assertIn("XƯNG HÔ", prompt)
        self.assertIn("NGẮT NGHỈ", prompt)
        self.assertIn("dấu phẩy", prompt)
        self.assertEqual(translator._clean_translated_line("Xin chào ,   anh ơi !"), "Xin chào, anh ơi!")

        seen_users = []

        def fake_post(_url, headers=None, json=None, timeout=None):
            user_msg = json["messages"][1]["content"]
            seen_users.append(user_msg)
            count = user_msg.count("### SEGMENT ")
            if count == 0:
                return _ai_response("- Chủ đề: thử nghiệm.\n- Xưng hô: tôi / bạn.")
            return _ai_response(_ai_reply(*[f"vi_{i}" for i in range(count)]))

        segs = [{"start": float(i), "end": float(i + 0.8), "text": f"line_{i}"} for i in range(52)]
        with patch.dict("os.environ", {
            "AI_TRANSLATION_BASE_URL": "http://localhost:20128/v1",
            "AI_TRANSLATION_API_KEY": "test-key",
            "AI_TRANSLATION_MODEL": "test-model",
        }, clear=False), patch.object(translator.requests, "post", side_effect=fake_post), \
                patch.object(translator.time, "sleep"):
            result = translator.translate(segs)

        self.assertEqual(len(result), 52)
        self.assertEqual(len(seen_users), 3)
        self.assertIn("1: line_0", seen_users[0])
        self.assertIn("52: line_51", seen_users[0])
        self.assertNotIn("### SEGMENT ", seen_users[0])
        self.assertIn("[NGỮ CẢNH TOÀN VIDEO", seen_users[1])
        self.assertIn("tôi / bạn", seen_users[1])
        self.assertIn("[NGỮ CẢNH TOÀN VIDEO", seen_users[2])
        self.assertIn("[NGỮ CẢNH CÁC CÂU TRƯỚC", seen_users[2])
        self.assertIn("vi_49", seen_users[2])

    def test_pass1_skipped_when_single_batch_and_continues_on_pass1_failure(self):
        def fake_single_post(_url, headers=None, json=None, timeout=None):
            count = json["messages"][1]["content"].count("### SEGMENT ")
            return _ai_response(_ai_reply(*[f"vi_{i}" for i in range(count)]))

        segs_50 = [{"start": float(i), "end": float(i + 0.5), "text": f"line_{i}"} for i in range(50)]
        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", side_effect=fake_single_post) as post:
            res_50 = translator.translate(segs_50)
        self.assertEqual(len(res_50), 50)
        self.assertEqual(post.call_count, 1)

        def fail_pass1_then_ok(_url, headers=None, json=None, timeout=None):
            count = json["messages"][1]["content"].count("### SEGMENT ")
            if count == 0:
                raise requests.ConnectionError("pass 1 timeout")
            return _ai_response(_ai_reply(*[f"vi_{i}" for i in range(count)]))

        segs_52 = [{"start": float(i), "end": float(i + 0.5), "text": f"line_{i}"} for i in range(52)]
        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", side_effect=fail_pass1_then_ok), \
                patch.object(translator.requests, "get") as get:
            res_52 = translator.translate(segs_52)
        self.assertEqual(len(res_52), 52)
        get.assert_not_called()

    def test_compact_transcript_truncates_middle_for_very_long_videos(self):
        segs = [{"text": f"cau_{i}_" + ("x" * 20)} for i in range(30)]
        compact = translator._compact_transcript_for_context(segs, max_chars=220)
        self.assertIn("1: cau_0_", compact)
        self.assertIn("30: cau_29_", compact)
        self.assertIn("cắt bớt", compact)

    def test_maps_three_sentences_from_word_timestamps(self):
        result = translator._map_sentences_to_timing(_three_sentence_segment(), [
            {"text": "Một", "src_word_start": 0, "src_word_end": 1},
            {"text": "Hai?", "src_word_start": 2, "src_word_end": 3},
            {"text": "Ba", "src_word_start": 4, "src_word_end": 5},
        ])

        self.assertEqual([item["text"] for item in result], ["Một.", "Hai?", "Ba."])
        self.assertEqual([item["original"] for item in result], ["ab", "cd", "ef"])
        self.assertEqual([(item["start"], item["end"]) for item in result], [(10.0, 11.0), (11.2, 12.0), (12.5, 13.0)])
        self.assertEqual({item["timing_source"] for item in result}, {"word_map"})

    def test_bad_word_mapping_falls_back_to_character_ratio(self):
        good = _three_sentence_segment()
        cases = {
            "out of range": (good, [(0, 1), (2, 99)]),
            "overlap": (good, [(0, 3), (2, 5)]),
            "reversed": (good, [(1, 0), (2, 5)]),
            "negative": (good, [(-1, 1), (2, 5)]),
            "not int": (good, [("0", 1), (2, 5)]),
            "missing": (good, [(None, None), (2, 5)]),
            "no words": ({**good, "words": []}, [(0, 1), (2, 5)]),
            "broken word": ({**good, "words": [{}] * 6}, [(0, 1), (2, 5)]),
        }
        for name, (segment, ranges) in cases.items():
            with self.subTest(name):
                result = translator._map_sentences_to_timing(segment, [
                    {"text": text, "src_word_start": first, "src_word_end": last}
                    for text, (first, last) in zip(["aa", "bbbbbbbb"], ranges)
                ])

                self.assertEqual({item["timing_source"] for item in result}, {"ratio_fallback"})
                self.assertEqual(result[0]["start"], 10.0)
                self.assertAlmostEqual(result[0]["end"], 10.0 + 3.0 * 3 / 12)
                self.assertEqual(result[1]["start"], result[0]["end"])
                self.assertAlmostEqual(result[1]["end"], 13.0)

    def test_maps_real_whisper_segment_to_full_window(self):
        segment = {"start": 0.0, "end": 0.68, "text": "我叫陈宇", "words": [
            {"word": "我", "start": 0.0, "end": 0.24}, {"word": "叫", "start": 0.24, "end": 0.36},
            {"word": "陈", "start": 0.36, "end": 0.52}, {"word": "宇", "start": 0.52, "end": 0.68},
        ]}

        result = translator._map_sentences_to_timing(
            segment, [{"text": "Tôi là Trần Vũ", "src_word_start": 0, "src_word_end": 3}],
        )

        self.assertEqual(result, [{
            "start": 0.0, "end": 0.68, "original": "我叫陈宇",
            "text": "Tôi là Trần Vũ.", "timing_source": "word_map",
        }])

    def test_ai_splits_segment_into_timed_sentences_and_resumes(self):
        content = json.dumps({"segments": [{"id": 0, "sentences": [
            {"text": "Một", "src_word_start": 0, "src_word_end": 1},
            {"text": "Hai", "src_word_start": 2, "src_word_end": 3},
            {"text": "Ba", "src_word_start": 4, "src_word_end": 5},
        ]}]}, ensure_ascii=False)
        segment = _three_sentence_segment()
        progress = []
        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", return_value=_ai_response(f"```json\n{content}\n```")) as post:
            result = translator.translate([segment], progress_cb=lambda items: progress.extend(items))
            saved = json.loads(json.dumps(progress))
            resumed = translator.translate([segment], initial_translations=saved)

        self.assertEqual(post.call_count, 1)
        self.assertIn("[0]a [1]b [2]c", post.call_args.kwargs["json"]["messages"][1]["content"])
        self.assertEqual([item["text"] for item in result], ["Một.", "Hai.", "Ba."])
        self.assertEqual((result[0]["start"], result[-1]["end"]), (10.0, 13.0))
        self.assertEqual(resumed, result)

    def test_ai_wrong_indices_use_ratio_fallback(self):
        content = json.dumps({"segments": [{"id": 0, "sentences": [
            {"text": "Một", "src_word_start": 0, "src_word_end": 50},
            {"text": "Hai", "src_word_start": "x"},
        ]}]}, ensure_ascii=False)
        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", return_value=_ai_response(content)):
            result = translator.translate([_three_sentence_segment()])

        self.assertEqual([item["timing_source"] for item in result], ["ratio_fallback"] * 2)
        self.assertEqual((result[0]["start"], result[-1]["end"]), (10.0, 13.0))

    def test_unusable_ai_reply_falls_back_to_google_without_splitting(self):
        for content in ("not json", "{broken", '{"segments": 5}', '{"segments": []}', "[1]"):
            with self.subTest(content), patch.dict("os.environ", _AI_ENV), \
                    patch.object(translator.time, "sleep"), \
                    patch.object(translator.requests, "post", return_value=_ai_response(content)), \
                    patch.object(translator.requests, "get", return_value=_Response()):
                result = translator.translate([{"start": 0.0, "end": 1.0, "text": "hello"}])

                self.assertEqual(result, [{"start": 0.0, "end": 1.0, "original": "hello", "text": "vi:hello"}])

    def test_segment_skipped_by_ai_is_translated_by_google(self):
        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", return_value=_ai_response(_ai_reply("mot"))), \
                patch.object(translator.requests, "get", return_value=_Response(payload=[[["hai"]]])):
            result = translator.translate([
                {"start": 0.0, "end": 1.0, "text": "one"},
                {"start": 1.0, "end": 2.0, "text": "two"},
            ])

        self.assertEqual([item["text"] for item in result], ["mot.", "hai"])
        self.assertNotIn("timing_source", result[1])

    def test_segment_ai_always_skips_is_dropped_without_google(self):
        env = dict(_AI_ENV, TRANSLATION_ALLOW_GOOGLE="false")
        with patch.dict("os.environ", env), patch.object(translator.time, "sleep"), \
                patch.object(translator, "_AI_SPLIT_MAX_DEPTH", 0), \
                patch.object(translator.requests, "post", return_value=_ai_response(_ai_reply("mot"))):
            result = translator.translate([
                {"start": 0.0, "end": 1.0, "text": "one"},
                {"start": 1.0, "end": 2.0, "text": "rac ocr"},
            ])

        self.assertEqual([r["text"] for r in result], ["mot."])  # câu rác AI bỏ qua bị loại, không giữ chữ gốc

    def test_end_punctuation_is_added_only_when_requested(self):
        clean = translator._clean_translated_line
        self.assertEqual(clean("Xin chào"), "Xin chào")
        self.assertEqual(clean("Xin chào", ensure_end_punct=True), "Xin chào.")
        self.assertEqual(clean("Xin chào ,", ensure_end_punct=True), "Xin chào.")
        for done in ("Đi đi!", "Ai đó?", "Thôi…", "Rồi.", 'Anh bảo "đi."'):
            self.assertEqual(clean(done, ensure_end_punct=True), done)
        self.assertEqual(clean("  ", ensure_end_punct=True), "")
        self.assertEqual(clean(" , ", ensure_end_punct=True), "")

    def test_ai_requests_non_streaming_json_and_rejects_sse_response(self):
        seen_payloads = []

        def sse_or_json(_url, headers=None, json=None, timeout=None):
            seen_payloads.append(json)
            if json.get("stream") is not False:
                resp = unittest.mock.Mock()
                resp.headers = {"content-type": "text/event-stream"}
                resp.json.side_effect = requests.exceptions.JSONDecodeError("Expecting value", "data: {}", 0)
                return resp
            resp = _ai_response(_ai_reply("mot"))
            resp.headers = {"content-type": "application/json"}
            return resp

        with patch.dict("os.environ", _AI_ENV), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", side_effect=sse_or_json):
            result = translator.translate([{"start": 0.0, "end": 1.0, "text": "one"}])

        self.assertEqual(seen_payloads[0].get("stream"), False)
        self.assertEqual([item["text"] for item in result], ["mot."])

        # Nếu proxy vẫn trả về SSE bất chấp stream=False, phải báo rõ text/event-stream.
        sse_resp = unittest.mock.Mock()
        sse_resp.headers = {"Content-Type": "text/event-stream; charset=utf-8"}
        sse_resp.json.side_effect = AssertionError("should fail before json()")
        with patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", return_value=sse_resp):
            with self.assertRaisesRegex(ValueError, "text/event-stream"):
                translator._post_ai_chat("sys", "user", ("http://api", "key", "model"), retries=0)

    def test_pass1_and_batch_errors_report_reason_to_log_cb_without_api_key(self):
        secret_key = "sk-secret-key-do-not-leak"
        env = {**_AI_ENV, "AI_TRANSLATION_API_KEY": secret_key}

        # Pass 1 timeout -> log_cb phải nêu rõ timeout; Batch lỗi HTTP 400 -> log_cb phải nêu HTTP 400.
        http_err_resp = unittest.mock.Mock()
        http_err_resp.status_code = 400
        http_err = requests.HTTPError(f"400 Bad Request for {secret_key}", response=http_err_resp)

        def fake_post(_url, headers=None, json=None, timeout=None):
            user_msg = json["messages"][1]["content"]
            if "### SEGMENT " not in user_msg:
                raise requests.ReadTimeout("timed out")
            raise http_err

        logs = []
        segs = [{"start": float(i), "end": float(i + 0.5), "text": f"line_{i}"} for i in range(52)]
        with patch.dict("os.environ", env), patch.object(translator.time, "sleep"), \
                patch.object(translator.requests, "post", side_effect=fake_post), \
                patch.object(translator.requests, "get", return_value=_Response(
                    payload=[[[translator._SEGMENT_SEPARATOR.join(f"g{i}" for i in range(50))]]],
                )):
            # Batch 2 trả 2 câu để hoàn tất
            with patch.object(translator.requests, "get", side_effect=[
                _Response(payload=[[[translator._SEGMENT_SEPARATOR.join(f"g{i}" for i in range(50))]]]),
                _Response(payload=[[[translator._SEGMENT_SEPARATOR.join(["g50", "g51"])]]]),
            ]):
                translator.translate(segs, log_cb=logs.append)

        joined = "\n".join(logs)
        self.assertTrue(any("Pass 1" in line and "timeout" in line.lower() for line in logs), logs)
        self.assertTrue(any("Dich AI loi" in line and "HTTP 400" in line for line in logs), logs)
        self.assertNotIn(secret_key, joined)


if __name__ == "__main__":
    unittest.main()
