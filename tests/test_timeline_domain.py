import json
import tempfile
import unittest
from pathlib import Path

from src.timeline.autofit import autofit_clip, autofit_track
from src.timeline.commands import (
    Command,
    CommandStack,
    compute_trim_left,
    compute_trim_right,
    make_add_marker_command,
    make_autofit_command,
    make_delete_clips_command,
    make_edit_clip_command,
    make_edit_subtitle_command,
    make_move_clips_command,
    make_move_subtitles_command,
    make_split_clip_command,
    make_trim_clip_command,
)
from src.timeline.model import (
    Clip,
    Project,
    SubtitleItem,
    Track,
    find_overlapping_clip_ids,
    find_red_clip_ids,
    load_project,
    migrate_v1_dict,
)
from src.timeline.snapping import collect_snap_points, snap_clip_move, snap_ms


class TimelineDomainTests(unittest.TestCase):
    def test_round_trip_and_autofit(self):
        project = Project.from_dict(
            {
                "video": "v.mp4",
                "tracks": [
                    {
                        "id": "A2",
                        "clips": [
                            {
                                "id": 1,
                                "raw_audio": "a.wav",
                                "raw_duration_ms": 2000,
                                "target": {"start_ms": 0, "end_ms": 1000},
                            }
                        ],
                    }
                ],
            }
        )
        clip = project.tracks[0].clips[0]
        self.assertTrue(autofit_clip(clip, 1000, 3500))
        self.assertEqual(Project.from_dict(project.to_dict()).tracks[0].clips[0].start_ms, 1000)

    def test_target_window_preserved_independently_of_clip_move(self):
        project = Project.from_dict(
            {
                "video": "v.mp4",
                "tracks": [
                    {
                        "id": "A2",
                        "clips": [
                            {
                                "id": 1,
                                "raw_audio": "a.wav",
                                "start_ms": 1500,
                                "raw_duration_ms": 1200,
                                "speed": 1.0,
                                "target": {"start_ms": 1000, "end_ms": 2500},
                            }
                        ],
                    }
                ],
            }
        )
        reloaded = Project.from_dict(project.to_dict())
        clip = reloaded.dub_track.clips[0]
        self.assertEqual(clip.start_ms, 1500)
        self.assertEqual(clip.target_start_ms, 1000)
        self.assertEqual(clip.target_end_ms, 2500)
        self.assertTrue(clip.overflows_target)  # 1500 + 1200 = 2700 > 2500

    def test_v1_migration_creates_bak_and_computes_speed(self):
        v1 = {
            "version": 1,
            "video": "demo.mp4",
            "audio_track": "audio_long_tieng.wav",
            "entries": [
                {
                    "id": 1,
                    "start": 1.0,
                    "end": 3.0,
                    "text": "Xin chao",
                    "audio": "seg_0001.wav",
                    "raw_audio": "seg_0001_raw.wav",
                    "raw_duration": 2.6,
                    "duration": 2.0,
                }
            ],
        }
        migrated = migrate_v1_dict(v1)
        self.assertEqual(migrated["version"], 2)
        c = migrated["tracks"][0]["clips"][0]
        self.assertEqual(c["start_ms"], 1000)
        self.assertEqual(c["raw_duration_ms"], 2600)
        self.assertAlmostEqual(c["speed"], 1.3, places=3)
        self.assertEqual(c["target"], {"start_ms": 1000, "end_ms": 3000})

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dub_timeline.json"
            path.write_text(json.dumps(v1), encoding="utf-8")
            project, was_migrated = load_project(path, backup_v1=True)
            self.assertTrue(was_migrated)
            bak = path.with_suffix(".json.bak")
            self.assertTrue(bak.exists())
            self.assertEqual(json.loads(bak.read_text(encoding="utf-8"))["version"], 1)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 2)
            self.assertEqual(len(project.dub_track.clips), 1)

    def test_commands_move_trim_split_delete_autofit_undo_redo(self):
        c1 = Clip(id=1, raw_audio="s1.wav", start_ms=1000, raw_duration_ms=2000, target_start_ms=1000, target_end_ms=3000, text="mot")
        c2 = Clip(id=2, raw_audio="s2.wav", start_ms=4000, raw_duration_ms=1000, target_start_ms=4000, target_end_ms=5000, text="hai")
        track = Track(id="A2", type="dub", clips=[c1, c2])
        project = Project(video="v.mp4", tracks=[track], scene_cuts=[2500])
        stack = CommandStack()

        # Move + ripple
        stack.execute(make_move_clips_command(track, [1], 500, ripple=True))
        self.assertEqual((c1.start_ms, c2.start_ms), (1500, 4500))
        stack.undo()
        self.assertEqual((c1.start_ms, c2.start_ms), (1000, 4000))
        stack.redo()
        self.assertEqual((c1.start_ms, c2.start_ms), (1500, 4500))
        stack.undo()

        # Trim left and right
        ns, nti, nto = compute_trim_left(c1, 1200)
        stack.execute(make_trim_clip_command(c1, c1.start_ms, c1.trim_in_ms, c1.trim_out_ms, ns, nti, nto))
        self.assertEqual(c1.start_ms, 1200)
        self.assertEqual(c1.duration_ms, 1800)
        ns2, nti2, nto2 = compute_trim_right(c1, 2600)
        stack.execute(make_trim_clip_command(c1, c1.start_ms, c1.trim_in_ms, c1.trim_out_ms, ns2, nti2, nto2))
        self.assertEqual(c1.end_ms, 2600)
        stack.undo()
        stack.undo()
        self.assertEqual((c1.start_ms, c1.end_ms), (1000, 3000))

        # Split
        split_cmd = make_split_clip_command(track, 1, 2000)
        self.assertIsNotNone(split_cmd)
        stack.execute(split_cmd)
        self.assertEqual(len(track.clips), 3)
        self.assertEqual(track.clips[0].end_ms, 2000)
        self.assertEqual(track.clips[1].start_ms, 2000)
        self.assertEqual(track.clips[1].end_ms, 3000)
        stack.undo()
        self.assertEqual(len(track.clips), 2)
        self.assertEqual(track.clips[0].id, 1)

        # Delete + undo
        del_cmd = make_delete_clips_command(track, [2])
        stack.execute(del_cmd)
        self.assertEqual([c.id for c in track.clips], [1])
        stack.undo()
        self.assertEqual([c.id for c in track.clips], [1, 2])

        # Edit + marker
        stack.execute(make_edit_clip_command(c1, speed=1.4, text="moi"))
        self.assertTrue(c1.speed_warning)
        self.assertEqual(c1.text, "moi")
        stack.execute(make_add_marker_command(project, 2500, "cut"))
        self.assertEqual(len(project.markers), 1)
        stack.undo()
        stack.undo()
        self.assertEqual(c1.text, "mot")

    def test_autofit_track_borrows_gap_and_reports_red(self):
        # c1 fits naturally (short)
        c1 = Clip(id=1, raw_audio="1.wav", start_ms=200, raw_duration_ms=800, target_start_ms=0, target_end_ms=1000)
        # c2 needs 1.25x -> fits inside window without exceeding 1.30
        c2 = Clip(id=2, raw_audio="2.wav", start_ms=2000, raw_duration_ms=1250, target_start_ms=2000, target_end_ms=3000)
        # c3 needs 1.5x over [4000..5000], next starts at 6000 -> borrows gap at 1.30x
        c3 = Clip(id=3, raw_audio="3.wav", start_ms=4000, raw_duration_ms=1500, target_start_ms=4000, target_end_ms=5000)
        # c4 needs 3.0x over [6000..7000] and c5 is at 7050 -> still red after max_speed + borrow
        c4 = Clip(id=4, raw_audio="4.wav", start_ms=6000, raw_duration_ms=3000, target_start_ms=6000, target_end_ms=7000)
        c5 = Clip(id=5, raw_audio="5.wav", start_ms=7050, raw_duration_ms=500, target_start_ms=7050, target_end_ms=8000)
        track = Track(id="A2", type="dub", clips=[c1, c2, c3, c4, c5])

        stack = CommandStack()
        res_holder = []
        stack.execute(make_autofit_command(track, max_speed=1.30, borrow_gap=True, result_out=res_holder))
        res = res_holder[0]
        self.assertEqual(c1.start_ms, 0)
        self.assertEqual(c1.speed, 1.0)
        self.assertLessEqual(c2.end_ms, 3000)
        self.assertLessEqual(c2.speed, 1.30)
        self.assertEqual(res.borrowed_count, 1)
        self.assertEqual(res.red_clip_ids, [4])

        # Undo restores original state
        stack.undo()
        self.assertEqual(c1.start_ms, 200)
        self.assertEqual(c4.speed, 1.0)

    def test_snapping_and_conflicts(self):
        value = [1]
        stack = CommandStack()
        stack.execute(Command(lambda: value.__setitem__(0, 2), lambda: value.__setitem__(0, 1)))
        stack.undo()
        self.assertEqual(value[0], 1)
        stack.redo()
        self.assertEqual(value[0], 2)
        self.assertEqual(snap_ms(1030, [1000]), 1000)

        c1 = Clip(id=1, raw_audio="1.wav", start_ms=0, raw_duration_ms=1500, target_start_ms=0, target_end_ms=1000)
        c2 = Clip(id=2, raw_audio="2.wav", start_ms=1200, raw_duration_ms=800, target_start_ms=1200, target_end_ms=2200)
        project = Project(video="v.mp4", tracks=[Track(id="A2", type="dub", clips=[c1, c2])], scene_cuts=[3000])

        self.assertEqual(find_overlapping_clip_ids([c1, c2]), {1, 2})
        self.assertEqual(find_red_clip_ids([c1, c2]), {1})

        pts = collect_snap_points(project, playhead_ms=2500, exclude_clip_ids={2})
        self.assertIn(3000, pts)
        self.assertIn(2500, pts)
        snapped, guide = snap_clip_move(2170, 810, pts, threshold_ms=80)
        self.assertEqual((snapped, guide), (2190, 3000))  # right edge 2980 (dist 20) snaps to scene cut 3000


    def test_subtitles_seed_from_legacy_roundtrip_and_isolation_from_autofit_and_a2(self):
        # Old v2 dict without "subtitles" key seeds SubtitleItems from Clip.target_*
        legacy_v2 = {
            "version": 2,
            "video": "v.mp4",
            "tracks": [
                {
                    "id": "A2",
                    "type": "dub",
                    "clips": [
                        {
                            "id": 1,
                            "raw_audio": "1.wav",
                            "start_ms": 1000,
                            "raw_duration_ms": 1400,
                            "speed": 1.0,
                            "target": {"start_ms": 1000, "end_ms": 2000},
                            "text": "Câu một",
                        },
                        {
                            "id": 2,
                            "raw_audio": "2.wav",
                            "start_ms": 3000,
                            "raw_duration_ms": 900,
                            "speed": 1.0,
                            "target": {"start_ms": 3000, "end_ms": 4000},
                            "text": "Câu hai",
                        },
                    ],
                }
            ],
        }
        project = Project.from_dict(legacy_v2)
        self.assertEqual(len(project.subtitles), 2)
        self.assertEqual((project.subtitles[0].start_ms, project.subtitles[0].end_ms, project.subtitles[0].clip_id), (1000, 2000, 1))
        self.assertEqual(project.duration_ms(), 4000)

        # Edit/move subtitles -> A2 clips, Clip.target_*, red clip IDs, and autofit stay invariant
        c1 = project.dub_track.clip_by_id(1)
        c2 = project.dub_track.clip_by_id(2)
        red_before = find_red_clip_ids(project.dub_track.clips)
        self.assertEqual(red_before, {1})

        make_move_subtitles_command(project, [1], 5000).apply()
        make_edit_subtitle_command(project, project.subtitle_by_id(1), start_ms=8000, end_ms=9500).apply()
        self.assertGreaterEqual(project.duration_ms(), 9500)
        self.assertEqual((c1.start_ms, c1.target_start_ms, c1.target_end_ms), (1000, 1000, 2000))
        self.assertEqual(find_red_clip_ids(project.dub_track.clips), red_before)

        # Autofit still fits c1 using original target window [1000, 2000], ignoring subtitle at [8000, 9500]
        res = autofit_track(project.dub_track.clips, max_speed=1.30, borrow_gap=True)
        self.assertEqual((project.subtitle_by_id(1).start_ms, project.subtitle_by_id(1).end_ms), (8000, 9500))
        self.assertLessEqual(c1.end_ms, 2800)
        self.assertEqual(res.borrowed_count, 1)

        # Moving A2 clip c2 does not move SubtitleItem #2
        make_move_clips_command(project.dub_track, [2], 1200).apply()
        self.assertEqual(c2.start_ms, 4200)
        self.assertEqual((project.subtitle_by_id(2).start_ms, project.subtitle_by_id(2).end_ms), (3000, 4000))

        # Round-trip save/load preserves edited subtitles
        reloaded = Project.from_dict(project.to_dict())
        self.assertEqual((reloaded.subtitle_by_id(1).start_ms, reloaded.subtitle_by_id(1).end_ms), (8000, 9500))
        self.assertEqual((reloaded.subtitle_by_id(2).start_ms, reloaded.subtitle_by_id(2).end_ms), (3000, 4000))

if __name__ == "__main__":
    unittest.main()
