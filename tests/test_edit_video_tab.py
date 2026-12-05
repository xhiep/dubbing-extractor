"""L2: tab 'Xem trước' được gộp vào tab 'Biên tập video'."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.qt_app import PAGE_EDITOR, PAGE_LOG, StudioWindow


class EditVideoTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp = Path(self._tmp.name)
        self.windows = []

    def tearDown(self):
        for win in self.windows:
            win.close()
            win.deleteLater()
        self._tmp.cleanup()

    def _window(self, config=None):
        with patch("src.qt_app.load_app_config", return_value=dict(config or {})), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            win = StudioWindow()
        win.timer.stop()
        self.windows.append(win)
        return win

    def test_menu_has_one_merged_tab(self):
        win = self._window()
        labels = [win.nav.button(i).text() for i in range(len(win.nav.buttons()))]
        self.assertEqual(len(labels), 4)
        self.assertEqual(win.pages.count(), 4)
        self.assertTrue(labels[PAGE_EDITOR].startswith("Biên tập video"))
        self.assertFalse(any(label.startswith("Xem trước") for label in labels))
        self.assertIs(win.pages.widget(PAGE_EDITOR), win.timeline_editor)
        self.assertTrue(labels[PAGE_LOG].startswith("Nhật ký"))

    def test_settings_live_in_the_editor_side_column(self):
        win = self._window()
        body = win.timeline_editor.insp_scroll.widget()
        for widget in (win.preview_font_scale, win.preview_chars, win.preview_band_bottom,
                       win.preview_band_height, win.preview_power, win.preview_sub_offset,
                       win.preview_timing_scale, win.open_preview_button, win.editor_output_button):
            self.assertTrue(body.isAncestorOf(widget), widget)
        self.assertEqual(win.editor_output_button.text().strip(), "Mở thư mục output")

    def test_output_button_opens_the_output_folder(self):
        with patch.object(StudioWindow, "_open_output") as opened:
            win = self._window()
            win.editor_output_button.click()
        opened.assert_called_once()

    def test_no_ffmpeg_preview_while_the_preview_window_is_closed(self):
        from PySide6.QtTest import QTest

        with patch.object(StudioWindow, "_load_preview") as load, \
                patch("src.qt_app.render_local_preview_composite") as render:
            win = self._window()
            QTest.qWait(350)
            win.preview_video = str(self.tmp / "video_ready.mp4")
            win.preview_power.setValue(7)
            win.preview_margin.setValue(-8)
        load.assert_not_called()
        render.assert_not_called()

    def test_video_without_dubbing_can_still_preview_cover_and_srt(self):
        out = self.tmp / "render"
        out.mkdir()
        subprocess.run([ffmpeg_cmd(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=gray:s=640x360:d=2", "-pix_fmt", "yuv420p", str(out / "video_ready.mp4")], check=True)
        (out / "file_sub_viet.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chào\n", encoding="utf-8")
        win = self._window({"last_render_dir": str(out)})
        win.pages.setCurrentIndex(PAGE_EDITOR)
        self.assertIsNone(win.timeline_editor.project)
        win.open_preview_button.click()
        self.assertTrue(win.preview_dialog.isVisible())
        self.assertFalse(win.preview_image.pixmap().isNull())
        self.assertIn("Xin chào", win.preview_text.toPlainText())

        # Mở lại không được nạp đè phần SRT đang sửa dở.
        win.preview_text.setPlainText("1\n00:00:00,000 --> 00:00:02,000\nĐang sửa dở\n")
        win.preview_dialog.close()
        win.open_preview_button.click()
        self.assertIn("Đang sửa dở", win.preview_text.toPlainText())

        # Render mới (thư mục khác) thì phải nạp lại.
        newer = self.tmp / "render2"
        shutil.copytree(out, newer)
        win.config["last_render_dir"] = str(newer)
        win.preview_dialog.close()
        win.open_preview_button.click()
        self.assertEqual(Path(win.preview_video).parent, newer)
        self.assertIn("Xin chào", win.preview_text.toPlainText())


if __name__ == "__main__":
    unittest.main()
