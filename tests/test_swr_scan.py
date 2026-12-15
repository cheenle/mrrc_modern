"""Remote SWR SCAN (swr_scan.py) — pure planning + state machine, fake radio.

Mirrors the SQ9PD FT-710 Mod V3.1 SWR SCAN window: 101 points around the
active VFO, a short CW carrier per point, SWR from the RM6 meter, restore
of mode/frequency/power/tuner/clarifier afterwards, and a hard 30 s cap.
Everything here runs on an injected fake rig, fake clock and fake sleep —
no radio, no real waiting.
"""
import asyncio
import unittest

import swr_scan
from swr_scan import (
    SwrScan, SweepError, plan_sweep, validate_params,
    POINTS, BW_CHOICES, POWERS, MAX_SECONDS, FREQ_MIN_HZ, FREQ_MAX_HZ,
    POWER_GROUP_SPLIT_HZ, MIN_POWER_RAW,
)


class FakeRig:
    """The slice of CatController SwrScan drives, with a call log."""

    def __init__(self, swr_raw=100, pwr_raw=80, tuner="AC000",
                 fail_freq=False, fail_ptt=False):
        self.calls = []
        self.freq_a = 7_050_000
        self.freq_b = 7_100_000
        self.mode = 0x01              # LSB
        self.power = 100
        self.ptt_on = False
        self.tuner_state = 0
        self.swr_raw = swr_raw
        self.pwr_raw = pwr_raw
        self.tuner_answer = tuner
        self.fail_freq = fail_freq
        self.fail_ptt = fail_ptt
        self.sets = []

    async def query(self, cmd, timeout=None):
        self.calls.append(("query", cmd))
        if cmd == "PC":
            return f"PC{self.power:03d}"
        if cmd == "AC":
            return self.tuner_answer
        if cmd == "CF000":
            return "CF0000000"
        if cmd == "CF001":
            return "CF001+0000"
        if cmd == "TX":
            return "TX2" if self.ptt_on else "TX0"
        return None

    async def get_frequency(self, vfo="A", timeout=None):
        self.calls.append(("get_frequency", vfo))
        return self.freq_b if vfo == "B" else self.freq_a

    async def set_frequency(self, hz, vfo="A"):
        self.calls.append(("set_frequency", hz, vfo))
        if self.fail_freq:
            return False
        if vfo == "B":
            self.freq_b = hz
        else:
            self.freq_a = hz
        return True

    async def get_mode(self, timeout=None):
        return self.mode

    async def set_mode(self, num):
        self.calls.append(("set_mode", num))
        self.mode = num
        return True

    async def set_rf_power(self, w):
        self.calls.append(("set_rf_power", w))
        self.power = w
        return True

    async def set_ptt(self, on):
        self.calls.append(("set_ptt", on))
        if on and self.fail_ptt:
            return False
        self.ptt_on = bool(on)
        return True

    async def set_tuner(self, v):
        self.calls.append(("set_tuner", v))
        self.tuner_state = v
        return True

    async def get_meter(self, meter, timeout=None):
        self.calls.append(("get_meter", meter))
        if meter == "RM6":
            return self.swr_raw
        if meter == "RM5":
            return self.pwr_raw
        return None

    async def set(self, cmd):
        self.calls.append(("set", cmd))
        self.sets.append(cmd)
        return True


async def _no_sleep(_seconds):
    await asyncio.sleep(0)


class FakeClock:
    """Monotonic clock that advances a fixed step per reading (no real time)."""

    def __init__(self, step=0.1):
        self.t = 0.0
        self.step = step

    def __call__(self):
        self.t += self.step
        return self.t


def _params(**kw):
    p = {"bw": 100_000, "power": 5, "tuner": "thru",
         "center": 7_050_000, "vfo": "A"}
    p.update(kw)
    return p


def _run(scan, params):
    return asyncio.run(scan.run(params))


class PlanSweepTests(unittest.TestCase):
    def test_101_points_include_both_ends(self):
        pts = plan_sweep(7_050_000, 500_000)
        self.assertEqual(len(pts), POINTS)
        self.assertEqual(pts[0], 7_050_000 - 250_000)
        self.assertEqual(pts[-1], 7_050_000 + 250_000)
        self.assertEqual(pts, sorted(pts))

    def test_band_uses_the_band_edges(self):
        bands = [{"name": "40m", "start": 7_000_000, "end": 7_300_000}]
        pts = plan_sweep(7_050_000, "band", bands)
        self.assertEqual(pts[0], 7_000_000)
        self.assertEqual(pts[-1], 7_300_000)
        self.assertEqual(len(pts), POINTS)

    def test_band_outside_any_band_falls_back_to_1m(self):
        bands = [{"name": "40m", "start": 7_000_000, "end": 7_300_000}]
        pts = plan_sweep(3_600_000, "band", bands)
        self.assertEqual(pts[0], 3_600_000 - 500_000)
        self.assertEqual(pts[-1], 3_600_000 + 500_000)

    def test_points_are_clamped_to_the_plausible_range(self):
        pts = plan_sweep(FREQ_MIN_HZ, 100_000)
        self.assertGreaterEqual(min(pts), FREQ_MIN_HZ)
        pts = plan_sweep(FREQ_MAX_HZ, 100_000)
        self.assertLessEqual(max(pts), FREQ_MAX_HZ)

    def test_bad_bandwidth_is_refused(self):
        with self.assertRaises(ValueError):
            plan_sweep(7_000_000, 123_456)

    def test_validate_params(self):
        p = validate_params(_params())
        self.assertEqual(p["power"], 5)
        for bad in ({"bw": 777}, {"power": 7}, {"tuner": "off"}):
            with self.assertRaises(ValueError):
                validate_params(_params(**bad))


class SweepHappyPathTests(unittest.TestCase):
    def _scan(self, rig=None, **kw):
        rig = rig or FakeRig()
        updates = []

        async def on_update(snap):
            updates.append(snap)

        scan = SwrScan(rig, bands=[{"start": 7_000_000, "end": 7_300_000}],
                       swr_from_raw=lambda raw: raw / 50.0,
                       on_update=on_update, sleep=_no_sleep,
                       clock=FakeClock(), **kw)
        return scan, rig, updates

    def test_a_full_sweep_measures_101_points_and_restores_the_radio(self):
        scan, rig, updates = self._scan()
        _run(scan, _params(bw=100_000, power=10, tuner="thru"))
        snap = scan.snapshot()
        self.assertEqual(snap["status"], "done")
        self.assertEqual(len(snap["points"]), POINTS)
        self.assertEqual(snap["progress"], POINTS)
        self.assertEqual(snap["min"], {"freq": 7_000_000, "swr": 2.0})
        self.assertEqual(snap["message"], "")
        self.assertTrue(all(p["swr"] == 2.0 for p in snap["points"]))
        # every point keyed the carrier and released it
        keys = [c for c in rig.calls if c[0] == "set_ptt"]
        self.assertEqual(len([c for c in keys if c[1] is True]), POINTS)
        self.assertEqual(len([c for c in keys if c[1] is False]), POINTS)
        self.assertFalse(rig.ptt_on)
        # mode restored before frequency (the ~700 Hz shift lesson from the mod)
        self.assertEqual(rig.mode, 0x01)
        self.assertEqual(rig.freq_a, 7_050_000)
        idx_mode = max(i for i, c in enumerate(rig.calls)
                       if c[0] == "set_mode" and c[1] == 0x01)
        idx_freq = max(i for i, c in enumerate(rig.calls)
                       if c[0] == "set_frequency" and c[1] == 7_050_000)
        self.assertLess(idx_mode, idx_freq)
        # tuner THRU during the scan, power restored to 100 afterwards
        self.assertIn(("set_tuner", 0), rig.calls)
        self.assertEqual(rig.power, 100)
        # clarifier snapshot replayed
        self.assertIn("CF0000000", rig.sets)
        self.assertIn("CF001+0000", rig.sets)
        self.assertGreaterEqual(len(updates), 2)
        self.assertEqual(updates[0]["status"], "scanning")

    def test_tuner_on_selects_the_internal_tuner_during_the_scan(self):
        scan, rig, _ = self._scan(rig=FakeRig(tuner="AC000"))
        _run(scan, _params(tuner="on"))
        self.assertEqual(scan.status, "done")
        self.assertIn(("set_tuner", 1), rig.calls)
        # restored to OFF at the end (what the snapshot said)
        self.assertEqual(rig.tuner_state, 0)

    def test_power_is_set_again_when_crossing_the_41_5_mhz_group_boundary(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0,
                       on_update=None, sleep=_no_sleep, clock=FakeClock())
        center = 41_500_000
        _run(scan, _params(bw=1_000_000, power=10, center=center))
        self.assertEqual(scan.status, "done")
        pows = [c[1] for c in rig.calls if c[0] == "set_rf_power"]
        self.assertGreaterEqual(pows.count(10), 2, pows)
        self.assertEqual(pows[-1], 100)   # restored after the sweep
        self.assertEqual(rig.power, 100)
        freqs = [p["freq"] for p in scan.points]
        self.assertTrue(any(f < POWER_GROUP_SPLIT_HZ for f in freqs))
        self.assertTrue(any(f >= POWER_GROUP_SPLIT_HZ for f in freqs))

    def test_vfo_b_is_scanned_and_restored(self):
        scan, rig, _ = self._scan()
        _run(scan, _params(vfo="B"))
        self.assertEqual(scan.status, "done")
        self.assertTrue(all(c[2] == "B" for c in rig.calls
                            if c[0] == "set_frequency"))
        self.assertEqual(rig.freq_b, 7_100_000)
        self.assertEqual(rig.freq_a, 7_050_000)


class SweepErrorTests(unittest.TestCase):
    def _scan(self, rig=None, **kw):
        rig = rig or FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock(), **kw)
        return scan, rig

    def test_no_power_at_a_point_leaves_a_gap_and_says_err_no_pwr(self):
        scan, rig = self._scan(rig=FakeRig(pwr_raw=0))
        _run(scan, _params())
        self.assertEqual(scan.status, "done")
        self.assertTrue(all(p["swr"] is None for p in scan.points))
        self.assertIsNone(scan.min)
        self.assertEqual(scan.message, "ERR NO PWR")

    def test_a_transient_low_power_read_is_retried_while_still_keyed(self):
        class FlakyRig(FakeRig):
            def __init__(self):
                super().__init__(pwr_raw=50)
                self.rm5 = 0

            async def get_meter(self, meter, timeout=None):
                if meter == "RM5":
                    self.rm5 += 1
                    if self.rm5 == 1:
                        # first read of the sweep: meter still shows pre-key 0
                        self.calls.append(("get_meter", meter))
                        return 0
                return await super().get_meter(meter, timeout)

        rig = FlakyRig()
        scan, _ = self._scan(rig=rig)
        _run(scan, _params())
        self.assertEqual(scan.status, "done")
        self.assertEqual(scan.message, "")
        self.assertTrue(all(p["swr"] == 2.0 for p in scan.points))
        # the retry happened inside the same key-down: no extra carrier
        keys = [c for c in rig.calls if c[0] == "set_ptt"]
        self.assertEqual(len([c for c in keys if c[1] is True]), POINTS)
        self.assertEqual(len([c for c in keys if c[1] is False]), POINTS)

    def test_a_point_that_stays_below_the_power_floor_is_read_only_three_times(self):
        scan, rig = self._scan(rig=FakeRig(pwr_raw=10))
        _run(scan, _params())
        self.assertEqual(scan.status, "done")
        self.assertTrue(all(p["swr"] is None for p in scan.points))
        self.assertEqual(scan.message, "ERR NO PWR")
        reads = [c for c in rig.calls if c == ("get_meter", "RM5")]
        self.assertEqual(len(reads), swr_scan.READ_ATTEMPTS * POINTS)

    def test_time_limit_aborts_and_still_restores(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock(step=1.0))
        _run(scan, _params())
        self.assertEqual(scan.status, "error")
        self.assertEqual(scan.message, "ERR TIME")
        self.assertLess(len(scan.points), POINTS)
        self.assertFalse(rig.ptt_on)
        self.assertEqual(rig.freq_a, 7_050_000)
        self.assertEqual(rig.mode, 0x01)

    def test_radio_rejecting_a_frequency_is_err_range(self):
        scan, rig = self._scan(rig=FakeRig(fail_freq=True))
        _run(scan, _params())
        self.assertEqual(scan.status, "error")
        self.assertEqual(scan.message, "ERR RANGE")
        self.assertFalse(rig.ptt_on)

    def test_radio_refusing_the_carrier_is_err_no_tx(self):
        scan, rig = self._scan(rig=FakeRig(fail_ptt=True))
        _run(scan, _params())
        self.assertEqual(scan.status, "error")
        self.assertEqual(scan.message, "ERR NO TX")
        self.assertEqual(len(scan.points), 0)
        self.assertEqual(rig.mode, 0x01)

    def test_busy_at_start_is_err_tx_and_nothing_is_changed(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock(),
                       busy_check=lambda: True)
        _run(scan, _params())
        self.assertEqual(scan.status, "error")
        self.assertEqual(scan.message, "ERR TX")
        self.assertEqual(len(scan.points), 0)
        self.assertEqual(rig.mode, 0x01)
        self.assertEqual(rig.freq_a, 7_050_000)

    def test_busy_mid_scan_aborts_with_err_tx_and_restores(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock())
        scan._busy_check = lambda: len(scan.points) >= 3
        _run(scan, _params())
        self.assertEqual(scan.status, "error")
        self.assertEqual(scan.message, "ERR TX")
        self.assertGreaterEqual(len(scan.points), 3)
        self.assertFalse(rig.ptt_on)
        self.assertEqual(rig.freq_a, 7_050_000)


class SweepStopTests(unittest.TestCase):
    def test_request_stop_aborts_between_points_and_restores(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock())

        async def drive():
            task = asyncio.create_task(scan.run(_params()))
            while len(scan.points) < 2:
                await asyncio.sleep(0)
            scan.request_stop()
            await task

        asyncio.run(drive())
        self.assertEqual(scan.status, "aborted")
        self.assertLess(len(scan.points), POINTS)
        self.assertFalse(rig.ptt_on)
        self.assertEqual(rig.mode, 0x01)
        self.assertEqual(rig.freq_a, 7_050_000)
        self.assertEqual(rig.power, 100)

    def test_request_stop_with_a_code_keeps_the_message(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock())

        async def drive():
            task = asyncio.create_task(scan.run(_params()))
            while len(scan.points) < 1:
                await asyncio.sleep(0)
            scan.request_stop("ERR TUNE")
            await task

        asyncio.run(drive())
        self.assertEqual(scan.status, "aborted")
        self.assertEqual(scan.message, "ERR TUNE")


class SnapshotTests(unittest.TestCase):
    def test_snapshot_shape_is_json_safe(self):
        rig = FakeRig()
        scan = SwrScan(rig, swr_from_raw=lambda r: r / 50.0, on_update=None,
                       sleep=_no_sleep, clock=FakeClock())
        snap = scan.snapshot()
        for key in ("status", "center", "bw", "power", "tuner",
                    "points", "progress", "min", "message"):
            self.assertIn(key, snap)
        self.assertEqual(snap["status"], "idle")
        self.assertFalse(scan.active)


if __name__ == "__main__":
    unittest.main()
