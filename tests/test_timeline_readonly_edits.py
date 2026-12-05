"""U6d-3: bản timeline dở không sửa được — CommandStack khoá, canvas không kéo thả, bảng chỉnh bị tắt."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from src.timeline.commands import CommandStack
from src.timeline.model import Clip, Project, Track, save_project
from src.utils.timeline_locator import PARTIAL_FILENAME
from src.views import timeline_editor as te
from src.views.timeline_canvas import TimelineCanvas
from src.views.timeline_editor import TimelineEditor


class FakeCommand:
    def __init__(self):
        self.applied = 0
        self.reverted = 0
        self.description = "fake"

    def apply(self):
        self.applied += 1

    def revert(self):
        self.reverted += 1


class CommandStackLockTests(unittest.TestCase):
    def test_locked_stack_ignores_execute_undo_redo(self):
        stack = CommandStack()
        done, undone = FakeCommand(), FakeCommand()
        stack.execute(done)
        stack.execute(undone)
        stack.undo()  # undone nằm ở redo_stack, done ở undo_stack
        stack.locked = True
        skipped = FakeCommand()
        stack.execute(skipped)
        self.assertEqual(skipped.applied, 0)
        self.assertIsNone(stack.undo())
        self.assertIsNone(stack.redo())
        self.assertEqual((done.reverted, undone.applied), (0, 1))
        self.assertEqual((len(stack.undo_stack), len(stack.redo_stack)), (1, 1))

    def test_unlocked_stack_still_works(self):
        stack = CommandStack()
        cmd = FakeCommand()
        stack.execute(cmd)
        self.assertEqual(cmd.applied, 1)
        self.assertIs(stack.undo(), cmd)
        self.assertIs(stack.redo(), cmd)


def make_project():
    return Project(video="", tracks=[Track("A2", "dub", [Clip(id=1, raw_audio="a.wav", start_ms=0, raw_duration_ms=4000)])])


class CanvasReadOnlyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def press_on_clip(self, canvas):
        clip = canvas.project.dub_track.clips[0]
        centre = canvas._clip_rect(clip).center()
        event = QMouseEvent(QEvent.MouseButtonPress, QPointF(centre), QPointF(centre),
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        canvas.mousePressEvent(event)

    def make_canvas(self):
        canvas = TimelineCanvas()
        canvas.resize(900, 300)
        canvas.set_project(make_project(), 4000)
        return canvas

    def test_press_on_clip_starts_a_move_when_editable(self):
        canvas = self.make_canvas()
        self.press_on_clip(canvas)
        self.assertEqual(canvas._mode, "move")

    def test_press_on_clip_only_scrubs_when_read_only(self):
        canvas = self.make_canvas()
        canvas.read_only = True
        self.press_on_clip(canvas)
        self.assertEqual(canvas._mode, "scrub")
        self.assertEqual(canvas._drag_initial, {})


class EditorLocksEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        save_project(make_project(), self.out / PARTIAL_FILENAME)
        save_project(make_project(), self.out / "dub_timeline.json")
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)
        prep = patch.object(te, "MediaPrepWorker", MagicMock())
        prep.start()
        self.addCleanup(prep.stop)

    def test_partial_locks_stack_canvas_and_inspector(self):
        e = self.editor
        e.load_path(self.out / PARTIAL_FILENAME)
        self.assertTrue(e.commands.locked)
        self.assertTrue(e.canvas.read_only)
        self.assertFalse(e.insp_scroll.isEnabled())

    def test_shortcut_delete_does_not_change_partial(self):
        e = self.editor
        e.load_path(self.out / PARTIAL_FILENAME)
        e.canvas.selected_ids = {1}
        e.delete_selected()
        self.assertEqual(len(e.project.dub_track.clips), 1)

    def test_real_timeline_unlocks_everything(self):
        e = self.editor
        e.load_path(self.out / PARTIAL_FILENAME)
        e.load_path(self.out / "dub_timeline.json")
        self.assertFalse(e.commands.locked)
        self.assertFalse(e.canvas.read_only)
        self.assertTrue(e.insp_scroll.isEnabled())
        e.canvas.selected_ids = {1}
        e.delete_selected()
        self.assertEqual(len(e.project.dub_track.clips), 0)


if __name__ == "__main__":
    unittest.main()
