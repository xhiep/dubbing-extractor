"""Regression tests for FFmpeg dubbing command construction."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules.tts.audio_dubber import _build_dub_track


class AudioDubberTests(unittest.TestCase):
    def test_large_dub_uses_short_paths_and_filter_script(self):
        with tempfile.TemporaryDirectory() as temp:
            dub_dir = Path(temp) / "dub_segments"
            dub_dir.mkdir()
            placements = [(dub_dir / f"seg_{index:04d}.wav", index * 1.25) for index in range(354)]
            out_path = Path(temp) / "audio_long_tieng.wav"
            observed = {}

            def fake_run(command, log_cb=None, cwd=None):
                script = Path(cwd) / command[command.index("-filter_complex_script") + 1]
                observed["command"] = command
                observed["cwd"] = cwd
                observed["script"] = script
                observed["graph"] = script.read_text(encoding="utf-8")

            with patch("src.modules.tts.audio_dubber._run", side_effect=fake_run):
                _build_dub_track(placements, 500.0, out_path)

            command = observed["command"]
            self.assertEqual(observed["cwd"], dub_dir)
            self.assertIn("-filter_complex_script", command)
            self.assertNotIn("-filter_complex", command)
            self.assertLess(len(" ".join(command)), 10_000)
            self.assertIn("[354:a]adelay=441250|441250[seg354]", observed["graph"])
            self.assertFalse(observed["script"].exists())


if __name__ == "__main__":
    unittest.main()
