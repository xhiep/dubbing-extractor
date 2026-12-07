"""VoiceStudio API wrapper tests; all HTTP is mocked."""
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from src.modules.tts import voicestudio_engine as engine


class _Response:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class VoiceStudioEngineTests(unittest.TestCase):
    def test_lists_profile_voice_names(self):
        response = _Response(json.dumps({"voices": [{"name": "youtube 2"}]}).encode())
        with patch.object(engine, "urlopen", return_value=response) as request:
            self.assertEqual(engine.list_preset_voices(), ["youtube 2"])
        self.assertEqual(request.call_args.args[0].full_url, "http://127.0.0.1:3900/v1/audio/voices")

    def test_synthesis_writes_valid_wav_and_uses_expected_payload(self):
        audio = b"RIFF\x00\x00\x00\x00WAVEfmt "
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(engine, "urlopen", return_value=_Response(audio)) as request:
            result = engine.synthesize_speech("xin chao", Path(temp_dir) / "voice.wav", preset_voice="youtube 2")
            self.assertEqual(result.read_bytes(), audio)
        payload = json.loads(request.call_args.args[0].data)
        self.assertEqual(payload, {"model": "omnivoice", "voice": "youtube 2", "input": "xin chao", "response_format": "wav", "speed": 1.0, "language": "vi"})

    def test_rejects_non_wav_response(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(engine, "urlopen", return_value=_Response(b"not audio")):
            with self.assertRaisesRegex(RuntimeError, "khong phai WAV"):
                engine.synthesize_speech("xin chao", Path(temp_dir) / "voice.wav", preset_voice="youtube 2")

    def test_surfaces_connection_timeout_and_missing_model(self):
        timeout = URLError("timed out")
        with patch.object(engine, "urlopen", side_effect=timeout):
            self.assertIn("Khong ket noi", engine.get_voicestudio_error())
        response = _Response(b'{"detail":"model missing"}')
        conflict = HTTPError("http://127.0.0.1:3900/v1/audio/speech", 409, "Conflict", None, response)
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(engine, "urlopen", side_effect=conflict):
            with self.assertRaisesRegex(RuntimeError, "chua cai model"):
                engine.synthesize_speech("xin chao", Path(temp_dir) / "voice.wav", preset_voice="youtube 2")


class ReopenWhenIdleStoppedTests(unittest.TestCase):
    """VoiceStudio chạy ngầm tự tắt khi rảnh 15 phút: lần đọc sau phải tự mở lại rồi đọc tiếp."""

    def test_offline_server_is_reopened_and_request_retried_once(self):
        from src.modules.tts import voicestudio_launcher as launcher

        calls = [URLError("refused"), _Response(b"RIFF\x00\x00\x00\x00WAVEfmt ")]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(engine, "urlopen", side_effect=calls) as request, \
                patch.object(launcher, "server_state", return_value=launcher.OFFLINE), \
                patch.object(launcher, "ensure_from_settings") as ensure:
            out = engine.synthesize_speech("Xin chào", Path(tmp) / "a.wav", preset_voice="v1")
            self.assertTrue(out.exists())
        ensure.assert_called_once()
        self.assertEqual(request.call_count, 2)

    def test_busy_server_is_not_sent_the_text_twice(self):
        from src.modules.tts import voicestudio_launcher as launcher

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(engine, "urlopen", side_effect=URLError("timed out")) as request, \
                patch.object(launcher, "server_state", return_value=launcher.BUSY), \
                patch.object(launcher, "ensure_from_settings") as ensure:
            with self.assertRaises(engine.VoiceStudioUnreachable):
                engine.synthesize_speech("Xin chào", Path(tmp) / "a.wav", preset_voice="v1")
        ensure.assert_not_called()
        self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
