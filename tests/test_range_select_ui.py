"""Y2e-3: Shift + kéo trên thước thời gian để chọn khoảng cho 'Nhận diện lại'."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from src.views import timeline_canvas as tc
from src.views import timeline_editor as te
from src.views.timeline_editor import TimelineEditor

RULER_Y = 10.0  # trong thước (<= RULER_HEIGHT)
TRACK_Y = float(tc.RULER_HEIGHT + 60)  # vùng track, không phải thước


class RangeSelectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.job = Path(self._tmp.name)
        (self.job / "dub_segments").mkdir()
        entries = [
            {"id": i, "start": start, "end": start + 2.0, "text": text, "audio": f"seg_{i:04d}.wav",
             "raw_audio": f"seg_{i:04d}_raw.wav", "raw_duration": 1.8, "duration": 2.0}
            for i, start, text in ((1, 0.0, "Câu một"), (2, 8.0, "Câu hai"))
        ]
        self.path = self.job / "dub_timeline.json"
        self.path.write_text(json.dumps({"version": 1, "video": "missing.mp4", "entries": entries}), encoding="utf-8")
        self.editor = TimelineEditor({})
        self.editor.load_path(self.path)
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()
        self.canvas = self.editor.canvas
        self.canvas.snap_enabled = False
        self.got: list[tuple[int, int]] = []
        self.canvas.rangeSelected.connect(lambda a, b: self.got.append((a, b)))

    def tearDown(self):
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def _mouse(self, kind, ms, y=RULER_Y, shift=False):
        x = self.canvas.ms_to_x(ms)
        pressed = kind != QEvent.MouseButtonRelease
        ev = QMouseEvent(
            kind, QPointF(x, y), QPointF(x, y), Qt.LeftButton, Qt.LeftButton if pressed else Qt.NoButton,
            Qt.ShiftModifier if shift else Qt.NoModifier,
        )
        handler = {
            QEvent.MouseButtonPress: self.canvas.mousePressEvent,
            QEvent.MouseMove: self.canvas.mouseMoveEvent,
            QEvent.MouseButtonRelease: self.canvas.mouseReleaseEvent,
        }[kind]
        handler(ev)

    def _drag(self, start_ms, end_ms, y=RULER_Y, shift=True):
        self._mouse(QEvent.MouseButtonPress, start_ms, y, shift)
        self._mouse(QEvent.MouseMove, end_ms, y, shift)
        self._mouse(QEvent.MouseButtonRelease, end_ms, y, shift)

    def _key(self, key):
        self.canvas.keyPressEvent(QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))

    def test_shift_drag_on_ruler_selects_and_announces_the_range(self):
        self._drag(3000, 6000)
        start, end = self.canvas.range_sel
        self.assertAlmostEqual(start, 3000, delta=15)
        self.assertAlmostEqual(end, 6000, delta=15)
        self.assertEqual(self.got, [self.canvas.range_sel])

    def test_dragging_backwards_gives_the_same_ordered_range(self):
        self._drag(6000, 3000)
        start, end = self.canvas.range_sel
        self.assertLess(start, end)
        self.assertAlmostEqual(start, 3000, delta=15)

    def test_plain_drag_on_ruler_only_scrubs(self):
        self._drag(3000, 6000, shift=False)
        self.assertIsNone(self.canvas.range_sel)
        self.assertEqual(self.got, [])
        self.assertAlmostEqual(self.canvas.playhead_ms, 6000, delta=15)

    def test_shift_drag_outside_the_ruler_does_not_select(self):
        self._drag(3000, 6000, y=TRACK_Y)
        self.assertIsNone(self.canvas.range_sel)
        self.assertEqual(self.got, [])

    def test_very_short_drag_selects_nothing(self):
        self._drag(3000, 3100)
        self.assertIsNone(self.canvas.range_sel)
        self.assertEqual(self.got, [])

    def test_shift_click_without_drag_clears_existing_selection(self):
        self.canvas.range_sel = (1000, 5000)
        self._mouse(QEvent.MouseButtonPress, 3000, shift=True)
        self._mouse(QEvent.MouseButtonRelease, 3000, shift=True)
        self.assertIsNone(self.canvas.range_sel)
        self.assertEqual(self.got, [])

    def test_plain_scrub_keeps_the_selection(self):
        self._drag(3000, 6000)
        kept = self.canvas.range_sel
        self._drag(1000, 2000, shift=False)
        self.assertEqual(self.canvas.range_sel, kept)

    def test_escape_clears_the_selection(self):
        self._drag(3000, 6000)
        self._key(Qt.Key_Escape)
        self.assertIsNone(self.canvas.range_sel)

    def test_snaps_to_subtitle_edge_when_enabled(self):
        self.canvas.snap_enabled = True  # sub thứ hai bắt đầu đúng 8000 ms
        self._drag(3000, 8040)
        self.assertEqual(self.canvas.range_sel[1], 8000)

    def test_selection_is_clamped_inside_the_timeline(self):
        self._drag(3000, self.canvas.duration_ms + 60_000)
        self.assertEqual(self.canvas.range_sel[1], self.canvas.duration_ms)

    def test_selection_does_not_move_the_playhead(self):
        self.canvas.set_playhead(1234)
        self._drag(3000, 6000)
        self.assertEqual(self.canvas.playhead_ms, 1234)

    # --- nối với hộp thoại / editor ---
    def test_dialog_is_prefilled_from_the_selection(self):
        self.canvas.range_sel = (489_491, 518_580)
        dlg = self.editor._build_redetect_dialog(*self.editor._redetect_suggestion())
        self.assertEqual((dlg.start_edit.text(), dlg.end_edit.text()), ("08:09.491", "08:38.580"))

    def test_without_selection_dialog_still_uses_the_gap_around_playhead(self):
        self.editor.playback.seek(4000)
        self.assertIsNone(self.canvas.range_sel)
        self.assertEqual(self.editor._redetect_suggestion(), (2000, 8000))

    def test_status_tells_the_range_and_how_to_use_it(self):
        self._drag(3000, 6000)
        text = self.editor.status.text()
        self.assertIn("Đã chọn", text)
        self.assertIn("Nhận diện lại", text)
        self.assertIn("giây", text)

    def test_selection_is_cleared_once_redetect_finishes(self):
        (self.job / "audio_giong_noi.wav").write_bytes(b"\0" * 200)
        self.canvas.range_sel = (3000, 7000)
        with patch.object(te, "RedetectWorker"):
            self.editor.redetect_range(3000, 7000)
        self.assertIsNotNone(self.canvas.range_sel)  # đang chạy: còn giữ để thấy chỗ đang nhận diện
        self.editor._on_redetect_done([])
        self.assertIsNone(self.canvas.range_sel)

    def test_failed_redetect_keeps_the_selection_for_a_retry(self):
        (self.job / "audio_giong_noi.wav").write_bytes(b"\0" * 200)
        self.canvas.range_sel = (3000, 7000)
        with patch.object(te, "RedetectWorker"):
            self.editor.redetect_range(3000, 7000)
        self.editor._on_redetect_failed("lỗi giả")
        self.assertEqual(self.canvas.range_sel, (3000, 7000))

    def test_loading_another_timeline_drops_the_selection(self):
        self.canvas.range_sel = (3000, 7000)
        self.editor.load_path(self.path)
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()
        self.assertIsNone(self.canvas.range_sel)


if __name__ == "__main__":
    unittest.main()
