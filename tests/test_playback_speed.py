"""Z4: SyncPlaybackEngine phát hình theo video_speed (video_player giả ghi lại lệnh, không cần file/âm thanh thật)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication

from src.timeline.playback import SyncPlaybackEngine

_app = QCoreApplication.instance() or QCoreApplication([])


class _Source:
    def isValid(self):
        return True


class FakePlayer:
    def __init__(self):
        self.calls = []
        self.pos = 0
        self.rate = 1.0

    def setSource(self, url):
        self.calls.append(("setSource",))

    def setPlaybackRate(self, r):
        self.rate = r
        self.calls.append(("rate", r))

    def setPosition(self, ms):
        self.pos = ms
        self.calls.append(("pos", ms))

    def position(self):
        return self.pos

    def playbackRate(self):
        return self.rate

    def play(self):
        self.calls.append(("play",))

    def pause(self):
        self.calls.append(("pause",))

    def source(self):
        return _Source()

    def playbackState(self):
        return 1  # không phải StoppedState


class _Mixer:
    pass


def make(speed=None):
    eng = SyncPlaybackEngine()
    eng.video_player = FakePlayer()
    if speed is None:
        eng.load_media(None, _Mixer(), 60000)
    else:
        eng.load_media(None, _Mixer(), 60000, video_speed=speed)
    eng.video_player.calls.clear()
    eng._audio_device = type("Null", (), {"isNull": lambda self: True})()  # không mở thiết bị âm thanh
    return eng


class PlaybackSpeedTests(unittest.TestCase):
    def test_default_speed_is_one(self):
        eng = make()
        self.assertEqual(eng.video_speed, 1.0)
        eng.playhead_ms = 1000
        eng.play()
        self.assertIn(("rate", 1.0), eng.video_player.calls)
        self.assertIn(("pos", 1000), eng.video_player.calls)
        eng.pause()

    def test_load_media_clamps_speed(self):
        self.assertEqual(make(99).video_speed, 4.0)
        self.assertEqual(make(0.01).video_speed, 0.5)

    def test_play_uses_speed_and_media_position(self):
        eng = make(2.0)
        eng.playhead_ms = 1000
        eng.play()
        self.assertIn(("rate", 2.0), eng.video_player.calls)
        self.assertIn(("pos", 2000), eng.video_player.calls)
        self.assertNotIn(("rate", 1.0), eng.video_player.calls)
        eng.pause()
        self.assertEqual(eng.video_player.rate, 2.0)  # pause không trả về 1.0

    def test_seek_while_playing_converts_to_media(self):
        eng = make(1.5)
        eng.playhead_ms = 0
        eng.play()
        eng.video_player.calls.clear()
        eng.seek(4000)
        self.assertIn(("pos", 6000), eng.video_player.calls)
        self.assertIn(("rate", 1.5), eng.video_player.calls)
        eng.pause()

    def test_seek_while_paused_converts_to_media(self):
        eng = make(0.5)
        eng._primed = True
        eng.seek(4000)
        self.assertIn(("pos", 2000), eng.video_player.calls)

    def test_prime_uses_speed_and_media_position(self):
        eng = make(2.0)
        eng.playhead_ms = 500
        eng._primed = False
        eng._prime_preview_frame()
        self.assertIn(("rate", 2.0), eng.video_player.calls)
        self.assertIn(("pos", 1000), eng.video_player.calls)

    def _tick(self, eng, ema, position):
        eng.playing = True
        eng.mixer = _Mixer()
        eng._sink = None
        eng.playhead_ms = 1000
        eng._play_ticks = 30
        eng._ema_drift = ema
        eng.video_player.pos = position
        eng._on_tick()
        eng.playing = False
        eng._timer.stop()

    def test_drift_nudge_is_relative_to_speed(self):
        eng = make(2.0)
        # hình ở đúng mốc media của 1020ms timeline -> độ lệch tức thời 0; ema -40 -> -34 (< -20) => nhanh thêm 2% của 2.0
        self._tick(eng, -40.0, 2040)
        self.assertAlmostEqual(eng.video_player.rate, 2.04)
        eng = make(2.0)
        self._tick(eng, 40.0, 2040)
        self.assertAlmostEqual(eng.video_player.rate, 1.96)

    def test_settled_returns_to_exact_speed(self):
        eng = make(2.0)
        eng.video_player.rate = 2.04
        self._tick(eng, 0.0, 2040)
        self.assertEqual(eng.video_player.rate, 2.0)

    def test_large_drift_hard_seeks_in_media_time(self):
        eng = make(2.0)
        # hình lệch +1500ms timeline (media 2040+3000) -> ema 225 > 150 -> seek về media của audio_ms=1020 => 2040
        self._tick(eng, 0.0, 2040 + 3000)
        self.assertIn(("pos", 2040), eng.video_player.calls)
        self.assertEqual(eng.video_player.rate, 2.0)
        self.assertEqual(eng._ema_drift, 0.0)

    def test_speed_one_drift_unchanged_from_old_behaviour(self):
        eng = make()
        self._tick(eng, -40.0, 1020)
        self.assertAlmostEqual(eng.video_player.rate, 1.02)


if __name__ == "__main__":
    unittest.main()
