"""U8: đổi thiết lập khi đang xử lý có tác dụng với bước chưa bắt đầu."""
import os
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src import qt_app
from src.modules import workflow
from src.qt_app import StudioWindow

SOURCE = "https://example.test/video"


class StageReadTests(unittest.TestCase):
    """``process_video`` đọc lại thiết lập ngay trước từng bước."""

    def run_pipeline(self, changes, **kwargs):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        output = Path(tmp.name) / "output"
        render, temp = output / "video", Path(tmp.name) / "tmp"
        render.mkdir(parents=True)
        temp.mkdir()
        prepared = {"raw_video": "v.mp4", "raw_audio": "a.wav", "title": "t", "out_dir": str(render), "temp_dir": str(temp)}
        self.stages = []

        def options_cb(stage):
            self.stages.append(stage)
            return changes.get(stage, {})

        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(output) if k == "output_base_dir" else d), \
                patch.object(workflow, "_log_runtime_memory"), patch.object(workflow, "release_tts_resources"), \
                patch.object(workflow, "step1_prepare", return_value=prepared), \
                patch.object(workflow, "step2_transcribe", return_value=[{"start": 0, "end": 1, "text": "a"}]) as s2, \
                patch.object(workflow, "step3_translate", return_value=[{"start": 0, "end": 1, "text": "b."}]) as s3, \
                patch.object(workflow, "step4_cover", return_value={"final_video": "v.mp4", "cover_meta": {}}) as s4, \
                patch.object(workflow, "step5_export", return_value="") as s5, \
                patch.object(workflow, "step7_dub") as s7, \
                patch.object(workflow, "step4_defer_cover", return_value={"final_video": "v.mp4", "cover_meta": {}}) as defer:
            workflow.process_video(SOURCE, options_cb=options_cb, **kwargs)
        return s2, s3, s4, s5, s7, defer

    def test_changes_reach_the_steps_not_started_yet(self):
        s2, s3, s4, _, s7, defer = self.run_pipeline({
            "transcribe": {"isolate_vocals": False},
            "translate": {"video_speed": 1.5},
            "cover": {"enable_dub": True, "cover_mode": "blackbar"},
            "dub": {"dub_preset_voice": "giọng mới"},
        })
        self.assertFalse(s2.call_args.kwargs["isolate_vocals"])
        self.assertEqual(s3.call_args.args[3], 1.5)
        s4.assert_not_called()
        self.assertEqual(defer.call_args.args[2], "blackbar")
        self.assertEqual(defer.call_args.kwargs["video_speed"], 1.5)
        self.assertEqual(s7.call_args.kwargs["dub_preset_voice"], "giọng mới")

    def test_review_ticked_mid_run_stops_after_translation(self):
        *_, s4, s5, s7, defer = self.run_pipeline({"review": {"stop_after_translate": True}})
        for step in (s4, s5, s7, defer):
            step.assert_not_called()


class WindowLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            self.win = StudioWindow()
        self.win.timer.stop()
        self.addCleanup(self.win.deleteLater)
        self.win.source.setText(SOURCE)
        self.win.ai_enabled.setChecked(False)
        self.win.dub.setChecked(True)
        self.win.voice.setEditText("v")
        self.win.review_before_dub.setChecked(False)
        for patcher in (patch.object(qt_app, "save_app_config"), patch.object(qt_app.Worker, "start")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.win._start()
        self.worker = self.win.worker

    def tick_ai(self, key="k"):
        self.win.ai_enabled.setChecked(True)
        self.win.ai_base_url.setText("http://localhost:1/v1")
        self.win.ai_api_key.setText(key)
        self.win.ai_model.setText("m")
        self.win._publish_live_options()  # QTimer làm việc này khi app chạy

    def test_ai_ticked_after_start_is_used_by_the_translate_step(self):
        self.assertEqual(os.environ["AI_TRANSLATION_ENABLED"], "false")
        self.tick_ai()
        self.worker._options_for("translate")
        self.assertEqual(os.environ["AI_TRANSLATION_ENABLED"], "true")
        self.assertEqual(os.environ["AI_TRANSLATION_MODEL"], "m")

    def test_incomplete_ai_settings_stop_the_translate_step(self):
        self.win.ai_enabled.setChecked(True)
        self.win.ai_model.setText("")
        self.win._publish_live_options()
        with patch.dict(os.environ, {"AI_TRANSLATION_MODEL": ""}), self.assertRaises(ValueError):
            self.worker._options_for("translate")

    def test_timer_is_running_during_the_run(self):
        self.assertTrue(self.win._live_timer.isActive())

    def test_review_ticked_mid_run_shows_the_review_table(self):
        self.win.review_before_dub.setChecked(True)
        self.win._publish_live_options()
        self.assertTrue(self.worker._options_for("review")["stop_after_translate"])
        self.worker.settled.emit(dict(self.worker.effective))
        self.assertEqual(self.win._pending_options["source_input"], SOURCE)

    def test_continuing_after_review_does_not_stop_again(self):
        self.win.review_before_dub.setChecked(True)
        self.win._run_worker(dict(self.worker.options, stop_after_translate=False), resume_after_review=True)
        self.assertEqual(self.win.worker._options_for("review"), {})


if __name__ == "__main__":
    unittest.main()
