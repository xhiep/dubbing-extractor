"""Overlay sub Việt phải tính vị trí theo kích thước video GỐC, không theo khung proxy (K-b/K1).

Lỗi cũ: ``_layout_sub_overlay`` đọc khóa ``video_h`` (không tồn tại; ``step5_export`` ghi
``video_height``) rồi rơi về kích thước khung đang phát. Khung đó là proxy 480p
(``VideoPreviewWidget._on_video_frame`` ghi đè ``_video_size``) trong khi ``subtitle_top_y/bottom_y``
là pixel video gốc, nên lề và cỡ chữ bị tính theo sai chiều cao.

Số kỳ vọng tính tay (đơn vị libass h/288, K2), sub Việt nằm GIỮA dải che 930..1000:
video 1080p, font tự động int(1080*0.030) = 32, tâm dải 965 -> margin_v =
round((1080-965)/(1080/288) - 32/2) = 15; khung hiển thị cao 360 -> 15*360/288 = 18.75px.
Nếu bị tính theo proxy 480: tâm dải nằm ngoài khung, margin_v bị kẹp về 8 -> 10px.
"""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QApplication

from src.utils.subtitle_overlay import overlay_edge_padding
from src.views.timeline_editor import TimelineEditor

FRAME_W, FRAME_H = 640, 360
PROXY = QSize(854, 480)


def _text_gap_to_bottom(editor: TimelineEditor) -> int:
    """Từ đáy khung tới đáy ô chữ (bỏ lề chừa cho viền)."""
    o = editor.sub_overlay
    return FRAME_H - (o.y() + o.height() - overlay_edge_padding(o._outline_px))


def _dispose_editor(editor: TimelineEditor, app: QApplication) -> None:
    """Nhả mọi handle vào file video trong thư mục tạm TRƯỚC khi xóa thư mục.

    Windows không xóa được file đang mở (Linux thì được, nên lỗi này chỉ lộ trên Windows):
    ``MediaPrepWorker`` là thread nền chạy ffmpeg tạo proxy (``cancel()`` chỉ đặt cờ), và
    QMediaPlayer giữ nguồn video. Phải đợi thread xong rồi ``playback.unload()``.
    """
    if editor._prep_worker:
        editor._prep_worker.cancel()
    for t in threading.enumerate():
        if t.name == "timeline-media-prep":
            t.join(timeout=30)
    editor.playback.unload()
    editor.deleteLater()
    app.processEvents()


class OverlaySourceSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _editor(self, meta: dict, probed=None) -> TimelineEditor:
        editor = TimelineEditor({})
        editor.video_widget.video_rect = lambda: QRect(0, 0, FRAME_W, FRAME_H)
        editor._render_meta = dict(meta)
        if probed is not None:
            editor._probed_video_dims = probed
        # Mô phỏng khung proxy 480p đang phát ghi đè kích thước video của widget.
        editor.video_widget._video_size = QSize(PROXY)
        editor.sub_overlay.setText("Chào mọi người nhé.")
        return editor

    def test_margin_uses_source_height_from_step5_export_keys(self):
        editor = self._editor(
            {"video_width": 1920, "video_height": 1080, "subtitle_top_y": 930, "subtitle_bottom_y": 1000}
        )
        editor._layout_sub_overlay()
        self.assertAlmostEqual(_text_gap_to_bottom(editor), 18.75, delta=1)

    def test_auto_font_size_comes_from_source_height_not_proxy(self):
        editor = self._editor(
            {"video_width": 1920, "video_height": 1080, "subtitle_top_y": 930, "subtitle_bottom_y": 1000}
        )
        editor._layout_sub_overlay()
        # font = int(1080*0.030) = 32 -> ô chữ 32*360/288 = 40px; theo proxy 480 (font 14) sẽ ra 17.5px.
        fm = QFontMetricsF(editor.sub_overlay._custom_font)
        self.assertAlmostEqual(fm.ascent() + fm.descent(), 40, delta=1.5)

    def test_probed_size_is_used_when_meta_has_no_dimensions(self):
        editor = self._editor({"subtitle_top_y": 930, "subtitle_bottom_y": 1000}, probed=(1920, 1080))
        editor._layout_sub_overlay()
        self.assertAlmostEqual(_text_gap_to_bottom(editor), 18.75, delta=1)

    def test_meta_dimensions_win_over_probed(self):
        editor = self._editor(
            {"video_width": 1920, "video_height": 1080, "subtitle_top_y": 930, "subtitle_bottom_y": 1000},
            probed=(854, 480),
        )
        editor._layout_sub_overlay()
        self.assertAlmostEqual(_text_gap_to_bottom(editor), 18.75, delta=1)

    def test_no_dimension_info_keeps_old_fallback_to_widget_size(self):
        """Không có thông tin nào về video gốc: giữ hành vi cũ (dùng kích thước widget), không crash."""
        editor = self._editor({"subtitle_top_y": 430, "subtitle_bottom_y": 470})
        editor._layout_sub_overlay()
        # src_h = 480 (widget), font 14, tâm dải 450: margin_v = round(30/(480/288) - 7) = 11 -> 11*360/288 = 13.75
        self.assertAlmostEqual(_text_gap_to_bottom(editor), 13.75, delta=1)


@unittest.skipUnless(shutil.which("ffmpeg"), "cần ffmpeg để tạo video thật")
class LoadPathSourceSizeTests(unittest.TestCase):
    """Đi qua TimelineEditor.load_path thật (project + render_meta.json + video ffmpeg thật)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _job(self, tmp, meta: dict, with_video: bool = True) -> Path:
        job = Path(tmp) if Path(tmp).name in ("a", "b") else Path(tmp) / "job"
        (job / "dub_segments").mkdir(parents=True)
        if with_video:
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=1",
                 "-pix_fmt", "yuv420p", str(job / "raw.mp4")],
                check=True,
            )
        entries = [{"id": 1, "start": 0.0, "end": 1.0, "text": "Xin chào.", "audio": "seg_0001.wav",
                    "raw_audio": "seg_0001_raw.wav", "raw_duration": 1.0, "duration": 1.0}]
        (job / "dub_timeline.json").write_text(
            json.dumps({"version": 1, "video": "raw.mp4", "entries": entries}), encoding="utf-8")
        (job / "render_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return job

    def _load(self, job: Path) -> TimelineEditor:
        editor = TimelineEditor({})
        editor.resize(1200, 720)
        editor.load_path(job / "dub_timeline.json")
        if editor._prep_worker:
            editor._prep_worker.cancel()
        return editor

    def test_load_records_probed_size_of_the_video_file(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            editor = self._load(self._job(tmp, {"subtitle_top_y": 100, "subtitle_bottom_y": 150}))
            self.assertEqual(editor._probed_video_dims, (320, 180))
            _dispose_editor(editor, self.app)

    def test_layout_after_real_load_uses_meta_height_even_if_proxy_frame_arrives(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            meta = {"video_width": 1920, "video_height": 1080, "subtitle_top_y": 930, "subtitle_bottom_y": 1000}
            editor = self._load(self._job(tmp, meta))
            editor.video_widget.video_rect = lambda: QRect(0, 0, FRAME_W, FRAME_H)
            editor.video_widget._video_size = QSize(PROXY)  # khung proxy ghi đè khi phát
            editor.sub_overlay.setText("Chào mọi người nhé.")
            editor._layout_sub_overlay()
            self.assertAlmostEqual(_text_gap_to_bottom(editor), 18.75, delta=1)
            _dispose_editor(editor, self.app)

    def test_missing_video_file_takes_size_from_meta(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            meta = {"video_width": 1080, "video_height": 1920}
            editor = self._load(self._job(tmp, meta, with_video=False))
            self.assertIsNone(editor._probed_video_dims)
            self.assertEqual(editor.video_widget.video_dimensions(), (1080, 1920))
            _dispose_editor(editor, self.app)

    def test_reload_does_not_keep_probed_size_of_previous_project(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            with_video = self._job(Path(tmp) / "a", {})
            without_video = self._job(Path(tmp) / "b", {}, with_video=False)
            editor = self._load(with_video)
            self.assertEqual(editor._probed_video_dims, (320, 180))
            editor.load_path(without_video / "dub_timeline.json")
            if editor._prep_worker:
                editor._prep_worker.cancel()
            self.assertIsNone(editor._probed_video_dims)
            _dispose_editor(editor, self.app)


if __name__ == "__main__":
    unittest.main()
