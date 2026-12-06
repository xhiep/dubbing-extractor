"""U11b: workflow.process_video áp chỉnh sửa phụ đề ở tab Biên tập trước khi xuất SRT và lồng tiếng."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow
from src.timeline.live_edits import diff_edits, load_edits, save_edits
from src.timeline.model import Project, SubtitleItem, load_project
from src.timeline.preview_timeline import write_preview_timeline
from src.timeline.subtitle_edits import LOCK_FILENAME, lock_subtitle_edits, subtitle_edits_open
from src.utils.timeline_locator import PARTIAL_FILENAME


class WorkflowU11Tests(unittest.TestCase):
    SOURCE = "https://example.test/video"

    def _setup_env(self, tmp):
        output = Path(tmp) / "output"
        render = output / "video"
        render.mkdir(parents=True)
        temp = Path(tmp) / "tmp"
        temp.mkdir()
        raw_video = render / "video_goc.mp4"
        raw_audio = render / "audio.wav"
        raw_video.write_bytes(b"v")
        raw_audio.write_bytes(b"a")
        prepared = {
            "raw_video": str(raw_video), "raw_audio": str(raw_audio),
            "title": "t", "out_dir": str(render), "temp_dir": str(temp),
        }
        segs_src = [
            {"start": 1.0, "end": 2.0, "text": "你好"},
            {"start": 3.0, "end": 4.0, "text": "再见"},
        ]
        segs_vi = [
            {"start": 1.0, "end": 2.0, "text": "Xin chào.", "original": "你好"},
            {"start": 3.0, "end": 4.0, "text": "Tạm biệt.", "original": "再见"},
        ]
        cover = {"final_video": str(raw_video), "cover_meta": {"cover_at_export": True}}
        return output, render, raw_video, prepared, segs_src, segs_vi, cover

    def _run_process(self, output, prepared, segs_src, segs_vi, cover, *,
                     stop_after_translate=False, enable_dub=True, log_cb=None,
                     preview_cb=None, step7_side_effect=None):
        captured = {}

        def _srt_ts(sec: float) -> str:
            ms = int(round(sec * 1000))
            h, rem = divmod(ms, 3600000)
            m, rem = divmod(rem, 60000)
            s, ms = divmod(rem, 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        def fake_step5(segs, *args, **kwargs):
            captured["step5_segs"] = [dict(s) for s in segs]
            srt = Path(prepared["out_dir"]) / "file_sub_viet.srt"
            blocks = [
                f"{i}\n{_srt_ts(s['start'])} --> {_srt_ts(s['end'])}\n{s['text']}\n"
                for i, s in enumerate(segs, 1)
            ]
            srt.write_text("\n".join(blocks), encoding="utf-8")
            return str(srt)

        def fake_step7(final_video, segs, *args, **kwargs):
            captured["step7_segs"] = [dict(s) for s in segs]
            if step7_side_effect:
                raise step7_side_effect
            return str(Path(prepared["out_dir"]) / "dub_timeline.json")

        with patch.object(workflow.config, "get", side_effect=lambda k, d=None: str(output) if k == "output_base_dir" else d),              patch.object(workflow, "_log_runtime_memory"),              patch.object(workflow, "release_tts_resources"),              patch.object(workflow, "step1_prepare", return_value=prepared),              patch.object(workflow, "step2_transcribe", return_value=segs_src),              patch.object(workflow, "step3_translate", return_value=segs_vi),              patch.object(workflow, "step4_defer_cover", return_value=cover),              patch.object(workflow, "step4_cover", return_value=cover),              patch.object(workflow, "step5_export", side_effect=fake_step5),              patch.object(workflow, "step7_dub", side_effect=fake_step7):
            workflow.process_video(
                self.SOURCE,
                enable_dub=enable_dub,
                stop_after_translate=stop_after_translate,
                log_cb=log_cb,
                preview_cb=preview_cb,
            )
        return captured

    def test_editor_subtitle_edit_during_review_reaches_srt_and_dub_and_locks(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, render, raw_video, prepared, segs_src, segs_vi, cover = self._setup_env(tmp)
            self._run_process(output, prepared, segs_src, segs_vi, cover, stop_after_translate=True)

            # Người dùng sửa phụ đề câu 1 trên bản xem trước ở tab Biên tập
            partial = write_preview_timeline(render, raw_video, segs_vi)
            base_dict = load_project(partial)[0].to_dict()
            edited = Project.from_dict(base_dict)
            edited.subtitles[0].text = "Chào cả nhà."
            save_edits(render, diff_edits(base_dict, edited.to_dict()))

            logs = []
            captured = self._run_process(output, prepared, segs_src, segs_vi, cover,
                                         stop_after_translate=False, log_cb=logs.append)
            self.assertEqual([s["text"] for s in captured["step5_segs"]], ["Chào cả nhà.", "Tạm biệt."])
            self.assertEqual([s["text"] for s in captured["step7_segs"]], ["Chào cả nhà.", "Tạm biệt."])
            self.assertEqual(captured["step5_segs"][0]["original"], "你好")
            self.assertTrue((render / LOCK_FILENAME).exists())
            self.assertFalse(subtitle_edits_open(render, has_clips=False))
            self.assertNotIn("subtitles", load_edits(render) or {})
            self.assertTrue(any("Đã áp 1 chỉnh sửa phụ đề" in m for m in logs))

    def test_review_table_wins_on_conflict_and_logs_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, render, raw_video, prepared, segs_src, segs_vi, cover = self._setup_env(tmp)
            self._run_process(output, prepared, segs_src, segs_vi, cover, stop_after_translate=True)

            # Tab Biên tập sửa cả câu 1 và câu 2
            partial = write_preview_timeline(render, raw_video, segs_vi)
            base_dict = load_project(partial)[0].to_dict()
            edited = Project.from_dict(base_dict)
            edited.subtitles[0].text = "Bản tab Biên tập câu 1"
            edited.subtitles[1].text = "Bản tab Biên tập câu 2"
            save_edits(render, diff_edits(base_dict, edited.to_dict()))

            # Nhưng ở bảng kiểm tra trước khi bấm Tiếp tục, người dùng sửa câu 1 khác đi
            with patch.object(workflow.config, "get", return_value=str(output)):
                workflow.save_reviewed_segments(self.SOURCE, [
                    {"start": 1.0, "end": 2.0, "text": "Bản bảng duyệt câu 1", "original": "你好"},
                    {"start": 3.0, "end": 4.0, "text": "Tạm biệt.", "original": "再见"},
                ])

            logs = []
            captured = self._run_process(output, prepared, segs_src, segs_vi, cover,
                                         stop_after_translate=False, log_cb=logs.append)
            self.assertEqual(
                [s["text"] for s in captured["step7_segs"]],
                ["Bản bảng duyệt câu 1", "Bản tab Biên tập câu 2"],
            )
            self.assertTrue(any("Bỏ qua 1 chỉnh sửa phụ đề" in m for m in logs))

    def test_unlocks_if_starting_before_step4(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, render, raw_video, prepared, segs_src, segs_vi, cover = self._setup_env(tmp)
            self._run_process(output, prepared, segs_src, segs_vi, cover, stop_after_translate=True)
            # Giả lập file lock sót từ lượt trước dù checkpoint còn ở bước 3
            lock_subtitle_edits(render)
            self.assertFalse(subtitle_edits_open(render, has_clips=False))

            seen_open = []
            self._run_process(
                output, prepared, segs_src, segs_vi, cover,
                stop_after_translate=True,
                log_cb=lambda _m: seen_open.append(subtitle_edits_open(render, has_clips=False)),
            )
            self.assertTrue(any(seen_open))
            self.assertTrue(subtitle_edits_open(render, has_clips=False))


    def test_checkpoint_preserves_applied_edits_if_step7_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, render, raw_video, prepared, segs_src, segs_vi, cover = self._setup_env(tmp)
            self._run_process(output, prepared, segs_src, segs_vi, cover, stop_after_translate=True)
            partial = write_preview_timeline(render, raw_video, segs_vi)
            base_dict = load_project(partial)[0].to_dict()
            edited = Project.from_dict(base_dict)
            edited.subtitles[0].text = "Sửa trước khi step 7 lỗi."
            save_edits(render, diff_edits(base_dict, edited.to_dict()))

            previews = []

            def on_preview(path):
                proj, _ = load_project(Path(path))
                previews.append((proj.subtitles[0].text, (render / LOCK_FILENAME).exists()))

            self._run_process(
                output, prepared, segs_src, segs_vi, cover,
                preview_cb=on_preview, step7_side_effect=RuntimeError("tts down"),
            )
            self.assertEqual(previews[-1], ("Sửa trước khi step 7 lỗi.", True))
            self.assertNotIn("subtitles", load_edits(render) or {})

            # Chạy tiếp từ checkpoint bước 4: step7 nhận đúng bản đã sửa lưu trong checkpoint
            captured = self._run_process(output, prepared, segs_src, segs_vi, cover)
            self.assertEqual(captured["step7_segs"][0]["text"], "Sửa trước khi step 7 lỗi.")

if __name__ == "__main__":
    unittest.main()
