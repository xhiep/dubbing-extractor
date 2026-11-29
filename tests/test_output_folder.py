import tempfile
import unittest
from pathlib import Path

from src.utils.output_folder import resolve_output_folder


class OutputFolderTests(unittest.TestCase):
    def test_prefers_existing_render_then_falls_back_to_output_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            render = root / "render"
            render.mkdir()

            self.assertEqual(resolve_output_folder(str(render), "output", root), render)
            self.assertEqual(resolve_output_folder("missing", "output", root), root / "output")
