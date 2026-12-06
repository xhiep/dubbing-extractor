"""Y2c: nút 'Nhận diện lại' ở tab Biên tập (chọn khoảng -> Whisper -> dịch -> thêm phụ đề)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from src.views import timeline_editor as te
from src.views.timeline_editor import RedetectWorker, TimelineEditor


class RedetectUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.job = Path(self._tmp.name)
        (self.job / "dub_segments").mkdir()
        entries = [
            {"id": i, "start": start, "end": start + 2.0, "text": text, "audio": f"seg_{i:04d}.wav",
             "raw_audio": f"seg_{i:04d}_raw.wav", "raw_duration": 1.8, "duration": 2.0}
            for i, start, text in ((1, 0.0, "Câu một"), (2, 8.0, "Câu hai"))
        ]
        path = self.job / "dub_timeline.json"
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

    def _audio(self, name="audio_giong_noi.wav"):
        (self.job / name).write_bytes(b"\0" * 200)

    def _start(self, start=3000, end=7000):
        with patch.object(te, "RedetectWorker") as worker:
            self.editor.redetect_range(start, end)
        return worker

    def test_button_exists(self):
        self.assertIn("Nhận diện lại", [b.text() for b in self.editor.findChildren(QPushButton)])

    def test_dialog_is_prefilled_with_the_gap_around_playhead(self):
        self.editor.playback.seek(4000)
        dlg = self.editor._build_redetect_dialog(*te.suggest_range(self.editor.project.subtitles, 4000))
        self.assertEqual((dlg.start_edit.text(), dlg.end_edit.text()), ("00:02.000", "00:08.000"))
        self.assertEqual(dlg.range_ms(), (2000, 8000))
        self.assertEqual(dlg.len_lbl.text(), "Dài 6,0 giây")

    def test_dialog_shows_minutes_not_raw_seconds(self):
        dlg = self.editor._build_redetect_dialog(489_491, 518_580)
        self.assertEqual((dlg.start_edit.text(), dlg.end_edit.text()), ("08:09.491", "08:38.580"))
        self.assertEqual(dlg.len_lbl.text(), "Dài 29,1 giây")

    def test_dialog_accepts_typed_minutes_or_plain_seconds(self):
        dlg = self.editor._build_redetect_dialog(2000, 8000)
        dlg.start_edit.setText("08:09.491")
        dlg.end_edit.setText("518,580")
        self.assertEqual(dlg.range_ms(), (489_491, 518_580))
        self.assertTrue(dlg.ok_btn.isEnabled())
        self.assertEqual(dlg.len_lbl.text(), "Dài 29,1 giây")

    def test_bad_text_disables_ok_and_explains(self):
        dlg = self.editor._build_redetect_dialog(2000, 8000)
        dlg.start_edit.setText("abc")
        self.assertFalse(dlg.ok_btn.isEnabled())
        self.assertIn("Từ", dlg.len_lbl.text())
        dlg.start_edit.setText("00:09")
        dlg.end_edit.setText("00:05")  # Đến trước Từ
        self.assertFalse(dlg.ok_btn.isEnabled())
        self.assertIn("sau", dlg.len_lbl.text())
        dlg.end_edit.setText("00:15")
        self.assertTrue(dlg.ok_btn.isEnabled())

    def test_accepting_dialog_starts_redetect_with_typed_range(self):
        real_build = self.editor._build_redetect_dialog

        def build(start, end):
            dlg = real_build(start, end)
            dlg.start_edit.setText("0:03")
            dlg.end_edit.setText("0:07.5")
            dlg.voice_chk.setChecked(False)
            dlg.exec = lambda: te.QDialog.Accepted
            return dlg

        with patch.object(self.editor, "_build_redetect_dialog", side_effect=build), \
                patch.object(self.editor, "redetect_range") as go:
            self.editor.open_redetect_dialog()
        go.assert_called_once_with(3000, 7500, auto_voice=False)

    def test_cancelled_dialog_starts_nothing(self):
        real_build = self.editor._build_redetect_dialog

        def build(start, end):
            dlg = real_build(start, end)
            dlg.exec = lambda: te.QDialog.Rejected
            return dlg

        with patch.object(self.editor, "_build_redetect_dialog", side_effect=build), \
                patch.object(self.editor, "redetect_range") as go:
            self.editor.open_redetect_dialog()
        go.assert_not_called()

    def test_no_audio_means_no_worker_and_clear_message(self):
        worker = self._start()
        worker.assert_not_called()
        self.assertIn("audio", self.editor.status.text())

    def test_prefers_separated_voice_then_falls_back_to_original_audio(self):
        self._audio("audio_goc.mp3")
        self.assertEqual(self.editor._redetect_audio().name, "audio_goc.mp3")
        self._audio("audio_giong_noi.wav")
        self.assertEqual(self.editor._redetect_audio().name, "audio_giong_noi.wav")

    def test_starts_worker_with_audio_seconds_undoing_timeline_offset(self):
        self._audio()
        self.editor._render_meta = {"subtitle_offset_sec": 1.0}
        worker = self._start(3000, 7000)
        args = worker.call_args.args
        self.assertEqual(args[0].name, "audio_giong_noi.wav")
        self.assertAlmostEqual(args[1], 2.0)
        self.assertAlmostEqual(args[2], 6.0)
        worker.return_value.start.assert_called_once()
        self.assertFalse(self.editor.redetect_btn.isEnabled())

    def test_second_request_is_ignored_while_running(self):
        self._audio()
        self._start()
        worker = self._start(1000, 5000)
        worker.assert_not_called()

    def test_short_range_is_reported_and_not_started(self):
        self._audio()
        worker = self._start(3000, 3200)
        worker.assert_not_called()
        self.assertIn("quá ngắn", self.editor.status.text())

    def test_refused_while_read_only(self):
        self._audio()
        self.editor._read_only = True
        worker = self._start()
        worker.assert_not_called()
        self.editor.open_redetect_dialog()
        self.assertIn("Chờ tạo giọng xong", self.editor.status.text())

    def _run_done(self, segments, start=3000, end=7000):
        self._audio()
        self._start(start, end)
        self.editor._on_redetect_done(segments)

    def test_done_adds_subtitles_selects_them_and_one_undo_removes_all(self):
        before = len(self.editor.project.subtitles)
        self._run_done([
            {"start": 3.0, "end": 4.5, "text": "Mới một", "original": "一"},
            {"start": 5.0, "end": 6.5, "text": "Mới hai", "original": "二"},
        ])
        subs = self.editor.project.subtitles
        self.assertEqual(len(subs), before + 2)
        new = [s for s in subs if s.text.startswith("Mới")]
        self.assertEqual([(s.start_ms, s.end_ms) for s in new], [(3000, 4500), (5000, 6500)])
        self.assertTrue(all(s.clip_id is None for s in new))
        self.assertEqual(self.editor.canvas.selected_sub_ids, {s.id for s in new})
        self.assertTrue(self.editor.redetect_btn.isEnabled())
        self.assertIn("Đã thêm 2 phụ đề", self.editor.status.text())
        self.editor.undo()
        self.assertEqual(len(self.editor.project.subtitles), before)

    def test_done_with_nothing_heard_changes_nothing(self):
        before = len(self.editor.project.subtitles)
        self._run_done([])
        self.assertEqual(len(self.editor.project.subtitles), before)
        self.assertIn("không nghe thấy", self.editor.status.text())
        self.assertTrue(self.editor.redetect_btn.isEnabled())

    def test_done_with_only_already_covered_sentences_says_so(self):
        before = len(self.editor.project.subtitles)
        self._run_done([{"start": 8.0, "end": 10.0, "text": "trùng"}], start=7000, end=11_000)
        self.assertEqual(len(self.editor.project.subtitles), before)
        self.assertIn("đã có phụ đề", self.editor.status.text())

    def test_failed_reenables_button_and_reports(self):
        self._audio()
        self._start()
        self.editor._on_redetect_failed("hết VRAM")
        self.assertTrue(self.editor.redetect_btn.isEnabled())
        self.assertIn("hết VRAM", self.editor.status.text())
        self.assertIsNone(self.editor._redetect_worker)

    # ---- Y3b: dùng đúng AI/model/Whisper đang chọn ----
    def test_provider_error_blocks_the_run_instead_of_silently_using_google(self):
        self._audio()
        self.editor.settings_provider = lambda: ("Bật dịch AI cần Endpoint, API key và Model.", "")
        worker = self._start()
        worker.assert_not_called()
        self.assertIn("Bật dịch AI cần", self.editor.status.text())
        self.assertIsNone(self.editor._redetect_worker)
        self.assertIsNone(self.editor._redetect_job)
        self.assertTrue(self.editor.redetect_btn.isEnabled())

    def test_provider_label_is_shown_and_given_to_the_worker(self):
        self._audio()
        self.editor.settings_provider = lambda: (None, "AI gemini-x · Whisper medium")
        worker = self._start()
        self.assertEqual(worker.call_args.args[3], "AI gemini-x · Whisper medium")
        self.assertIn("AI gemini-x · Whisper medium", self.editor.status.text())

    def test_provider_runs_before_the_worker_is_created(self):
        self._audio()
        order = []
        self.editor.settings_provider = lambda: order.append("settings") or (None, "x")
        with patch.object(te, "RedetectWorker", side_effect=lambda *a: order.append("worker") or MagicMock()):
            self.editor.redetect_range(3000, 7000)
        self.assertEqual(order, ["settings", "worker"])

    def test_translation_really_sees_the_ai_model_chosen_in_the_ui(self):
        """End-to-end (logic): app vừa mở, env trống; ô AI đang tích với model-ui -> translate() phải thấy model-ui."""
        from src.modules.transcription.translator import _ai_settings
        from src.qt_app import apply_recognition_settings

        self._audio()
        seen = []

        def fake_translate(segments, log=None, *a, **k):
            seen.append(_ai_settings())
            return []

        self.editor.settings_provider = lambda: apply_recognition_settings(
            True, "http://localhost:20128/v1", "key-ui", "model-ui", "small")
        segs = [{"start": 3.0, "end": 5.0, "text": "hello"}]
        with patch.dict("os.environ", {}, clear=True), \
                patch.object(te.RedetectWorker, "start", lambda self: self._run()), \
                patch("src.modules.transcription.whisper_engine.transcribe_range", return_value=segs), \
                patch("src.modules.transcription.translator.translate", fake_translate):
            self.editor.redetect_range(3000, 7000)
        self.assertEqual(seen, [("http://localhost:20128/v1", "key-ui", "model-ui")])

    # ---- Y3c: log hiện ra Nhật ký để biết AI/model nào chạy ----
    def _logs(self):
        lines = []
        self.editor.logMessage.connect(lines.append)
        return lines

    def test_start_is_logged_with_engine_model_and_audio(self):
        self._audio()
        lines = self._logs()
        self.editor.settings_provider = lambda: (None, "AI gemini-x · Whisper medium")
        self._start()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("[INFO] Nhận diện lại: bắt đầu 00:03.000 → 00:07.000"))
        self.assertIn("audio_giong_noi.wav", lines[0])
        self.assertIn("AI gemini-x · Whisper medium", lines[0])

    def test_config_error_is_logged_as_error(self):
        self._audio()
        lines = self._logs()
        self.editor.settings_provider = lambda: ("Bật dịch AI cần Endpoint, API key và Model.", "")
        self._start()
        self.assertEqual(lines, ["[ERROR] Nhận diện lại: Bật dịch AI cần Endpoint, API key và Model."])

    def test_worker_progress_reaches_status_and_log_including_google_fallback(self):
        lines = self._logs()
        self.editor._on_redetect_progress("! Dich AI loi (timeout); chuyen sang Google cho nhom hien tai.")
        self.assertIn("chuyen sang Google", self.editor.status.text())
        self.assertEqual(lines, ["[INFO] Nhận diện lại: ! Dich AI loi (timeout); chuyen sang Google cho nhom hien tai."])

    def test_failure_and_result_are_logged(self):
        self._audio()
        lines = self._logs()
        self._start()
        self.editor._on_redetect_failed("hết VRAM")
        self.assertEqual(lines[-1], "[ERROR] Nhận diện lại: lỗi: hết VRAM")
        self._start()
        self.editor._on_redetect_done([])
        self.assertIn("không nghe thấy lời nào", lines[-1])
        self._start()
        seg = {"start": 3.5, "end": 5.0, "text": "Xin chào", "original": "hello"}
        self.editor._on_redetect_done([seg])
        self.assertIn("nghe được 1 câu, thêm 1 phụ đề", lines[-1])


class RedetectWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _run(self, transcribed=None, translated=None, transcribe_error=None):
        worker = RedetectWorker(Path("a.wav"), 10.0, 20.0)
        done, failed = [], []
        worker.done.connect(done.append)
        worker.failed.connect(failed.append)
        translate = MagicMock(return_value=translated or [])
        with patch("src.modules.transcription.whisper_engine.transcribe_range",
                   side_effect=transcribe_error, return_value=transcribed or []) as tr, \
                patch("src.modules.transcription.translator.translate", translate):
            worker._run()
        return done, failed, tr, translate

    def test_junk_is_dropped_before_translation_and_result_is_emitted(self):
        segs = [{"start": 10.0, "end": 12.0, "text": "你好"}, {"start": 13.0, "end": 14.0, "text": "  "}]
        out = [{"start": 10.0, "end": 12.0, "text": "Xin chào", "original": "你好"}]
        done, failed, tr, translate = self._run(segs, out)
        self.assertEqual(done, [out])
        self.assertEqual(failed, [])
        self.assertEqual(tr.call_args.args[1:3], (10.0, 20.0))
        self.assertEqual([s["text"] for s in translate.call_args.args[0]], ["你好"])

    def test_nothing_heard_skips_translation(self):
        done, _, _, translate = self._run([{"start": 1.0, "end": 2.0, "text": " "}])
        self.assertEqual(done, [[]])
        translate.assert_not_called()

    def test_error_is_reported_as_failed(self):
        done, failed, _, _ = self._run(transcribe_error=RuntimeError("hỏng"))
        self.assertEqual(done, [])
        self.assertEqual(failed, ["hỏng"])


if __name__ == "__main__":
    unittest.main()
