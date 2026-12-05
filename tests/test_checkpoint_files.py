import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow

from src.utils.checkpoint_files import apply_resume_check, resume_step_for


class ResumeStepForTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.video = self._touch("video_goc.mp4")
        self.audio = self._touch("audio_goc.mp3")
        self.final = self._touch("video_ready.mp4")

    def _touch(self, name):
        path = self.out / name
        path.write_bytes(b"x")
        return path

    def state(self, step, **over):
        base = {"current_step": step, "out_dir": str(self.out), "raw_video": str(self.video),
                "raw_audio": str(self.audio), "final_video": str(self.final),
                "segs_vi": [{"start": 0, "end": 1, "text": "a"}]}
        base.update(over)
        return base

    def test_all_files_present_keeps_step(self):
        for step in (1, 2, 3, 4):
            self.assertEqual(resume_step_for(self.state(step)), (step, []))

    def test_step_zero_needs_nothing(self):
        self.assertEqual(resume_step_for({"current_step": 0}), (0, []))

    def test_missing_raw_video_goes_back_to_zero_with_clear_message(self):
        self.video.unlink()
        for step in (1, 3, 4):
            new_step, notes = resume_step_for(self.state(step))
            self.assertEqual(new_step, 0)
            self.assertEqual(len(notes), 1)
            self.assertIn("video gốc", notes[0])
            self.assertIn(str(self.video), notes[0])

    def test_missing_out_dir_goes_back_to_zero(self):
        new_step, notes = resume_step_for(self.state(3, out_dir=str(self.root / "gone")))
        self.assertEqual(new_step, 0)
        self.assertIn("thư mục output", notes[0])

    def test_missing_audio_only_matters_before_step_2(self):
        self.audio.unlink()
        self.assertEqual(resume_step_for(self.state(1))[0], 0)
        self.assertEqual(resume_step_for(self.state(2)), (2, []))
        self.assertEqual(resume_step_for(self.state(4)), (4, []))

    def test_missing_final_video_at_step_4_redoes_step_4_keeping_translation(self):
        self.final.unlink()
        new_step, notes = resume_step_for(self.state(4))
        self.assertEqual(new_step, 3)
        self.assertIn("video nền của bước 4", notes[0])

    def test_missing_final_video_without_translation_goes_to_zero(self):
        self.final.unlink()
        self.assertEqual(resume_step_for(self.state(4, segs_vi=[]))[0], 0)

    def test_missing_final_video_does_not_matter_before_step_4(self):
        self.final.unlink()
        self.assertEqual(resume_step_for(self.state(3)), (3, []))

    def test_empty_or_missing_path_values_count_as_missing(self):
        self.assertEqual(resume_step_for(self.state(3, raw_video=""))[0], 0)
        state = self.state(3)
        del state["raw_video"]
        self.assertEqual(resume_step_for(state)[0], 0)

    def test_unreadable_step_goes_to_zero(self):
        self.assertEqual(resume_step_for({"current_step": "abc"})[0], 0)


class ApplyResumeCheckTests(unittest.TestCase):
    def test_unchanged_state_is_returned_as_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "v.mp4").write_bytes(b"x")
            (out / "a.mp3").write_bytes(b"x")
            state = {"current_step": 2, "out_dir": str(out), "raw_video": str(out / "v.mp4"),
                     "raw_audio": str(out / "a.mp3"), "segs": [1]}
            new, notes = apply_resume_check(state)
            self.assertIs(new, state)
            self.assertEqual(notes, [])

    def test_reset_to_zero_drops_stale_keys(self):
        state = {"current_step": 3, "out_dir": "/nope", "raw_video": "/nope/v.mp4", "segs_vi": [1], "title": "t"}
        new, notes = apply_resume_check(state)
        self.assertEqual(new, {"current_step": 0})
        self.assertTrue(notes)

    def test_reset_to_step_3_keeps_translation_and_drops_step_4_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "v.mp4").write_bytes(b"x")
            (out / "a.mp3").write_bytes(b"x")
            state = {"current_step": 4, "out_dir": str(out), "raw_video": str(out / "v.mp4"),
                     "raw_audio": str(out / "a.mp3"), "final_video": str(out / "gone.mp4"),
                     "cover_meta": {"x": 1}, "srt_path": "s.srt", "segs_vi": [{"text": "a"}], "title": "t"}
            new, notes = apply_resume_check(state)
            self.assertEqual(new["current_step"], 3)
            self.assertEqual(new["segs_vi"], [{"text": "a"}])
            self.assertEqual(new["title"], "t")
            for key in ("final_video", "cover_meta", "srt_path"):
                self.assertNotIn(key, new)
            self.assertEqual(state["current_step"], 4)  # bản gốc không bị sửa

    def test_unreadable_step_resets_without_raising(self):
        new, notes = apply_resume_check({"current_step": "abc"})
        self.assertEqual(new, {"current_step": 0})


class ProcessVideoResumeTests(unittest.TestCase):
    """process_video phải tự lùi bước khi file của checkpoint đã mất (U2)."""

    SOURCE = "https://example.test/video"

    def _run(self, temporary, state, *, make_files):
        output = Path(temporary) / "output"
        render = output / "video"
        render.mkdir(parents=True)
        files = {name: render / name for name in ("video_goc.mp4", "audio_goc.mp3", "video_ready.mp4")}
        for name in make_files:
            files[name].write_bytes(b"x")
        full = {"source_input": self.SOURCE, "out_dir": str(render), "title": "t",
                "raw_video": str(files["video_goc.mp4"]), "raw_audio": str(files["audio_goc.mp3"]),
                "final_video": str(files["video_ready.mp4"]), "temp_dir": str(Path(temporary) / "tmp"),
                "segs": [{"start": 0, "end": 1, "text": "你好"}],
                "segs_vi": [{"start": 0.0, "end": 1.0, "text": "Xin chào."}]}
        full.update(state)
        (render / "pipeline_checkpoint.json").write_text(json.dumps(full), encoding="utf-8")
        prepared = {"raw_video": str(files["video_goc.mp4"]), "raw_audio": str(files["audio_goc.mp3"]),
                    "title": "t", "out_dir": str(render), "temp_dir": str(Path(temporary) / "tmp")}
        cover = {"final_video": str(files["video_ready.mp4"]), "cover_meta": {}}
        logs = []
        workflow._ACTIVE_CHECKPOINTS.clear()
        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(output) if k == "output_base_dir" else d), \
             patch.object(workflow, "_log_runtime_memory"), \
             patch.object(workflow, "release_tts_resources"), \
             patch.object(workflow, "step1_prepare", return_value=prepared) as s1, \
             patch.object(workflow, "step2_transcribe", return_value=full["segs"]) as s2, \
             patch.object(workflow, "step3_translate", return_value=full["segs_vi"]) as s3, \
             patch.object(workflow, "step4_cover", return_value=cover) as s4, \
             patch.object(workflow, "step5_export", return_value=str(render / "x.srt")) as s5:
            result = workflow.process_video(self.SOURCE, log_cb=logs.append)
        return result, logs, (s1, s2, s3, s4, s5)

    def test_healthy_step_3_checkpoint_still_resumes_at_step_4(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, logs, (s1, s2, s3, s4, s5) = self._run(
                tmp, {"current_step": 3}, make_files=("video_goc.mp4", "audio_goc.mp3"))
            self.assertIsNotNone(result)
            for step in (s1, s2, s3):
                step.assert_not_called()
            s4.assert_called_once()
            self.assertFalse(any("Không còn" in line for line in logs))

    def test_missing_raw_video_restarts_from_step_1_and_says_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, logs, (s1, s2, s3, s4, s5) = self._run(
                tmp, {"current_step": 3}, make_files=("audio_goc.mp3",))
            self.assertIsNotNone(result)
            for step in (s1, s2, s3, s4):
                step.assert_called_once()
            self.assertTrue(any("Không còn video gốc" in line for line in logs), logs)

    def test_missing_final_video_redoes_only_step_4_and_5(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, logs, (s1, s2, s3, s4, s5) = self._run(
                tmp, {"current_step": 4}, make_files=("video_goc.mp4", "audio_goc.mp3"))
            self.assertIsNotNone(result)
            for step in (s1, s2, s3):
                step.assert_not_called()
            s4.assert_called_once()
            s5.assert_called_once()
            self.assertTrue(any("Không còn video nền của bước 4" in line for line in logs), logs)


if __name__ == "__main__":
    unittest.main()
