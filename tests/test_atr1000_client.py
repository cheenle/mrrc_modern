"""
Tests for ATR1000Client — frame codec, LearningBuffer, relay throttle,
and the METER-stream learning flow. No hardware, no real sockets.
"""
import asyncio
import struct
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from atr1000_client import (
    ATR1000Client,
    LearningBuffer,
    SCMD_FLAG,
    SCMD_SYNC,
    SCMD_TUNE_MODE,
    SCMD_RELAY_STATUS,
    LEARN_MIN_POWER,
    RELAY_MIN_INTERVAL,
    SWR_RETUNE_COOLDOWN,
    SWR_RETUNE_DEBOUNCE,
    SWR_RETUNE_MAX_FAILS,
    TUNE_HARD_TIMEOUT,
    TUNE_NO_MOVE_S,
    TUNE_SETTLE_S,
    HEALTH_PERSIST_S,
    HEALTH_RTT_MS,
    OUTBOUND_BURST,
    PING_INTERVAL_S,
    PING_TIMEOUT_S,
    PING_MAX_MISSES,
    RECONNECT_DELAY_MIN,
    RELAY_MIN_GAP_S,
    build_sync_frame,
    build_set_relay_frame,
    build_reboot_frame,
    build_tune_frame,
)


def make_meter_frame(swr_raw: int, power_w: float = 0.0, max_fwd: int = 0) -> bytes:
    """Legal 10-byte METER frame: FF 02 07 00 <H swr> <H fwd/10> <H maxFwd>.

    ``power_w`` is in watts; the wire carries tenths of a watt (documented
    ``fwd / 10``), so 50 W encodes as 500.  The old fixtures were 8 bytes
    while declaring LEN=7 — a shape the document's reply-length table does
    not allow, which is how the /10 scaling went unnoticed.
    """
    payload = b"\x00" + struct.pack('<HHH', swr_raw, int(round(power_w * 10)), max_fwd)
    return bytes([SCMD_FLAG, 2, len(payload)]) + payload


def make_relay_frame(sw: int, ind: int, cap: int,
                     ind_uh_raw: int = 470, cap_pf_raw: int = 790) -> bytes:
    """Legal 10-byte RELAY frame: sw, ind, cap, <H L/100 µH>, <H C pF>."""
    payload = bytes([sw, ind, cap]) + struct.pack('<HH', ind_uh_raw, cap_pf_raw)
    return bytes([SCMD_FLAG, SCMD_RELAY_STATUS, len(payload)]) + payload


def make_bypass_frame(in_line: int) -> bytes:
    """0x03 TUNE_BYPASS: 1 = tuner in line, 0 = bypassed (through)."""
    return bytes([SCMD_FLAG, 3, 1, in_line])


def make_tune_mode_frame(mode: int, trigger: int = None) -> bytes:
    """0x04 TUNE_MODE: mode [, trigger] — 4- or 5-byte reply."""
    payload = bytes([mode]) if trigger is None else bytes([mode, trigger])
    return bytes([SCMD_FLAG, 4, len(payload)]) + payload


class FrameEncodeTests(unittest.TestCase):
    """Outbound frame byte sequences must match the reference exactly."""

    def test_sync_frame(self):
        self.assertEqual(build_sync_frame(), bytes([0xFF, 0x01, 0x00]))

    def test_set_relay_frame(self):
        self.assertEqual(build_set_relay_frame(1, 47, 79),
                         bytes([0xFF, 0x05, 0x03, 1, 47, 79]))

    def test_set_relay_frame_lc(self):
        self.assertEqual(build_set_relay_frame(0, 0, 0),
                         bytes([0xFF, 0x05, 0x03, 0, 0, 0]))

    def test_tune_frame_modes(self):
        for mode in range(4):
            self.assertEqual(build_tune_frame(mode),
                             bytes([0xFF, 0x04, 0x01, mode]))

    def test_tune_frame_default_full(self):
        self.assertEqual(build_tune_frame(2), bytes([0xFF, 0x04, 0x01, 0x02]))


class FrameParseTests(unittest.TestCase):
    """Inbound frame parsing: _parse_frame + decode helpers (pure, no socket)."""

    def test_parse_frame_splits_cmd_and_payload(self):
        cmd, payload = ATR1000Client._parse_frame(make_meter_frame(150, 50))
        self.assertEqual(cmd, 2)
        self.assertEqual(payload, b"\x00" + struct.pack('<HHH', 150, 500, 0))

    def test_parse_frame_rejects_bad_flag(self):
        with self.assertRaises(ValueError):
            ATR1000Client._parse_frame(bytes([0x00, 0x02, 0x00]))

    def test_parse_frame_rejects_short(self):
        with self.assertRaises(ValueError):
            ATR1000Client._parse_frame(bytes([0xFF, 0x02]))

    def test_parse_frame_rejects_the_old_eight_byte_meter_shape(self):
        # LEN=7 with only two little-endian halves never was a legal frame.
        legacy = bytes([0xFF, 2, 7, 0]) + struct.pack('<HH', 150, 50)
        with self.assertRaises(ValueError):
            ATR1000Client._parse_frame(legacy)

    @staticmethod
    def _meter_payload(swr_raw, power_w, max_fwd=0):
        _, payload = ATR1000Client._parse_frame(
            make_meter_frame(swr_raw, power_w, max_fwd))
        return payload

    def test_meter_swr_scaled(self):
        # raw 150 → 1.5, and 50 W arrives as 500 (documented fwd / 10)
        self.assertEqual(
            ATR1000Client._decode_meter(self._meter_payload(150, 50)), (1.5, 50.0))

    def test_meter_swr_integer(self):
        # raw 3 → 3.0 (integer SWR)
        decoded = ATR1000Client._decode_meter(self._meter_payload(3, 30))
        assert decoded is not None
        swr, power = decoded
        self.assertEqual(swr, 3.0)
        self.assertEqual(power, 30.0)

    def test_meter_swr_zero_is_perfect_match(self):
        decoded = ATR1000Client._decode_meter(self._meter_payload(0, 1))
        assert decoded is not None
        self.assertEqual(decoded[0], 1.0)

    def test_meter_power_is_tenths_of_a_watt(self):
        _, payload = ATR1000Client._parse_frame(make_meter_frame(120, 51.3))
        decoded = ATR1000Client._decode_meter(payload)
        assert decoded is not None
        self.assertAlmostEqual(decoded[1], 51.3)

    def test_meter_too_short(self):
        self.assertIsNone(ATR1000Client._decode_meter(bytes([0, 150, 0, 50])))

    def test_relay_basic(self):
        _, payload = ATR1000Client._parse_frame(make_relay_frame(1, 47, 79))
        decoded = ATR1000Client._decode_relay(payload)
        assert decoded is not None
        self.assertEqual(decoded["sw"], 1)
        self.assertEqual(decoded["ind"], 47)
        self.assertEqual(decoded["cap"], 79)

    def test_relay_with_uh_pf(self):
        # Frame offsets 6..7 = L/100 µH, 8..9 = C pF (payload 3..4, 5..6).
        _, payload = ATR1000Client._parse_frame(make_relay_frame(0, 47, 79))
        self.assertEqual(len(payload), 7)
        decoded = ATR1000Client._decode_relay(payload)
        assert decoded is not None
        self.assertEqual(decoded["sw"], 0)
        self.assertEqual(decoded["ind"], 47)
        self.assertEqual(decoded["cap"], 79)
        self.assertAlmostEqual(decoded["ind_uh"], 4.70)
        self.assertEqual(decoded["cap_pf"], 790)

    def test_relay_too_short(self):
        self.assertIsNone(ATR1000Client._decode_relay(bytes([1, 47, 79])))

    def test_tune_bypass_is_the_in_line_state(self):
        _, payload = ATR1000Client._parse_frame(make_bypass_frame(1))
        self.assertTrue(ATR1000Client._decode_tune(payload))
        _, payload = ATR1000Client._parse_frame(make_bypass_frame(0))
        self.assertFalse(ATR1000Client._decode_tune(payload))

    def test_tune_status_too_short(self):
        self.assertIsNone(ATR1000Client._decode_tune(b""))


class LearningBufferTests(unittest.TestCase):
    """Stable-window learning: resets, thresholds, median."""

    def setUp(self):
        self.buf = LearningBuffer()
        self.buf.set_relay(1, 10, 20)
        self.buf.set_freq(14_200_000)

    def _feed(self, n, power=50.0, swr=1.2, sw=1, ind=10, cap=20):
        results = [self.buf.add_sample(power, swr, sw, ind, cap) for _ in range(n)]
        return results[-1]

    def test_learns_after_four_stable_samples(self):
        for i in range(3):
            should, _ = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
            self.assertFalse(should, f"sample {i + 1} should not learn yet")
        should, median = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
        self.assertTrue(should)
        self.assertAlmostEqual(median, 1.2)

    def test_rejects_low_power(self):
        should, _ = self._feed(6, power=LEARN_MIN_POWER - 0.1)
        self.assertFalse(should)

    def test_accepts_min_power_boundary(self):
        should, _ = self._feed(4, power=LEARN_MIN_POWER)
        self.assertTrue(should)

    def test_rejects_swr_above_max(self):
        should, _ = self._feed(6, swr=1.81)
        self.assertFalse(should)

    def test_rejects_swr_below_min(self):
        should, _ = self._feed(6, swr=0.99)
        self.assertFalse(should)

    def test_rejects_unstable_spread(self):
        # spread 0.20 > 0.08
        for swr in (1.1, 1.3, 1.1, 1.3):
            should, _ = self.buf.add_sample(50.0, swr, 1, 10, 20)
        self.assertFalse(should)

    def test_median_swr_used(self):
        for swr in (1.20, 1.22, 1.18, 1.25):
            should, median = self.buf.add_sample(50.0, swr, 1, 10, 20)
        self.assertTrue(should)
        # even window: mean of the two middle values (1.20, 1.22)
        self.assertAlmostEqual(median, 1.21)

    def test_rejects_mismatched_relay_params(self):
        should, _ = self._feed(6, sw=0, ind=10, cap=20)
        self.assertFalse(should)

    def test_reset_on_relay_change(self):
        self._feed(3)
        self.buf.set_relay(0, 5, 5)   # changed → window cleared
        self.buf.set_relay(1, 10, 20)  # back to original → cleared again
        should, _ = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
        self.assertFalse(should)  # only 1 sample in the fresh window

    def test_no_reset_on_same_relay(self):
        self._feed(3)
        self.buf.set_relay(1, 10, 20)  # unchanged → window kept
        should, _ = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
        self.assertTrue(should)

    def test_reset_on_freq_change_over_1khz(self):
        self._feed(3)
        self.buf.set_freq(14_202_000)  # >1kHz → cleared
        should, _ = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
        self.assertFalse(should)

    def test_no_reset_on_small_freq_change(self):
        self._feed(3)
        self.buf.set_freq(14_200_500)  # 500Hz → kept
        should, _ = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
        self.assertTrue(should)

    def test_reset_on_tx_toggle(self):
        self._feed(3)
        self.buf.reset()  # TX start/stop
        should, _ = self.buf.add_sample(50.0, 1.2, 1, 10, 20)
        self.assertFalse(should)
        # relay/freq state preserved across reset
        self.assertEqual(self.buf.current_relay, (1, 10, 20))
        self.assertEqual(self.buf.current_freq, 14_200_000)


class RelayThrottleTests(unittest.IsolatedAsyncioTestCase):
    """set_relay: immediate on param change, 5s min interval for identical params."""

    def setUp(self):
        self.client = ATR1000Client("127.0.0.1", 1234)
        self.client._send = AsyncMock()

    async def test_first_send_immediate(self):
        sent = await self.client.set_relay(1, 10, 20)
        self.assertTrue(sent)
        self.client._send.assert_awaited_once_with(build_set_relay_frame(1, 10, 20))

    async def test_same_params_within_5s_suppressed(self):
        await self.client.set_relay(1, 10, 20)
        sent = await self.client.set_relay(1, 10, 20)
        self.assertFalse(sent)
        self.assertEqual(self.client._send.await_count, 1)

    async def test_changed_params_immediate(self):
        await self.client.set_relay(1, 10, 20)
        # A changed relay outside the minimum gap goes out at once.
        self.client._last_relay_sent -= RELAY_MIN_GAP_S + 0.01
        sent = await self.client.set_relay(0, 10, 20)  # changed
        self.assertTrue(sent)
        self.assertEqual(self.client._send.await_count, 2)

    async def test_changed_params_within_gap_waits(self):
        from unittest.mock import patch
        await self.client.set_relay(1, 10, 20)
        with patch("atr1000_client.asyncio.sleep", new=AsyncMock()) as slp:
            sent = await self.client.set_relay(0, 10, 20)
        self.assertTrue(sent)
        slp.assert_awaited_once()
        self.assertEqual(self.client._send.await_count, 2)

    async def test_same_params_after_5s_sent(self):
        await self.client.set_relay(1, 10, 20)
        self.client._last_relay_sent -= RELAY_MIN_INTERVAL + 0.1
        sent = await self.client.set_relay(1, 10, 20)
        self.assertTrue(sent)
        self.assertEqual(self.client._send.await_count, 2)

    async def test_send_updates_learning_buffer_and_timestamp(self):
        await self.client.set_relay(1, 10, 20)
        self.assertEqual(self.client._learning.current_relay, (1, 10, 20))
        self.assertGreater(self.client._relay_changed_at, 0)


class FakeStorage:
    """Minimal stand-in for atr1000_tuner.TunerStorage."""

    def __init__(self):
        self.learned = []
        self.params = None

    def learn(self, freq, sw, ind, cap, swr, force_update=False):
        self.learned.append((freq, sw, ind, cap, swr, force_update))
        return True

    def find_best(self, freq):
        return None

    def get_tune_params(self, freq):
        return self.params


class MeterLearningFlowTests(unittest.TestCase):
    """Learning runs on the METER stream while tx is True."""

    def setUp(self):
        self.storage = FakeStorage()
        self.client = ATR1000Client("127.0.0.1", 1234, storage=self.storage)
        self.client.notify_freq(14_200_000)
        # Relay frame primes state + learning buffer
        self.client._handle_frame(make_relay_frame(1, 10, 20))
        self.client.notify_tx(True)
        # Skip the 1.0s ignore windows
        past = time.monotonic() - 5.0
        self.client._tx_started_at = past
        self.client._relay_changed_at = past

    def test_learns_after_stable_meter_stream(self):
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 50))  # SWR 1.20, 50W
        self.assertEqual(len(self.storage.learned), 1)
        freq, sw, ind, cap, swr, force = self.storage.learned[0]
        self.assertEqual((freq, sw, ind, cap), (14_200_000, 1, 10, 20))
        self.assertAlmostEqual(swr, 1.20)
        self.assertFalse(force)

    def test_learns_without_the_server_tx_signal(self):
        """V5.8.5 parity: a panel/external transmission learns too — measured
        power, not notify_tx(), is the gate."""
        self.client.notify_tx(False)
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 50))
        self.assertEqual(len(self.storage.learned), 1)

    def test_no_learning_below_min_power(self):
        for _ in range(6):
            self.client._handle_frame(make_meter_frame(120, 2))   # 2 W idle read
        self.assertEqual(len(self.storage.learned), 0)

    def test_qrp_level_power_still_learns(self):
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 4))   # 4 W ≥ 3 W
        self.assertEqual(len(self.storage.learned), 1)

    def test_no_learning_during_ignore_window(self):
        self.client._tx_started_at = time.monotonic()  # inside 1.0s window
        for _ in range(6):
            self.client._handle_frame(make_meter_frame(120, 50))
        self.assertEqual(len(self.storage.learned), 0)

    def test_dedup_skips_worse_swr(self):
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 50))  # learns 1.20
        self.assertEqual(len(self.storage.learned), 1)
        self.client._learning.samples = []
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(140, 50))  # worse: 1.40
        self.assertEqual(len(self.storage.learned), 1)

    def test_dedup_cooldown_on_unchanged(self):
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 50))
        self.client._learning.samples = []
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 50))  # same SWR, <5s
        self.assertEqual(len(self.storage.learned), 1)

    def test_dedup_immediate_on_improvement(self):
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(140, 50))  # learns 1.40
        self.client._learning.samples = []
        for _ in range(4):
            self.client._handle_frame(make_meter_frame(120, 50))  # better: 1.20
        self.assertEqual(len(self.storage.learned), 2)


class TuneSessionTests(unittest.TestCase):
    """A tune is a session closed by relay motion — not by the 0x03 bit.

    The protocol reports no "tuning in progress" field at all; ``0x03`` is
    the in-line state.  These tests pin the replacement: motion + settle, no
    motion, and the hard deadline.
    """

    def setUp(self):
        self.client = ATR1000Client("127.0.0.1", 1234)

    def _open_session(self, started_ago=1.0, mode=2):
        self.client._tune_session = {
            "mode": mode,
            "started": time.monotonic() - started_ago,
            "last_move": 0.0,
            "moves": 0,
            "origin": (1, 10, 20),
        }
        self.client._tuning = True

    def test_bypass_frame_is_in_line_not_tuning(self):
        self.client._handle_frame(make_bypass_frame(1))
        state = self.client.read_state()
        self.assertTrue(state["in_line"])
        self.assertFalse(state["tuning"])

        self.client._handle_frame(make_bypass_frame(0))
        self.assertFalse(self.client.read_state()["in_line"])

    def test_tune_mode_frame_carries_mode_and_trigger(self):
        self.client._handle_frame(make_tune_mode_frame(2, 1))
        state = self.client.read_state()
        self.assertEqual(state["tune_mode"], 2)
        self.assertEqual(state["tune_trigger"], 1)

    def test_relay_motion_then_settle_closes_the_session(self):
        self._open_session()
        self.client._handle_frame(make_relay_frame(1, 40, 60))
        self.assertEqual(self.client._tune_session["moves"], 1)

        now = time.monotonic()
        # Too early: the array may still be moving.
        self.client._check_tune_session(now)
        self.assertTrue(self.client.read_state()["tuning"])
        # After the settle window with no further motion, it is over.
        self.client._check_tune_session(now + TUNE_SETTLE_S + 0.1)
        self.assertFalse(self.client.read_state()["tuning"])

    def test_no_relay_motion_closes_after_the_grace_period(self):
        self._open_session(started_ago=0.1)
        self.client._check_tune_session(time.monotonic())
        self.assertTrue(self.client.read_state()["tuning"])
        self.client._check_tune_session(time.monotonic() + TUNE_NO_MOVE_S)
        self.assertFalse(self.client.read_state()["tuning"])

    def test_hard_timeout_closes_a_stuck_session(self):
        self._open_session(started_ago=TUNE_HARD_TIMEOUT + 1)
        self.client._tune_session["moves"] = 5
        self.client._tune_session["last_move"] = time.monotonic()
        self.client._check_tune_session(time.monotonic())
        self.assertFalse(self.client.read_state()["tuning"])

    def test_tx_stop_does_not_close_the_session(self):
        # The device keeps tuning while the operator unkeys.
        self._open_session()
        self.client.notify_tx(True)
        self.client.notify_tx(False)
        self.assertTrue(self.client.read_state()["tuning"])

    def test_tx_toggles_reset_learning_window(self):
        self.client._learning.samples = [(50.0, 1.2)] * 3
        self.client.notify_tx(True)
        self.assertEqual(self.client._learning.samples, [])

class StateCallbackTests(unittest.TestCase):
    """read_state shape and on_change dispatch."""

    def test_read_state_keys(self):
        client = ATR1000Client("127.0.0.1", 1234)
        state = client.read_state()
        self.assertEqual(set(state), {
            "connected", "power", "power_raw", "swr", "rvs", "max_fwd",
            "sw", "ind", "cap", "ind_uh", "cap_pf",
            "in_line", "tune_mode", "tune_trigger", "tuning", "tx", "freq",
            "memory_id", "version", "model", "hw_version", "radio_name",
            "rejects", "last_update", "health",
        })
        self.assertFalse(state["connected"])
        self.assertEqual(state["swr"], 1.0)

    def test_on_change_called_on_meter(self):
        client = ATR1000Client("127.0.0.1", 1234)
        calls = []
        client.on_change = calls.append
        client._handle_frame(make_meter_frame(150, 42))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["power"], 42)
        self.assertAlmostEqual(calls[0]["swr"], 1.5)

    def test_on_change_exception_contained(self):
        client = ATR1000Client("127.0.0.1", 1234)
        client.on_change = lambda state: 1 / 0
        client._handle_frame(make_meter_frame(150, 42))  # must not raise


class PlaceholderMeterTests(unittest.TestCase):
    """The SYNC burst carries METER frames that have not been measured.

    Firmware v2.26.alpha6 replies to SYNC with this exact frame twice
    (adc all ones = 0x7FF, fwd = 22216 = 2221.6 W).  Treating it as a real
    reading makes the client "learn" the current relays with SWR=1.00 at
    every SYNC — polluting the learned store without any transmission.
    """

    PLACEHOLDER = bytes.fromhex(
        "ff 02 0b 00 00 00 c8 56 64 00 00 00 ff 07")

    def setUp(self):
        self.storage = FakeStorage()
        self.client = ATR1000Client("127.0.0.1", 1234, storage=self.storage)
        self.client.notify_freq(14_200_000)
        self.client._handle_frame(make_relay_frame(1, 10, 20))
        past = time.monotonic() - 5.0
        self.client._tx_started_at = past
        self.client._relay_changed_at = past

    def test_placeholder_is_not_a_reading(self):
        before = self.client.read_state()
        calls = []
        self.client.on_change = calls.append
        self.client._handle_frame(self.PLACEHOLDER)
        state = self.client.read_state()
        self.assertEqual(state["power"], 0.0)
        self.assertEqual(state["power_raw"], 0)
        self.assertEqual(state["swr"], 1.0)
        self.assertEqual(state["max_fwd"], 0)
        self.assertIsNone(state["rvs"])
        self.assertEqual(state["last_update"], before["last_update"])
        self.assertEqual(calls, [])

    def test_placeholder_never_learns(self):
        for _ in range(8):
            self.client._handle_frame(self.PLACEHOLDER)
        self.assertEqual(self.storage.learned, [])

    def test_placeholder_does_not_fill_the_learning_window(self):
        # 3 real samples + placeholders + 1 real sample must still learn
        # the 4-sample window (placeholders neither add nor clear samples).
        for _ in range(3):
            self.client._handle_frame(make_meter_frame(120, 50))
        for _ in range(6):
            self.client._handle_frame(self.PLACEHOLDER)
        self.assertEqual(self.storage.learned, [])
        self.client._handle_frame(make_meter_frame(120, 50))
        self.assertEqual(len(self.storage.learned), 1)


class SwrRetuneGuardTests(unittest.TestCase):
    """High-SWR auto-retune guard (sibling mrrc V5.8.0 parity)."""

    def setUp(self):
        self.client = ATR1000Client("127.0.0.1", 1234, storage=FakeStorage())
        self.client.notify_freq(7_074_000)
        self.client._handle_frame(make_relay_frame(1, 10, 20))
        self.client._relay_changed_at = time.monotonic() - 5.0

    def _meter(self, swr_raw, power):
        self.client._handle_frame(make_meter_frame(swr_raw, power))

    def _aged_run(self):
        """Prime a run at the current frequency, then age it past the debounce."""
        self._meter(240, 50)                       # starts the run (sets the freq)
        self.client._swr_high_since = time.monotonic() - SWR_RETUNE_DEBOUNCE - 0.1

    def _fire_run(self):
        """A run primed at the current frequency and older than the debounce."""
        self._aged_run()
        self._meter(240, 50)                       # fires on this frame

    def test_debounce_blocks_until_the_run_is_long_enough(self):
        self._meter(240, 50)                       # starts a run
        self.assertIsNone(self.client._pending_tune_mode)
        self.client._swr_high_since = time.monotonic() - SWR_RETUNE_DEBOUNCE - 0.1
        self._meter(240, 50)
        self.assertEqual(self.client._pending_tune_mode, 2)
        self.assertIsNotNone(self.client._auto_tune)
        self.assertAlmostEqual(self.client._auto_tune["swr_before"], 2.4)

    def test_low_power_never_fires(self):
        self.client._swr_high_since = time.monotonic() - 10.0
        self._meter(240, 2)                        # idle leakage / tuner scan
        self.assertIsNone(self.client._pending_tune_mode)
        self.assertEqual(self.client._swr_high_since, 0.0)

    def test_no_fire_while_the_tuner_is_busy(self):
        self.client._tuning = True
        self.client._swr_high_since = time.monotonic() - 10.0
        self._meter(240, 50)
        self.assertIsNone(self.client._pending_tune_mode)
        self.assertEqual(self.client._swr_high_since, 0.0)

    def test_frequency_change_restarts_the_run(self):
        self._meter(240, 50)                       # run starts at 7.074 MHz
        self.client._swr_high_since = time.monotonic() - 10.0
        self.client.notify_freq(14_100_000)        # QSY
        self._meter(240, 50)
        self.assertIsNone(self.client._pending_tune_mode)   # run restarted

    def test_relay_change_restarts_the_run(self):
        self._meter(240, 50)                       # run starts
        self.client._swr_high_since = time.monotonic() - 10.0
        self.client._relay_changed_at = time.monotonic()
        self._meter(240, 50)
        self.assertIsNone(self.client._pending_tune_mode)

    def test_cooldown_blocks_the_next_run(self):
        self._fire_run()
        self.client._auto_tune = None              # ignore the pending compare
        self.client._pending_tune_mode = None
        self._aged_run()
        self._meter(240, 50)                       # inside the 30 s cooldown
        self.assertIsNone(self.client._pending_tune_mode)
        self.client._last_retune_at = time.monotonic() - SWR_RETUNE_COOLDOWN - 1
        self._aged_run()
        self._meter(240, 50)
        self.assertEqual(self.client._pending_tune_mode, 2)

    def test_start_event_and_failure_count(self):
        events = []
        self.client.on_tune_event = events.append
        self._fire_run()
        self.assertEqual(events[0]["phase"], "auto_start")
        self.assertEqual(events[0]["attempt"], 1)
        self.assertEqual(events[0]["freq"], 7_074_000)
        self.assertAlmostEqual(events[0]["swr_before"], 2.4)
        self.assertEqual(self.client._retune_fail_count[7074], 1)

    def test_recovery_clears_the_failure_count(self):
        for _ in range(SWR_RETUNE_MAX_FAILS):
            self._fire_run()
            self.client._auto_tune = None
            self.client._pending_tune_mode = None
            self.client._last_retune_at = time.monotonic() - SWR_RETUNE_COOLDOWN - 1
        self.assertEqual(self.client._retune_fail_count[7074], SWR_RETUNE_MAX_FAILS)
        self._meter(120, 50)                       # SWR 1.20 — matched again
        self.assertNotIn(7074, self.client._retune_fail_count)

    def test_give_up_after_three_failures_announces_once(self):
        events = []
        self.client.on_tune_event = events.append
        for _ in range(SWR_RETUNE_MAX_FAILS):
            self._fire_run()
            self.client._auto_tune = None
            self.client._pending_tune_mode = None
            self.client._last_retune_at = time.monotonic() - SWR_RETUNE_COOLDOWN - 1
        self.assertEqual(self.client._swr_high_since, 0.0)
        events.clear()
        self._meter(240, 50)                       # first frame of the next run
        self.assertIsNone(self.client._pending_tune_mode)   # no 4th tune
        self.assertEqual([e["phase"] for e in events], ["auto_giveup"])
        self._meter(240, 50)                       # announce once per run only
        self.assertEqual([e["phase"] for e in events], ["auto_giveup"])

    def test_failure_count_is_per_frequency(self):
        self._fire_run()
        self.client._auto_tune = None
        self.client._pending_tune_mode = None
        self.client._last_retune_at = time.monotonic() - SWR_RETUNE_COOLDOWN - 1
        self.client.notify_freq(14_100_000)        # QSY keeps 7074's count
        self.assertEqual(self.client._retune_fail_count[7074], 1)
        self._aged_run()                           # a QSY restarts the run
        self._meter(240, 50)
        self.assertEqual(self.client._pending_tune_mode, 2)   # new freq fires
        self.assertEqual(self.client._retune_fail_count[14100], 1)
        self.assertEqual(self.client._retune_fail_count[7074], 1)

    def test_tune_event_callback_exception_is_contained(self):
        self.client.on_tune_event = lambda event: 1 / 0
        self._fire_run()                           # must not raise
        self.assertEqual(self.client._pending_tune_mode, 2)


class _FakeWS:
    def __init__(self):
        self.sent = []
        self.closed = False

    async def send(self, data):
        self.sent.append(data)

    async def close(self):
        self.closed = True


class KeepaliveTests(unittest.IsolatedAsyncioTestCase):
    """App-level PING is the only keepalive (protocol ping disabled)."""

    async def test_first_miss_retries_immediately(self):
        client = ATR1000Client("127.0.0.1", 1234)
        ws = _FakeWS()
        client._ws = ws
        now = time.monotonic()
        client._ping_sent_at = now - PING_TIMEOUT_S - 1
        client._last_ping_at = now - PING_TIMEOUT_S - 1
        await client._keepalive(now)
        self.assertEqual(client._ping_misses, 1)
        self.assertEqual(len(ws.sent), 1)
        self.assertEqual(ws.sent[0], bytes([0xFF, 0xFE, 0x00]))
        self.assertAlmostEqual(client._ping_sent_at, now)

    async def test_second_consecutive_miss_drops_the_socket(self):
        client = ATR1000Client("127.0.0.1", 1234)
        ws = _FakeWS()
        client._ws = ws
        client._ping_misses = PING_MAX_MISSES - 1
        now = time.monotonic()
        client._ping_sent_at = now - PING_TIMEOUT_S - 1
        await client._keepalive(now)
        # The reboot resets the miss streak; the socket is closed so the
        # reconnect starts from a fresh firmware.
        self.assertEqual(client._ping_misses, 0)
        self.assertTrue(ws.closed)
        # An unresponsive device gets one reboot frame before the socket is
        # dropped.
        self.assertEqual(ws.sent, [build_reboot_frame()])
        self.assertEqual(client._reboots, 1)

    async def test_no_ping_before_the_interval_elapses(self):
        client = ATR1000Client("127.0.0.1", 1234)
        ws = _FakeWS()
        client._ws = ws
        now = time.monotonic()
        client._last_ping_at = now - 1.0
        await client._keepalive(now)
        self.assertEqual(ws.sent, [])


class RelayResetRecoveryTests(unittest.IsolatedAsyncioTestCase):
    """A device reset clears the relays to 0/0/0; the client restores them.

    Field 2026-12-17: after a device-side reset the SYNC reply reports
    RELAY sw=0 ind=0 cap=0 while the radio is still sitting on a frequency
    whose learned parameters are e.g. CL L=6 C=14.  Nothing changed the VFO,
    so without this the tuner would stay at 0/0/0 ("ATR1000 stopped
    responding") until the operator QSY'd.
    """

    def setUp(self):
        self.storage = FakeStorage()
        self.storage.params = (1, 6, 14)
        self.client = ATR1000Client("127.0.0.1", 1234, storage=self.storage)
        self.client.notify_freq(14_270_000)
        self.client._pending_freq = None       # consume the notify_freq arm
        self.client._ws = _FakeWS()
        self.client._await_sync_relay = True   # as set on a new connection

    async def test_zero_relays_after_connect_rearm_the_current_frequency(self):
        self.client._handle_frame(make_relay_frame(0, 0, 0))
        self.assertEqual(self.client._pending_freq, 14_270_000)
        await self.client._apply_pending_freq()
        self.assertEqual(self.client._ws.sent,
                         [bytes([0xFF, 0x05, 0x03, 1, 6, 14])])

    async def test_preserved_relays_after_connect_do_not_reapply(self):
        self.client._handle_frame(make_relay_frame(1, 6, 14))
        self.assertIsNone(self.client._pending_freq)

    async def test_no_learned_params_leaves_the_device_alone(self):
        self.storage.params = None
        self.client._handle_frame(make_relay_frame(0, 0, 0))
        await self.client._apply_pending_freq()
        self.assertEqual(self.client._ws.sent, [])

    async def test_restore_is_deferred_until_tx_ends(self):
        self.client.notify_tx(True)
        self.client._handle_frame(make_relay_frame(0, 0, 0))
        self.assertIsNone(self.client._pending_freq)
        self.client.notify_tx(False)
        self.assertEqual(self.client._pending_freq, 14_270_000)
        await self.client._apply_pending_freq()
        self.assertEqual(self.client._ws.sent,
                         [bytes([0xFF, 0x05, 0x03, 1, 6, 14])])

    async def test_later_relay_frames_are_not_mistaken_for_the_sync(self):
        # The first RELAY after connect (the SYNC reply) is the one that
        # reports the device state; a later broadcast must not re-arm.
        self.client._handle_frame(make_relay_frame(1, 6, 14))  # sync reply
        self.client._handle_frame(make_relay_frame(0, 0, 0))   # later change
        self.assertIsNone(self.client._pending_freq)


class HealthAndRebootTests(unittest.IsolatedAsyncioTestCase):
    """Link-health accounting and the automatic device reboot.

    The monitor adds no device traffic: its inputs are the PING replies
    (already sent every 30 s), connection errors, and keepalive misses.
    """

    def setUp(self):
        self.storage = FakeStorage()
        self.client = ATR1000Client("127.0.0.1", 1234, storage=self.storage)
        self.client._ws = _FakeWS()
        self.client._connected = True
        self.client.notify_freq(14_270_000)
        self.client._pending_freq = None

    def test_read_state_health_shape(self):
        h = self.client.read_state()["health"]
        for key in ("rtt_median_ms", "rtt_last_ms", "ping_misses", "drops",
                    "reboots", "last_reboot_reason", "degraded", "boot_count"):
            self.assertIn(key, h)
        self.assertEqual(h["reboots"], 0)
        self.assertFalse(h["degraded"])

    async def test_ping_reply_records_rtt_and_clears_misses(self):
        now = time.monotonic()
        self.client._ping_sent_at = now - 0.2
        self.client._ping_misses = 1
        self.client._handle_frame(bytes([0xFF, 253, 0]))
        self.assertAlmostEqual(self.client._ping_rtts[-1], 200, delta=80)
        self.assertEqual(self.client._ping_misses, 0)

    def test_three_faults_in_the_window_is_degraded(self):
        now = time.monotonic()
        self.client._miss_times = [now - 1, now - 2]
        self.client._drop_times = [now - 3]
        self.assertIsNotNone(self.client._health_fault(now))

    def test_slow_rtt_median_is_degraded(self):
        now = time.monotonic()
        self.client._ping_rtts = [HEALTH_RTT_MS + 300.0] * 5
        self.assertIsNotNone(self.client._health_fault(now))

    def test_one_drop_and_normal_rtt_are_healthy(self):
        now = time.monotonic()
        self.client._drop_times = [now - 10]
        self.client._ping_rtts = [120.0, 180.0, 140.0, 200.0, 130.0]
        self.assertIsNone(self.client._health_fault(now))

    def test_stale_faults_fall_out_of_the_window(self):
        now = time.monotonic()
        self.client._miss_times = [now - 700, now - 800]
        self.client._drop_times = [now - 900]
        self.assertIsNone(self.client._health_fault(now))

    async def test_second_ping_miss_requests_a_reboot(self):
        now = time.monotonic()
        self.client._ping_misses = PING_MAX_MISSES - 1
        self.client._ping_sent_at = now - PING_TIMEOUT_S - 1
        await self.client._keepalive(now)
        self.assertEqual(self.client._reboots, 1)
        self.assertTrue(self.client._ws.closed)
        self.assertIn(build_reboot_frame(), self.client._ws.sent)
        self.assertIn("unanswered", self.client._last_reboot_reason)
        self.assertGreater(self.client._reboot_grace_until, now)

    async def test_no_reboot_while_transmitting(self):
        now = time.monotonic()
        self.client.notify_tx(True)
        self.client._ping_misses = PING_MAX_MISSES - 1
        self.client._ping_sent_at = now - PING_TIMEOUT_S - 1
        await self.client._keepalive(now)
        self.assertEqual(self.client._reboots, 0)
        self.assertNotIn(build_reboot_frame(), self.client._ws.sent)
        self.assertTrue(self.client._ws.closed)

    async def test_reboot_cooldown_blocks_a_second_reboot(self):
        now = time.monotonic()
        self.client._last_reboot_at = now - 10.0
        self.client._ping_misses = PING_MAX_MISSES - 1
        self.client._ping_sent_at = now - PING_TIMEOUT_S - 1
        await self.client._keepalive(now)
        self.assertEqual(self.client._reboots, 0)
        self.assertNotIn(build_reboot_frame(), self.client._ws.sent)

    async def test_degraded_health_reboots_only_after_persistence(self):
        now = time.monotonic()
        self.client._ping_rtts = [HEALTH_RTT_MS + 300.0] * 5
        self.assertFalse(await self.client._health_tick(now))
        self.assertGreater(self.client._degraded_since, 0)
        self.assertFalse(
            await self.client._health_tick(now + HEALTH_PERSIST_S - 1))
        self.assertEqual(self.client._reboots, 0)
        self.assertTrue(
            await self.client._health_tick(now + HEALTH_PERSIST_S + 1))
        self.assertEqual(self.client._reboots, 1)
        self.assertIn(build_reboot_frame(), self.client._ws.sent)
        self.assertTrue(self.client._ws.closed)

    async def test_health_recovery_clears_the_degraded_state(self):
        now = time.monotonic()
        self.client._ping_rtts = [HEALTH_RTT_MS + 300.0] * 5
        await self.client._health_tick(now)
        self.assertGreater(self.client._degraded_since, 0)
        self.client._ping_rtts = [120.0] * 5
        await self.client._health_tick(now + 5)
        self.assertEqual(self.client._degraded_since, 0.0)
        self.assertEqual(self.client._reboots, 0)

    async def test_reboot_grace_suppresses_health_judgement(self):
        now = time.monotonic()
        self.client._reboot_grace_until = now + 30
        self.client._ping_rtts = [5000.0] * 5
        self.assertFalse(await self.client._health_tick(now))
        self.assertEqual(self.client._degraded_since, 0.0)

    async def test_alpha7_ping_reply_is_accepted(self):
        now = time.monotonic()
        self.client._ping_sent_at = now - 0.1
        self.client._ping_misses = 1
        self.client._handle_frame(bytes.fromhex("ff fd 01 ff"))
        self.assertEqual(self.client._reject_count, 0)
        self.assertEqual(self.client._ping_misses, 0)
        self.assertEqual(len(self.client._ping_rtts), 1)

    async def test_post_reboot_reapplies_after_a_stale_boot_restore(self):
        # v2.26.alpha7 restores "the last relay state" on boot; it can be
        # the wrong band's.  After our own reboot the client re-applies the
        # learned params even when the device did not report 0/0/0.
        self.storage.params = (1, 6, 14)       # 14270 kHz CL L=6 C=14
        self.client._pre_reboot_relays = (14_270_000, 0, 44, 127)
        self.client._await_sync_relay = True
        self.client._handle_frame(make_relay_frame(0, 44, 127))
        self.assertEqual(self.client._pending_freq, 14_270_000)
        await self.client._apply_pending_freq()
        self.assertIn(build_set_relay_frame(1, 6, 14), self.client._ws.sent)

    def test_rom_recorder_reply_records_the_boot_count(self):
        payload = bytes.fromhex("00 00 18 00 ae 08 00 00 be")  # count = 24
        self.client._handle_frame(bytes([0xFF, 251, 9]) + payload)
        self.assertEqual(self.client._boot_count, 24)

    async def test_post_reboot_restore_falls_back_to_pre_reboot_relays(self):
        # No learned params for the frequency; after our reboot the device
        # reports 0/0/0 → put back the relays that were in effect before.
        self.client._pre_reboot_relays = (14_270_000, 1, 6, 14)
        self.client._await_sync_relay = True
        self.client._handle_frame(make_relay_frame(0, 0, 0))
        await self.client._apply_pending_freq()
        self.assertIn(build_set_relay_frame(1, 6, 14), self.client._ws.sent)
        self.assertIsNone(self.client._pre_reboot_relays)

    async def test_stale_reboot_snapshot_is_never_reused_for_another_freq(self):
        # After a reboot the VFO may have moved: the snapshot belongs to the
        # old frequency and must not re-arm on every later reconnect.
        self.client._pre_reboot_relays = (3_850_000, 0, 44, 127)
        self.client._await_sync_relay = True
        self.client._handle_frame(make_relay_frame(0, 44, 127))
        self.assertEqual(self.client._pending_freq, None)
        self.assertIsNone(self.client._pre_reboot_relays)

    async def test_reboot_clears_the_fault_window(self):
        now = time.monotonic()
        self.client._miss_times = [now - 1, now - 2]
        self.client._drop_times = [now - 3]
        self.client._ping_rtts = [1500.0]
        await self.client._send_reboot("test")
        self.assertEqual(self.client._miss_times, [])
        self.assertEqual(self.client._drop_times, [])
        self.assertEqual(self.client._ping_rtts, [])


class SendPacingTests(unittest.IsolatedAsyncioTestCase):
    """The outbound token bucket caps how fast any caller can push frames."""

    async def test_burst_does_not_sleep(self):
        from unittest.mock import patch
        client = ATR1000Client("127.0.0.1", 1234)
        client._ws = _FakeWS()
        with patch("atr1000_client.asyncio.sleep", new=AsyncMock()) as slp:
            for _ in range(int(OUTBOUND_BURST)):
                await client._send(b"\xff\xfe\x00")
        slp.assert_not_awaited()

    async def test_empty_bucket_waits_for_a_token(self):
        from unittest.mock import patch
        client = ATR1000Client("127.0.0.1", 1234)
        client._ws = _FakeWS()
        client._send_tokens = 0.0
        client._send_tokens_at = time.monotonic()
        with patch("atr1000_client.asyncio.sleep", new=AsyncMock()) as slp:
            await client._send(b"\xff\xfe\x00")
        slp.assert_awaited_once()
        self.assertEqual(len(client._ws.sent), 1)


class AutoTuneCompletionTests(unittest.TestCase):
    """Queued-frame flush + post-tune comparison (write back, never roll back)."""

    def setUp(self):
        self.storage = FakeStorage()
        self.client = ATR1000Client("127.0.0.1", 1234, storage=self.storage)
        self.client.notify_freq(7_074_000)
        self.client._handle_frame(make_relay_frame(1, 10, 20))
        self.client._relay_changed_at = time.monotonic() - 5.0
        self.events = []
        self.client.on_tune_event = self.events.append

    def _flush(self):
        """Worker step with the comparison deadline reached."""
        if self.client._auto_tune_compare_at:
            self.client._auto_tune_compare_at = time.monotonic() - 0.001
        asyncio.run(self.client._flush_auto_tune(time.monotonic()))

    def _close_tune(self, reason="relay settled"):
        """Close an open tune session the way the worker tick does."""
        self.client._tune_session = {
            "mode": 2, "started": time.monotonic(), "last_move": 0.0,
            "moves": 1, "origin": (1, 10, 20),
        }
        self.client._tuning = True
        self.client._finish_tune(reason)

    def _pending(self, swr_before=2.4):
        """An auto tune that fired and waits for its tuning-clear (compare_at
        is armed by the clear path, exactly like production)."""
        self.client._auto_tune = {
            "freq": 7_074_000, "swr_before": swr_before,
            "relays": (1, 10, 20), "count": 1, "reason": "",
        }
        self.client._auto_tune_compare_at = 0.0

    def test_worker_flushes_a_queued_tune_frame(self):
        self.client._ws = AsyncMock()
        self.client._pending_tune_mode = 2
        asyncio.run(self.client._flush_auto_tune(time.monotonic()))
        self.assertEqual(self.client._ws.send.await_count, 1)
        self.assertEqual(self.client._pending_tune_mode, None)
        self.assertTrue(self.client._tuning)

    def test_improved_swr_writes_back_with_force_update(self):
        self._pending()
        # The tuner landed on better relays and the SWR improved.
        self.client._handle_frame(make_relay_frame(1, 40, 60))
        self.client._handle_frame(make_meter_frame(135, 50))   # SWR 1.35
        self._close_tune()                                     # tuning finished
        self._flush()
        self.assertEqual(self.storage.learned,
                         [(7_074_000, 1, 40, 60, 1.35, True)])
        self.assertEqual(self.events[-1]["phase"], "auto_success")
        self.assertIsNone(self.client._auto_tune)

    def test_no_improvement_writes_nothing_and_keeps_the_relays(self):
        self._pending()
        self.client._handle_frame(make_relay_frame(1, 40, 60))
        self.client._handle_frame(make_meter_frame(240, 50))   # still 2.40
        self._close_tune()
        self._flush()
        self.assertEqual(self.storage.learned, [])
        self.assertEqual(self.events[-1]["phase"], "auto_no_improve")
        self.assertEqual((self.client._sw, self.client._ind, self.client._cap),
                         (1, 40, 60))          # what the tuner chose stays

    def test_improvement_outside_the_learn_gate_is_not_stored(self):
        self._pending(swr_before=3.4)
        self.client._handle_frame(make_relay_frame(1, 40, 60))
        self.client._handle_frame(make_meter_frame(200, 50))   # SWR 2.00 > 1.8
        self._close_tune()
        self._flush()
        self.assertEqual(self.storage.learned, [])
        self.assertEqual(self.events[-1]["phase"], "auto_no_improve")

    def test_hard_timeout_is_reported_as_timeout(self):
        self._pending()
        self.client._tune_session = {
            "mode": 2, "started": time.monotonic() - TUNE_HARD_TIMEOUT - 1,
            "last_move": time.monotonic(), "moves": 3, "origin": (1, 10, 20),
        }
        self.client._tuning = True
        self.client._check_tune_session(time.monotonic())
        self.client._handle_frame(make_meter_frame(240, 50))
        self._flush()
        self.assertEqual(self.events[-1]["phase"], "auto_timeout")

    def test_relay_settle_arms_the_comparison(self):
        self._pending()
        self._close_tune()                                     # relays settled
        self.assertEqual(self.client._auto_tune["reason"], "relay settled")
        self.client._handle_frame(make_meter_frame(120, 50))   # SWR 1.20
        self._flush()
        self.assertEqual(self.events[-1]["phase"], "auto_success")

    def test_disconnect_aborts_a_pending_comparison(self):
        self._pending()
        self._close_tune()
        self.client._abort_auto_tune("tuner disconnected")
        self.assertIsNone(self.client._auto_tune)
        self.assertEqual(self.client._auto_tune_compare_at, 0.0)
        self.assertEqual(self.events[-1]["phase"], "auto_aborted")
        self.assertEqual(self.events[-1]["message"], "tuner disconnected")

    def test_abort_without_pending_state_is_silent(self):
        self.client._abort_auto_tune("tuner disconnected")
        self.assertEqual(self.events, [])


class GuardSourceTests(unittest.TestCase):
    """The auto-retune guard must be structurally unable to key the radio."""

    def test_client_has_no_cat_or_ptt_reference(self):
        src = Path("atr1000_client.py").read_text(encoding="utf-8")
        for forbidden in ("set_ptt", "set_tune(", "cat_controller", "import server"):
            self.assertNotIn(forbidden, src)

    def test_guard_section_only_queues_a_tune_frame(self):
        src = Path("atr1000_client.py").read_text(encoding="utf-8")
        guard = src.split("# ── High-SWR auto-retune guard", 1)[1]
        guard = guard.split("# ── Internals", 1)[0]
        self.assertIn("self._pending_tune_mode = 2", guard)
        self.assertNotIn("set_relay", guard)

    def test_disconnect_wires_the_abort(self):
        src = Path("atr1000_client.py").read_text(encoding="utf-8")
        self.assertIn('self._abort_auto_tune("tuner disconnected")', src)

    def test_library_ping_is_disabled_so_keepalive_is_single_sourced(self):
        # The vendor's own browser client sends no protocol-level ping at
        # all.  Keeping the websockets library's 20 s ping alongside our
        # app-level PING doubles the traffic the ESP32 has to answer.
        src = Path("atr1000_client.py").read_text(encoding="utf-8")
        self.assertIn("ping_interval=None", src)

    def test_no_proactive_refresh_timer(self):
        # The device drops connections on its own ~hourly cadence at a fixed
        # phase.  A 55-minute refresh landed 5 minutes before that drop and
        # turned one drop per hour into two reconnects per hour.
        src = Path("atr1000_client.py").read_text(encoding="utf-8")
        self.assertNotIn("REFRESH_THRESHOLD", src)
        self.assertNotIn("proactive refresh", src)

    def test_reconnect_delay_starts_at_the_vendor_page_value(self):
        # Vendor UI: RECONNECT_MS = 2000.
        self.assertEqual(RECONNECT_DELAY_MIN, 2.0)

    def test_ping_cadence_matches_the_protocol_browser(self):
        # dev.html: heartbeatMs = 30000.
        self.assertEqual(PING_INTERVAL_S, 30.0)


if __name__ == "__main__":
    unittest.main()
