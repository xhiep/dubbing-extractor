"""U5d-3: nối kế hoạch nạp lại vào tab Biên tập. Cần PySide6."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.views.timeline_editor import TimelineEditor


class LoadAfterProcessingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.editor = TimelineEditor({})
        self.addCleanup(self.editor.deleteLater)

    def folder(self, name):
        folder = self.root / name
        folder.mkdir()
        (folder / "dub_timeline.json").write_text("{}", encoding="utf-8")
        return folder

    def run_reload(self, new, current):
        self.editor.project, self.editor.path, self.editor._dirty = object(), current, True
        with patch("src.views.timeline_editor.save_project") as save, \
                patch.object(self.editor, "load_path") as load:
            loaded = self.editor.load_after_processing(str(new))
        self.editor.project = None
        return loaded, save, load

    def test_switching_project_saves_unsaved_edits_first(self):
        old, new = self.folder("cu"), self.folder("moi")
        loaded, save, load = self.run_reload(new, old / "dub_timeline.json")
        self.assertTrue(loaded)
        save.assert_called_once()
        load.assert_called_once_with(new / "dub_timeline.json")

    def test_rewritten_timeline_is_not_clobbered(self):
        same = self.folder("cung")
        loaded, save, load = self.run_reload(same, same / "dub_timeline.json")
        self.assertTrue(loaded)
        save.assert_not_called()
        load.assert_called_once()

    def test_run_without_timeline_keeps_the_editor(self):
        empty = self.root / "trong"
        empty.mkdir()
        loaded, save, load = self.run_reload(empty, None)
        self.assertFalse(loaded)
        load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
