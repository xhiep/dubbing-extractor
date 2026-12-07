"""Tổng kết độ trễ giọng lồng so với phụ đề (mục T, video dài).

Không đổi hành vi đặt clip (vẫn không tăng tốc): chỉ báo MỘT dòng tổng kết để người dùng biết
giọng bị trễ bao nhiêu thay vì phải lội log từng câu của hàng nghìn câu.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.tts.audio_dubber import render_dubbed_outputs, summarize_dub_lag


class SummarizeDubLagTests(unittest.TestCase):
    def test_no_lag_returns_none(self):
        self.assertIsNone(summarize_dub_lag([(1, 0.0), (2, 0.4), (3, 1.9)]))
        self.assertIsNone(summarize_dub_lag([]))

    def test_reports_count_worst_and_where(self):
        lags = [(1, 0.0), (2, 2.5), (3, 7.0), (4, 3.0), (5, 0.1)]
        msg = summarize_dub_lag(lags)
        self.assertIn("3/5", msg)          # 3 câu trễ > 2s trên 5 câu
        self.assertIn("7.0s", msg)         # trễ nhất
        self.assertIn("cum 3", msg)        # ở cụm số 3

    def test_long_lag_is_shown_in_minutes(self):
        msg = summarize_dub_lag([(1, 0.0), (1371, 177.0)])
        self.assertIn("3.0 phut", msg)  # 177s = 2.95 phút, làm tròn 1 chữ số
        self.assertIn("cum 1371", msg)

    def test_threshold_is_exclusive_of_small_lags(self):
        self.assertIsNone(summarize_dub_lag([(1, 2.0)], threshold=2.0))
        self.assertIsNotNone(summarize_dub_lag([(1, 2.01)], threshold=2.0))


class DubLagSummaryIntegrationTests(unittest.TestCase):
    def _run(self, duration, segments):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        video = out / "video_goc.mp4"
        video.write_bytes(b"mp4")
        logs = []

        def fake_synth(text, out_path, **_kw):
            out_path.write_bytes(b"RIFF" + b"x" * 200)
            return out_path

        with patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}), \
                patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"), \
                patch("src.modules.tts.audio_dubber.probe_duration", return_value=duration), \
                patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9999.0), \
                patch("src.modules.tts.audio_dubber._build_dub_track"), \
                patch("src.modules.tts.audio_dubber._mux_dubbed_video"), \
                patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth):
            render_dubbed_outputs(
                video, [dict(s) for s in segments], out, mode="preset", engine_mode="voicestudio",
                remote_api_base="http://127.0.0.1:3900", preset_voice="v1", ref_audio="", ref_text="",
                render_video=False, log_cb=logs.append, allow_speedup=False)  # đo độ trễ khi giữ tốc độ gốc
        return logs

    def test_voice_longer_than_slot_accumulates_and_is_summarised_once(self):
        # 20 câu, mỗi câu cách nhau 1.5s nhưng giọng dài 3s: trễ tăng dần.
        segments = [{"start": i * 1.5, "end": i * 1.5 + 1.0, "text": f"Cau {i}."} for i in range(20)]
        logs = self._run(3.0, segments)
        summary = [line for line in logs if "Tong ket do tre" in line]
        self.assertEqual(len(summary), 1, logs)
        self.assertIn("cum 20", summary[0])  # câu cuối trễ nhất

    def test_voice_that_fits_has_no_lag_warning(self):
        segments = [{"start": i * 3.0, "end": i * 3.0 + 1.0, "text": f"Cau {i}."} for i in range(10)]
        logs = self._run(1.0, segments)
        self.assertFalse([line for line in logs if "Tong ket do tre" in line], logs)


if __name__ == "__main__":
    unittest.main()
