"""RTLSDRService 的离线测试：假设备 + 真 sdr_dsp（不需要 SDR 硬件）。"""
import os
import unittest

from backends.rtlsdr import rtl
from backends.rtlsdr.engine import (
    Config, RTLSDRService, RX_RATE, SPEC_BINS, DEFAULT_CENTER_HZ,
    S_METER_DBFS_OFFSET, S_METER_MIN_DBM, S_METER_MAX_DBM, IQ_XFER_BYTES,
)
from sdr_dsp_binding import MODE_AM, MODE_USB
from tests.rtlsdr_fakes import FakeDevice, wait_for
from tests.test_sdr_dsp import build_lib_path


class EngineTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = build_lib_path()
        if path is None:
            raise unittest.SkipTest("no C compiler / libsdr_dsp")
        cls._old_dsp = os.environ.get("MRRC_SDR_DSP_LIB")
        os.environ["MRRC_SDR_DSP_LIB"] = path

    @classmethod
    def tearDownClass(cls):
        if cls._old_dsp is None:
            os.environ.pop("MRRC_SDR_DSP_LIB", None)
        else:
            os.environ["MRRC_SDR_DSP_LIB"] = cls._old_dsp

    def _engine(self, fake=None, **cfg):
        fake = fake or FakeDevice()
        eng = RTLSDRService(Config(**cfg), open_device=lambda device: fake)
        self.addCleanup(eng.stop)
        return eng, fake


class StartTests(EngineTestBase):
    def test_start_opens_device_at_configured_rate_and_center(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.connected)
        self.assertEqual(eng.sample_rate, 2_400_000)
        self.assertEqual(eng.center_hz, DEFAULT_CENTER_HZ)
        self.assertIn(("fs", 2_400_000), fake.calls)
        self.assertIn(("freq", DEFAULT_CENTER_HZ), fake.calls)
        self.assertFalse(fake.gain_manual)          # 默认自动增益模式
        eng.stop()
        self.assertTrue(fake.closed)

    def test_missing_device_reports_reason(self):
        def _raise(device):
            raise rtl.RTLError("no RTL-SDR device found")
        eng = RTLSDRService(Config(), open_device=_raise)
        self.addCleanup(eng.stop)
        self.assertFalse(eng.start())
        self.assertFalse(eng.connected)
        self.assertIn("no RTL-SDR device found", eng.last_error)

    def test_configured_gain_enters_manual_mode_with_nearest_step(self):
        eng, fake = self._engine(gain_db=10.0)
        self.assertTrue(eng.start())
        self.assertTrue(fake.gain_manual)
        self.assertEqual(eng.gain_tenths, 99)
        eng.stop()

    def test_bad_configured_rate_falls_back_to_default(self):
        eng, fake = self._engine(sample_rate=512_000)
        self.assertEqual(eng.sample_rate, 2_400_000)
        eng.stop()


class StreamingTests(EngineTestBase):
    def test_worker_publishes_850_bin_spectrum(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: len(eng.snapshot().spectrum) == SPEC_BINS),
                        "spectrum snapshot never filled")
        snap = eng.snapshot()
        self.assertEqual(len(snap.spectrum), SPEC_BINS)
        self.assertEqual(snap.center_hz, DEFAULT_CENTER_HZ)
        self.assertEqual(snap.span_hz, 2_400_000)
        self.assertTrue(snap.connected)
        self.assertEqual(snap.tuner, "FC0013")
        self.assertGreater(max(snap.spectrum), 0)
        # 归一化到 dBFS + 自适应噪声底：不是把 int16 原值当功率（那样每个 bin
        # 都越过上限被钳成 255 → 瀑布一色、FFT 线贴顶边，2026-12-26 现场
        # 「没有频谱和瀑布」）。纯音 + 无噪声：峰值亮、绝大多数 bin 暗。
        self.assertLess(sum(snap.spectrum) / len(snap.spectrum), 30)
        self.assertLess(min(snap.spectrum), 30)
        self.assertGreater(max(snap.spectrum), 200)
        self.assertLess(snap.s_meter_raw, 255)
        self.assertGreater(snap.s_meter_raw, 100)
        eng.stop()

    def test_worker_reads_uint8_iq_two_bytes_per_sample(self):
        """librtlsdr streams unsigned 8-bit I/Q pairs (2 B per complex sample).

        2026-12-26: reading block_samples*4 bytes as int16 consumed 40 ms of
        signal per loop but produced only 20 ms of garbled "samples", so the
        RX loop emitted ~9 ms of audio per tick (~0.45x real time) and the
        browser had no audible audio.  The read must ask for ~20 ms worth of
        *2-byte* samples, rounded to read_sync's 512-byte rule.
        """
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: fake.reads >= 2))
        eng.stop()
        self.assertTrue(fake.read_sizes, "no device reads recorded")
        self.assertTrue(all(n % 512 == 0 for n in fake.read_sizes), fake.read_sizes)
        # librtlsdr async transfers are 64 KB = 32768 uint8 I/Q pairs (2 B per
        # complex sample; 13.65 ms @ 2.4 MSPS).  Requesting 4 bytes/sample (int16)
        # was the half-rate no-audio bug.
        self.assertEqual(IQ_XFER_BYTES, 65536)
        self.assertEqual(fake.read_sizes[0], IQ_XFER_BYTES)

    def test_worker_produces_48k_pcm_blocks(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: eng.read_pcm() is not None), "no PCM")
        eng.stop()

    def test_pcm_is_48k_int16_at_the_block_rate_after_warmup(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: fake.reads > 8))
        pcm = None
        for _ in range(40):
            pcm = eng.read_pcm()
            if pcm and len(pcm) >= 1200:
                break
        self.assertIsNotNone(pcm)
        self.assertEqual(len(pcm) % 2, 0)
        # one 64 KB uint8 transfer = 32768 complex samples = 13.65 ms @ 2.4 MSPS
        # -> ~654 samples (1308 B) of 48 kHz PCM
        self.assertGreater(len(pcm), 1200)
        self.assertEqual(RX_RATE, 48000)
        eng.stop()


class CommandQueueTests(EngineTestBase):
    def test_set_mode_and_bandwidth_reach_the_channelizer(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_mode(MODE_AM, 6000.0))
        self.assertEqual(eng.mode, MODE_AM)
        self.assertEqual(eng.bandwidth, 6000.0)
        self.assertTrue(eng.set_bandwidth(9000.0))
        self.assertEqual(eng.bandwidth, 9000.0)
        eng.stop()

    def test_set_frequency_tunes_device(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_center_freq(21_000_000))
        self.assertEqual(eng.center_hz, 21_000_000)
        self.assertEqual(fake.hz, 21_000_000)
        self.assertIn(("freq", 21_000_000), fake.calls)
        self.assertFalse(eng.set_center_freq(5))          # 10 kHz 以下拒绝
        eng.stop()

    def test_set_frequency_below_tuner_min_goes_direct_sampling(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_center_freq(7_074_000))
        self.assertTrue(eng.direct_sampling_active)
        self.assertEqual(fake.ds, 2)
        self.assertEqual(eng.center_hz, 7_074_000)
        eng.stop()

    def test_sample_rate_change_rebuilds_the_channelizer(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_sample_rate(1_440_000))
        self.assertEqual(eng.sample_rate, 1_440_000)
        self.assertEqual(fake.fs, 1_440_000)
        self.assertTrue(wait_for(lambda: eng.snapshot().span_hz == 1_440_000))
        eng.stop()

    def test_invalid_sample_rate_is_rejected_without_touching_device(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertFalse(eng.set_sample_rate(512_000))
        self.assertEqual(eng.sample_rate, 2_400_000)
        self.assertEqual(fake.fs, 2_400_000)
        eng.stop()

    def test_rf_gain_ui_maps_to_a_ladder_step(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_rf_gain_ui(100))
        self.assertTrue(fake.gain_manual)
        self.assertEqual(fake.gain_tenths, 197)
        self.assertEqual(eng.gain_tenths, 197)
        self.assertTrue(eng.set_rf_gain_ui(0))
        self.assertEqual(fake.gain_tenths, 0)
        eng.stop()


class FailureTests(EngineTestBase):
    def test_read_failure_marks_disconnected(self):
        fake = FakeDevice()
        eng, _ = self._engine(fake=fake)
        self.assertTrue(eng.start())
        fake.fail_after = 3
        self.assertTrue(wait_for(lambda: not eng.connected, timeout=3.0))
        self.assertIn("read failed", eng.last_error)
        eng.stop()

    def test_commands_after_stop_fail_cleanly(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        eng.stop()
        self.assertFalse(eng.set_center_freq(14_100_000))


class SpectrumScaleTests(unittest.TestCase):
    """850 bin 是 dBFS 归一化后的 0..255（不是 int16 计数）。"""

    def test_spectrum_is_normalized_to_dbfs(self):
        import numpy as np
        eng = RTLSDRService(Config())
        n = 8192
        t = np.arange(n)
        z = 3277 * np.exp(2j * np.pi * 1000 * t / 2_400_000)   # 10% FS tone
        iq = np.empty(n * 2, dtype=np.int16)
        iq[0::2] = np.round(np.real(z)).astype(np.int16)
        iq[1::2] = np.round(np.imag(z)).astype(np.int16)
        eng._update_spectrum(iq)
        snap = eng.snapshot()
        self.assertEqual(len(snap.spectrum), SPEC_BINS)
        # 旧实现（int16 当功率）这里每个 bin 都是 255
        self.assertLess(min(snap.spectrum), 30)
        self.assertLess(sum(snap.spectrum) / len(snap.spectrum), 30)
        self.assertGreater(max(snap.spectrum), 200)
        self.assertLess(snap.s_meter_raw, 255)
        self.assertGreater(snap.s_meter_raw, 80)

    def test_noise_floor_is_dark_and_a_signal_stands_out(self):
        """噪声底（p20 自适应）→ 暗；比噪声高 20 dB 的信号 → 亮，层次拉开。"""
        import numpy as np
        eng = RTLSDRService(Config())
        rng = np.random.default_rng(1234)
        n = 8192
        for _ in range(20):                     # 让噪声底跟随稳定
            noise = (rng.normal(0, 0.01, n) + 1j * rng.normal(0, 0.01, n))
            z = noise + 0.1 * np.exp(2j * np.pi * 1000 * np.arange(n) / 2_400_000)
            iq = np.empty(n * 2, dtype=np.int16)
            iq[0::2] = np.clip(np.round(np.real(z) * 32768), -32768, 32767).astype(np.int16)
            iq[1::2] = np.clip(np.round(np.imag(z) * 32768), -32768, 32767).astype(np.int16)
            eng._update_spectrum(iq)
        spec = np.frombuffer(eng.snapshot().spectrum, dtype=np.uint8)
        self.assertLess(float(np.median(spec)), 40)      # 噪声底暗
        self.assertGreater(int(spec.max()), 200)         # 信号亮
        self.assertLess(float(spec.mean()), 30)          # 不是整屏饱和


class MeterAndSquelchTests(unittest.TestCase):
    def test_squelch_threshold_compares_passband_dbm(self):
        eng = RTLSDRService(Config())
        eng._squelch = 0
        eng._passband_dbfs = -100.0
        self.assertFalse(eng._below_squelch())
        eng._squelch = 50           # threshold = -80 dBm
        eng._passband_dbfs = -70.0  # -70 + (-20) = -90 dBm < -80 → muted
        self.assertTrue(eng._below_squelch())
        eng._passband_dbfs = -50.0  # -70 dBm >= -80 → open
        self.assertFalse(eng._below_squelch())

    def test_af_gain_scales_pcm(self):
        import numpy as np
        eng = RTLSDRService(Config())
        data = np.full(64, 1000, dtype=np.int16).tobytes()
        eng._af_gain = 50
        out = np.frombuffer(eng._scale_af(data), dtype=np.int16)
        self.assertTrue((out == 500).all())
        eng._af_gain = 100
        self.assertEqual(eng._scale_af(data), data)

    def test_dbfs_to_dbm_offset_is_the_documented_estimate(self):
        self.assertEqual(S_METER_DBFS_OFFSET, -20.0)
        self.assertEqual(S_METER_MIN_DBM, -140.0)
        self.assertEqual(S_METER_MAX_DBM, -20.0)


if __name__ == "__main__":
    unittest.main()
