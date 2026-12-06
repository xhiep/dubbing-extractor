"""Cache clip của TimelineAudioMixer phải có giới hạn dung lượng (LRU).

Mỗi clip 3 giây ở 48 kHz stereo float32 ~1.1 MB; video 2h có ~4300 clip nên cache không giới hạn
sẽ lên ~5 GB khi nghe hết video. Test dùng loader giả nên không cần file âm thanh thật.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.timeline import mixer as mixer_mod
from src.timeline.mixer import TimelineAudioMixer
from src.timeline.model import Clip, Project, Track

FRAMES = 1000  # mỗi buffer giả: 1000 frame x 2 kênh x 4 byte = 8000 byte
BUF_BYTES = FRAMES * 2 * 4


def _fake_loader(path, sample_rate, channels):
    # Giá trị phụ thuộc tên file để kiểm tra đúng clip được trộn.
    level = (int(Path(path).stem.split("_")[1]) % 7 + 1) / 10.0
    return np.full((FRAMES, channels), level, dtype=np.float32)


def _clip(i):
    return Clip(id=i + 1, raw_audio=f"seg_{i:04d}_raw.wav", start_ms=i * 100, raw_duration_ms=20,
                target_start_ms=i * 100, target_end_ms=i * 100 + 20)


class MixerClipCacheLimitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patches = [
            mock.patch.object(mixer_mod, "load_clip_pcm_f32", _fake_loader),
            mock.patch.object(mixer_mod, "prepare_atempo_clip", lambda raw, cache, speed: raw),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _mixer(self, clips, cap_buffers):
        project = Project(video="v.mp4", tracks=[Track(id="A2", type="dub", clips=clips)])
        return TimelineAudioMixer(
            project, self.root / "dub", self.root / "cache", sample_rate=48000, channels=2,
            clip_cache_max_bytes=cap_buffers * BUF_BYTES,
        )

    def test_cache_never_exceeds_cap_and_evicts_oldest(self):
        clips = [_clip(i) for i in range(10)]
        mixer = self._mixer(clips, cap_buffers=3)
        for clip in clips:
            mixer.get_clip_buffer(clip)
        self.assertEqual(len(mixer._clip_cache), 3)
        self.assertEqual([k[0] for k in mixer._clip_cache], [c.raw_audio for c in clips[-3:]])

    def test_recently_used_clip_survives_eviction(self):
        clips = [_clip(i) for i in range(4)]
        mixer = self._mixer(clips, cap_buffers=3)
        for clip in clips[:3]:
            mixer.get_clip_buffer(clip)
        mixer.get_clip_buffer(clips[0])      # làm clip 0 thành 'mới dùng'
        mixer.get_clip_buffer(clips[3])      # đẩy clip 1 (cũ nhất) ra
        kept = {k[0] for k in mixer._clip_cache}
        self.assertEqual(kept, {clips[0].raw_audio, clips[2].raw_audio, clips[3].raw_audio})

    def test_single_buffer_bigger_than_cap_is_still_returned(self):
        clip = _clip(0)
        mixer = self._mixer([clip], cap_buffers=0)
        buf = mixer.get_clip_buffer(clip)
        self.assertEqual(buf.shape, (FRAMES, 2))

    def test_invalidate_keeps_byte_accounting_correct(self):
        clips = [_clip(i) for i in range(6)]
        mixer = self._mixer(clips, cap_buffers=3)
        for clip in clips[:3]:
            mixer.get_clip_buffer(clip)
        mixer.invalidate_clip_cache(clips[0].raw_audio)
        mixer.invalidate_clip_cache()
        for clip in clips:
            mixer.get_clip_buffer(clip)
        self.assertLessEqual(len(mixer._clip_cache), 3)

    def test_render_output_is_identical_with_tiny_and_huge_cache(self):
        clips = [_clip(i) for i in range(30)]
        small = self._mixer(clips, cap_buffers=2)
        large = self._mixer(clips, cap_buffers=1000)
        for start_ms in (0, 500, 1500, 2900, 400, 0):  # có cả tua lùi
            a = small.render_chunk(int(start_ms * 48), 4800)
            b = large.render_chunk(int(start_ms * 48), 4800)
            np.testing.assert_array_equal(a, b)
        self.assertLessEqual(len(small._clip_cache), 2)


if __name__ == "__main__":
    unittest.main()
