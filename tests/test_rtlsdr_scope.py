"""RTLSDRScopeProducer：引擎快照 → ScopeHandler 850 bin 字段（无硬件）。"""
import asyncio
import unittest

from backends.ft710.scope_frame import WF_SIZE
from backends.rtlsdr.engine import Snapshot
from backends.rtlsdr.scope import RTLSDRScopeProducer


class _FakeEngine:
    def __init__(self):
        self.snap = Snapshot(spectrum=bytes(range(256)) * 4,
                             center_hz=14_270_000, span_hz=2_400_000,
                             s_meter_raw=120, connected=True,
                             device="Fake", tuner="FC0013",
                             sample_rate=2_400_000)
        self.sample_rate = 2_400_000
        self.rates = []

    def snapshot(self):
        return self.snap

    def set_sample_rate(self, fs):
        self.rates.append(int(fs))
        return int(fs) in (960_000, 1_440_000, 1_920_000, 2_400_000, 2_880_000)


class _FakeScope:
    def __init__(self):
        self.spectrum_rx1 = [0] * WF_SIZE
        self.spectrum_rx2 = [0] * WF_SIZE
        self.scope_mode = -1
        self.scope_span = -1
        self.scope_start_freq = -1
        self.last_update = 0.0
        self._frame_count = 0
        self._connected = False
        self.s_meter = -1


class EmitOnceTests(unittest.TestCase):
    def test_emit_once_fills_the_scope_handler(self):
        eng, scope = _FakeEngine(), _FakeScope()
        prod = RTLSDRScopeProducer(eng, scope, None)
        ok = asyncio.run(prod._emit_once())
        self.assertTrue(ok)
        self.assertTrue(scope._connected)
        self.assertEqual(len(scope.spectrum_rx1), WF_SIZE)
        self.assertEqual(scope.spectrum_rx1[:255], bytes(range(255)))
        self.assertEqual(scope.scope_mode, 0)
        self.assertEqual(scope.scope_span, 3)            # 2.4 MHz = index 3
        self.assertEqual(scope.scope_start_freq, 14_270_000 - 1_200_000)
        self.assertGreater(scope.last_update, 0)
        self.assertEqual(scope._frame_count, 1)
        self.assertEqual(prod.frames_emitted, 1)
        self.assertEqual(scope.s_meter, -1)              # S 表由 poll 提供，不抢

    def test_on_frame_callback_receives_the_scope(self):
        eng, scope = _FakeEngine(), _FakeScope()
        seen = []

        async def cb(sc):
            seen.append(sc)

        prod = RTLSDRScopeProducer(eng, scope, cb)
        asyncio.run(prod._emit_once())
        self.assertEqual(seen, [scope])

    def test_no_spectrum_yet_means_no_frame(self):
        eng, scope = _FakeEngine(), _FakeScope()
        eng.snap = Snapshot(connected=True)
        prod = RTLSDRScopeProducer(eng, scope, None)
        self.assertFalse(asyncio.run(prod._emit_once()))
        self.assertEqual(scope._frame_count, 0)

    def test_disconnected_snapshot_marks_scope_disconnected(self):
        eng, scope = _FakeEngine(), _FakeScope()
        eng.snap = Snapshot(spectrum=b"\x01" * WF_SIZE, connected=False)
        prod = RTLSDRScopeProducer(eng, scope, None)
        asyncio.run(prod._emit_once())
        self.assertFalse(scope._connected)


class SpanAndContractTests(unittest.TestCase):
    def test_keeps_running_because_rx_audio_shares_the_engine(self):
        prod = RTLSDRScopeProducer(_FakeEngine(), _FakeScope(), None)
        self.assertTrue(prod.keeps_running())

    def test_set_span_switches_the_sample_rate(self):
        eng = _FakeEngine()
        prod = RTLSDRScopeProducer(eng, _FakeScope(), None)
        self.assertTrue(asyncio.run(prod.set_span(1)))
        self.assertEqual(eng.rates, [1_440_000])
        self.assertEqual(prod.span_index, 1)
        self.assertEqual(prod.span_hz, 1_440_000)
        self.assertFalse(asyncio.run(prod.set_span(99)))
        self.assertEqual(prod.span_index, 1)

    def test_set_span_failure_keeps_the_old_index(self):
        eng = _FakeEngine()
        prod = RTLSDRScopeProducer(eng, _FakeScope(), None)
        eng.set_sample_rate = lambda fs: False
        self.assertFalse(asyncio.run(prod.set_span(0)))
        self.assertEqual(prod.span_index, 3)

    def test_notify_tx_is_a_noop(self):
        prod = RTLSDRScopeProducer(_FakeEngine(), _FakeScope(), None)
        prod.notify_tx(True)
        prod.notify_tx(False)


if __name__ == "__main__":
    unittest.main()
