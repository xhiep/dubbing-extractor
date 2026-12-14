import json
import os
import shutil
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QApplication

from src.qt_app import STYLESHEET, StudioWindow
from src.timeline.export import probe_av_durations


def _write_wav(path: Path, dur: float = 1.0, rate: int = 24000) -> None:
    t = np.linspace(0, dur, int(rate * dur), endpoint=False)
    pcm = (np.sin(2 * np.pi * 440.0 * t) * 14000).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())


class AllTabsEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        icon_dir = Path("src/assets/icons").resolve().as_posix()
        cls.app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", icon_dir))

    def _make_window(self, cfg: dict | None = None) -> StudioWindow:
        with patch("src.qt_app.load_app_config", return_value=dict(cfg or {})), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a", "voice-b"]):
            win = StudioWindow()
        win.timer.stop()
        return win

    def test_tab0_studio_validation_and_worker_lifecycle(self):
        with patch.dict("os.environ", dict(os.environ), clear=False):
            win = self._make_window({"source_input": "", "ai_translation_enabled": False})
            win.pages.setCurrentIndex(0)
            win.source.setText("")
            win._start()
            self.assertIn("Nhập nguồn video", win.status.text())

            # Incomplete AI settings fail cleanly
            win.source.setText("data/sample/test.mp4")
            win.ai_enabled.setChecked(True)
            win.ai_base_url.setText("http://localhost:20128/v1")
            win.ai_model.setText("")
            win.ai_api_key.setText("")
            os.environ.pop("AI_TRANSLATION_API_KEY", None)
            os.environ.pop("AI_TRANSLATION_MODEL", None)
            win._start()
            self.assertIn("Bật dịch AI cần", win.status.text())

            # Valid start -> switches to Nhật ký tab (3) and updates status on complete/fail
            win.ai_enabled.setChecked(False)
            with patch("src.qt_app.save_app_config"), \
                    patch("src.qt_app.Worker.start") as mock_start:
                win._start()
                mock_start.assert_called_once()
            self.assertEqual(win.pages.currentIndex(), 3)
            self.assertFalse(win.start_button.isEnabled())
            with patch("src.qt_app.save_app_config"):
                win._complete("output/job_1")
            self.assertTrue(win.start_button.isEnabled())
            self.assertIn("Hoàn tất", win.status.text())
            win._failed("mock error")
            self.assertIn("thất bại", win.status.text())
            win.deleteLater()

    def test_tab1_preview_real_ffmpeg_frame_and_srt_save(self):
        sample_mp4 = Path("data/sample/test.mp4")
        self.assertTrue(sample_mp4.exists())
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "render"
            out_dir.mkdir()
            shutil.copy2(sample_mp4, out_dir / "video_ready.mp4")
            srt_path = out_dir / "file_sub_viet.srt"
            srt_path.write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chào thử nghiệm\n", encoding="utf-8")

            win = self._make_window({"last_render_dir": str(out_dir)})
            win.pages.setCurrentIndex(1)
            win._load_preview()
            self.assertIsNotNone(win.preview_image.pixmap())
            self.assertFalse(win.preview_image.pixmap().isNull())
            self.assertIn("Xin chào thử nghiệm", win.preview_text.toPlainText())

            win.preview_text.setPlainText("1\n00:00:00,000 --> 00:00:02,000\nPhụ đề đã sửa\n")
            win._save_preview_srt()
            self.assertIn("Phụ đề đã sửa", srt_path.read_text(encoding="utf-8"))
            win.preview_time.setValue(10)
            self.assertIn("1.0s", win.preview_status.text())
            win.deleteLater()

    def test_tab2_voice_load_and_preview_signals(self):
        win = self._make_window({"enable_dub": True, "dub_preset_voice": "voice-a"})
        win.pages.setCurrentIndex(2)
        self.assertEqual(win.voice.count(), 1)  # lúc mở chỉ có giọng đã lưu, chưa gọi VoiceStudio
        with patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a", "voice-b"]):
            win._load_voices_if_empty()  # VoiceStudio báo online
        self.assertEqual(win.voice.count(), 2)
        win.voice_text.setPlainText("")
        win._play_voice_preview()
        self.assertIn("Nhập nội dung", win.voice_status.text())

        win.voice_text.setPlainText("Xin chào")
        with patch("src.qt_app.VoicePreviewWorker.start") as mock_start:
            win._play_voice_preview()
            mock_start.assert_called_once()
        win._voice_preview_failed("timeout")
        self.assertIn("Nghe thử lỗi", win.voice_status.text())
        self.assertTrue(win.voice_preview.isEnabled())
        win.deleteLater()

    def test_tab3_timeline_editor_all_controls_and_real_export(self):
        sample_mp4 = Path("data/sample/test.mp4")
        # ignore_cleanup_errors: lưới an toàn nếu Windows nhả file chậm.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            job = Path(tmp) / "job"
            dub_dir = job / "dub_segments"
            dub_dir.mkdir(parents=True)
            shutil.copy2(sample_mp4, job / "test.mp4")
            _write_wav(dub_dir / "seg_0001_raw.wav", dur=1.2)
            _write_wav(dub_dir / "seg_0002_raw.wav", dur=1.0)

            v1 = {
                "version": 1,
                "video": "test.mp4",
                "entries": [
                    {
                        "id": 1, "start": 0.5, "end": 1.5, "text": "Câu một",
                        "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav",
                        "raw_duration": 1.2, "duration": 1.0,
                    },
                    {
                        "id": 2, "start": 3.0, "end": 4.2, "text": "Câu hai",
                        "audio": "seg_0002.wav", "raw_audio": "seg_0002_raw.wav",
                        "raw_duration": 1.0, "duration": 1.2,
                    },
                ],
            }
            json_path = job / "dub_timeline.json"
            json_path.write_text(json.dumps(v1), encoding="utf-8")

            win = self._make_window({"last_render_dir": str(job)})
            ed = win.timeline_editor
            win.pages.setCurrentIndex(1)
            ed.load_path(json_path)
            if ed._prep_worker:
                ed._prep_worker.cancel()

            self.assertEqual(ed.clip_model.rowCount(), 2)
            # Inspector edit + undo/redo
            ed.text_edit.setPlainText("Câu một đã sửa")
            self.assertEqual(ed.project.dub_track.clip_by_id(1).text, "Câu một đã sửa")
            ed.undo()
            self.assertEqual(ed.project.dub_track.clip_by_id(1).text, "Câu một")
            ed.redo()
            self.assertEqual(ed.project.dub_track.clip_by_id(1).text, "Câu một đã sửa")

            # Playback seek + frame step + mix flags
            ed.playback.seek(1000)
            ed._step_frame(1)
            self.assertGreater(ed.playback.playhead_ms, 1000)
            ed.ducking_chk.setChecked(True)
            ed.a1_vol.setValue(25)
            self.assertTrue(ed.project.ducking)

            # Regenerate voice callback
            _write_wav(dub_dir / "seg_0001_raw_regen.wav", dur=0.9)
            ed._on_regen_done(1, "seg_0001_raw_regen.wav", 900, "Xin chào")
            self.assertEqual(ed.project.dub_track.clip_by_id(1).raw_duration_ms, 900)

            # Real v2 export
            ed.save()
            from src.timeline.export import export_timeline_project
            res = export_timeline_project(job / "test.mp4", job, ed.project)
            v_dur, a_dur = probe_av_durations(res["dub_video"])
            self.assertLessEqual(abs(v_dur - a_dur), 1.0 / 30.0 + 0.005)
            self.assertIn("Câu một đã sửa", res["dub_srt"].read_text(encoding="utf-8"))

            # cancel() chỉ đặt cờ: đợi thread ffmpeg xong rồi mới nhả video và xoá thư mục (Windows).
            for thread in threading.enumerate():
                if thread.name == "timeline-media-prep":
                    thread.join(timeout=30)
            ed.playback.unload()
            win.deleteLater()
            QApplication.processEvents()

    def test_tab4_activity_log_copy_and_clear(self):
        win = self._make_window()
        win.pages.setCurrentIndex(3)
        win.log.append("[INFO] Dòng nhật ký thử nghiệm")
        win.copy_log_btn.click()
        self.assertIn("Dòng nhật ký thử nghiệm", QApplication.clipboard().text())
        win.clear_log_btn.click()
        self.assertEqual(win.log.toPlainText(), "")
        win.deleteLater()

    def test_playback_emits_video_frame_on_load_and_seek_without_play(self):
        import time
        from PySide6.QtMultimedia import QVideoSink
        from src.timeline.mixer import TimelineAudioMixer
        from src.timeline.model import Project
        from src.timeline.playback import SyncPlaybackEngine

        sample_mp4 = Path("data/sample/test.mp4")
        self.assertTrue(sample_mp4.exists())
        with tempfile.TemporaryDirectory() as tmp:
            engine = SyncPlaybackEngine()
            sink = QVideoSink()
            engine.set_video_output(sink)
            frames = []
            sink.videoFrameChanged.connect(lambda f: frames.append(f.isValid()))
            mixer = TimelineAudioMixer(Project(video="test.mp4"), Path(tmp), Path(tmp))
            engine.load_media(sample_mp4, mixer, 10_000)

            deadline = time.perf_counter() + 2.0
            while not frames and time.perf_counter() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)
            self.assertGreater(len(frames), 0)
            before = len(frames)

            engine.seek(4500)
            deadline = time.perf_counter() + 1.5
            while len(frames) == before and time.perf_counter() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)
            self.assertGreater(len(frames), before)
            self.assertFalse(engine.playing)
            # Switching source mid-load or reloading same source does not deadlock or clear _current_source
            same_source = engine.current_source
            engine.load_media(sample_mp4, mixer, 10_000)
            self.assertEqual(engine.current_source, same_source)
            engine.unload()
            QApplication.processEvents()

    def test_cached_proxy_lookup_avoids_redundant_video_reload(self):
        from src.timeline.proxy import ensure_preview_proxy, get_cached_proxy_path

        sample_mp4 = Path("data/sample/test.mp4")
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "_timeline_cache"
            vid = Path(tmp) / "test.mp4"
            shutil.copy2(sample_mp4, vid)
            self.assertIsNone(get_cached_proxy_path(vid, cache))
            proxy = ensure_preview_proxy(vid, cache)
            self.assertEqual(get_cached_proxy_path(vid, cache), proxy)


if __name__ == "__main__":
    unittest.main()
