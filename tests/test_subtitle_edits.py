"""U11a: chỉnh sửa phụ đề ở tab Biên tập được đưa vào segs_vi trước khi xuất SRT / lồng tiếng."""
import json
import tempfile
import unittest
from pathlib import Path

from src.timeline.live_edits import EDITS_FILENAME, diff_edits, load_edits, save_edits
from src.timeline.subtitle_edits import (
    LOCK_FILENAME,
    apply_subtitle_edits,
    clear_subtitle_edits,
    collect_subtitle_edits,
    lock_subtitle_edits,
    preview_rows,
    subtitle_edits_open,
    take_subtitle_edits,
    unlock_subtitle_edits,
)


def segs():
    return [
        {"start": 1.2345, "end": 2.5, "text": "Xin chào", "original": "你好"},
        {"start": 3.0, "end": 4.123456, "text": "Tạm biệt", "original": "再见"},
        {"start": 5.0, "end": 6.0, "text": "Hẹn gặp lại", "original": "回头见"},
    ]


def base_payload(segments):
    return {"subtitles": [{k: r[k] for k in ("id", "start_ms", "end_ms", "text")} | {"clip_id": None}
                          for r in preview_rows(segments)]}


def edits_from(segments, mutate):
    """Giống editor: nạp bản xem trước, người dùng sửa, lưu chênh lệch."""
    base = base_payload(segments)
    current = json.loads(json.dumps(base))
    mutate(current["subtitles"])
    return diff_edits(base, current)


class ApplySubtitleEditsTests(unittest.TestCase):
    def test_no_edits_returns_same_segments(self):
        original = segs()
        out, report = apply_subtitle_edits(original, None)
        self.assertEqual(out, original)
        self.assertEqual(report, {"changed": 0, "deleted": 0, "added": 0, "skipped": 0})

    def test_text_change_keeps_original_and_untouched_floats(self):
        original = segs()
        edits = edits_from(original, lambda s: s[1].update(text="Tạm biệt nhé"))
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual(report["changed"], 1)
        self.assertEqual(out[1]["text"], "Tạm biệt nhé")
        self.assertEqual(out[1]["original"], "再见")
        self.assertEqual(out[1]["start"], 3.0)
        self.assertEqual(out[1]["end"], 4.123)  # dòng đã sửa đi qua mili giây
        self.assertEqual(out[0], original[0])   # dòng không sửa: nguyên số thực 1.2345
        self.assertEqual(out[0]["start"], 1.2345)
        self.assertEqual(original[1]["text"], "Tạm biệt")  # không đổi bản gốc

    def test_time_change(self):
        original = segs()
        edits = edits_from(original, lambda s: s[2].update(start_ms=5500, end_ms=7000))
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual((out[2]["start"], out[2]["end"]), (5.5, 7.0))
        self.assertEqual(report["changed"], 1)

    def test_delete(self):
        original = segs()
        edits = edits_from(original, lambda s: s.pop(1))
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual([x["text"] for x in out], ["Xin chào", "Hẹn gặp lại"])
        self.assertEqual(report["deleted"], 1)

    def test_add_is_inserted_in_time_order(self):
        original = segs()
        edits = edits_from(original, lambda s: s.append(
            {"id": 99, "start_ms": 2600, "end_ms": 2900, "text": "Ừ", "clip_id": None}))
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual([x["text"] for x in out], ["Xin chào", "Ừ", "Tạm biệt", "Hẹn gặp lại"])
        self.assertNotIn("original", out[1])
        self.assertEqual(report["added"], 1)

    def test_split_changes_one_and_adds_one(self):
        original = segs()

        def split(subs):
            subs[0].update(end_ms=1800, text="Xin")
            subs.append({"id": 50, "start_ms": 1800, "end_ms": 2500, "text": "chào", "clip_id": None})

        out, report = apply_subtitle_edits(original, edits_from(original, split))
        self.assertEqual([x["text"] for x in out][:3], ["Xin", "chào", "Tạm biệt"])
        self.assertEqual((report["changed"], report["added"]), (1, 1))

    def test_edit_ignored_when_text_changed_elsewhere(self):
        original = segs()
        edits = edits_from(original, lambda s: s[0].update(text="Chào bạn"))
        reviewed = segs()
        reviewed[0]["text"] = "Chào cậu"  # bảng kiểm tra bản dịch đã sửa câu này
        out, report = apply_subtitle_edits(reviewed, edits)
        self.assertEqual(out[0]["text"], "Chào cậu")
        self.assertEqual(report["skipped"], 1)
        self.assertEqual(report["changed"], 0)

    def test_blank_text_drops_the_line(self):
        original = segs()
        edits = edits_from(original, lambda s: s[1].update(text="   "))
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual([x["text"] for x in out], ["Xin chào", "Hẹn gặp lại"])
        self.assertEqual(report["deleted"], 1)

    def test_end_not_after_start_gets_minimum_length(self):
        original = segs()
        edits = edits_from(original, lambda s: s[0].update(start_ms=2000, end_ms=2000))
        out, _ = apply_subtitle_edits(original, edits)
        self.assertEqual((out[0]["start"], out[0]["end"]), (2.0, 2.1))

    def test_ids_follow_preview_when_junk_segments_are_skipped(self):
        original = [{"start": 0.0, "end": 0.0, "text": ""}] + segs()  # đoạn rỗng đứng đầu
        rows = preview_rows(original)
        self.assertEqual([(r["id"], r["seg"]) for r in rows], [(1, 1), (2, 2), (3, 3)])
        edits = edits_from(original, lambda s: s[1].update(text="Tạm biệt nhé"))
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual(report["changed"], 1)
        self.assertIn("Tạm biệt nhé", [x["text"] for x in out])
        self.assertIn({"start": 0.0, "end": 0.0, "text": ""}, out)  # đoạn rỗng không bị mất

    def test_apply_twice_same_result_for_time_only_edit(self):
        original = segs()
        edits = edits_from(original, lambda s: s[0].update(end_ms=3000))
        once, _ = apply_subtitle_edits(original, edits)
        twice, _ = apply_subtitle_edits(once, edits)
        self.assertEqual(once, twice)

    def test_clip_part_of_edits_is_ignored(self):
        original = segs()
        edits = {"clips": {"changed": [{"was": "a.wav", "item": {"id": 1, "raw_audio": "b.wav"}}],
                           "deleted": [], "added": []}}
        out, report = apply_subtitle_edits(original, edits)
        self.assertEqual(out, original)
        self.assertEqual(report["changed"], 0)


class FilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_collect_reads_edits_file_without_modifying_it(self):
        original = segs()
        edits = edits_from(original, lambda s: s[0].update(text="Chào"))
        save_edits(self.dir, edits)
        before = (self.dir / EDITS_FILENAME).read_text(encoding="utf-8")
        out, report = collect_subtitle_edits(self.dir, original)
        self.assertEqual(out[0]["text"], "Chào")
        self.assertEqual(report["changed"], 1)
        self.assertEqual((self.dir / EDITS_FILENAME).read_text(encoding="utf-8"), before)

    def test_collect_without_file(self):
        out, report = collect_subtitle_edits(self.dir, segs())
        self.assertEqual(out, segs())
        self.assertEqual(report["changed"], 0)

    def test_clear_keeps_clip_part(self):
        save_edits(self.dir, {"subtitles": {"changed": [], "deleted": [], "added": [{"id": 9}]},
                              "clips": {"changed": [], "deleted": [{"id": 1, "was": "x"}], "added": []}})
        clear_subtitle_edits(self.dir)
        self.assertEqual(list(load_edits(self.dir)), ["clips"])

    def test_clear_removes_file_when_only_subtitles(self):
        save_edits(self.dir, {"subtitles": {"changed": [], "deleted": [], "added": [{"id": 9}]}})
        clear_subtitle_edits(self.dir)
        self.assertFalse((self.dir / EDITS_FILENAME).exists())

    def test_clear_without_file_is_noop(self):
        clear_subtitle_edits(self.dir)
        self.assertFalse((self.dir / EDITS_FILENAME).exists())

    def test_take_applies_logs_and_locks_but_keeps_the_edits_file(self):
        original = segs()
        save_edits(self.dir, edits_from(original, lambda s: s[0].update(text="Chào")))
        lines = []
        out = take_subtitle_edits(self.dir, original, lines.append)
        self.assertEqual(out[0]["text"], "Chào")
        self.assertTrue((self.dir / LOCK_FILENAME).exists())
        self.assertIsNotNone(load_edits(self.dir))  # chưa xoá: chờ lưu checkpoint xong
        self.assertEqual(len(lines), 1)
        self.assertIn("1 chỉnh sửa", lines[0])
        # dừng giữa chừng rồi chạy lại: áp lại trên bản đã sửa không làm hỏng gì
        again = take_subtitle_edits(self.dir, out)
        self.assertEqual(again[0]["text"], "Chào")

    def test_take_reports_skipped_edits(self):
        original = segs()
        save_edits(self.dir, edits_from(original, lambda s: s[0].update(text="Chào bạn")))
        reviewed = segs()
        reviewed[0]["text"] = "Chào cậu"
        lines = []
        out = take_subtitle_edits(self.dir, reviewed, lines.append)
        self.assertEqual(out[0]["text"], "Chào cậu")
        self.assertEqual(len(lines), 1)
        self.assertIn("Bỏ qua 1", lines[0])

    def test_take_survives_a_corrupt_edits_file(self):
        (self.dir / EDITS_FILENAME).write_text(json.dumps({"subtitles": {"changed": [{"oops": 1}]}}), encoding="utf-8")
        lines = []
        out = take_subtitle_edits(self.dir, segs(), lines.append)
        self.assertEqual(out, segs())
        self.assertEqual(len(lines), 1)
        self.assertIn("file hỏng", lines[0])
        self.assertTrue((self.dir / LOCK_FILENAME).exists())

    def test_take_without_edits_is_silent_but_still_locks(self):
        lines = []
        out = take_subtitle_edits(self.dir, segs(), lines.append)
        self.assertEqual(out, segs())
        self.assertEqual(lines, [])
        self.assertTrue((self.dir / LOCK_FILENAME).exists())

    def test_lock_decides_whether_subtitles_are_editable(self):
        self.assertTrue(subtitle_edits_open(self.dir, has_clips=False))
        self.assertFalse(subtitle_edits_open(self.dir, has_clips=True))
        lock_subtitle_edits(self.dir)
        self.assertTrue((self.dir / LOCK_FILENAME).exists())
        self.assertFalse(subtitle_edits_open(self.dir, has_clips=False))
        unlock_subtitle_edits(self.dir)
        self.assertTrue(subtitle_edits_open(self.dir, has_clips=False))
        unlock_subtitle_edits(self.dir)  # không có file cũng không lỗi


if __name__ == "__main__":
    unittest.main()
