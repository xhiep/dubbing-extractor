"""Nạp lại tab Biên tập khi luồng chuẩn bị media cũ chưa xong: không được hai luồng cùng ghi một file cache."""
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.timeline import mixer
from src.views import timeline_editor as te


class MediaPrepConcurrencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vocals = self.root / "vocals.wav"
        self.vocals.write_bytes(b"0" * 100)
        self.running = self.peak = self.decodes = 0
        self.guard = threading.Lock()

    def slow_ffmpeg(self, cmd, **kwargs):
        """Giả FFmpeg giải mã lâu; đếm số tiến trình cùng chạy."""
        with self.guard:
            self.running += 1
            self.decodes += 1
            self.peak = max(self.peak, self.running)
        time.sleep(0.3)
        Path(cmd[-1]).write_bytes(b"\0" * 80)
        with self.guard:
            self.running -= 1
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def worker(self, log):
        w = te.MediaPrepWorker(self.root / "no_video.mp4", self.root, self.root / "cache", [],
                               need_scenes=False, vocals_path=self.vocals)
        w.status.connect(log.append, te.Qt.DirectConnection)
        return w

    def test_second_worker_waits_and_reuses_the_cache(self):
        log = []
        with patch.object(mixer.subprocess, "run", self.slow_ffmpeg), patch.object(te, "extract_peaks", return_value=None):
            first, second = self.worker(log), self.worker(log)
            threads = [threading.Thread(target=w._run) for w in (first, second)]
            threads[0].start()
            time.sleep(0.05)
            first.cancel()  # đúng như load_path: chỉ đặt cờ, luồng cũ vẫn kẹt trong FFmpeg
            threads[1].start()
            for t in threads:
                t.join(10)
        self.assertEqual(self.peak, 1)
        self.assertEqual(self.decodes, 1)
        self.assertEqual([m for m in log if "lỗi" in m], [])


if __name__ == "__main__":
    unittest.main()
