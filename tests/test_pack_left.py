import unittest

from src.timeline.autofit import pack_left
from src.timeline.commands import CommandStack, make_pack_left_command
from src.timeline.model import Clip, Track


def _clip(cid, start, dur, target_start, target_end=None, speed=1.0):
    return Clip(
        id=cid,
        raw_audio=f"c{cid}.wav",
        start_ms=start,
        raw_duration_ms=int(round(dur * speed)),
        speed=speed,
        target_start_ms=target_start,
        target_end_ms=target_end if target_end is not None else target_start + dur,
    )


def _starts(clips):
    return {c.id: c.start_ms for c in clips}


class PackLeftPureTests(unittest.TestCase):
    def test_clips_after_anchor_move_left_to_their_sub(self):
        # Neo #1 đã chỉnh tay đúng chỗ; #2..#4 còn nằm trễ ~10s so với sub.
        clips = [
            _clip(1, 0, 1000, 0),
            _clip(2, 10_000, 1000, 2000),
            _clip(3, 11_500, 1000, 4000),
            _clip(4, 13_000, 1000, 6000),
        ]
        res = pack_left(clips, anchor_clip_id=1)
        self.assertEqual(_starts(clips), {1: 0, 2: 2000, 3: 4000, 4: 6000})
        self.assertEqual(res.moved_count, 3)
        self.assertEqual(res.recovered_ms, 8000 + 7500 + 7000)
        self.assertEqual(res.max_lag_after_ms, 0)

    def test_anchor_itself_never_moves(self):
        clips = [_clip(1, 5000, 1000, 0), _clip(2, 9000, 1000, 1000)]
        pack_left(clips, anchor_clip_id=1)
        self.assertEqual(clips[0].start_ms, 5000)

    def test_clips_before_anchor_untouched(self):
        clips = [_clip(1, 9000, 1000, 0), _clip(2, 12_000, 1000, 100), _clip(3, 20_000, 1000, 15_000)]
        pack_left(clips, anchor_clip_id=2)
        self.assertEqual(clips[0].start_ms, 9000)
        self.assertEqual(clips[1].start_ms, 12_000)

    def test_cannot_overlap_previous_clip_and_keeps_gap(self):
        # #2 dài 3s ở sub 0..1s => tràn; #3 có sub ngay 1s nhưng phải đợi #2 xong + 40ms.
        clips = [
            _clip(1, 0, 500, 0),
            _clip(2, 5000, 3000, 600, 1600),
            _clip(3, 9000, 1000, 1000, 2000),
        ]
        res = pack_left(clips, anchor_clip_id=1, min_gap_ms=40)
        self.assertEqual(clips[1].start_ms, 600)
        self.assertEqual(clips[2].start_ms, 600 + 3000 + 40)
        # #3 vẫn trễ so với sub của nó: báo đúng mức trễ còn lại.
        self.assertEqual(res.max_lag_after_ms, clips[2].start_ms - 1000)

    def test_never_moves_right_even_if_before_its_sub(self):
        clips = [_clip(1, 0, 500, 0), _clip(2, 1000, 500, 8000)]
        res = pack_left(clips, anchor_clip_id=1)
        self.assertEqual(clips[1].start_ms, 1000)
        self.assertEqual(res.moved_count, 0)
        self.assertEqual(res.recovered_ms, 0)

    def test_overlapping_clip_is_not_pushed_right(self):
        # Người dùng kéo neo đè lên #2: không tự đẩy #2 sang phải.
        clips = [_clip(1, 1000, 3000, 0), _clip(2, 2000, 1000, 0)]
        pack_left(clips, anchor_clip_id=1)
        self.assertEqual(clips[1].start_ms, 2000)

    def test_clip_after_a_short_overlapped_clip_still_waits_for_the_long_one(self):
        # Neo dài 5s; #2 ngắn bị kéo đè lên neo (đứng yên); #3 không được chui vào giữa neo.
        clips = [_clip(1, 0, 5000, 0), _clip(2, 1000, 500, 0), _clip(3, 9000, 1000, 1600)]
        pack_left(clips, anchor_clip_id=1, min_gap_ms=40)
        self.assertEqual(clips[1].start_ms, 1000)
        self.assertEqual(clips[2].start_ms, 5040)

    def test_no_anchor_packs_whole_track(self):
        clips = [_clip(1, 7000, 1000, 0), _clip(2, 9000, 1000, 2000)]
        pack_left(clips, anchor_clip_id=None)
        self.assertEqual(_starts(clips), {1: 0, 2: 2000})

    def test_unknown_anchor_changes_nothing(self):
        clips = [_clip(1, 7000, 1000, 0)]
        res = pack_left(clips, anchor_clip_id=99)
        self.assertEqual(clips[0].start_ms, 7000)
        self.assertEqual(res.moved_count, 0)

    def test_order_follows_current_position_not_list_order(self):
        clips = [_clip(2, 9000, 1000, 2000), _clip(1, 0, 1000, 0)]
        pack_left(clips, anchor_clip_id=1)
        self.assertEqual(_starts(clips), {1: 0, 2: 2000})

    def test_speed_is_never_changed(self):
        clips = [_clip(1, 0, 1000, 0), _clip(2, 9000, 2000, 1500, speed=1.2)]
        pack_left(clips, anchor_clip_id=1)
        self.assertEqual(clips[1].speed, 1.2)

    def test_long_drift_is_recovered_in_one_pass(self):
        clips = [_clip(1, 0, 1000, 0)]
        for i in range(2, 502):
            sub = (i - 1) * 3000
            clips.append(_clip(i, sub + 170_000, 1000, sub))
        pack_left(clips, anchor_clip_id=1)
        self.assertTrue(all(c.start_ms == c.target_start_ms for c in clips))


class PackLeftCommandTests(unittest.TestCase):
    def test_apply_undo_redo(self):
        track = Track(id="A2", type="dub", clips=[_clip(1, 0, 1000, 0), _clip(2, 9000, 1000, 2000)])
        stack = CommandStack()
        out = []
        stack.execute(make_pack_left_command(track, 1, result_out=out))
        self.assertEqual(track.clips[1].start_ms, 2000)
        self.assertEqual(out[0].moved_count, 1)
        stack.undo()
        self.assertEqual(track.clips[1].start_ms, 9000)
        stack.redo()
        self.assertEqual(track.clips[1].start_ms, 2000)

    def test_command_snapshot_is_taken_when_applied_not_created(self):
        track = Track(id="A2", type="dub", clips=[_clip(1, 0, 1000, 0), _clip(2, 9000, 1000, 2000)])
        cmd = make_pack_left_command(track, 1)
        track.clips[1].start_ms = 8000  # người dùng kéo thêm trước khi lệnh chạy
        cmd.apply()
        cmd.revert()
        self.assertEqual(track.clips[1].start_ms, 8000)


if __name__ == "__main__":
    unittest.main()
