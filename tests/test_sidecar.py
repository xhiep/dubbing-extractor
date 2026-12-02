import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.sidecar import SidecarServer


class SidecarTests(unittest.TestCase):
    def test_ping_and_unknown_method(self):
        buf = io.StringIO()
        srv = SidecarServer(out_stream=buf)
        self.assertEqual(srv.handle_request({"id": 1, "method": "ping"}), {"id": 1, "ok": True, "result": {"status": "ok"}})
        bad = srv.handle_request({"id": 2, "method": "missing_op"})
        self.assertFalse(bad["ok"])
        self.assertIn("Unknown sidecar method", bad["error"])

    def test_timeline_load_save_autofit_and_clip_prepare(self):
        buf = io.StringIO()
        srv = SidecarServer(out_stream=buf)
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            (job / "dub_segments").mkdir(parents=True)
            v1 = {
                "version": 1,
                "video": "missing.mp4",
                "entries": [{
                    "id": 1, "start": 0.5, "end": 1.5, "text": "Xin chào",
                    "audio": "seg_0001.wav", "raw_audio": "seg_0001_raw.wav",
                    "raw_duration": 1.3, "duration": 1.0,
                }],
            }
            tp = job / "dub_timeline.json"
            tp.write_text(json.dumps(v1), encoding="utf-8")

            loaded = srv.handle_request({"id": 3, "method": "timeline_load", "params": {"path": str(tp)}})
            self.assertTrue(loaded["ok"])
            res = loaded["result"]
            self.assertTrue(res["found"])
            self.assertTrue(res["migrated"])
            proj = res["project"]
            self.assertEqual(proj["version"], 2)

            fit = srv.handle_request({"id": 4, "method": "timeline_autofit", "params": {"project": proj, "max_speed": 1.3}})
            self.assertTrue(fit["ok"])
            self.assertEqual(fit["result"]["fitted_count"], 1)

            saved = srv.handle_request({"id": 5, "method": "timeline_save", "params": {"path": str(tp), "project": fit["result"]["project"]}})
            self.assertTrue(saved["result"]["saved"])
            self.assertEqual(json.loads(tp.read_text(encoding="utf-8"))["version"], 2)

    def test_preview_load_and_render_with_sample_video(self):
        buf = io.StringIO()
        srv = SidecarServer(out_stream=buf)
        sample = Path("data/sample/test.mp4")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "render"
            out_dir.mkdir()
            shutil.copy2(sample, out_dir / "video_ready.mp4")
            srt = out_dir / "file_sub_viet.srt"
            srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chào sidecar\n", encoding="utf-8")

            with patch("src.sidecar.load_app_config", return_value={"last_render_dir": str(out_dir)}):
                loaded = srv.handle_request({"id": 6, "method": "preview_load"})
            self.assertTrue(loaded["ok"])
            self.assertTrue(loaded["result"]["found"])
            self.assertEqual(len(loaded["result"]["segments"]), 1)

            frame_res = srv.handle_request({
                "id": 7,
                "method": "preview_render_frame",
                "params": {
                    "video_path": loaded["result"]["video_path"],
                    "srt_path": loaded["result"]["srt_path"],
                    "srt_text": loaded["result"]["srt_text"],
                    "timestamp": 1.0,
                    "cover_mode": "blur",
                },
            })
            self.assertTrue(frame_res["ok"])
            self.assertTrue(Path(frame_res["result"]["frame_path"]).exists())


if __name__ == "__main__":
    unittest.main()
