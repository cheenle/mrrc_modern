"""rtl.py 的离线单测：纯函数 + 假 librtlsdr 库对象（不需要硬件）。"""
import unittest

from backends.rtlsdr import rtl


class GainSelectionTests(unittest.TestCase):
    def test_pick_gain_step_is_nearest_tenth_db(self):
        gains = [0, 66, 99, 132, 164, 197]
        self.assertEqual(rtl.pick_gain_step(gains, 19.7), 197)
        self.assertEqual(rtl.pick_gain_step(gains, 10.0), 99)
        self.assertEqual(rtl.pick_gain_step(gains, 5.0), 66)
        self.assertEqual(rtl.pick_gain_step([], 10.0), 0)

    def test_ui_gain_round_trips_through_the_ladder(self):
        gains = [0, 66, 99, 132, 164, 197]
        for ui in (0, 20, 40, 60, 80, 100):
            self.assertIn(rtl.ui_gain_to_tenths(gains, ui), gains)
        self.assertEqual(rtl.ui_gain_to_tenths(gains, 0), 0)
        self.assertEqual(rtl.ui_gain_to_tenths(gains, 100), 197)
        self.assertEqual(rtl.ui_gain_from_tenths(gains, 197), 100)
        self.assertEqual(rtl.ui_gain_from_tenths([], 0), 0)
        self.assertEqual(rtl.ui_gain_from_tenths([120], 120), 100)


class SpanLadderTests(unittest.TestCase):
    def test_ladder_rates_satisfy_both_sdr_dsp_constraints(self):
        for fs in rtl.SPAN_LADDER_HZ:
            self.assertEqual(fs % 96000, 0, fs)
            self.assertEqual(fs % 480000, 0, fs)
            self.assertTrue(900001 <= fs <= 3200000, fs)

    def test_valid_sample_rate_rejects_512k(self):
        self.assertFalse(rtl.valid_sample_rate(512_000))
        self.assertTrue(rtl.valid_sample_rate(2_400_000))
        self.assertEqual(rtl.span_ladder_fs(3), 2_400_000)
        self.assertIsNone(rtl.span_ladder_fs(9))
        self.assertEqual(rtl.span_ladder_index(1_440_000), 1)
        self.assertEqual(rtl.span_ladder_index(123), rtl.DEFAULT_SPAN_INDEX)

    def test_ds_setting_normalizes_unknown_to_auto(self):
        self.assertEqual(rtl.ds_setting(" Q "), "q")
        self.assertEqual(rtl.ds_setting("bogus"), "auto")
        self.assertEqual(rtl.ds_setting(""), "auto")


class FakeTuneDevice:
    """只实现 tune_center 用到的三个调用；记录调用顺序。"""

    def __init__(self, tuner_min_hz=13_500_000):
        self.calls = []
        self.freq = 0
        self.ds = 0
        self.tuner_min_hz = tuner_min_hz

    def set_center_freq(self, hz):
        self.calls.append(("freq", int(hz)))
        if self.ds == 0 and hz < self.tuner_min_hz:
            return -1
        self.freq = int(hz)
        return 0

    def get_center_freq(self):
        return self.freq

    def set_direct_sampling(self, mode):
        self.calls.append(("ds", int(mode)))
        self.ds = int(mode)
        return 0


class DirectSamplingTests(unittest.TestCase):
    def test_auto_switches_to_direct_sampling_below_tuner_min(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 7_074_000, "auto", False)
        self.assertTrue(ok)
        self.assertTrue(in_ds)
        self.assertEqual(dev.calls[-2:], [("ds", 2), ("freq", 7_074_000)])

    def test_auto_stays_on_the_tuner_above_the_limit(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "auto", False)
        self.assertTrue(ok)
        self.assertFalse(in_ds)
        self.assertNotIn(("ds", 2), dev.calls)

    def test_auto_returns_to_tuner_by_tuning_before_disabling_ds(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 7_074_000, "auto", False)
        self.assertTrue(ok and in_ds)
        dev.calls.clear()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "auto", True)
        self.assertTrue(ok)
        self.assertFalse(in_ds)
        self.assertEqual(dev.calls[0], ("freq", 14_270_000))
        self.assertEqual(dev.calls[1], ("ds", 0))

    def test_off_never_touches_direct_sampling(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "off", False)
        self.assertTrue(ok)
        self.assertFalse(in_ds)
        self.assertNotIn(("ds", 2), dev.calls)
        self.assertFalse(rtl.tune_center(dev, 7_074_000, "off", False)[0])

    def test_forced_q_always_enables_q_first(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "q", False)
        self.assertTrue(ok)
        self.assertTrue(in_ds)
        self.assertEqual(dev.calls[0], ("ds", 2))


class _FakeLib:
    """最小假 librtlsdr：函数是普通函数对象，可被 _bind 设 argtypes。"""

    def __init__(self, count=1):
        self.count = count
        gains = [0, 66, 99, 132, 164, 197]
        self.rtlsdr_get_device_count = lambda: self.count
        self.rtlsdr_get_device_name = lambda idx: b"RTL2832U FC0013"
        self.rtlsdr_get_device_usb_strings = lambda i, m, p, s: 0
        self.rtlsdr_open = lambda devp, idx: 0
        self.rtlsdr_close = lambda dev: 0
        self.rtlsdr_get_tuner_type = lambda dev: 3
        self.rtlsdr_get_tuner_gains = self._make_gains(gains)
        self.rtlsdr_set_tuner_gain_mode = lambda dev, manual: 0
        self.rtlsdr_set_tuner_gain = lambda dev, g: 0
        self.rtlsdr_get_tuner_gain = lambda dev: 0
        self.rtlsdr_set_sample_rate = lambda dev, fs: 0
        self.rtlsdr_get_sample_rate = lambda dev: 2400000
        self.rtlsdr_set_center_freq = lambda dev, hz: 0
        self.rtlsdr_get_center_freq = lambda dev: 14270000
        self.rtlsdr_set_freq_correction = lambda dev, ppm: 0
        self.rtlsdr_set_direct_sampling = lambda dev, mode: 0
        self.rtlsdr_reset_buffer = lambda dev: 0
        self.rtlsdr_read_sync = lambda dev, buf, n, n_read: 0
        self.rtlsdr_read_async = lambda dev, cb, ctx, n, ln: 0
        self.rtlsdr_cancel_async = lambda dev: 0

    @staticmethod
    def _make_gains(gains):
        def fn(dev, arr):
            if arr is None:
                return len(gains)
            for i, g in enumerate(gains):
                arr[i] = g
            return len(gains)
        return fn


class RTLDeviceOpenTests(unittest.TestCase):
    def test_open_reads_name_tuner_and_gains(self):
        dev = rtl.RTLDevice.open("", lib=_FakeLib())
        self.assertEqual(dev.name, "RTL2832U FC0013")
        self.assertEqual(dev.tuner_name(), "FC0013")
        self.assertEqual(dev.gains(), [0, 66, 99, 132, 164, 197])

    def test_open_raises_when_no_device(self):
        with self.assertRaises(rtl.RTLError):
            rtl.RTLDevice.open("", lib=_FakeLib(count=0))

    def test_open_rejects_missing_index(self):
        with self.assertRaises(rtl.RTLError):
            rtl.RTLDevice.open("5", lib=_FakeLib(count=1))


if __name__ == "__main__":
    unittest.main()
