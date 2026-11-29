import tempfile
import unittest
from pathlib import Path

from src.utils.render_preview import resolve_render_preview


class RenderPreviewTests(unittest.TestCase):
    def test_uses_clean_video_with_real_srt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            (folder / "file_sub_viet.srt").touch()
            (folder / "video_ready.mp4").touch()
            (folder / "video_sub_viet.mp4").touch()

            video, srt = resolve_render_preview(str(folder))

            self.assertEqual(video, folder / "video_ready.mp4")
            self.assertEqual(srt, folder / "file_sub_viet.srt")
