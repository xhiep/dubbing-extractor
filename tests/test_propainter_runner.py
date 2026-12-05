import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from src.modules.video_processing import propainter_runner as pr
from src.modules.video_processing.propainter_runner import (
    InpaintRegion,
    ProPainterRunner,
    blend_region_frame,
    build_propainter_command,
    collect_propainter_frames,
    find_propainter,
    inpaint_video_regions,
)
from src.utils.inpaint_regions import Box

FF = shutil.which("ffmpeg")
W, H, FPS, FRAMES = 320, 180, 10, 24
TOL = 6


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"lệnh lỗi (code {proc.returncode}): {' '.join(map(str, cmd))}\n{proc.stderr[-800:]}")


def _decode(video: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    _run([FF, "-y", "-i", str(video), "-start_number", "0", str(out / "%06d.png")])
    return sorted(out.glob("*.png"))


def _probe(video: Path, entries: str, select: str):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", select, "-show_entries", entries, "-of", "json", str(video)],
        check=True, capture_output=True, text=True).stdout
    return json.loads(out)["streams"]


class FakeRunner:
    """Giả ProPainter: vùng mask = (255 - độ sáng trung bình của khung đầu vào)."""

    def __init__(self):
        self.calls = []

    def __call__(self, frames_dir, mask_path, out_dir, width, height):
        self.calls.append((width, height, len(list(Path(frames_dir).glob("*.png")))))
        out_dir.mkdir(parents=True, exist_ok=True)
        mask = np.asarray(Image.open(mask_path).convert("L")) > 127
        assert mask.shape == (height, width), (mask.shape, width, height)
        for f in sorted(Path(frames_dir).glob("*.png")):
            arr = np.asarray(Image.open(f).convert("RGB")).copy()
            assert arr.shape[:2] == (height, width)
            arr[mask] = 255 - int(round(arr.mean()))
            Image.fromarray(arr).save(out_dir / f.name)


@unittest.skipUnless(FF and shutil.which("ffprobe"), "cần ffmpeg + ffprobe")
class InpaintVideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="test_pp_"))
        cls.src = cls.tmp / "src.mp4"
        # mỗi khung N là một màu xám phẳng khác nhau -> kiểm tra được vá đúng khung
        _run([FF, "-y",
              "-f", "lavfi", "-i", f"color=c=gray:s={W}x{H}:r={FPS}:d={FRAMES / FPS},geq=lum='mod(N*12,240)':cb=128:cr=128",
              "-f", "lavfi", "-i", f"sine=frequency=440:duration={FRAMES / FPS}",
              "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.src)])
        cls.src_frames = _decode(cls.src, cls.tmp / "src_png")
        assert len(cls.src_frames) == FRAMES, len(cls.src_frames)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _px(self, path, x, y):
        return int(np.asarray(Image.open(path).convert("RGB"))[y, x].mean())

    def _process(self, name, regions, **kw):
        dst = self.tmp / f"{name}.mp4"
        runner = FakeRunner()
        info = inpaint_video_regions(self.src, dst, regions, runner, **kw)
        return dst, runner, info, _decode(dst, self.tmp / f"{name}_png")

    def test_alignment_integrity_and_audio_across_chunks(self):
        box = Box(100, 60, 120, 48)
        dst, runner, info, out = self._process("a", [InpaintRegion(box)], chunk_frames=7)
        self.assertEqual(len(out), FRAMES)
        self.assertGreaterEqual(len(runner.calls), 4)  # 24 khung / 7 = 4 đoạn
        self.assertEqual(info["frames"], FRAMES)
        v = _probe(dst, "stream=width,height", "v:0")[0]
        self.assertEqual((v["width"], v["height"]), (W, H))
        self.assertEqual(len(_probe(dst, "stream=codec_name", "a")), 1, "mất audio")
        for k in range(FRAMES):
            lum = self._px(self.src_frames[k], 10, 10)
            self.assertAlmostEqual(self._px(out[k], 160, 84), 255 - lum, delta=TOL, msg=f"khung {k} vá sai/lệch khung")
            self.assertAlmostEqual(self._px(out[k], 10, 10), lum, delta=TOL, msg=f"khung {k} ngoài vùng bị đổi")
            self.assertAlmostEqual(self._px(out[k], 300, 170), lum, delta=TOL)

    def test_multi_tile_has_no_seam_and_tiles_fit_budget(self):
        box = Box(100, 60, 120, 48)
        dst, runner, _info, out = self._process("b", [InpaintRegion(box)], max_tile_pixels=4096, chunk_frames=24)
        self.assertGreaterEqual(len(runner.calls), 2)
        for w, h, _n in runner.calls:
            self.assertEqual((w % 8, h % 8), (0, 0))
            self.assertLessEqual(w * h, 4096)
        k = 5
        lum = self._px(self.src_frames[k], 10, 10)
        for x in range(104, 216):
            self.assertAlmostEqual(self._px(out[k], x, 84), 255 - lum, delta=TOL, msg=f"mối nối tại x={x}")

    def test_ellipse_leaves_corners_untouched(self):
        box = Box(100, 60, 120, 48)
        _dst, _r, _i, out = self._process("c", [InpaintRegion(box, shape="ellipse")], chunk_frames=24)
        k = 3
        lum = self._px(self.src_frames[k], 10, 10)
        self.assertAlmostEqual(self._px(out[k], 160, 84), 255 - lum, delta=TOL)
        self.assertAlmostEqual(self._px(out[k], 103, 63), lum, delta=TOL, msg="góc elip bị xoá")

    def test_two_regions(self):
        regs = [InpaintRegion(Box(10, 10, 60, 40)), InpaintRegion(Box(240, 120, 60, 40))]
        _dst, _r, info, out = self._process("d", regs, chunk_frames=12)
        self.assertEqual(info["regions"], 2)
        k = 9
        lum = self._px(self.src_frames[k], 160, 90)
        self.assertAlmostEqual(self._px(out[k], 40, 30), 255 - lum, delta=TOL)
        self.assertAlmostEqual(self._px(out[k], 270, 140), 255 - lum, delta=TOL)
        self.assertAlmostEqual(self._px(out[k], 160, 90), lum, delta=TOL)

    def test_runner_error_propagates_without_output_and_cleans_temp(self):
        def boom(*_a):
            raise RuntimeError("hết VRAM")

        dst = self.tmp / "e.mp4"
        before = set(self.tmp.iterdir())
        with self.assertRaisesRegex(RuntimeError, "hết VRAM"):
            inpaint_video_regions(self.src, dst, [InpaintRegion(Box(100, 60, 120, 48))], boom)
        self.assertFalse(dst.exists())
        self.assertEqual({p for p in self.tmp.iterdir() if p.name.startswith("inpaint_")}, set())
        self.assertEqual(set(self.tmp.iterdir()) - before, set())

    def test_no_regions_rejected(self):
        with self.assertRaises(ValueError):
            inpaint_video_regions(self.src, self.tmp / "x.mp4", [], FakeRunner())


class BlendTests(unittest.TestCase):
    def test_single_tile_is_exact(self):
        arr = (np.arange(40 * 64 * 3) % 251).astype(np.uint8).reshape(40, 64, 3)
        out = blend_region_frame(Box(0, 0, 64, 40), [(Box(0, 0, 64, 40), arr)], 16)
        np.testing.assert_array_equal(out, arr)

    def test_overlap_blends_smoothly_and_is_exact_elsewhere(self):
        a = np.full((16, 64, 3), 0, np.uint8)
        b = np.full((16, 64, 3), 200, np.uint8)
        ta, tb = Box(0, 0, 64, 16), Box(48, 0, 64, 16)  # chồng nhau x=48..63
        out = blend_region_frame(Box(0, 0, 112, 16), [(ta, a), (tb, b)], 16)
        row = out[8, :, 0].astype(int)
        self.assertTrue((row[:40] == 0).all())
        self.assertTrue((row[72:] == 200).all())
        mid = row[48:64]
        self.assertTrue(all(x <= y for x, y in zip(mid, mid[1:])), "không đơn điệu")
        self.assertTrue(0 < mid[7] < 200)

    def test_region_smaller_than_tile_is_cropped(self):
        arr = np.full((32, 32, 3), 77, np.uint8)
        out = blend_region_frame(Box(8, 8, 10, 10), [(Box(0, 0, 32, 32), arr)], 8)
        self.assertEqual(out.shape, (10, 10, 3))
        self.assertTrue((out == 77).all())


class ProPainterAdapterTests(unittest.TestCase):
    def test_command_has_expected_flags(self):
        cmd = build_propainter_command(Path("py"), Path("pp"), Path("in"), Path("m.png"), Path("o"), 664, 152, True, 40)
        joined = " ".join(cmd)
        for want in (f"--video {Path('in').absolute()}", f"--mask {Path('m.png').absolute()}",
                     f"--output {Path('o').absolute()}", "--width 664", "--height 152",
                     "--subvideo_length 40", "--save_frames", "--fp16"):
            self.assertIn(want, joined)
        self.assertNotIn("--fp16", " ".join(build_propainter_command(
            Path("py"), Path("pp"), Path("in"), Path("m.png"), Path("o"), 8, 8, False, 40)))

    def test_collect_frames_orders_and_validates(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "res"
            fr = root / "clip" / "frames"
            fr.mkdir(parents=True)
            for i in (2, 0, 1):
                Image.fromarray(np.full((8, 8, 3), i * 50, np.uint8)).save(fr / f"{i:04d}.png")
            dst = Path(t) / "dst"
            self.assertEqual(collect_propainter_frames(root, 3, dst), 3)
            vals = [int(np.asarray(Image.open(dst / f"{i:06d}.png"))[0, 0, 0]) for i in range(3)]
            self.assertEqual(vals, [0, 50, 100])
            with self.assertRaisesRegex(RuntimeError, "cần 5"):
                collect_propainter_frames(root, 5, Path(t) / "dst2")

    def test_collect_frames_reports_tree_when_nothing_written(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "res" / "x").mkdir(parents=True)
            (Path(t) / "res" / "x" / "log.txt").write_text("hi")
            with self.assertRaisesRegex(RuntimeError, "log.txt"):
                collect_propainter_frames(Path(t) / "res", 1, Path(t) / "d")

    def test_missing_install_is_reported_not_crash(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(find_propainter(t))
            self.assertIsNone(find_propainter(None))
            with self.assertRaisesRegex(FileNotFoundError, "install_propainter"):
                ProPainterRunner(Path(t))
            (Path(t) / "inference_propainter.py").write_text("")
            self.assertEqual(find_propainter(t), Path(t))

    def test_runner_failure_message_has_stderr_tail(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "inference_propainter.py").write_text("import sys; sys.stderr.write('CUDA out of memory'); sys.exit(3)")
            r = ProPainterRunner(Path(t), python_exe=Path(__import__("sys").executable))
            fdir = Path(t) / "w" / "in"
            fdir.mkdir(parents=True)
            Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(fdir / "000000.png")
            mask = Path(t) / "w" / "m.png"
            Image.fromarray(np.zeros((8, 8), np.uint8)).save(mask)
            with self.assertRaisesRegex(RuntimeError, "CUDA out of memory"):
                r(fdir, mask, Path(t) / "w" / "out", 8, 8)


if __name__ == "__main__":
    unittest.main()
