"""Chuyển động giao diện (src/components/motion.py), chạy Qt offscreen."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from src.components import motion


class MotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reduce_motion_switch_turns_animation_off(self):
        with patch.dict(os.environ, {"DUBBING_REDUCE_MOTION": "1", "QT_QPA_PLATFORM": "windows"}):
            self.assertFalse(motion.motion_enabled())

    def test_indicator_lands_on_the_selected_button(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        indicator = motion.SlidingIndicator(panel)
        first, second = QPushButton("A"), QPushButton("B")
        layout.addWidget(first)
        layout.addWidget(second)
        panel.resize(200, 120)
        panel.show()
        self.app.processEvents()
        indicator.follow(second)
        self.assertTrue(indicator.isVisible())
        self.assertEqual(indicator.geometry(), second.geometry())
        panel.resize(260, 160)
        self.app.processEvents()
        indicator.resync()
        self.assertEqual(indicator.geometry(), second.geometry())
        panel.deleteLater()

    def test_fade_slide_in_is_skipped_without_motion(self):
        page = QWidget()
        page.show()
        self.assertIsNone(motion.fade_slide_in(page))  # offscreen: tắt chuyển động, không để lại hiệu ứng
        self.assertIsNone(page.graphicsEffect())
        page.deleteLater()


if __name__ == "__main__":
    unittest.main()
