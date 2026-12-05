"""Overlay sub Việt trong tab Chỉnh lồng tiếng không được xuống dòng khi chữ còn vừa khung.

Hồi quy cho lỗi g5 (PROGRESS.md mục K-g): QLabel wordWrap + adjustSize() chọn bề rộng
theo tỉ lệ khung nên câu 15 ký tự cũng bị chẻ 2 dòng dù khung còn dư chỗ.
"""
import unittest

from PySide6.QtCore import QRect
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QWidget

from src.utils.subtitle_overlay import WRAP_SAFETY_PX, overlay_edge_padding
from src.views.timeline_editor import SubtitleOverlayLabel, TimelineEditor

SHORT = "Chào mọi người nhé."
MEDIUM = "Hôm nay mình sẽ nấu món canh chua cá cho cả nhà."
LONG = "Hôm nay mình sẽ nấu món canh chua cá thật ngon cho cả nhà ăn nhé."


def _line_count(label: SubtitleOverlayLabel) -> int:
    fm = QFontMetrics(label._custom_font or label.font())
    pad = overlay_edge_padding(label._outline_px)
    return round((label.height() - 2 * pad) / fm.lineSpacing())


class OverlayLabelFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _label(self, text: str, px: int = 22) -> SubtitleOverlayLabel:
        self._parent = QWidget()
        self._parent.resize(800, 450)
        label = SubtitleOverlayLabel(text, self._parent)
        label.setWordWrap(True)
        font = QFont("Arial")
        font.setPixelSize(px)
        font.setBold(True)
        label.set_overlay_font(font)
        label._outline_px = 2
        return label

    def test_short_sentence_is_one_line_and_hugs_the_text(self):
        label = self._label(SHORT)
        label.fit_to_width(563)
        fm = QFontMetrics(label._custom_font)
        pad = overlay_edge_padding(label._outline_px)
        self.assertEqual(_line_count(label), 1)
        self.assertGreaterEqual(label.width(), fm.horizontalAdvance(SHORT) + 2 * pad)
        self.assertLessEqual(label.width(), fm.horizontalAdvance(SHORT) + 2 * pad + WRAP_SAFETY_PX + 1)
        self.assertLess(label.width(), 563)

    def test_medium_sentence_that_fits_the_frame_stays_on_one_line(self):
        label = self._label(MEDIUM)
        fm = QFontMetrics(label._custom_font)
        # Điều kiện của ca này: chữ thật sự vừa trong khung (nếu không thì test vô nghĩa).
        self.assertLess(fm.horizontalAdvance(MEDIUM), 563 - 2 * overlay_edge_padding(2))
        label.fit_to_width(563)
        self.assertEqual(_line_count(label), 1)

    def test_long_sentence_is_capped_and_wraps_into_two_lines(self):
        label = self._label(LONG)
        fm = QFontMetrics(label._custom_font)
        self.assertGreater(fm.horizontalAdvance(LONG), 563)
        label.fit_to_width(563)
        self.assertEqual(label.width(), 563)
        self.assertEqual(_line_count(label), 2)

    def test_explicit_newline_gives_two_lines_each_short(self):
        label = self._label("Chào mọi người nhé.\nHôm nay mình nấu canh chua.")
        label.fit_to_width(563)
        self.assertEqual(_line_count(label), 2)
        self.assertLess(label.width(), 563)

    def test_no_early_wrap_across_font_sizes(self):
        """Cắt phần lẻ của advance từng làm ngắt oan ~49% ca (đo 401/816); quét nhiều cỡ chữ để khóa."""
        for px in range(10, 61):
            for text in (SHORT, MEDIUM):
                with self.subTest(px=px, text=text[:12]):
                    label = self._label(text, px=px)
                    fm = QFontMetrics(label._custom_font)
                    cap = fm.horizontalAdvance(text) + 200  # khung luôn dư chỗ
                    label.fit_to_width(cap)
                    self.assertEqual(_line_count(label), 1)

    def test_empty_text_gets_a_positive_size(self):
        label = self._label("")
        label.fit_to_width(563)
        self.assertGreater(label.width(), 0)
        self.assertGreater(label.height(), 0)


class EditorLayoutOverlayTests(unittest.TestCase):
    """Đi qua TimelineEditor._layout_sub_overlay thật, chỉ giả kích thước khung video."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _editor(self, frame_w: int, frame_h: int) -> TimelineEditor:
        editor = TimelineEditor({})
        editor.video_widget.video_rect = lambda: QRect(0, 0, frame_w, frame_h)
        return editor

    def test_short_sentence_not_wrapped_in_real_layout(self):
        editor = self._editor(640, 360)
        editor.sub_overlay.setText(SHORT)
        editor._layout_sub_overlay()
        self.assertEqual(_line_count(editor.sub_overlay), 1)

    def test_sentence_that_fits_libass_width_not_wrapped_in_real_layout(self):
        for frame_w, frame_h in ((640, 360), (800, 450), (360, 640)):
            with self.subTest(frame=(frame_w, frame_h)):
                editor = self._editor(frame_w, frame_h)
                editor.sub_overlay.setText(MEDIUM)
                editor._layout_sub_overlay()
                fm = QFontMetrics(editor.sub_overlay._custom_font)
                pad = overlay_edge_padding(editor.sub_overlay._outline_px)
                # Trần dòng = bề rộng chữ của libass (lề trái/phải 10/384), cộng lề chừa cho viền.
                text_width = int(frame_w * 364 / 384)
                fits = fm.horizontalAdvance(MEDIUM) + WRAP_SAFETY_PX <= text_width
                if fits:
                    self.assertEqual(_line_count(editor.sub_overlay), 1)
                self.assertLessEqual(editor.sub_overlay.width(), text_width + 2 * pad)

    def test_overlay_is_centered_and_stays_inside_frame(self):
        editor = self._editor(640, 360)
        editor.sub_overlay.setText(LONG)
        editor._layout_sub_overlay()
        o = editor.sub_overlay
        self.assertGreaterEqual(o.x(), 0)
        self.assertLessEqual(o.x() + o.width(), 640)
        self.assertLessEqual(o.y() + o.height(), 360)
        self.assertLessEqual(abs((o.x() + o.width() / 2) - 320), 1)


if __name__ == "__main__":
    unittest.main()
