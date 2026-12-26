"""RTLSRDAudioHandler 表面测试（与 AudioHandler / SunSDR / Flex 同形）。"""
import unittest
from collections import deque

from backends.rtlsdr.audio import RTLSRDAudioHandler
from opus_rx import AUDIO_TAG_OPUS, AUDIO_TAG_PCM


class _FakeEngine:
    def __init__(self):
        self.q = deque()

    def read_pcm(self):
        return self.q.popleft() if self.q else None

    def clear_pcm(self):
        self.q.clear()


class RxSurfaceTests(unittest.TestCase):
    def _handler(self):
        eng = _FakeEngine()
        return RTLSRDAudioHandler(eng), eng

    def test_read_rx_chunk_drains_the_engine_queue(self):
        h, eng = self._handler()
        eng.q.append(b"\x01\x00" * 960)
        self.assertIsNone(h.read_rx_chunk())          # not started yet
        self.assertTrue(h.start_rx())
        self.assertEqual(h.read_rx_chunk(), b"\x01\x00" * 960)
        self.assertIsNone(h.read_rx_chunk())
        h.stop_rx()
        eng.q.append(b"zz")
        self.assertIsNone(h.read_rx_chunk())

    def test_restart_rx_drops_stale_blocks(self):
        h, eng = self._handler()
        eng.q.append(b"stale")
        h.start_rx()
        h.restart_rx()
        self.assertIsNone(h.read_rx_chunk())

    def test_note_rx_chunk_tracks_silence(self):
        h, _eng = self._handler()
        h.note_rx_chunk(b"\x00\x00" * 960)
        self.assertEqual(h._rx_last_peak, 0)
        self.assertGreater(h.rx_silent_seconds(), 0.0)
        h.note_rx_chunk(b"\x10\x00" * 960)
        self.assertEqual(h._rx_last_peak, 16)
        self.assertEqual(h.rx_silent_seconds(), 0.0)

    def test_encode_rx_audio_tags_every_frame(self):
        h, _eng = self._handler()
        frames = h.encode_rx_audio(b"\x00\x00" * 960)
        self.assertTrue(frames)
        for f in frames:
            self.assertIn(f[0], (AUDIO_TAG_OPUS, AUDIO_TAG_PCM))
        self.assertEqual(h.encode_rx_audio(b"\x00" * 10), [])


class TxRefusalTests(unittest.TestCase):
    def _handler(self):
        eng = _FakeEngine()
        return RTLSRDAudioHandler(eng), eng

    def test_tx_audio_is_permanently_unavailable(self):
        h, _eng = self._handler()
        self.assertFalse(RTLSRDAudioHandler.tx_audio_available)
        self.assertFalse(h.tx_audio_available)
        self.assertFalse(h.start_tx())
        self.assertFalse(h.has_pending_tx_audio())
        self.assertEqual(h.tx_queue_frames(), 0)

    def test_feed_tx_audio_is_counted_and_dropped(self):
        h, _eng = self._handler()
        h.feed_tx_audio(b"\x01\x02" * 100)
        h.feed_tx_audio(b"\x01\x02" * 100, input_rate=16000)
        stats = h.tx_stats()
        self.assertEqual(stats["written"], 0)
        self.assertEqual(stats["write_err"], 2)
        self.assertEqual(set(stats), {"written", "write_err", "peak", "queued",
                                      "queue_drops"})

    def test_device_rates_is_a_property(self):
        h, _eng = self._handler()
        rates = h.device_rates
        self.assertEqual(rates, {"rx": 48000, "tx": 48000})
        self.assertIsInstance(RTLSRDAudioHandler.device_rates, property)

    def test_close_is_idempotent(self):
        h, _eng = self._handler()
        h.close()
        h.close()
        self.assertFalse(h.start_rx())


if __name__ == "__main__":
    unittest.main()
