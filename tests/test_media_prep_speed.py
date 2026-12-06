"""Z3: MediaPrepWorker dùng stem đã co giãn. Trích đúng mã lớp từ file nguồn (không cần PySide6)."""
import ast
import shutil
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[1] / "src" / "views" / "timeline_editor.py"
HAS_FFMPEG = shutil.which("ffmpeg") is not None


class _Signal:
    def __init__(self, *_a):
        pass

    def __set_name__(self, _owner, name):
        self._name = "_sig_" + name

    def __get__(self, obj, _type=None):
        if obj is None:
            return self
        return obj.__dict__.setdefault(self._name, _Recorder())


class _Recorder:
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


def _load_worker(ns_extra):
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MediaPrepWorker")
    from src.timeline.stem_speed import prepare_stretched_stem, stretched_sources as real

    def stretched_sources(a1, music, cache, speed):  # ffmpeg chỉ rõ: không kéo theo gói `modules` (cần torch)
        return real(a1, music, cache, speed, stretch=lambda s, c, sp: prepare_stretched_stem(s, c, sp, ffmpeg="ffmpeg"))

    ns = {"QObject": object, "Signal": _Signal, "threading": threading, "Path": Path, "Any": Any,
          "stretched_sources": stretched_sources, "annotations": __import__("__future__").annotations}
    ns.update(ns_extra)
    exec(compile(ast.Module([node], []), str(SRC), "exec"), ns)
    return ns["MediaPrepWorker"]


def _wav(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x01\x00" * int(seconds * 8000))


def _dur(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


class MediaPrepSpeedTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        d = Path(self._tmp.name)
        self.video = d / "video_goc.mp4"
        self.video.write_bytes(b"v" * 100)
        self.vocals = d / "audio_giong_noi.wav"
        self.music = d / "audio_nhac_nen.wav"
        _wav(self.vocals, 4.0)
        _wav(self.music, 4.0)
        self.cache = d / "cache"
        self.peaks, self.mm = [], []
        self.cls = _load_worker({
            "ensure_preview_proxy": lambda v, c: v,
            "extract_peaks": lambda p, c: self.peaks.append(Path(p)) or "peaks",
            "ensure_pcm_f32_memmap": lambda p, c: self.mm.append(Path(p)) or "mm",
            "get_cached_scene_cuts": lambda v, c: [],
            "detect_scene_cuts": lambda *a, **k: [],
        })

    def _run(self, speed, vocals=True, music=True):
        w = self.cls(self.video, self.cache, self.cache, [], False,
                     vocals_path=self.vocals if vocals else None,
                     music_path=self.music if music else None, video_speed=speed)
        w._prepare()
        return w

    def test_no_override_uses_original_stems(self):
        for speed in (None, 1.0):
            self.peaks.clear(), self.mm.clear()
            w = self._run(speed)
            self.assertEqual(self.peaks, [self.vocals])
            self.assertEqual(self.mm, [self.vocals, self.music])
            self.assertFalse(any("co giãn" in c[0] for c in w.status.calls))

    def test_no_vocals_falls_back_to_video_audio_as_before(self):
        self._run(None, vocals=False)
        self.assertEqual(self.peaks, [self.video])

    @unittest.skipUnless(HAS_FFMPEG, "cần ffmpeg")
    def test_override_feeds_stretched_files_to_peaks_and_memmap(self):
        w = self._run(2.0)
        self.assertEqual(len(self.peaks), 1)
        self.assertNotEqual(self.peaks[0], self.vocals)
        self.assertAlmostEqual(_dur(self.peaks[0]), 2.0, delta=0.1)
        self.assertEqual(self.mm[0], self.peaks[0])  # sóng và âm thanh phát cùng một file
        self.assertAlmostEqual(_dur(self.mm[1]), 2.0, delta=0.1)
        self.assertTrue(any("2.00x" in c[0] for c in w.status.calls))

    @unittest.skipUnless(HAS_FFMPEG, "cần ffmpeg")
    def test_payload_is_emitted_with_stretched_music(self):
        w = self._run(0.5)
        payload = w.ready.calls[0][0]
        self.assertEqual((payload["a1_mm"], payload["music_mm"]), ("mm", "mm"))
        self.assertAlmostEqual(_dur(self.mm[1]), 8.0, delta=0.15)

    def test_failed_stretch_drops_source_instead_of_using_unstretched(self):
        self.music.write_bytes(b"not a wav" * 40)  # ffmpeg không đọc được
        w = self._run(1.5, vocals=True, music=True)
        self.assertNotIn(self.music, self.mm)
        self.assertEqual(w.ready.calls[0][0]["music_mm"], None)
        self.assertTrue(any("audio_nhac_nen.wav" in c[0] for c in w.status.calls))


class CallSiteTests(unittest.TestCase):
    def test_prep_worker_passes_project_video_speed_only_when_overridden(self):
        tree = ast.parse(SRC.read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "MediaPrepWorker"]
        self.assertEqual(len(calls), 1)
        kw = {k.arg: ast.unparse(k.value) for k in calls[0].keywords}
        # Z4: chỉ co giãn stem khi hình cũng được dựng từ video gốc theo tốc độ (xem test_editor_video_plan).
        self.assertEqual(kw.get("video_speed"), "project.video_speed if plan.overridden else None")


if __name__ == "__main__":
    unittest.main()
