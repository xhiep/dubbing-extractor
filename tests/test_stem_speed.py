import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from src.timeline.stem_speed import prepare_stretched_stem, stretched_sources
from src.timeline.video_speed import atempo_chain

HAS_FFMPEG = shutil.which("ffmpeg") is not None


def _write_wav(path: Path, seconds: float, rate: int = 8000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(seconds * rate))


def _duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


class AtempoChainTests(unittest.TestCase):
    def test_single_stage_within_two(self):
        self.assertEqual(atempo_chain(1.25), "atempo=1.25000")
        self.assertEqual(atempo_chain(0.5), "atempo=0.50000")
        self.assertEqual(atempo_chain(2.0), "atempo=2.00000")

    def test_two_stages_above_two(self):
        self.assertEqual(atempo_chain(4.0), "atempo=2.0,atempo=2.00000")
        self.assertEqual(atempo_chain(3.0), "atempo=2.0,atempo=1.50000")

    def test_product_equals_speed(self):
        import re
        for speed in (0.5, 0.8, 1.0, 1.7, 2.0, 2.5, 3.99, 4.0):
            factor = 1.0
            for value in re.findall(r"atempo=([0-9.]+)", atempo_chain(speed)):
                factor *= float(value)
            self.assertAlmostEqual(factor, speed, places=4)

    def test_out_of_range_is_clamped(self):
        self.assertEqual(atempo_chain(0.1), atempo_chain(0.5))
        self.assertEqual(atempo_chain(9), atempo_chain(4.0))


@unittest.skipUnless(HAS_FFMPEG, "cần ffmpeg")
class PrepareStemTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.src = self.dir / "audio_giong_noi.wav"
        _write_wav(self.src, 4.0)
        self.cache = self.dir / "cache"

    def test_faster_is_shorter_by_the_speed_factor(self):
        out = prepare_stretched_stem(self.src, self.cache, 2.0, ffmpeg="ffmpeg")
        self.assertAlmostEqual(_duration(out), 2.0, delta=0.1)

    def test_slower_is_longer(self):
        out = prepare_stretched_stem(self.src, self.cache, 0.5, ffmpeg="ffmpeg")
        self.assertAlmostEqual(_duration(out), 8.0, delta=0.15)

    def test_second_call_hits_cache_without_running_ffmpeg(self):
        first = prepare_stretched_stem(self.src, self.cache, 1.5, ffmpeg="ffmpeg")
        calls = []
        second = prepare_stretched_stem(
            self.src, self.cache, 1.5, ffmpeg="ffmpeg", run=lambda *a, **k: calls.append(a)
        )
        self.assertEqual(first, second)
        self.assertEqual(calls, [])

    def test_source_change_invalidates_cache(self):
        first = prepare_stretched_stem(self.src, self.cache, 1.5, ffmpeg="ffmpeg")
        _write_wav(self.src, 6.0)
        second = prepare_stretched_stem(self.src, self.cache, 1.5, ffmpeg="ffmpeg")
        self.assertNotEqual(first, second)
        self.assertAlmostEqual(_duration(second), 4.0, delta=0.1)

    def test_video_source_is_accepted_via_audio_only(self):
        # nguồn là file có thể có hình: lệnh phải bỏ hình (-vn), kiểm bằng lệnh thật được gửi đi
        seen = []

        def spy(cmd, **kw):
            seen.append(list(cmd))
            return subprocess.run(cmd, **kw)

        prepare_stretched_stem(self.src, self.cache, 1.25, ffmpeg="ffmpeg", run=spy)
        self.assertIn("-vn", seen[0])


class PrepareStemFailureTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.src = self.dir / "a.wav"
        _write_wav(self.src, 1.0)
        self.cache = self.dir / "cache"

    def _failing(self, cmd, **kw):
        Path(cmd[-1]).write_bytes(b"x" * 200)  # ffmpeg chết giữa chừng, để lại file dở
        return subprocess.CompletedProcess(cmd, 1, "", "boom")

    def test_failure_raises_and_leaves_no_partial_file(self):
        with self.assertRaises(RuntimeError):
            prepare_stretched_stem(self.src, self.cache, 1.5, ffmpeg="ffmpeg", run=self._failing)
        self.assertEqual(list(self.cache.glob("*")), [])

    def test_output_is_written_to_temp_then_renamed(self):
        written = []

        def fake(cmd, **kw):
            written.append(cmd[-1])
            Path(cmd[-1]).write_bytes(b"x" * 200)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        out = prepare_stretched_stem(self.src, self.cache, 1.5, ffmpeg="ffmpeg", run=fake)
        self.assertNotEqual(Path(written[0]), out)  # ghi vào tên tạm, không phải tên cuối
        self.assertTrue(out.exists())
        self.assertEqual(sorted(p.name for p in self.cache.glob("*")), [out.name])

    def test_speed_one_is_not_processed(self):
        out = prepare_stretched_stem(self.src, self.cache, 1.0, ffmpeg="ffmpeg", run=self._failing)
        self.assertEqual(out, self.src)

    def test_missing_source_raises(self):
        with self.assertRaises(FileNotFoundError):
            prepare_stretched_stem(self.dir / "nope.wav", self.cache, 1.5, ffmpeg="ffmpeg")


class StretchedSourcesTests(unittest.TestCase):
    def setUp(self):
        self.a1 = Path("/x/audio_giong_noi.wav")
        self.music = Path("/x/audio_nhac_nen.wav")
        self.cache = Path("/x/cache")

    def fake(self, src, cache, speed):
        return Path(f"/s/{src.stem}_x{speed:.2f}.wav")

    def test_no_override_or_speed_one_returns_inputs(self):
        for speed in (None, 1.0, 1.001):
            res = stretched_sources(self.a1, self.music, self.cache, speed, stretch=self.fake)
            self.assertEqual((res.a1, res.music, res.warnings), (self.a1, self.music, []))

    def test_both_are_stretched(self):
        res = stretched_sources(self.a1, self.music, self.cache, 1.5, stretch=self.fake)
        self.assertEqual(res.a1, Path("/s/audio_giong_noi_x1.50.wav"))
        self.assertEqual(res.music, Path("/s/audio_nhac_nen_x1.50.wav"))

    def test_none_inputs_stay_none(self):
        res = stretched_sources(self.a1, None, self.cache, 1.5, stretch=self.fake)
        self.assertIsNone(res.music)
        self.assertIsNotNone(res.a1)

    def test_failed_stem_is_dropped_with_warning_not_used_unstretched(self):
        def boom(src, cache, speed):
            if "nhac" in src.name:
                raise RuntimeError("ffmpeg hỏng")
            return self.fake(src, cache, speed)

        res = stretched_sources(self.a1, self.music, self.cache, 1.5, stretch=boom)
        self.assertIsNone(res.music)
        self.assertEqual(res.a1, Path("/s/audio_giong_noi_x1.50.wav"))
        self.assertEqual(len(res.warnings), 1)
        self.assertIn("audio_nhac_nen.wav", res.warnings[0])

    def test_speed_is_clamped_before_stretching(self):
        seen = []
        stretched_sources(self.a1, None, self.cache, 99, stretch=lambda s, c, sp: seen.append(sp) or s)
        self.assertEqual(seen, [4.0])


if __name__ == "__main__":
    unittest.main()
