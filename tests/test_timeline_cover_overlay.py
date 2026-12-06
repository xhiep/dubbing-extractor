"""U5c-3: khung xem trực tiếp phủ vùng sẽ che lúc Xuất. Cần PySide6."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import VideoPreviewWidget

REGIONS = [("blackbar", (0, 252, 640, 72)), ("top_box", (320, 0, 160, 36))]


class CoverOverlayPaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = VideoPreviewWidget()
        self.widget.resize(640, 360)
        self.widget.set_video_dimensions(640, 360)
        frame = QImage(640, 360, QImage.Format_RGB32)
        frame.fill(QColor(200, 40, 40))
        self.widget._frame_image = frame
        self.addCleanup(self.widget.deleteLater)

    def red(self, x, y):
        return self.widget.grab().toImage().pixelColor(x, y).red()

    def test_regions_are_painted_where_export_covers(self):
        self.widget.set_cover_regions(REGIONS, (640, 360))
        self.assertLess(self.red(100, 290), 20)   # trong dải che
        self.assertLess(self.red(330, 20), 20)    # trong ô đen
        self.assertGreater(self.red(100, 100), 180)  # ngoài vùng che

    def test_empty_list_removes_the_overlay(self):
        self.widget.set_cover_regions(REGIONS, (640, 360))
        self.widget.set_cover_regions([], (0, 0))
        self.assertGreater(self.red(100, 290), 180)


if __name__ == "__main__":
    unittest.main()
