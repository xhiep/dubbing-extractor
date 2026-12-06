"""U10: tab Biên tập nhận video sau bước tải, phụ đề sau bước nhận dạng / dịch."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src import qt_app
from src.modules import workflow
from src.qt_app import PAGE_LOG, StudioWindow
from src.timeline.model import load_project
from src.timeline.preview_timeline import write_preview_timeline
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te


class PipelinePreviewTests(unittest.TestCase):
    def run_pipeline(self, **kwargs):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        output = Path(tmp.name) / "output"
        render, temp = output / "video", Path(tmp.name) / "tmp"
        render.mkdir(parents=True)
        temp.mkdir()
        prepared = {"raw_video": str(render / "raw.mp4"), "raw_audio": "a.wav", "title": "t",
                    "out_dir": str(render), "temp_dir": str(temp)}
        self.seen = []

        def preview(path):
            project = load_project(path, backup_v1=False)[0]
            self.seen.append((project.video, [s.text for s in project.subtitles]))

        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(output) if k == "output_base_dir" else d), \
                patch.object(workflow, "_log_runtime_memory"), patch.object(workflow, "release_tts_resources"), \
                patch.object(workflow, "step1_prepare", return_value=prepared), \
                patch.object(workflow, "step2_transcribe", return_value=[{"start": 0, "end": 1, "text": "你好"}]), \
                patch.object(workflow, "step3_translate", return_value=[{"start": 0, "end": 1, "text": "Xin chào."}]), \
                patch.object(workflow, "step4_defer_cover", return_value={"final_video": str(render / "base.mp4"), "cover_meta": {}}), \
                patch.object(workflow, "step5_export", return_value=""), patch.object(workflow, "step7_dub"):
            workflow.process_video("https://example.test/v", preview_cb=preview, **kwargs)
        return render

    def test_each_step_pushes_what_it_has(self):
        self.run_pipeline(enable_dub=True)
        self.assertEqual(self.seen, [("raw.mp4", []), ("raw.mp4", ["你好"]), ("raw.mp4", ["Xin chào."]),
                                     ("base.mp4", ["Xin chào."])])

    def test_run_without_dubbing_leaves_no_partial_file(self):
        with patch.object(workflow, "step4_cover", return_value={"final_video": "x.mp4", "cover_meta": {}}):
            render = self.run_pipeline(enable_dub=False)
        self.assertEqual(len(self.seen), 4)
        self.assertFalse((render / PARTIAL_FILENAME).exists())

    def test_voiced_partial_of_a_stopped_run_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / PARTIAL_FILENAME
            target.write_text(json.dumps({"tracks": [{"clips": [{"id": 1}]}]}), encoding="utf-8")
            before = target.read_bytes()
            write_preview_timeline(Path(tmp), Path(tmp) / "v.mp4", [])
            self.assertEqual(target.read_bytes(), before)


class EditorPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_editor_shows_preview_without_leaving_the_log_page(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        for patcher in (patch.object(te, "MediaPrepWorker", MagicMock()), patch.object(qt_app, "save_app_config"),
                        patch.object(qt_app.Worker, "start")):
            patcher.start()
            self.addCleanup(patcher.stop)
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            win = StudioWindow()
        win.timer.stop()
        self.addCleanup(win.deleteLater)
        win.pages.setCurrentIndex(PAGE_LOG)
        win._run_worker({"source_input": "x"})
        path = write_preview_timeline(out, out / "v.mp4", [{"start": 0, "end": 1, "text": "Xin chào."}])
        win.worker.partial.emit(str(path), 0, 0)
        self.assertEqual([s.text for s in win.timeline_editor.project.subtitles], ["Xin chào."])
        self.assertEqual(win.pages.currentIndex(), PAGE_LOG)
        self.assertFalse(win.timeline_editor.export_btn.isEnabled())
        self.assertNotIn("0/0", win.timeline_editor.status.text() + win.status.text())


if __name__ == "__main__":
    unittest.main()
