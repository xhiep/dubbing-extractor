"""E1: tab Xử lý phải cuộn thay vì nén các card khi bảng review hiện ra."""
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPushButton, QScrollArea, QTableWidget

from src.qt_app import STYLESHEET, StudioWindow

SEGS = [{"start": float(i), "end": i + 0.9, "text": f"Câu số {i}."} for i in range(40)]


class StudioScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        icon_dir = Path("src/assets/icons").resolve().as_posix()
        cls.app.setStyleSheet(STYLESHEET.replace("__ICON_DIR__", icon_dir))

    def _make_window(self):
        with patch("src.qt_app.load_app_config", return_value={"enable_dub": True}), \
                patch("src.qt_app.list_voicestudio_voices", return_value=["voice-a"]):
            win = StudioWindow()
        win.timer.stop()
        win.resize(win.minimumSize())
        win.show()
        self.addCleanup(win.close)
        return win

    def test_review_table_does_not_squash_any_card(self):
        win = self._make_window()
        win._show_review_table(SEGS)
        win.continue_button.show()
        for _ in range(3):
            self.app.processEvents()
        scroll = win.studio_scroll
        self.assertIsInstance(scroll, QScrollArea)
        canvas = scroll.widget()
        self.assertGreaterEqual(canvas.height(), canvas.minimumSizeHint().height())
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        checked = 0
        for kind in (QLabel, QCheckBox, QLineEdit, QPushButton, QTableWidget):
            for widget in canvas.findChildren(kind):
                if not widget.isVisibleTo(canvas):
                    continue
                checked += 1
                with self.subTest(widget=f"{kind.__name__} {widget.objectName()}"):
                    # QTableWidget tự cuộn nên chỉ cần đủ chiều cao tối thiểu đã đặt.
                    needed = widget.minimumHeight() if kind is QTableWidget else widget.minimumSizeHint().height()
                    self.assertGreaterEqual(widget.height(), needed)
        self.assertGreater(checked, 15)


if __name__ == "__main__":
    unittest.main()
