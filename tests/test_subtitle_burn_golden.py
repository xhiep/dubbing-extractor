"""Golden (K6): sub trong video xuất bằng ffmpeg/libass thật phải trùng hàm hình học và overlay Qt.

So pixel chữ trắng trên nền đen. Cần ffmpeg có libass và font Arial hoặc Liberation Sans
(cùng số đo với Arial); thiếu thì skip.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetricsF, QImage, QPainterPath, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from src.modules.transcription.srt_generator import write_srt
from src.modules.video_processing import subtitle_burner as burner
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd
from src.views.timeline_editor import TimelineEditor

RESOLUTIONS = ((1920, 1080), (1280, 720), (1080, 1920))
MARGIN_OFFSETS = (-20, 0, 60)
FONT_SIZE = 20  # đủ nhỏ để chữ mẫu nằm trên một dòng cả ở video dọc
WORD = "HELLO"  # không có nét thòng/dấu
SENTENCE = "Hôm nay mình sẽ nấu món canh chua cá thật ngon cho cả nhà ăn nhé."


def _glyph_metrics(text: str):
    """(đáy ô chữ -> đáy nét, chiều cao nét) theo tỉ lệ ô chữ, đọc từ font đậm đang có trên máy.

    Arial (Windows) và Liberation Sans (Linux) trùng bề rộng chữ nhưng KHÔNG trùng hình nét,
    nên không được ghi cứng số đo của một font.
    """
    font = QFont("Arial")
    font.setBold(True)
    font.setPixelSize(1000)
    font.setHintingPreference(QFont.PreferNoHinting)
    metrics = QFontMetricsF(font)
    path = QPainterPath()
    path.addText(0, 0, font, text)  # gốc tại đường chân chữ, y dương đi xuống
    ink = path.boundingRect()
    cell = metrics.ascent() + metrics.descent()
    return (metrics.descent() - ink.bottom()) / cell, ink.height() / cell


def _gray_bbox(width: int, height: int, data: bytes):
    """(left, top, right, bottom) của các pixel sáng; None nếu không có."""
    left, top, right, bottom = width, height, 0, 0
    bright = bytes(1 if value > 128 else 0 for value in range(256))
    for y in range(height):
        row = data[y * width:(y + 1) * width].translate(bright)
        first = row.find(1)
        if first < 0:
            continue
        left, right = min(left, first), max(right, row.rfind(1) + 1)
        top, bottom = min(top, y), y + 1
    return (left, top, right, bottom) if bottom else None


class BurnGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        font = QFont("Arial")
        font.setBold(True)
        if QFontInfo(font).family() not in ("Arial", "Liberation Sans"):
            raise unittest.SkipTest("không có Arial/Liberation Sans")
        if not burner._check_libass():
            raise unittest.SkipTest("cần ffmpeg có libass")
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp = Path(cls._tmp.name)
        cls.sources = {}
        for width, height in RESOLUTIONS:
            path = cls.tmp / f"black_{width}x{height}.mp4"
            subprocess.run([ffmpeg_cmd(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"color=c=black:s={width}x{height}:d=0.2", "-pix_fmt", "yuv420p", str(path)],
                           check=True)
            cls.sources[(width, height)] = path

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _burned_bbox(self, size, text, font_size, margin_offset, bottom_y=None):
        """Đốt sub bằng chính ``burn_subtitle`` rồi đo pixel khung đầu của file xuất."""
        srt, out = self.tmp / "sub.srt", self.tmp / "out.mp4"
        srt.write_text(f"1\n00:00:00,000 --> 00:00:05,000\n{text}\n", encoding="utf-8")
        with patch.object(burner, "_has_nvenc", return_value=False):
            burner.burn_subtitle(self.sources[size], srt, out, None, bottom_y,
                                 font_size_override=font_size, margin_offset=margin_offset)
        raw = subprocess.run([ffmpeg_cmd(), "-loglevel", "error", "-i", str(out), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        return _gray_bbox(size[0], size[1], raw)

    def _overlay_bbox(self, size, text, font_size, margin_offset, bottom_y=None, through_editor=False):
        """Vẽ overlay thật của tab Chỉnh lồng tiếng trên khung đúng bằng kích thước video."""
        width, height = size
        editor = TimelineEditor({})
        editor.video_widget.video_rect = lambda: QRect(0, 0, width, height)
        editor._render_meta = {"video_width": width, "video_height": height, "subtitle_bottom_y": bottom_y}
        editor.set_subtitle_style(font_size=font_size, margin_px=margin_offset)
        if through_editor:  # đúng đường tab Chỉnh nạp chữ lên overlay
            editor.project = object()
            with patch("src.views.timeline_editor.subtitle_at", return_value=text):
                editor.project = type("P", (), {"subtitles": []})()
                editor._update_sub_overlay(0)
            editor.project = None
        else:
            editor.sub_overlay.setText(text)
        editor._layout_sub_overlay()
        label = editor.sub_overlay
        image = QImage(label.size(), QImage.Format_RGB32)
        image.fill(QColor("black"))
        label.render(image, QPoint(), QRegion(), QWidget.DrawChildren)
        gray = image.convertToFormat(QImage.Format_Grayscale8)
        data = bytes(gray.constBits())
        stride = gray.bytesPerLine()
        data = b"".join(data[y * stride:y * stride + gray.width()] for y in range(gray.height()))
        left, top, right, bottom = _gray_bbox(gray.width(), gray.height(), data)
        editor.deleteLater()
        return left + label.x(), top + label.y(), right + label.x(), bottom + label.y()

    def _view(self, size, font_size, margin_offset, bottom_y=None):
        layout = burner.compute_subtitle_layout(
            size[1], None, bottom_y, font_size_override=font_size, margin_offset=margin_offset)
        return burner.project_layout_to_frame(layout, *size)

    def test_export_matches_shared_geometry(self):
        ink_gap, ink_height = _glyph_metrics(WORD)
        for size in RESOLUTIONS:
            for offset in MARGIN_OFFSETS:
                with self.subTest(size=size, offset=offset):
                    view = self._view(size, FONT_SIZE, offset)
                    _, top, _, bottom = self._burned_bbox(size, WORD, FONT_SIZE, offset)
                    cell = view["font_cell_px"]
                    expected_bottom = size[1] - view["margin_bottom_px"] - cell * ink_gap
                    self.assertAlmostEqual(bottom, expected_bottom, delta=2)
                    self.assertAlmostEqual(bottom - top, cell * ink_height, delta=max(2, cell * 0.02))

    def test_overlay_matches_export(self):
        for size in RESOLUTIONS:
            for offset in MARGIN_OFFSETS:
                with self.subTest(size=size, offset=offset):
                    burned = self._burned_bbox(size, WORD, FONT_SIZE, offset)
                    overlay = self._overlay_bbox(size, WORD, FONT_SIZE, offset)
                    tolerance = max(3, size[1] * 0.004)
                    for name, exported, shown in zip(("left", "top", "right", "bottom"), burned, overlay):
                        self.assertAlmostEqual(shown, exported, delta=tolerance, msg=name)

    def test_overlay_matches_export_with_detected_original_subtitle(self):
        for size in RESOLUTIONS:
            with self.subTest(size=size):
                bottom_y = int(size[1] * 0.93)
                burned = self._burned_bbox(size, WORD, FONT_SIZE, 0, bottom_y=bottom_y)
                overlay = self._overlay_bbox(size, WORD, FONT_SIZE, 0, bottom_y=bottom_y)
                self.assertAlmostEqual(overlay[3], burned[3], delta=max(3, size[1] * 0.004))

    def test_long_sentence_wraps_into_the_same_number_of_lines(self):
        for size in RESOLUTIONS:
            for font_size in (0, 12):  # 0 = cỡ tự động
                with self.subTest(size=size, font_size=font_size):
                    cell = self._view(size, font_size, 0)["font_cell_px"]
                    burned = self._burned_bbox(size, SENTENCE, font_size, 0)
                    overlay = self._overlay_bbox(size, SENTENCE, font_size, 0)
                    lines_burned = round((burned[3] - burned[1]) / cell)
                    lines_overlay = round((overlay[3] - overlay[1]) / cell)
                    self.assertEqual(lines_overlay, lines_burned)

    def test_overlay_breaks_lines_like_the_exported_srt(self):
        """Video xuất đi qua write_srt (ngắt ở 45 ký tự); overlay phải ngắt giống vậy."""
        for size in RESOLUTIONS:
            with self.subTest(size=size):
                srt = self.tmp / "written.srt"
                write_srt([{"start": 0.0, "end": 5.0, "text": SENTENCE}], srt)
                text = srt.read_text(encoding="utf-8").split("\n", 2)[2].strip()
                cell = self._view(size, 12, 0)["font_cell_px"]
                burned = self._burned_bbox(size, text, 12, 0)
                overlay = self._overlay_bbox(size, SENTENCE, 12, 0, through_editor=True)
                self.assertEqual(round((overlay[3] - overlay[1]) / cell), round((burned[3] - burned[1]) / cell))
                # Video dọc: libass còn tự ngắt thêm và chia đều các dòng, Qt nhồi đầy từng dòng,
                # nên chỉ so được bề rộng ở khổ ngang (khác biệt đã ghi trong PROGRESS.md).
                if size[0] > size[1]:
                    self.assertAlmostEqual(overlay[2] - overlay[0], burned[2] - burned[0], delta=size[0] * 0.02)


if __name__ == "__main__":
    unittest.main()
