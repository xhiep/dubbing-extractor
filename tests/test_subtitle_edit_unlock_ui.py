"""U11c: tab Biên tập cho sửa phụ đề ở bản xem trước (chưa có giọng); sửa xong lồng tiếng dùng bản đã sửa.

Cần PySide6 (chạy offscreen). Tiếng Việt trong test là dữ liệu mẫu.
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.timeline.live_edits import load_edits  # noqa: E402
from src.timeline.preview_timeline import write_preview_timeline  # noqa: E402
from src.timeline.subtitle_edits import lock_subtitle_edits, take_subtitle_edits  # noqa: E402
from src.utils.timeline_locator import PARTIAL_FILENAME  # noqa: E402
from src.views.timeline_editor import TimelineEditor  # noqa: E402

SEGS = [
    {"start": 1.0, "end": 2.5, "text": "Xin chào", "original": "你好"},
    {"start": 3.0, "end": 4.5, "text": "Tạm biệt", "original": "再见"},
]


class SubtitleEditUnlockUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.partial = write_preview_timeline(self.dir, self.dir / "video_goc.mp4", SEGS)
        for target, kwargs in (
            ("src.views.timeline_editor.get_cached_proxy_path", {"return_value": None}),
            ("src.views.timeline_editor.MediaPrepWorker.start", {}),
        ):
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)

    def test_preview_subtitles_are_editable_before_the_lock(self):
        self.editor.load_path(self.partial)
        self.assertEqual(self.editor.canvas.locked_sub_ids, set())
        self.assertTrue(self.editor.sub_text_edit.isEnabled())
        self.assertTrue(self.editor.sub_start_spin.isEnabled())

    def test_editing_a_subtitle_is_stored_and_reaches_the_segments(self):
        self.editor.load_path(self.partial)
        self.editor.sub_text_edit.setPlainText("Xin chào các bạn")
        edits = load_edits(self.dir)
        self.assertEqual(edits["subtitles"]["changed"][0]["item"]["text"], "Xin chào các bạn")
        taken = take_subtitle_edits(self.dir, [dict(seg) for seg in SEGS])
        self.assertEqual([seg["text"] for seg in taken], ["Xin chào các bạn", "Tạm biệt"])
        self.assertEqual(taken[0]["original"], "你好")

    def test_subtitles_are_locked_after_the_lock_point(self):
        lock_subtitle_edits(self.dir)
        self.editor.load_path(self.partial)
        self.assertEqual(self.editor.canvas.locked_sub_ids, {1, 2})
        self.assertFalse(self.editor.sub_text_edit.isEnabled())

    def test_reload_keeps_the_edit(self):
        self.editor.load_path(self.partial)
        self.editor.sub_text_edit.setPlainText("Chào nhé")
        self.editor.load_path(write_preview_timeline(self.dir, self.dir / "video_goc.mp4", SEGS))
        self.assertEqual(self.editor.project.subtitles[0].text, "Chào nhé")


if __name__ == "__main__":
    unittest.main()
