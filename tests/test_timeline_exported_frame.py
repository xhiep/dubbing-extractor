"""K5: sau khi xuất, hiện khung lấy từ CHÍNH FILE video đã ghi phụ đề."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.timeline.export import extract_video_frame
from src.timeline.model import SubtitleItem
from src.timeline.subtitles import pick_verify_time_ms
from src.views.timeline_editor import TimelineEditor

SUBS = [SubtitleItem(1, 1000, 2000, "một"), SubtitleItem(2, 4000, 6000, "hai")]


class PickVerifyTimeTests(unittest.TestCase):
    def test_keeps_playhead_when_a_subtitle_is_visible(self):
        self.assertEqual(pick_verify_time_ms(SUBS, 1500), 1500)

    def test_jumps_to_middle_of_next_subtitle(self):
        self.assertEqual(pick_verify_time_ms(SUBS, 2500), 5000)

    def test_wraps_to_first_subtitle_after_the_last_one(self):
        self.assertEqual(pick_verify_time_ms(SUBS, 9000), 1500)

    def test_ignores_blank_text_and_keeps_playhead_without_subtitles(self):
        self.assertEqual(pick_verify_time_ms([SubtitleItem(1, 1000, 2000, "  ")], 700), 700)
        self.assertEqual(pick_verify_time_ms([], 700), 700)


class ExtractVideoFrameTests(unittest.TestCase):
    def test_frame_comes_from_the_given_file_at_the_given_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "bw.mp4"
            subprocess.run([ffmpeg_cmd(), "-y", "-loglevel", "error",
                            "-f", "lavfi", "-i", "color=c=black:s=160x90:d=1",
                            "-f", "lavfi", "-i", "color=c=white:s=160x90:d=1",
                            "-filter_complex", "[0][1]concat=n=2:v=1[v]", "-map", "[v]",
                            "-pix_fmt", "yuv420p", str(video)], check=True)
            cache = Path(tmp) / "cache"
            for second, bright in ((0.5, False), (1.5, True)):
                frame = QImage(str(extract_video_frame(video, second, cache)))
                self.assertEqual(frame.width(), 160)
                self.assertEqual(frame.pixelColor(80, 45).red() > 128, bright)
            with self.assertRaises(RuntimeError):
                extract_video_frame(video, 60.0, cache)


class ExportDoneShowsFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.editor = TimelineEditor({})
        self.editor.output_dir = self.tmp

    def tearDown(self):
        if self.editor._real_frame_dialog is not None:
            self.editor._real_frame_dialog.close()
        self.editor.deleteLater()
        self._tmp.cleanup()

    def test_export_remembers_the_verify_time(self):
        video = self.tmp / "raw.mp4"
        video.write_bytes(b"x")
        self.editor.video = video
        self.editor.project = type("P", (), {"subtitles": SUBS})()
        with patch.object(self.editor, "save"), patch("src.views.timeline_editor.ExportWorker"):
            self.editor.export()
        self.assertEqual(self.editor._export_verify_ms, 1500)
        self.editor.project = None

    def test_burned_result_starts_worker_on_that_file(self):
        burned = self.tmp / "burned.mp4"
        self.editor._export_verify_ms = 5000
        with patch("src.views.timeline_editor.ExportedFrameWorker") as worker:
            self.editor._on_export_done({"dub_video": self.tmp / "d.mp4", "burned_video": burned})
        self.assertEqual(worker.call_args.args, (burned, 5.0, self.tmp / "_timeline_cache"))
        worker.return_value.start.assert_called_once()
        self.assertIn("burned.mp4", self.editor.status.text())
        self.assertTrue(self.editor.export_btn.isEnabled())

    def test_no_frame_without_burned_video(self):
        with patch("src.views.timeline_editor.ExportedFrameWorker") as worker:
            self.editor._on_export_done({"dub_video": self.tmp / "d.mp4"})
        worker.assert_not_called()

    def test_dialog_shows_image_with_its_own_title(self):
        png = self.tmp / "f.png"
        image = QImage(64, 36, QImage.Format_RGB32)
        image.fill(0)
        image.save(str(png))
        self.editor.real_frame_btn.setEnabled(False)
        self.editor._on_exported_frame_done(str(png))
        self.assertFalse(self.editor._real_frame_label.pixmap().isNull())
        self.assertIn("file đã xuất", self.editor._real_frame_dialog.windowTitle())
        self.assertFalse(self.editor.real_frame_btn.isEnabled())
        self.editor._on_real_frame_done(str(png))
        self.assertIn("Khung thật", self.editor._real_frame_dialog.windowTitle())

    def test_failure_does_not_claim_export_failed(self):
        self.editor._on_exported_frame_failed("hỏng")
        self.assertIn("Đã xuất", self.editor.status.text())
        self.assertIn("hỏng", self.editor.status.text())


if __name__ == "__main__":
    unittest.main()
