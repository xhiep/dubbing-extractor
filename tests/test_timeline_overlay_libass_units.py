"""Overlay sub Việt trong tab Chỉnh lồng tiếng phải theo đơn vị libass h/288 như video xuất (K2b).

Khung hiển thị 640x360 -> 1 đơn vị libass = 360/288 = 1.25px. Mọi số kỳ vọng dưới đây tính tay.
"""
import unittest

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from src.utils.subtitle_overlay import overlay_edge_padding
from src.views.timeline_editor import TimelineEditor

FRAME_W, FRAME_H = 640, 360
SHORT = "Chào mọi người nhé."
LONG = "Hôm nay mình sẽ hướng dẫn cả nhà cách nấu một nồi nước dùng thật ngọt mà không cần bột ngọt."
META_1080 = {"video_width": 1920, "video_height": 1080}


class OverlayLibassUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _editor(self, meta=META_1080, text=SHORT, top=0, **style) -> TimelineEditor:
        editor = TimelineEditor({})
        editor.video_widget.video_rect = lambda: QRect(0, top, FRAME_W, FRAME_H)
        editor._render_meta = dict(meta)
        editor.sub_overlay.setText(text)
        if style:
            editor.set_subtitle_style(**style)
        editor._layout_sub_overlay()
        return editor

    @staticmethod
    def _gap(editor, top=0) -> int:
        """Từ đáy vùng video tới đáy ô chữ (không tính lề chừa cho viền)."""
        o = editor.sub_overlay
        return top + FRAME_H - (o.y() + o.height() - overlay_edge_padding(o._outline_px))

    @staticmethod
    def _cell(editor) -> float:
        fm = QFontMetricsF(editor.sub_overlay._custom_font)
        return fm.ascent() + fm.descent()

    def test_auto_style_without_detected_subtitle_matches_export_formula(self):
        # 1080p: margin_v = int(1080*0.035) = 37 -> 46.25px; font = int(1080*0.030) = 32 -> ô chữ 40px
        editor = self._editor()
        self.assertAlmostEqual(self._gap(editor), 46.25, delta=1)
        self.assertAlmostEqual(self._cell(editor), 40, delta=1.5)

    def test_manual_font_size_is_in_libass_units(self):
        editor = self._editor(font_size=24)
        self.assertAlmostEqual(self._cell(editor), 30, delta=1.5)

    def test_margin_offset_moves_by_libass_units(self):
        base = self._gap(self._editor())
        raised = self._gap(self._editor(margin_px=20))
        self.assertAlmostEqual(raised - base, 25, delta=1)

    def test_video_rect_offset_is_respected(self):
        editor = self._editor(top=40)
        self.assertAlmostEqual(self._gap(editor, top=40), 46.25, delta=1)

    def test_long_line_wraps_at_libass_text_width(self):
        editor = self._editor(text=LONG)
        o = editor.sub_overlay
        inner = o.width() - 2 * overlay_edge_padding(o._outline_px)
        self.assertEqual(inner, int(FRAME_W * 364 / 384))

    def test_outline_follows_scale(self):
        self.assertEqual(self._editor().sub_overlay._outline_px, 2)  # round(2 * 1.25) = 2

    def test_text_pushed_above_the_frame_is_not_painted(self):
        # margin_v tối đa = int(1080*0.45) = 486 đơn vị > 288: libass đẩy chữ ra ngoài khung.
        editor = self._editor(top=100, margin_px=600)
        o = editor.sub_overlay
        self.assertLess(o.y() + o.height(), 100)
        image = QImage(o.size(), QImage.Format_RGB32)
        image.fill(QColor("black"))
        o.render(image, QPoint(), QRegion(), QWidget.DrawChildren)
        self.assertFalse(any(
            image.pixelColor(x, y) != QColor("black")
            for y in range(image.height()) for x in range(image.width())
        ))


if __name__ == "__main__":
    unittest.main()
