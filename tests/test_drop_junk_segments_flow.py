import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow

SOURCE = "https://example.test/video"
END = 130 * 60 + 38.0  # đoạn nằm quanh 130:38 như trong ảnh chủ repo gửi


def _vi(text, start, end):
    return {"start": start, "end": end, "original": "x", "text": text}


class CheckpointDropsBlankTranslationsTests(unittest.TestCase):
    def _render_with_step3(self, root, segs_vi, current_step=3):
        output = Path(root) / "output"
        render = output / "video"
        render.mkdir(parents=True)
        (render / "pipeline_checkpoint.json").write_text(json.dumps({
            "source_input": SOURCE, "out_dir": str(render),
            "segs_vi": segs_vi, "current_step": current_step,
        }), encoding="utf-8")
        return output, render

    def _blank_tail(self):
        return [
            _vi("Xin chào.", 0.0, 2.0),
            _vi("", END - 0.74, END - 0.69),      # 50ms, trống (do _apply_subtitle_timing ép +0.05s)
            _vi("", END - 0.74, END - 0.69),      # cùng mốc với dòng trên
            _vi("TÔI", END - 0.14, END + 0.22),
            _vi("   ", END + 0.22, END + 0.27),
            _vi("Tạm biệt.", END + 5.0, END + 6.0),
        ]

    def test_load_pending_segments_skips_blank_rows_so_the_review_table_can_be_exported(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, _ = self._render_with_step3(temporary, self._blank_tail())
            with patch.object(workflow.config, "get", return_value=str(output)):
                pending = workflow.load_pending_segments(SOURCE)
        self.assertEqual([seg["text"] for seg in pending], ["Xin chào.", "TÔI", "Tạm biệt."])

    def test_load_checkpoint_used_by_process_video_is_cleaned_too(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, _ = self._render_with_step3(temporary, self._blank_tail(), current_step=4)
            with patch.object(workflow.config, "get", return_value=str(output)):
                state = workflow._load_checkpoint(SOURCE, enable_dub=True)
        self.assertEqual([seg["text"] for seg in state["segs_vi"]], ["Xin chào.", "TÔI", "Tạm biệt."])

    def test_cleaned_rows_keep_all_their_other_fields(self):
        row = {"start": 0.0, "end": 2.0, "original": "你好", "text": "Xin chào.", "timing_source": "word_map"}
        with tempfile.TemporaryDirectory() as temporary:
            output, _ = self._render_with_step3(temporary, [row, _vi("", 3.0, 3.05)])
            with patch.object(workflow.config, "get", return_value=str(output)):
                self.assertEqual(workflow.load_pending_segments(SOURCE), [row])

    def test_checkpoint_without_segs_vi_is_unaffected(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            render = output / "video"
            render.mkdir(parents=True)
            (render / "pipeline_checkpoint.json").write_text(json.dumps({
                "source_input": SOURCE, "out_dir": str(render), "current_step": 2,
                "segs": [{"start": 0, "end": 1, "text": "你好"}],
            }), encoding="utf-8")
            with patch.object(workflow.config, "get", return_value=str(output)):
                state = workflow._load_checkpoint(SOURCE, enable_dub=False)
        self.assertNotIn("segs_vi", state)
        self.assertEqual(state["segs"][0]["text"], "你好")

    def test_save_reviewed_segments_still_replaces_the_translation_after_cleaning(self):
        new = [{"start": 0.2, "end": 1.5, "text": "Mới.", "timing_source": "word_map"}]
        with tempfile.TemporaryDirectory() as temporary:
            output, render = self._render_with_step3(temporary, self._blank_tail())
            with patch.object(workflow.config, "get", return_value=str(output)):
                workflow.save_reviewed_segments(SOURCE, new)
                self.assertEqual(workflow.load_pending_segments(SOURCE), new)
            state = json.loads((render / "pipeline_checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(state["segs_vi"], new)
        self.assertEqual(state["current_step"], 3)


class ReviewTableExportErrorTests(unittest.TestCase):
    """Chính lỗi chủ repo gặp: 'Dòng N: nội dung dịch đang để trống' chặn Xuất file / Tiếp tục xử lý."""

    @staticmethod
    def _rows(segs):
        return [(seg["start"], seg["end"], seg["text"]) for seg in segs]

    def test_a_blank_row_makes_the_review_table_refuse_the_whole_list(self):
        from src.utils.review_table import rows_to_segments
        segs = [_vi("Xin chào.", 0.0, 2.0), _vi("", END, END + 0.05), _vi("Tạm biệt.", END + 5, END + 6)]
        with self.assertRaises(ValueError) as caught:
            rows_to_segments(self._rows(segs), segs)
        self.assertEqual(str(caught.exception), "Dòng 2: nội dung dịch đang để trống.")

    def test_rows_loaded_for_review_after_the_fix_can_be_exported_and_continued(self):
        from src.utils.review_table import rows_to_segments
        blank_tail = [
            _vi("Xin chào.", 0.0, 2.0),
            _vi("", END - 0.74, END - 0.69),
            _vi("", END - 0.74, END - 0.69),
            _vi("TÔI", END - 0.14, END + 0.22),
            _vi("", END + 0.22, END + 0.27),
            _vi("Tạm biệt.", END + 5.0, END + 6.0),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            render = output / "video"
            render.mkdir(parents=True)
            (render / "pipeline_checkpoint.json").write_text(json.dumps({
                "source_input": SOURCE, "out_dir": str(render), "segs_vi": blank_tail, "current_step": 3,
            }), encoding="utf-8")
            with patch.object(workflow.config, "get", return_value=str(output)):
                pending = workflow.load_pending_segments(SOURCE)
        reviewed = rows_to_segments(self._rows(pending), pending)
        self.assertEqual([seg["text"] for seg in reviewed], ["Xin chào.", "TÔI.", "Tạm biệt."])


class Step3SkipsBlankSegmentsTests(unittest.TestCase):
    SEGS = [
        {"start": 0.0, "end": 1.0, "text": "你好"},
        {"start": 5.0, "end": 5.0, "text": ""},     # Whisper: đoạn tức thời bị xoá chữ
        {"start": 6.0, "end": 6.2, "text": " ♪ "},
        {"start": 7.0, "end": 8.0, "text": "再见"},
    ]

    @staticmethod
    def _fake_translate(seen):
        def fake(items, log_cb=None, progress=None, progress_cb=None):
            seen.extend(items)
            return [{"start": i["start"], "end": i["end"], "original": i["text"], "text": "Dịch."} for i in items]
        return fake

    def test_blank_segments_are_not_sent_to_the_translator_nor_returned(self):
        seen, logs = [], []
        with patch.object(workflow, "translate", side_effect=self._fake_translate(seen)):
            result = workflow.step3_translate(list(self.SEGS), log_cb=logs.append)
        self.assertEqual([seg["text"] for seg in seen], ["你好", "再见"])
        self.assertEqual([seg["original"] for seg in result], ["你好", "再见"])
        self.assertTrue(any("Bo qua 2" in message for message in logs), logs)

    def test_nothing_is_logged_when_every_segment_has_words(self):
        logs = []
        with patch.object(workflow, "translate", side_effect=self._fake_translate([])):
            workflow.step3_translate([{"start": 0, "end": 1, "text": "你好"}], log_cb=logs.append)
        self.assertFalse(any("Bo qua" in message for message in logs), logs)

    def test_all_blank_input_returns_empty_without_calling_the_translator(self):
        with patch.object(workflow, "translate") as translate:
            result = workflow.step3_translate([{"start": 0, "end": 0, "text": ""}, {"start": 1, "end": 1, "text": " "}])
        self.assertEqual(result, [])
        translate.assert_not_called()

    def test_input_list_is_not_modified(self):
        segs = list(self.SEGS)
        with patch.object(workflow, "translate", side_effect=self._fake_translate([])):
            workflow.step3_translate(segs)
        self.assertEqual(segs, self.SEGS)


class ZeroLengthSegmentTimingTests(unittest.TestCase):
    """Giải thích mốc trùng nhau trong ảnh: đoạn tức thời bị ép dài tối thiểu 0.05s."""

    def test_zero_length_segments_become_exactly_50ms_and_share_the_same_start(self):
        segs = [{"start": END, "end": END, "text": ""}, {"start": END, "end": END, "text": ""}]
        adjusted = workflow._apply_subtitle_timing(segs, 1.0, 0.0, 1.0)
        for seg in adjusted:
            self.assertAlmostEqual(seg["end"] - seg["start"], 0.05, places=6)
        self.assertEqual(adjusted[0]["start"], adjusted[1]["start"])


if __name__ == "__main__":
    unittest.main()
