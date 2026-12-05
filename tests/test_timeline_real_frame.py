"""K4: 'Khung thật (FFmpeg)' trong tab Chỉnh phải giống khung của file xuất."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.modules.video_processing import subtitle_burner as burner
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.timeline.export import render_export_preview_frame
from src.views.timeline_editor import TimelineEditor
from src.modules.transcription.srt_generator import write_srt

TEXT = "Hôm nay mình sẽ nấu món canh chua cá thật ngon cho cả nhà ăn nhé."
STYLE = dict(font_scale=1.0, font_size_override=20, margin_offset=24)


def _gray(path: Path) -> bytes:
    return subprocess.run([ffmpeg_cmd(), "-loglevel", "error", "-i", str(path), "-frames:v", "1",
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout


def _differing(a: bytes, b: bytes) -> int:
    return sum(1 for x, y in zip(a, b) if abs(x - y) > 48)


class RealFrameRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not burner._check_libass():
            raise unittest.SkipTest("cần ffmpeg có libass")
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp = Path(cls._tmp.name)
        cls.video = cls.tmp / "black.mp4"
        subprocess.run([ffmpeg_cmd(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=640x360:d=2", "-pix_fmt", "yuv420p", str(cls.video)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_frame_matches_exported_video(self):
        srt, out = self.tmp / "full.srt", self.tmp / "burned.mp4"
        write_srt([{"start": 0.0, "end": 2.0, "text": TEXT}], srt)
        with patch.object(burner, "_has_nvenc", return_value=False):
            burner.burn_subtitle(self.video, srt, out, None, None, **STYLE)
        frame = render_export_preview_frame(self.video, 1.0, TEXT, self.tmp / "cache", True, {}, **STYLE)
        exported, shown = _gray(out), _gray(frame)
        text_pixels = sum(1 for v in exported if v > 128)
        self.assertGreater(text_pixels, 200)
        self.assertEqual(len(shown), len(exported))
        self.assertLess(_differing(shown, exported), text_pixels * 0.05)

    def test_no_text_when_burn_is_off_or_no_subtitle(self):
        for burn, text in ((False, TEXT), (True, "")):
            frame = render_export_preview_frame(self.video, 1.0, text, self.tmp / "cache", burn, {}, **STYLE)
            self.assertEqual(sum(1 for v in _gray(frame) if v > 128), 0)

    def test_time_past_end_raises_instead_of_showing_a_stale_frame(self):
        render_export_preview_frame(self.video, 1.0, TEXT, self.tmp / "cache", True, {}, **STYLE)
        with self.assertRaises(RuntimeError):
            render_export_preview_frame(self.video, 60.0, TEXT, self.tmp / "cache", True, {}, **STYLE)


class RealFrameButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_button_passes_current_settings_and_shows_the_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "raw.mp4"
            video.write_bytes(b"x")
            editor = TimelineEditor({"burn_sub": True})
            editor.project = type("P", (), {"subtitles": []})()
            editor.output_dir, editor.video = Path(tmp), video
            editor.set_subtitle_style(font_size=30, margin_px=16)
            with patch("src.views.timeline_editor.subtitle_at", return_value="Xin chào"), \
                    patch("src.views.timeline_editor.RealFrameWorker") as worker:
                editor.real_frame_btn.click()
            args = worker.call_args.args
            self.assertEqual(args[0], video)
            self.assertEqual(args[2], "Xin chào")
            self.assertIs(args[4], True)
            self.assertEqual(worker.call_args.kwargs["font_size_override"], 30)
            self.assertEqual(worker.call_args.kwargs["margin_offset"], 16)
            self.assertFalse(editor.real_frame_btn.isEnabled())

            from PySide6.QtGui import QImage
            png = Path(tmp) / "f.png"
            image = QImage(64, 36, QImage.Format_RGB32)
            image.fill(0)
            image.save(str(png))
            editor._on_real_frame_done(str(png))
            self.assertTrue(editor.real_frame_btn.isEnabled())
            self.assertFalse(editor._real_frame_label.pixmap().isNull())
            editor._real_frame_dialog.close()
            editor.project = None
            editor.deleteLater()

    def test_failure_reenables_button(self):
        editor = TimelineEditor({})
        editor.real_frame_btn.setEnabled(False)
        editor._on_real_frame_failed("hỏng")
        self.assertTrue(editor.real_frame_btn.isEnabled())
        self.assertIn("hỏng", editor.status.text())
        editor.deleteLater()


if __name__ == "__main__":
    unittest.main()
