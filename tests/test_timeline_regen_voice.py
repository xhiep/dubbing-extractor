"""U4a: đổi clip trong lúc đang tạo lại giọng không được ghi nhầm chữ sang clip được tạo."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.modules.tts.audio_dubber import render_dubbed_outputs, tts_cache_key, tts_raw_path
from src.views.timeline_editor import RegenerateVoiceWorker, TimelineEditor


class RegenVoiceTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        job = Path(self._tmp.name)
        (job / "dub_segments").mkdir()
        entries = [
            {"id": i, "start": start, "end": start + 2.0, "text": text, "audio": f"seg_{i:04d}.wav",
             "raw_audio": f"seg_{i:04d}_raw.wav", "raw_duration": 1.8, "duration": 2.0}
            for i, start, text in ((1, 0.0, "Câu một"), (2, 3.0, "Câu hai"))
        ]
        path = job / "dub_timeline.json"
        path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")
        self.editor = TimelineEditor({})
        self.editor.load_path(path)
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()

    def tearDown(self):
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def _select(self, clip_id):
        self.editor.canvas.selected_sub_ids = set()
        self.editor.canvas.selected_ids = {clip_id}
        self.editor._populate_inspector(self.editor.project.dub_track.clip_by_id(clip_id))

    def _finish_regen(self, clip_id, spoken=None):
        spoken = spoken or self.editor.project.dub_track.clip_by_id(clip_id).text
        with patch("src.views.timeline_editor.extract_peaks", return_value=None):
            self.editor._on_regen_done(clip_id, "seg_new_raw.wav", 1500, spoken)

    def test_selecting_another_clip_while_waiting_keeps_both_texts(self):
        self._select(1)
        self._select(2)  # đổi clip trong lúc giọng clip 1 đang tạo
        self._finish_regen(1)
        project = self.editor.project
        for clip_id, text in ((1, "Câu một"), (2, "Câu hai")):
            self.assertEqual(project.dub_track.clip_by_id(clip_id).text, text)
            self.assertEqual(project.subtitle_for_clip(clip_id).text, text)
        self.assertEqual(project.dub_track.clip_by_id(1).raw_audio, "seg_new_raw.wav")
        self.assertEqual(project.dub_track.clip_by_id(2).raw_audio, "seg_0002_raw.wav")

    def test_edited_text_is_kept_after_regen(self):
        self._select(1)
        self.editor.text_edit.setPlainText("Câu một đã sửa")
        self._finish_regen(1)
        self.assertEqual(self.editor.project.dub_track.clip_by_id(1).text, "Câu một đã sửa")
        self.assertEqual(self.editor.project.subtitle_for_clip(1).text, "Câu một đã sửa")

    def _edit_text(self, clip_id, text):
        self._select(clip_id)
        self.editor.text_edit.setPlainText(text)

    def _label(self, row):
        return self.editor.clip_model.data(self.editor.clip_model.index(row, 0))

    def test_regen_then_edit_marks_clip_until_voice_is_remade(self):
        self._select(1)
        self._finish_regen(1)
        self.assertNotIn("GIỌNG CŨ", self._label(0))
        self._edit_text(1, "Câu một đã sửa")
        self.assertIn("GIỌNG CŨ", self._label(0))
        self.assertNotIn("GIỌNG CŨ", self._label(1))
        self.assertIn("1 giọng cũ", self.editor.issue_summary.text())
        self.assertIn("Giọng cũ", self.editor.insp_warning.text())
        self._finish_regen(1)
        self.assertNotIn("GIỌNG CŨ", self._label(0))
        self.assertNotIn("giọng cũ", self.editor.issue_summary.text())

    def test_text_edited_while_waiting_stays_marked(self):
        self._edit_text(1, "Chữ mới nhất")
        self._finish_regen(1, spoken="Câu một")  # giọng được đọc từ chữ trước khi sửa
        self.assertTrue(self.editor.project.dub_track.clip_by_id(1).voice_stale)
        self.assertIn("GIỌNG CŨ", self._label(0))

    def test_regen_worker_writes_key_and_canonical_so_next_dub_run_reuses_it(self):
        dub_dir = Path(self.editor.output_dir) / "dub_segments"
        cfg = {"dub_preset_voice": "v1", "remote_api_base": "http://127.0.0.1:3900"}
        worker = RegenerateVoiceWorker(1, "Câu một mới", dub_dir, cfg)
        results = []
        failed = []
        worker.done.connect(lambda *args: results.append(args))
        worker.failed.connect(failed.append)

        new_audio = b"RIFF" + b"NEW_VOICE_" * 25
        with patch("src.views.timeline_editor.ensure_voicestudio_ready"),                 patch("src.views.timeline_editor.probe_duration", return_value=1.2),                 patch("src.views.timeline_editor.synthesize_voicestudio_speech",
                      side_effect=lambda text, out_path, **_kw: out_path.write_bytes(new_audio)):
            worker._run()

        self.assertEqual(failed, [])
        self.assertEqual(len(results), 1)
        out_name = results[0][1]
        key = tts_cache_key("Câu một mới", "preset", "v1", "http://127.0.0.1:3900")
        canonical = tts_raw_path(dub_dir, key)
        self.assertTrue((dub_dir / out_name).with_suffix(".key").exists())
        self.assertTrue(canonical.exists())
        self.assertEqual(canonical.read_bytes(), new_audio)

        # Lần chạy lồng tiếng sau với đúng câu đó dùng lại giọng vừa tạo lại, KHÔNG gọi TTS lại.
        video = Path(self.editor.output_dir) / "video_ready.mp4"
        video.write_bytes(b"mp4")
        spoken = []
        with patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}),                 patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"),                 patch("src.modules.tts.audio_dubber.probe_duration", return_value=1.2),                 patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9.0),                 patch("src.modules.tts.audio_dubber._build_dub_track"),                 patch("src.modules.tts.audio_dubber._mux_dubbed_video"),                 patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech",
                      side_effect=lambda text, out_path, **_kw: spoken.append(text)):
            render_dubbed_outputs(
                video, [{"start": 0.0, "end": 1.5, "text": "Câu một mới"}],
                Path(self.editor.output_dir), mode="preset", engine_mode="voicestudio",
                remote_api_base="http://127.0.0.1:3900", preset_voice="v1",
                ref_audio="", ref_text="", render_video=False,
            )
        self.assertEqual(spoken, [])

    def test_regen_worker_falls_back_to_timestamped_key_if_canonical_locked(self):
        dub_dir = Path(self.editor.output_dir) / "dub_segments"
        cfg = {"dub_preset_voice": "v1", "remote_api_base": "http://127.0.0.1:3900"}
        worker = RegenerateVoiceWorker(2, "Câu hai mới", dub_dir, cfg)
        results = []
        failed = []
        worker.done.connect(lambda *args: results.append(args))
        worker.failed.connect(failed.append)

        locked_audio = b"RIFF" + b"LOCKED_OK_" * 25
        with patch("src.views.timeline_editor.ensure_voicestudio_ready"),                 patch("src.views.timeline_editor.probe_duration", return_value=1.1),                 patch("src.views.timeline_editor.os.replace", side_effect=PermissionError("locked")),                 patch("src.views.timeline_editor.synthesize_voicestudio_speech",
                      side_effect=lambda text, out_path, **_kw: out_path.write_bytes(locked_audio)):
            worker._run()

        self.assertEqual(failed, [])
        self.assertEqual(len(results), 1)
        video = Path(self.editor.output_dir) / "video_ready.mp4"
        video.write_bytes(b"mp4")
        spoken = []
        with patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}),                 patch("src.modules.tts.audio_dubber.ffmpeg_cmd", return_value="ffmpeg"),                 patch("src.modules.tts.audio_dubber.probe_duration", return_value=1.1),                 patch("src.modules.tts.audio_dubber._scene_safe_end", return_value=9.0),                 patch("src.modules.tts.audio_dubber._build_dub_track"),                 patch("src.modules.tts.audio_dubber._mux_dubbed_video"),                 patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech",
                      side_effect=lambda text, out_path, **_kw: spoken.append(text)):
            render_dubbed_outputs(
                video, [{"start": 0.0, "end": 1.5, "text": "Câu hai mới"}],
                Path(self.editor.output_dir), mode="preset", engine_mode="voicestudio",
                remote_api_base="http://127.0.0.1:3900", preset_voice="v1",
                ref_audio="", ref_text="", render_video=False,
            )
        self.assertEqual(spoken, [])


if __name__ == "__main__":
    unittest.main()
