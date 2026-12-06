"""U11b: workflow.process_video đưa chỉnh sửa phụ đề ở tab Biên tập vào segs_vi tại điểm khoá.

Các step nặng được thay bằng stub (cùng cách với test_workflow_checkpoint). Tiếng Việt là dữ liệu mẫu.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow
from src.timeline.live_edits import EDITS_FILENAME, diff_edits, load_edits, save_edits
from src.timeline.subtitle_edits import LOCK_FILENAME, preview_rows

SOURCE = "https://example.test/video"
SEGS_VI = [
    {"start": 1.0, "end": 2.5, "text": "Xin chào.", "original": "你好"},
    {"start": 3.0, "end": 4.5, "text": "Tạm biệt.", "original": "再见"},
]


def subtitle_edit(segments, mutate):
    """Như tab Biên tập: nạp bản xem trước, người dùng sửa, lưu chênh lệch."""
    base = {"subtitles": [{k: r[k] for k in ("id", "start_ms", "end_ms", "text")} | {"clip_id": None}
                          for r in preview_rows(segments)]}
    current = json.loads(json.dumps(base))
    mutate(current["subtitles"])
    return diff_edits(base, current)


class WorkflowSubtitleEditsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.output = root / "output"
        self.render = self.output / "video"
        self.render.mkdir(parents=True)
        self.temp = root / "tmp"
        self.temp.mkdir()
        self.step5_calls: list[list[dict]] = []
        self.on_step4 = None
        self.on_step5 = None

    def _checkpoint(self, current_step, segs_vi=None):
        # apply_resume_check chỉ giữ checkpoint khi các file nó nhắc tới còn trên đĩa.
        for name in ("v.mp4", "a.wav"):
            (self.render / name).write_bytes(b"x")
        (self.render / "pipeline_checkpoint.json").write_text(json.dumps({
            "source_input": SOURCE, "out_dir": str(self.render), "temp_dir": str(self.temp),
            "raw_video": str(self.render / "v.mp4"), "raw_audio": str(self.render / "a.wav"), "title": "t",
            "segs": [{"start": 0, "end": 1, "text": "你好"}],
            "segs_vi": SEGS_VI if segs_vi is None else segs_vi,
            "final_video": str(self.render / "v.mp4"), "cover_meta": {},
            "srt_path": str(self.render / "file_sub_viet.srt"), "current_step": current_step,
        }), encoding="utf-8")

    def _state(self):
        return json.loads((self.render / "pipeline_checkpoint.json").read_text(encoding="utf-8"))

    def _run(self, logs=None):
        cover = {"final_video": str(self.render / "v.mp4"), "cover_meta": {}}

        def fake_step4(*args, **kwargs):
            if self.on_step4:
                self.on_step4()
            return cover

        def fake_step5(segs, *args, **kwargs):
            self.step5_calls.append([dict(seg) for seg in segs])
            if self.on_step5:
                self.on_step5()
            return str(self.render / "file_sub_viet.srt")

        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(self.output) if k == "output_base_dir" else d), \
             patch.object(workflow, "_log_runtime_memory"), \
             patch.object(workflow, "release_tts_resources"), \
             patch.object(workflow, "step4_cover", side_effect=fake_step4), \
             patch.object(workflow, "step5_export", side_effect=fake_step5):
            return workflow.process_video(SOURCE, log_cb=(logs.append if logs is not None else None))

    def test_edits_reach_step5_checkpoint_and_log_then_the_edit_file_is_cleared(self):
        self._checkpoint(3)
        save_edits(self.render, subtitle_edit(SEGS_VI, lambda s: s[0].update(text="Xin chào các bạn.")))
        logs: list[str] = []
        self._run(logs)

        self.assertEqual(len(self.step5_calls), 1)
        self.assertEqual([seg["text"] for seg in self.step5_calls[0]], ["Xin chào các bạn.", "Tạm biệt."])
        self.assertEqual(self.step5_calls[0][0]["original"], "你好")
        state = self._state()
        self.assertEqual(state["segs_vi"][0]["text"], "Xin chào các bạn.")  # checkpoint giữ bản đã sửa
        self.assertIsNone(load_edits(self.render))                         # xoá SAU khi lưu checkpoint
        self.assertTrue((self.render / LOCK_FILENAME).exists())
        self.assertTrue(any("Đã áp 1 chỉnh sửa phụ đề" in line for line in logs))

    def test_clip_part_of_the_edit_file_survives_the_clear(self):
        self._checkpoint(3)
        edits = subtitle_edit(SEGS_VI, lambda s: s[0].update(text="Chào."))
        edits["clips"] = {"changed": [], "deleted": [{"id": 1, "was": "a.wav"}], "added": []}
        save_edits(self.render, edits)
        self._run()
        self.assertEqual(list(load_edits(self.render)), ["clips"])

    def test_no_edits_changes_nothing_but_still_locks(self):
        self._checkpoint(3)
        self._run()
        self.assertEqual(self.step5_calls[0], SEGS_VI)
        self.assertTrue((self.render / LOCK_FILENAME).exists())

    def test_resuming_before_the_lock_point_unlocks_then_locks_again(self):
        self._checkpoint(3)
        (self.render / LOCK_FILENAME).write_text("1", encoding="utf-8")  # lượt trước bị dừng sau khoá
        seen = {}
        self.on_step4 = lambda: seen.update(at_step4=(self.render / LOCK_FILENAME).exists())
        self._run()
        self.assertFalse(seen["at_step4"])  # đang trong cửa sổ sửa
        self.assertTrue((self.render / LOCK_FILENAME).exists())

    def test_resuming_after_the_lock_point_applies_nothing_and_keeps_the_lock(self):
        self._checkpoint(4)
        (self.render / LOCK_FILENAME).write_text("1", encoding="utf-8")
        edits = subtitle_edit(SEGS_VI, lambda s: s[0].update(text="Sửa muộn."))
        save_edits(self.render, edits)
        self._run()
        self.assertEqual(self.step5_calls, [])
        self.assertTrue((self.render / LOCK_FILENAME).exists())
        self.assertEqual(self._state()["segs_vi"][0]["text"], "Xin chào.")

    def test_edit_made_while_step4_runs_is_still_applied(self):
        """Cửa sổ sửa kéo dài tới hết bước 4 (thiết kế): sửa lúc bước 4 đang che sub vẫn được áp."""
        self._checkpoint(3)
        self.on_step4 = lambda: save_edits(
            self.render, subtitle_edit(SEGS_VI, lambda s: s[1].update(text="Hẹn gặp lại.")))
        self._run()
        self.assertEqual(self.step5_calls[0][1]["text"], "Hẹn gặp lại.")

    def test_edit_made_after_the_lock_point_is_dropped_not_applied(self):
        """Rủi ro đã biết (PROGRESS U11): sửa sau điểm khoá, trong lúc xuất SRT, không vào SRT và bị bỏ khi xoá file."""
        self._checkpoint(3)
        self.on_step5 = lambda: save_edits(
            self.render, subtitle_edit(SEGS_VI, lambda s: s[1].update(text="Sửa quá muộn.")))
        self._run()
        self.assertEqual(self.step5_calls[0][1]["text"], "Tạm biệt.")
        self.assertEqual(self._state()["segs_vi"][1]["text"], "Tạm biệt.")
        self.assertIsNone(load_edits(self.render))  # không để lại chỉnh sửa "ma" cho bản xem trước

    def test_a_corrupt_edit_file_does_not_break_the_run(self):
        self._checkpoint(3)
        (self.render / EDITS_FILENAME).write_text(
            json.dumps({"subtitles": {"changed": [{"oops": 1}]}}), encoding="utf-8")
        logs: list[str] = []
        self._run(logs)
        self.assertEqual(self.step5_calls[0], SEGS_VI)
        self.assertTrue(any("file hỏng" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
