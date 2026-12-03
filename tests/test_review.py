import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import review

SUB = """1
00:00:00,000 --> 00:00:01,639
con mèo trên tivi

2
00:00:01,639 --> 00:00:02,720
Tại sao bạn lại lớn như vậy?

3
00:00:06,219 --> 00:00:07,320
Cái đó gọi là hổ

"""


class ReviewFilesTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"AI_TRANSLATION_ENABLED": "false"})
        env.start()
        self.addCleanup(env.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / review.SUB_NAME).write_text(SUB, encoding="utf-8")

    def timings(self, name):
        return [cue["timing"] for cue in review.read_cues(self.project / name)]

    def revised(self, source, name, old, new):
        path = self.root / name
        path.write_text(source.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        return path

    def test_export_creates_three_files_and_prompt(self):
        exported = review.export_review_files(self.project, self.root / "out")
        self.assertEqual(
            {path.name for path in exported},
            {review.SCRIPT_NAME, review.SUB_NAME, review.DUB_NAME, review.PROMPT_NAME},
        )
        self.assertEqual(len(review.read_cues(self.root / "out" / review.DUB_NAME)), 2)
        self.assertEqual(len(review.read_script(self.root / "out" / review.SCRIPT_NAME)), 3)

    def test_import_changes_text_only(self):
        review.export_review_files(self.project, self.root / "out")
        before = self.timings(review.SUB_NAME)
        sub = self.revised(self.root / "out" / review.SUB_NAME, "ai.srt", "gọi là hổ", "là con hổ")
        result = review.import_review_files(self.project, [sub])
        self.assertIn(review.SUB_NAME, result["updated"])
        self.assertEqual(self.timings(review.SUB_NAME), before)
        self.assertIn("là con hổ", (self.project / review.SCRIPT_NAME).read_text(encoding="utf-8"))
        self.assertIn("là con hổ", (self.project / review.DUB_NAME).read_text(encoding="utf-8"))
        self.assertTrue(list((self.project / review.BACKUP_DIR_NAME).glob("*/" + review.SUB_NAME)))

    def test_invalid_file_writes_nothing(self):
        review.export_review_files(self.project, self.root / "out")
        sub = self.revised(self.root / "out" / review.SUB_NAME, "ai.srt", "gọi là hổ", "là con hổ")
        script = self.root / "ai.txt"
        script.write_text("chỉ một dòng\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            review.import_review_files(self.project, [sub, script])
        self.assertEqual((self.project / review.SUB_NAME).read_text(encoding="utf-8"), SUB)

    def test_shifted_timing_is_rejected(self):
        shifted = self.revised(self.project / review.SUB_NAME, "ai.srt", "00:00:06,219", "00:00:06,900")
        with self.assertRaises(ValueError):
            review.import_review_files(self.project, [shifted])

    def test_script_only_import_with_code_fences(self):
        review.export_review_files(self.project, self.root / "out")
        script = self.revised(self.root / "out" / review.SCRIPT_NAME, "ai.txt", "gọi là hổ", "là con hổ")
        script.write_text("```\n" + script.read_text(encoding="utf-8") + "```\n", encoding="utf-8")
        review.import_review_files(self.project, [script])
        self.assertEqual(review.read_cues(self.project / review.SUB_NAME)[2]["text"], "Cái đó là con hổ")

    def test_imported_dub_is_used_until_subtitle_is_edited(self):
        review.export_review_files(self.project, self.root / "out")
        dub = self.revised(self.root / "out" / review.DUB_NAME, "x_long_tieng.srt", "gọi là hổ", "là con hổ")
        review.import_review_files(self.project, [dub])
        self.assertEqual(review.reviewed_dub_segments(self.project)[1]["text"], "Cái đó là con hổ")
        (self.project / review.SUB_NAME).write_text(SUB.replace("tivi", "TV"), encoding="utf-8")
        self.assertIsNone(review.reviewed_dub_segments(self.project))

    def test_chat_text_after_last_cue_is_rejected(self):
        path = self.root / "ai.srt"
        path.write_text("```srt\n" + SUB + "```\nHy vọng bản dịch hữu ích!\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            review.import_review_files(self.project, [path])

    def test_edited_subtitle_rebuilds_stale_dub_before_export(self):
        review.export_review_files(self.project, self.root / "out")
        (self.project / review.SUB_NAME).write_text(SUB.replace("tivi", "TV"), encoding="utf-8")
        review.export_review_files(self.project, self.root / "out2")
        self.assertIn("TV", (self.root / "out2" / review.DUB_NAME).read_text(encoding="utf-8"))

    def test_resaving_same_words_keeps_imported_dub(self):
        review.export_review_files(self.project, self.root / "out")
        (self.project / review.SUB_NAME).write_text(SUB.strip() + "\n", encoding="utf-8")
        self.assertIsNotNone(review.reviewed_dub_segments(self.project))

    def test_importing_dub_then_sub_keeps_imported_dub(self):
        review.export_review_files(self.project, self.root / "out")
        dub = self.revised(self.root / "out" / review.DUB_NAME, "a_long_tieng.srt", "gọi là hổ", "là lời lồng")
        sub = self.revised(self.root / "out" / review.SUB_NAME, "a.srt", "gọi là hổ", "là phụ đề")
        review.import_review_files(self.project, [dub])
        review.import_review_files(self.project, [sub])
        self.assertEqual(review.reviewed_dub_segments(self.project)[1]["text"], "Cái đó là lời lồng")


class RenderProjectTests(unittest.TestCase):
    def test_render_voices_approved_clusters_then_burns_dub_srt(self):
        from src.modules import workflow

        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {"AI_TRANSLATION_ENABLED": "false"}):
            project = Path(temporary)
            (project / review.SUB_NAME).write_text(SUB, encoding="utf-8")
            (project / "video_ready.mp4").write_bytes(b"x")
            (project / "pipeline_checkpoint.json").write_text(json.dumps({"current_step": 4}), encoding="utf-8")
            review.ensure_dub_draft(project)
            review.mark_reviewed(project)
            dubbed = {"dub_video": project / "v.mp4", "dub_srt": project / review.DUB_NAME, "dub_track": project / "a.wav"}
            with patch.object(workflow, "render_dubbed_outputs", return_value=dubbed) as dub, \
                    patch.object(workflow, "burn_subtitle") as burn:
                workflow.render_project(str(project), burn_sub=True, enable_dub=True)
            self.assertTrue(dub.call_args.kwargs["pregrouped"])
            self.assertEqual(len(dub.call_args.args[1]), 2)
            self.assertEqual(burn.call_args.args[1], dubbed["dub_srt"])
            state = json.loads((project / "pipeline_checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(state["current_step"], 5)


if __name__ == "__main__":
    unittest.main()
