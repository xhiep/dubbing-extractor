"""Z4c: tab Biên tập chọn đúng nguồn hình/tốc độ khi nạp timeline (FFmpeg thật, Qt offscreen)."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.timeline.model import Project, save_project
from src.views.timeline_editor import TimelineEditor


def _make_video(path: Path, seconds: int) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=10:duration={seconds}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


class EditorVideoPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.job = Path(self._tmp.name)
        (self.job / "dub_segments").mkdir()
        _make_video(self.job / "video_nen.mp4", 4)
        _make_video(self.job / "video_goc.mp4", 12)
        entries = [{"id": 1, "start": 0.0, "end": 1.0, "text": "Câu một", "audio": "seg_0001.wav",
                    "raw_audio": "seg_0001_raw.wav", "raw_duration": 0.9, "duration": 1.0}]
        self.path = self.job / "dub_timeline.json"
        self.path.write_text(json.dumps({"version": 1, "video": "video_nen.mp4", "entries": entries}), encoding="utf-8")
        self.editor = TimelineEditor({})

    def tearDown(self):
        self.editor._autosave_timer.stop()
        self.editor.playback.stop()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def _load(self, speed):
        self.editor.load_path(self.path)
        project: Project = self.editor.project
        project.video_speed = speed
        save_project(project, self.path)
        self.editor.load_path(self.path)
        if self.editor._prep_worker:
            self.editor._prep_worker.cancel()

    def test_no_override_is_unchanged(self):
        self._load(None)
        self.assertFalse(self.editor._video_plan.overridden)
        self.assertEqual(self.editor.playback.video_speed, 1.0)
        self.assertEqual(self.editor._prep_worker.video_path.name, "video_nen.mp4")
        self.assertIsNone(self.editor._prep_worker.video_speed)
        self.assertEqual(self.editor._prep_worker.scene_speed, 1.0)
        self.assertAlmostEqual(self.editor.duration_ms, 4000, delta=300)

    def test_override_uses_original_speed_and_duration(self):
        self._load(2.0)
        self.assertTrue(self.editor._video_plan.overridden)
        self.assertEqual(self.editor.playback.video_speed, 2.0)
        self.assertEqual(self.editor.playback.current_source.name, "video_goc.mp4")
        self.assertEqual(self.editor._prep_worker.video_path.name, "video_goc.mp4")
        self.assertEqual(self.editor._prep_worker.video_speed, 2.0)
        self.assertEqual(self.editor._prep_worker.scene_speed, 2.0)
        self.assertAlmostEqual(self.editor.duration_ms, 6000, delta=300)  # 12s / 2

    def test_proxy_reload_keeps_speed(self):
        self._load(2.0)
        proxy = self.job / "proxy_test.mp4"
        _make_video(proxy, 3)
        self.editor._on_media_ready({"proxy": proxy})
        self.assertEqual(self.editor.playback.current_source.name, "proxy_test.mp4")
        self.assertEqual(self.editor.playback.video_speed, 2.0)

    def test_override_one_still_plays_original(self):
        self._load(1.0)
        self.assertEqual(self.editor.playback.current_source.name, "video_goc.mp4")
        self.assertAlmostEqual(self.editor.duration_ms, 12000, delta=300)

    def test_missing_original_keeps_baked_video_and_does_not_stretch(self):
        (self.job / "video_goc.mp4").unlink()
        self._load(2.0)
        self.assertEqual(self.editor._video_plan.reason, "missing_original")
        self.assertEqual(self.editor.playback.video_speed, 1.0)
        self.assertEqual(self.editor._prep_worker.video_path.name, "video_nen.mp4")
        self.assertIsNone(self.editor._prep_worker.video_speed)  # không co giãn stem khi hình không đổi
        self.assertAlmostEqual(self.editor.duration_ms, 4000, delta=300)


if __name__ == "__main__":
    unittest.main()
