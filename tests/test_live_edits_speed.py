"""Z5: tốc độ video chỉnh ở bản dở/xem trước được giữ qua lần ghi bản dở kế tiếp."""
import copy
import unittest

from src.timeline.live_edits import apply_edits, diff_edits
from tests.test_live_edits import MixEditsTests

mixed = MixEditsTests.mixed


class VideoSpeedEditsTests(unittest.TestCase):
    def test_speed_edit_is_recorded_and_survives_newer_snapshot(self):
        base = mixed(2)
        now = copy.deepcopy(base)
        now["video_speed"] = 1.25
        edits = diff_edits(base, now)
        self.assertEqual(edits, {"mix": {"video_speed": 1.25}})
        self.assertEqual(apply_edits(mixed(4), edits)["video_speed"], 1.25)

    def test_no_edit_keeps_key_absent(self):
        base = mixed(2)
        self.assertEqual(diff_edits(base, copy.deepcopy(base)), {})
        self.assertNotIn("video_speed", apply_edits(mixed(4), {}))

    def test_one_is_a_real_edit_when_base_has_none(self):
        base = mixed(2)
        now = copy.deepcopy(base)
        now["video_speed"] = 1.0
        self.assertEqual(diff_edits(base, now), {"mix": {"video_speed": 1.0}})

    def test_rounding_below_a_step_is_not_an_edit(self):
        base = mixed(2, video_speed=1.25)
        now = copy.deepcopy(base)
        now["video_speed"] = 1.2500001
        self.assertEqual(diff_edits(base, now), {})

    def test_change_from_existing_value(self):
        base = mixed(2, video_speed=1.25)
        now = copy.deepcopy(base)
        now["video_speed"] = 2.0
        edits = diff_edits(base, now)
        self.assertEqual(edits, {"mix": {"video_speed": 2.0}})
        self.assertEqual(apply_edits(mixed(4, video_speed=1.25), edits)["video_speed"], 2.0)

    def test_other_mix_edits_do_not_touch_speed(self):
        base = mixed(2)
        now = copy.deepcopy(base)
        now["music_volume"] = 0.5
        self.assertNotIn("video_speed", diff_edits(base, now)["mix"])


if __name__ == "__main__":
    unittest.main()
