"""U5d: lượt lồng tiếng không che ở bước 4, không tự tạo video; video chỉ che + tạo lúc Xuất.

Chạy ``process_video`` -> ``export_timeline_project`` bằng FFmpeg thật; chỉ giả giọng TTS.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.modules import workflow
from src.modules.video_processing import subtitle_burner, video_encoder
from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd, probe_duration
from src.timeline.export import export_timeline_project
from src.timeline.model import load_project

W, H = 640, 360
SEGS = [{"start": 0.5, "end": 1.5, "text": "Xin chào cả nhà."}, {"start": 2.0, "end": 3.0, "text": "Hẹn gặp lại."}]
# band_bottom 5% + band_height 20% trên khung 360: y 270..341
BAND = (270, 341)
OPTIONS = dict(cover_mode="blackbar", band_bottom_pct=5.0, band_height_pct=20.0)


def run_ffmpeg(*args):
    subprocess.run([ffmpeg_cmd(), "-y", "-loglevel", "error", *args], check=True)


def gray(path: Path, time_sec: float = 1.0) -> np.ndarray:
    raw = subprocess.run(
        [ffmpeg_cmd(), "-loglevel", "error", "-ss", f"{time_sec:.3f}", "-i", str(path), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W).astype(float)


def band_mean(path: Path) -> float:
    return float(gray(path)[BAND[0] + 2:BAND[1] - 2].mean())


def fake_synth(text, out_path, **_kw):
    run_ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=0.6", str(out_path))
    return out_path


class DubFlowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.video = self.out / "video_goc.mp4"
        run_ffmpeg("-f", "lavfi", "-i",
                   f"color=c=black:s={W}x{H}:r=25:d=4,geq=lum=40+120*mod(floor(X/4)\\,2):cb=128:cr=128",
                   "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                   "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-shortest", str(self.video))
        self.original_bytes = self.video.read_bytes()
        self.saved = []
        for target in (
            mock.patch.object(video_encoder, "_has_nvenc", return_value=False),
            mock.patch.object(subtitle_burner, "_has_nvenc", return_value=False),
            mock.patch.object(workflow, "ensure_voicestudio_ready"),
            mock.patch.object(workflow, "release_tts_resources"),
            mock.patch.object(workflow, "_save_checkpoint", lambda _s, state: self.saved.append(dict(state))),
            mock.patch("src.modules.tts.audio_dubber.synthesize_voicestudio_speech", side_effect=fake_synth),
        ):
            target.start()
            self.addCleanup(target.stop)

    def state(self, step=3, **extra):
        return {
            "current_step": step, "raw_video": str(self.video), "raw_audio": str(self.out / "a.mp3"),
            "title": "t", "out_dir": str(self.out), "temp_dir": None,
            "segs_vi": [dict(s) for s in SEGS], **extra,
        }

    def process(self, state, **options):
        logs = []
        with mock.patch.object(workflow, "_load_checkpoint", return_value=state):
            result = workflow.process_video("src.mp4", log_cb=logs.append, **{**OPTIONS, **options})
        self.assertIsNotNone(result, "\n".join(map(str, logs)))
        return logs

    def meta(self):
        return json.loads((self.out / "render_meta.json").read_text(encoding="utf-8"))

    def timeline_video(self):
        return json.loads((self.out / "dub_timeline.json").read_text(encoding="utf-8"))["video"]

    def export(self, **kwargs):
        project, _ = load_project(self.out / "dub_timeline.json", backup_v1=False)
        return export_timeline_project(self.out / project.video, self.out, project, cover_meta=self.meta(), **kwargs)

    def assert_no_auto_video(self):
        made = sorted(p.name for p in self.out.glob("video_*.mp4") if p.name not in ("video_goc.mp4", "video_nen.mp4"))
        self.assertEqual(made, [])

    def test_dub_run_makes_voices_and_timeline_but_no_video(self):
        self.process(self.state(), enable_dub=True, burn_sub=True)
        self.assert_no_auto_video()
        self.assertEqual(self.timeline_video(), "video_goc.mp4")
        self.assertEqual(self.video.read_bytes(), self.original_bytes)
        self.assertTrue((self.out / "audio_long_tieng.wav").exists())
        meta = self.meta()
        self.assertIs(meta["cover_at_export"], True)
        self.assertEqual((meta["subtitle_top_y"], meta["subtitle_bottom_y"]), BAND)
        self.assertEqual((meta["cover_mode"], meta["band_height_pct"]), ("blackbar", 20.0))
        self.assertEqual(self.saved[-1]["current_step"], 5)
        self.assertEqual(Path(self.saved[-1]["final_video"]).name, "video_goc.mp4")

    def test_export_covers_the_original_subtitle_exactly_once(self):
        self.process(self.state(), enable_dub=True)
        result = self.export(burn_sub=True)
        self.assertGreater(band_mean(self.video), 80)                    # video nền còn nguyên
        self.assertLess(band_mean(result["dub_video"]), 20)              # file xuất đã che
        self.assertTrue(result["burned_video"].exists())
        self.assertGreater(float(gray(result["dub_video"])[40:200].mean()), 80)

    def test_speed_change_builds_an_uncovered_base_and_export_covers_it(self):
        self.process(self.state(), enable_dub=True, video_speed=1.25)
        self.assertEqual(self.timeline_video(), "video_nen.mp4")
        base = self.out / "video_nen.mp4"
        self.assertAlmostEqual(probe_duration(base), 3.2, delta=0.15)
        self.assertGreater(band_mean(base), 80)
        self.assert_no_auto_video()
        self.assertLess(band_mean(self.export()["dub_video"]), 20)

    def test_run_without_dubbing_still_covers_at_step_4(self):
        self.process(self.state(), enable_dub=False)
        self.assertIs(self.meta()["cover_at_export"], False)
        self.assertLess(band_mean(self.out / "video_ready.mp4"), 20)
        self.assertFalse((self.out / "dub_timeline.json").exists())

    def test_resume_without_dubbing_after_deferred_cover_redoes_step_4(self):
        deferred = self.state(step=4, final_video=str(self.video), cover_meta={"cover_at_export": True},
                              srt_path=str(self.out / "file_sub_viet.srt"))
        logs = self.process(deferred, enable_dub=False, burn_sub=True)
        self.assertLess(band_mean(self.out / "video_ready.mp4"), 20)
        self.assertLess(float(gray(self.out / "video_sub_viet.mp4", 3.6)[BAND[0] + 2:BAND[1] - 2].mean()), 20)
        self.assertIs(self.meta()["cover_at_export"], False)
        self.assertTrue(any("che sub" in str(line) for line in logs), logs)

    def test_resume_old_checkpoint_with_covered_video_is_not_covered_again(self):
        ready = self.out / "video_ready.mp4"
        ready.write_bytes(self.original_bytes)
        old = self.state(step=4, final_video=str(ready), cover_meta={"subtitle_top_y": BAND[0]})
        with mock.patch.object(workflow, "step4_cover") as cover:
            self.process(old, enable_dub=True)
        cover.assert_not_called()
        self.assertEqual(self.timeline_video(), "video_ready.mp4")
        self.assertFalse((self.out / "video_long_tieng.mp4").exists())

    def test_resume_deferred_checkpoint_with_dubbing_keeps_it(self):
        self.process(self.state(), enable_dub=True)
        checkpoint = dict(self.saved[0])
        self.assertEqual(checkpoint["current_step"], 4)
        self.process(checkpoint, enable_dub=True)
        self.assertEqual(self.timeline_video(), "video_goc.mp4")
        self.assertIs(self.meta()["cover_at_export"], True)


if __name__ == "__main__":
    unittest.main()
