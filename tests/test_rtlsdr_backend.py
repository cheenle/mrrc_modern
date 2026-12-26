"""rtlsdr 后端的表、能力与 RX-only 硬语义（离线；不需要硬件/librtlsdr）。"""
import asyncio
import os
import unittest
from unittest import mock

import config
from backends.base import RadioBackend
from backends.rtlsdr import rtl
from backends.rtlsdr.backend import (
    BANDS, DISPLAY_NAME, FIXED_WIDTHS, MODE_NUMBERS, MODEL_KEY, SCOPE_SPANS,
    UI_MODES, VERIFIED, RTLSDRBackend, RTLSDRController, _band_for_frequency,
    _filter_hz, _raw_to_dbm, _raw_to_s_unit,
)
from tests.rtlsdr_fakes import FakeDevice
from tests.test_sdr_dsp import build_lib_path


class ConstructionTests(unittest.TestCase):
    def test_backend_is_a_radio_backend_with_a_controller(self):
        backend = RTLSDRBackend()
        self.assertIsInstance(backend, RadioBackend)
        self.assertIsInstance(backend.cat, RTLSDRController)
        self.assertEqual(backend.model, MODEL_KEY)
        self.assertEqual(MODEL_KEY, "rtlsdr")
        self.assertFalse(backend.connected)
        self.assertEqual(RTLSDRBackend.__abstractmethods__, frozenset())

    def test_required_server_surface_exists(self):
        backend = RTLSDRBackend()
        for name in ("cat", "capabilities", "bands", "ui_modes", "mode_name_to_num",
                     "filter_tables", "state_tables", "settings_poll_items",
                     "slow_poll_items", "tx_meter_items", "always_meter_items",
                     "connected", "model", "init_scope", "boot_verify",
                     "initial_state_sync", "create_scope_producer",
                     "create_audio_handler"):
            self.assertTrue(hasattr(backend, name), name)


class CapabilityTests(unittest.TestCase):
    def test_capabilities_are_receive_only(self):
        caps = RTLSDRBackend().capabilities
        self.assertEqual(caps.model_name, "rtlsdr")
        self.assertEqual(caps.display_name, DISPLAY_NAME)
        self.assertFalse(caps.verified)
        self.assertTrue(caps.tx_gated)
        self.assertEqual(caps.audio_rx_rate, 48000)
        self.assertEqual(caps.audio_tx_rate, 48000)
        self.assertEqual(caps.scope_type, "rtlsdr")
        self.assertEqual(caps.unverified_meters, ("s_meter",))
        self.assertEqual(caps.filter_model, "width_table")
        self.assertTrue(caps.has_squelch)
        self.assertTrue(caps.has_rf_gain)
        self.assertTrue(caps.has_af_gain)
        for flag in ("has_atu", "has_auto_notch", "has_noise_reduction",
                     "has_noise_blanker", "has_compressor", "has_split",
                     "has_vfo_b", "has_radio_power", "has_mic_gain",
                     "has_nr_level", "has_nb_level", "has_agc_threshold",
                     "has_monitor", "has_vd_id_meters", "has_swr_scan",
                     "scope_axis_from_pan"):
            self.assertFalse(getattr(caps, flag), flag)

    def test_tx_gate_cannot_be_opened_by_the_env_override(self):
        backend = RTLSDRBackend()
        with mock.patch.object(config, "ALLOW_UNVERIFIED_TX", True):
            self.assertTrue(backend.capabilities.tx_gated)

    def test_scope_spans_are_the_sample_rate_ladder(self):
        caps = RTLSDRBackend().capabilities
        self.assertEqual(sorted(caps.scope_spans), [0, 1, 2, 3, 4])
        for idx, fs in enumerate(rtl.SPAN_LADDER_HZ):
            self.assertEqual(caps.scope_spans[idx]["freq"], fs)
        self.assertEqual(caps.scope_spans[3]["name"], "2.4 MHz")


class TableTests(unittest.TestCase):
    def setUp(self):
        self.backend = RTLSDRBackend()

    def test_ui_modes_and_mode_numbers(self):
        self.assertEqual(self.backend.ui_modes, ["LSB", "USB", "CW-U", "AM", "FM", "WFM"])
        self.assertEqual(UI_MODES, ["LSB", "USB", "CW-U", "AM", "FM", "WFM"])
        self.assertEqual(set(self.backend.mode_name_to_num), set(UI_MODES))
        self.assertEqual(MODE_NUMBERS["WFM"], 6)

    def test_bands_cover_hf_to_uhf_and_adsb(self):
        names = [b["name"] for b in self.backend.bands]
        for name in ("160m", "80m", "40m", "20m", "10m", "6m", "2m", "70cm",
                     "FM 广播", "航空", "1090"):
            self.assertIn(name, names)
        self.assertEqual(_band_for_frequency(14_270_000)["name"], "20m")
        self.assertIsNone(_band_for_frequency(1_000_000))
        from config import plausible_freq_range
        self.assertGreaterEqual(plausible_freq_range(self.backend.bands)[1],
                                1_090_000_000)

    def test_filter_tables_carry_per_mode_fixed_widths(self):
        t = self.backend.filter_tables()
        self.assertEqual(t["voice"], [(0, 1800), (1, 2400), (2, 3000), (3, 3600)])
        self.assertEqual(t["narrow"], [(0, 200), (1, 500), (2, 1000)])
        self.assertEqual(t["narrowModes"], ["CW-U"])
        self.assertEqual(t["voiceCycle"], [0, 1, 2, 3])
        self.assertEqual(t["narrowCycle"], [0, 1, 2])
        self.assertEqual(t["fixed"], {"AM": 6000, "FM": 12500, "WFM": 200000})
        self.assertEqual(FIXED_WIDTHS["WFM"], 200000)

    def test_state_tables_map_modes_bands_and_the_s_meter(self):
        st = self.backend.state_tables()
        self.assertEqual(st["mode_num_to_name"][MODE_NUMBERS["USB"]], "USB")
        self.assertEqual(st["get_filter_hz"]("USB", 2), 3000)
        self.assertEqual(st["get_filter_hz"]("CW-U", 1), 500)
        self.assertEqual(st["get_filter_hz"]("WFM", 0), 200000)
        self.assertEqual(st["get_band_for_frequency"](7_074_000)["name"], "40m")
        self.assertAlmostEqual(_raw_to_dbm(255), -20.0)
        self.assertEqual(_raw_to_s_unit(255), 18)
        self.assertEqual(_raw_to_s_unit(142), 9)
        self.assertEqual(_raw_to_s_unit(0), 0)
        self.assertEqual(_filter_hz("USB", 99), None)

    def test_poll_tables_are_empty(self):
        self.assertEqual(self.backend.settings_poll_items(), [])
        self.assertEqual(self.backend.slow_poll_items(), [])
        self.assertEqual(self.backend.tx_meter_items(), [])
        self.assertEqual(self.backend.always_meter_items(), [])


class RefusalTests(unittest.TestCase):
    def setUp(self):
        self.backend = RTLSDRBackend()
        self.cat = self.backend.cat

    def test_ptt_and_tune_are_always_refused_release_allowed(self):
        async def go():
            self.assertFalse(await self.cat.set_ptt(True))
            self.assertTrue(await self.cat.set_ptt(False))
            self.assertFalse(await self.cat.set_tune(True))
            self.assertTrue(await self.cat.set_tune(False))
            self.assertEqual(await self.cat.get_ptt(), 0)
        asyncio.run(go())

    def test_raw_command_escape_hatches_are_inert(self):
        async def go():
            self.assertIsNone(await self.cat.send_command("FA"))
            self.assertIsNone(await self.cat.query("FA"))
            self.assertFalse(await self.cat.send_set_command("FA"))
            self.assertFalse(await self.cat.set("FA"))
            self.assertFalse(await self.cat.send_priority_set_command("FA"))
        asyncio.run(go())

    def test_unsupported_controls_report_false_or_none(self):
        async def go():
            for name, args in (
                ("set_rf_power", (50,)), ("set_preamp", (1,)),
                ("set_attenuator", (1,)), ("set_noise_blanker", (True,)),
                ("set_noise_reduction", (True,)), ("set_auto_notch", (True,)),
                ("set_compressor", (True,)), ("set_tuner", (1,)),
                ("set_vfo", ("B",)), ("set_split", (True,)),
                ("set_power", (True,)), ("set_mic_gain", (50,)),
                ("set_band_stack", (1,)), ("set_antenna", (1,)),
                ("set_agc", (1,)), ("set_dnr", (1,)), ("set_contour", (1,)),
                ("set_drive", (50,)), ("set_rit", (True,)),
                ("set_rit_freq", (10,)), ("set_xit", (True,)),
                ("set_vox", (True,)), ("set_break_in", (True,)),
                ("set_key_speed", (20,)), ("set_cw_pitch", (600,)),
                ("set_monitor", (True,)), ("set_monitor_gain", (50,)),
                ("set_meter_display", (1,)), ("set_amc_level", (50,)),
                ("set_nb_level", (3,)), ("set_nr_level", (3,)),
                ("set_compressor_level", (50,)),
            ):
                with self.subTest(method=name):
                    self.assertFalse(await getattr(self.cat, name)(*args))
            self.assertIsNone(await self.cat.get_antenna())
            self.assertIsNone(await self.cat.get_agc())
            self.assertIsNone(await self.cat.get_dnr())
            self.assertIsNone(await self.cat.get_contour())
            self.assertIsNone(await self.cat.get_meter_display())
            self.assertIsNone(await self.cat.get_amc_level())
        asyncio.run(go())


class ControllerConnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = build_lib_path()
        if path is None:
            raise unittest.SkipTest("no C compiler / libsdr_dsp")
        cls._old = os.environ.get("MRRC_SDR_DSP_LIB")
        os.environ["MRRC_SDR_DSP_LIB"] = path

    @classmethod
    def tearDownClass(cls):
        if cls._old is None:
            os.environ.pop("MRRC_SDR_DSP_LIB", None)
        else:
            os.environ["MRRC_SDR_DSP_LIB"] = cls._old

    def test_connect_exposes_state_and_mode_filter_frequency(self):
        backend = RTLSDRBackend()
        fake = FakeDevice()
        backend.engine._open_device = lambda device: fake
        cat = backend.cat

        async def go():
            self.assertTrue(await cat.connect())
            self.assertTrue(cat.connected)
            self.assertEqual(await cat.get_active_vfo(), "A")
            self.assertEqual(await cat.get_frequency(), 14_270_000)
            self.assertEqual(await cat.get_mode(), MODE_NUMBERS["USB"])
            self.assertTrue(await cat.set_mode(MODE_NUMBERS["AM"]))
            self.assertEqual(await cat.get_mode(), MODE_NUMBERS["AM"])
            self.assertFalse(await cat.set_filter_width(1))     # AM 固定带宽
            self.assertTrue(await cat.set_mode(MODE_NUMBERS["USB"]))
            self.assertTrue(await cat.set_filter_width(1))      # 2400 Hz
            self.assertEqual(await cat.get_filter_width(), 1)
            self.assertFalse(await cat.set_filter_width(99))
            self.assertTrue(await cat.set_frequency(21_000_000))
            self.assertEqual(await cat.get_frequency(), 21_000_000)
            self.assertTrue(await cat.set_squelch(30))
            self.assertTrue(await cat.set_rf_gain(255))
            self.assertEqual(backend.engine.gain_tenths, 197)
            self.assertTrue(await cat.set_af_gain(128))
            sync = await cat.initial_state_sync()
            self.assertEqual(sync["vfo_a_freq"], 21_000_000)
            self.assertEqual(sync["active_vfo"], "A")
            self.assertEqual(sync["mode"], MODE_NUMBERS["USB"])
            self.assertEqual(sync["squelch"], 30)
            self.assertEqual(sync["scope_span"], 3)
            await cat.disconnect()
            self.assertFalse(cat.connected)
            self.assertTrue(fake.closed)

        asyncio.run(go())

    def test_set_scope_span_goes_through_the_scope_producer(self):
        from backends.rtlsdr.scope import RTLSDRScopeProducer
        backend = RTLSDRBackend()
        fake = FakeDevice()
        backend.engine._open_device = lambda device: fake
        backend.scope_producer = RTLSDRScopeProducer(backend.engine, None, None)
        cat = backend.cat

        async def go():
            self.assertTrue(await cat.connect())
            self.assertTrue(await cat.set_scope_span(1))
            self.assertEqual(backend.engine.sample_rate, 1_440_000)
            self.assertFalse(await cat.set_scope_span(42))
            self.assertTrue(await cat.set_scope_mode(0))
            self.assertFalse(await cat.set_scope_mode(1))
            await cat.disconnect()

        asyncio.run(go())

    def test_get_s_meter_reads_the_engine_snapshot(self):
        backend = RTLSDRBackend()
        backend.engine._open_device = lambda device: FakeDevice()
        cat = backend.cat

        async def go():
            from tests.rtlsdr_fakes import wait_for
            self.assertTrue(await cat.connect())
            self.assertTrue(wait_for(
                lambda: backend.engine.snapshot().s_meter_raw >= 0, timeout=2.0))
            self.assertIsNotNone(await cat.get_s_meter())
            await cat.disconnect()

        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
