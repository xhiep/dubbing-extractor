"""WinError 206: hàng nghìn đoạn thoại không được dồn vào một dòng lệnh ffmpeg."""
import shutil
import subprocess
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from src.modules.tts import audio_dubber as ad

from src.modules.video_processing.ffmpeg_wrapper import ffmpeg_cmd

FF = ffmpeg_cmd() or shutil.which("ffmpeg")
RATE = 24000
AMP = 8000
CMD_LIMIT = 30000  # Windows CreateProcess tối đa 32767 ký tự


def _write_const_wav(path: Path, seconds: float, amp: int = AMP):
    n = int(RATE * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack("<h", amp) * n)


def _supports_slash_filter_complex(ff_bin: str) -> bool:
    with tempfile.NamedTemporaryFile("w", suffix=".fc", delete=False, encoding="utf-8") as tmp:
        tmp.write("[0:a]anull[out]")
        script = tmp.name
    try:
        res = subprocess.run(
            [ff_bin, "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
             "-t", "0.02", "-/filter_complex", script, "-map", "[out]", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        return res.returncode == 0
    finally:
        Path(script).unlink(missing_ok=True)


_USE_LEGACY_SCRIPT = bool(FF) and not _supports_slash_filter_complex(FF)


def _compat(cmd):
    """ffmpeg cũ (<7) chưa có `-/filter_complex`; chỉ đổi sang tên cũ khi ffmpeg không hỗ trợ `-/filter_complex`."""
    if not _USE_LEGACY_SCRIPT:
        return cmd
    return ["-filter_complex_script" if part == "-/filter_complex" else part for part in cmd]


def _read(path: Path):
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1
        raw = w.readframes(w.getnframes())
    return struct.unpack(f"<{len(raw) // 2}h", raw)


@unittest.skipUnless(FF, "cần ffmpeg")
class ManySegmentsTests(unittest.TestCase):
    def test_many_segments_split_into_short_commands_and_stay_in_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            dub_dir = Path(temp) / "dub_segments"
            dub_dir.mkdir()
            placements = []
            for i in range(850):
                path = dub_dir / f"seg_{i + 1:04d}.wav"
                # đoạn 399 dài 2s, tràn sang đợt kế tiếp để thử cộng chồng giữa các đợt
                _write_const_wav(path, 2.0 if i == 399 else 0.2)
                placements.append((path, i * 0.5))
            out = Path(temp) / "track.wav"
            lengths = []
            real_run = ad._run

            def spy(cmd, log_cb=None, cwd=None):
                lengths.append(len(" ".join(map(str, cmd))))
                return real_run(_compat(cmd), log_cb, cwd=cwd)

            total = 850 * 0.5 + 1.0
            # đường ffmpeg (dự phòng khi WAV khác định dạng); đường cộng trong RAM thử ở test riêng bên dưới
            with patch.object(ad, "_run", side_effect=spy), patch.object(ad, "_mix_in_memory", return_value=False):
                ad._build_dub_track(placements, total, out)

            self.assertGreater(len(lengths), 2, "phải chia thành nhiều đợt")
            self.assertLess(max(lengths), CMD_LIMIT, "dòng lệnh quá dài cho Windows")
            samples = _read(out)
            self.assertAlmostEqual(len(samples) / RATE, total, delta=0.05)

            def level(t):  # mức tại thời điểm t (giây), lấy giữa mẫu
                return samples[int(t * RATE)]

            for i in (0, 1, 398, 404, 799, 800, 849):
                start = i * 0.5
                dur = 0.2
                self.assertAlmostEqual(level(start + 0.1), AMP, delta=300, msg=f"đoạn {i} mất/lệch")
                self.assertAlmostEqual(level(start + 0.35), 0, delta=300, msg=f"đoạn {i} kéo dài sai")
                self.assertAlmostEqual(level(start - 0.05) if i else 0, 0, delta=300, msg=f"đoạn {i} đến sớm")
            # đoạn 399 (199.5s..201.5s) chồng lên đoạn 400 (200.0s..200.2s) ở đợt sau: phải cộng lại
            self.assertAlmostEqual(level(200.1), 2 * AMP, delta=300, msg="mất phần tràn giữa các đợt")
            self.assertAlmostEqual(level(201.3), AMP, delta=300, msg="đuôi đoạn dài bị cắt")

    def test_small_job_stays_single_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            dub_dir = Path(temp) / "dub_segments"
            dub_dir.mkdir()
            placements = []
            for i in range(30):
                path = dub_dir / f"seg_{i + 1:04d}.wav"
                _write_const_wav(path, 0.2)
                placements.append((path, i * 0.5))
            calls = []
            real_run = ad._run
            with patch.object(ad, "_run", side_effect=lambda c, l=None, cwd=None: (calls.append(1), real_run(_compat(c), l, cwd=cwd))[1]), \
                    patch.object(ad, "_mix_in_memory", return_value=False):
                ad._build_dub_track(placements, 16.0, Path(temp) / "t.wav")
            self.assertEqual(len(calls), 1)

    def test_in_memory_mix_matches_ffmpeg(self):
        with tempfile.TemporaryDirectory() as temp:
            dub_dir = Path(temp) / "dub_segments"
            dub_dir.mkdir()
            placements = []
            for i in range(850):
                path = dub_dir / f"seg_{i + 1:04d}.wav"
                _write_const_wav(path, 2.0 if i == 399 else 0.2, amp=AMP if i % 3 else 30000)  # có chỗ cộng vượt 16-bit
                placements.append((path, i * 0.5 + 0.0004 * i))
            total = 850 * 0.5 + 1.0
            fast, slow = Path(temp) / "fast.wav", Path(temp) / "slow.wav"
            real_run = ad._run
            calls = []
            with patch.object(ad, "_run", side_effect=lambda c, l=None, cwd=None: (calls.append(1), real_run(_compat(c), l, cwd=cwd))[1]):
                ad._build_dub_track(placements, total, fast)
            self.assertEqual(calls, [], "đường RAM không được gọi ffmpeg")
            with patch.object(ad, "_run", side_effect=lambda c, l=None, cwd=None: real_run(_compat(c), l, cwd=cwd)), \
                    patch.object(ad, "_mix_in_memory", return_value=False):
                ad._build_dub_track(placements, total, slow)
            a, b = _read(fast), _read(slow)
            self.assertLessEqual(abs(len(a) - len(b)), 1)
            n = min(len(a), len(b))
            self.assertEqual(max(abs(x - y) for x, y in zip(a[:n], b[:n])), 0, "RAM và ffmpeg phải ra cùng mẫu")


if __name__ == "__main__":
    unittest.main()
