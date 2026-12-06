"""Sidebar phải tô sáng đúng trang đang hiển thị, kể cả khi app tự đổi trang."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src import qt_app
from src.qt_app import PAGE_EDITOR, PAGE_LOG, PAGE_STUDIO, PAGE_VOICE, StudioWindow


class NavFollowsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch("src.qt_app.load_app_config", return_value={}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["v"]):
            self.win = StudioWindow()
        self.win.timer.stop()
        self.addCleanup(self.win.deleteLater)

    def test_initial_page_is_highlighted(self):
        self.assertEqual(self.win.nav.checkedId(), PAGE_STUDIO)

    def test_start_highlights_the_log_page(self):
        self.win.source.setText("x.mp4")
        self.win.ai_enabled.setChecked(False)
        self.win.dub.setChecked(False)
        # _start() ghi biến môi trường dịch AI: patch.dict để không lọt sang test khác.
        with patch.dict(os.environ), patch.object(qt_app, "save_app_config"), patch.object(qt_app.Worker, "start"):
            self.win._start()
        self.assertEqual(self.win.pages.currentIndex(), PAGE_LOG)
        self.assertEqual(self.win.nav.checkedId(), PAGE_LOG)

    def test_every_programmatic_switch_moves_the_highlight(self):
        for page in (PAGE_LOG, PAGE_VOICE, PAGE_EDITOR, PAGE_STUDIO):
            self.win.pages.setCurrentIndex(page)
            self.assertEqual(self.win.nav.checkedId(), page)


if __name__ == "__main__":
    unittest.main()
