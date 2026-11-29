"""Regression tests for FFmpeg dubbing command construction."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.tts.audio_dubber import _build_dub_track, _group_dub_segments


class AudioDubberTests(unittest.TestCase):
    def test_groups_adjacent_subtitles_into_natural_phrases(self):
        clusters = _group_dub_segments([
            {"start": 0.0, "end": 1.0, "text": "Xin chao"},
            {"start": 1.2, "end": 2.0, "text": "ban nhe"},
            {"start": 3.0, "end": 4.0, "text": "Cau moi"},
        ])

        self.assertEqual(clusters, [
            {"start": 0.0, "end": 2.0, "text": "Xin chao ban nhe"},
            {"start": 3.0, "end": 4.0, "text": "Cau moi"},
        ])

    def test_keeps_cluster_under_duration_and_text_limits(self):
        long_text = "a" * 420
        clusters = _group_dub_segments([
            {"start": 0.0, "end": 1.0, "text": long_text},
            {"start": 1.1, "end": 2.0, "text": "next"},
            {"start": 2.1, "end": 20.0, "text": "late"},
        ])

        self.assertEqual(len(clusters), 3)
        self.assertEqual(clusters[1]["text"], "next")
    def test_large_dub_uses_short_paths_and_filter_script(self):
        with tempfile.TemporaryDirectory() as temp:
            dub_dir = Path(temp) / "dub_segments"
            dub_dir.mkdir()
            placements = [(dub_dir / f"seg_{index:04d}.wav", index * 1.25) for index in range(354)]
            out_path = Path(temp) / "audio_long_tieng.wav"
            observed = {}

            def fake_run(command, log_cb=None, cwd=None):
                script = Path(cwd) / command[command.index("-/filter_complex") + 1]
                observed["command"] = command
                observed["cwd"] = cwd
                observed["script"] = script
                observed["graph"] = script.read_text(encoding="utf-8")

            with patch("src.modules.tts.audio_dubber._run", side_effect=fake_run):
                _build_dub_track(placements, 500.0, out_path)

            command = observed["command"]
            self.assertEqual(observed["cwd"], dub_dir)
            self.assertIn("-/filter_complex", command)
            self.assertNotIn("-filter_complex", command)
            self.assertLess(len(" ".join(command)), 10_000)
            self.assertIn("[354:a]adelay=441250|441250[seg354]", observed["graph"])
            self.assertFalse(observed["script"].exists())


if __name__ == "__main__":
    unittest.main()
