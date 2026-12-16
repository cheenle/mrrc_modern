"""Registration, wiring and backend contract (design §3 D9)."""
import unittest

from backends import create_backend, known_models, model_verification
from config import default_baud_for

KENWOOD_KEYS = ("ts590", "ts450")


class RegistryTests(unittest.TestCase):
    def test_keys_are_registered(self):
        for key in KENWOOD_KEYS:
            self.assertIn(key, known_models())

    def test_factory_returns_the_model_backend(self):
        from backends.kenwood.backend import TS450Backend, TS590Backend
        for key, cls in (("ts590", TS590Backend), ("ts450", TS450Backend)):
            backend = create_backend(key, "/dev/null")
            self.assertIsInstance(backend, cls)
            self.assertEqual(backend.model, key)
            self.assertEqual(backend.capabilities.model_name, key)

    def test_baud_defaults(self):
        self.assertEqual(default_baud_for("ts590"), 115200)
        self.assertEqual(default_baud_for("ts450"), 4800)

    def test_verification_reports_both_unverified(self):
        table = model_verification()
        self.assertEqual(table["ts590"]["name"], "Kenwood TS-590S")
        self.assertEqual(table["ts450"]["name"], "Kenwood TS-450SAT")
        self.assertFalse(table["ts590"]["verified"])
        self.assertFalse(table["ts450"]["verified"])

    def test_unknown_model_still_raises(self):
        with self.assertRaises(ValueError):
            create_backend("ts9999", "/dev/null")


class CapabilitiesTests(unittest.TestCase):
    def test_ts590_capabilities(self):
        caps = create_backend("ts590", "/dev/null").capabilities
        self.assertTrue(caps.has_atu)
        self.assertTrue(caps.has_noise_reduction)
        self.assertTrue(caps.has_noise_blanker)
        self.assertTrue(caps.has_compressor)
        self.assertTrue(caps.has_nr_level)
        self.assertTrue(caps.has_nb_level)
        self.assertTrue(caps.has_monitor)
        self.assertTrue(caps.has_radio_power)
        self.assertTrue(caps.has_mic_gain)
        self.assertFalse(caps.has_auto_notch)
        self.assertEqual(caps.att_steps, (0, 12))
        self.assertEqual(caps.preamp_steps, ("OFF", "AMP1"))
        self.assertEqual(caps.tune_via, "atu")
        self.assertEqual(caps.tuner_tune_cmd, "AC111")
        self.assertEqual(caps.scope_type, "none")
        self.assertFalse(caps.verified)
        self.assertTrue(caps.tx_gated)
        self.assertEqual(caps.audio_rx_rate, 48000)
        self.assertIn("USB AUDIO CODEC", caps.audio_name_hints)

    def test_ts450_capabilities(self):
        caps = create_backend("ts450", "/dev/null").capabilities
        self.assertFalse(caps.has_atu)
        self.assertFalse(caps.has_noise_reduction)
        self.assertFalse(caps.has_noise_blanker)
        self.assertFalse(caps.has_compressor)
        self.assertFalse(caps.has_mic_gain)
        self.assertFalse(caps.has_squelch)
        self.assertFalse(caps.has_rf_gain)
        self.assertFalse(caps.has_af_gain)
        self.assertFalse(caps.has_radio_power)
        self.assertEqual(caps.att_steps, ())
        self.assertEqual(caps.preamp_steps, ())
        self.assertEqual(caps.scope_type, "none")
        self.assertTrue(caps.verified is False and caps.tx_gated is True)
        self.assertEqual(caps.audio_rx_rate, 48000)

    def test_ui_tables(self):
        b = create_backend("ts590", "/dev/null")
        self.assertEqual(b.ui_modes[0], "LSB")
        self.assertEqual(b.mode_name_to_num["USB"], 2)
        bands = b.bands
        self.assertEqual(set(bands[0]), {"name", "start", "end", "default_freq"})
        self.assertIn("6m", [x["name"] for x in bands])
        tables = b.filter_tables()
        self.assertTrue(tables["voice"])
        self.assertTrue(tables["narrow"])
        st = b.state_tables()
        for key in ("mode_num_to_name", "raw_to_dbm", "raw_to_s_unit",
                    "get_band_for_frequency", "get_filter_hz"):
            self.assertIn(key, st)

    def test_poll_items_are_profile_gated(self):
        b590 = create_backend("ts590", "/dev/null")
        names590 = {name for name, _ in b590.settings_poll_items()}
        self.assertEqual(names590, {"af_gain", "rf_gain", "rf_power",
                                    "filter_width", "agc", "squelch",
                                    "mic_gain", "nb_level", "nr_level"})
        b450 = create_backend("ts450", "/dev/null")
        names450 = {name for name, _ in b450.settings_poll_items()}
        self.assertEqual(names450, {"filter_width"})
        self.assertEqual([item[0] for item in b590.always_meter_items()], ["S"])
        self.assertTrue(b590.tx_meter_items())
        self.assertEqual(b450.tx_meter_items(), [])

    def test_scope_is_absent(self):
        b = create_backend("ts590", "/dev/null")
        self.assertIsNone(b.create_scope_producer())


class TxGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_unverified_ptt_is_refused_and_release_never_gated(self):
        import config
        b = create_backend("ts590", "/dev/null")
        sent = []
        b._cat.send_priority_set_command = _recorder(sent)
        old = config.ALLOW_UNVERIFIED_TX
        config.ALLOW_UNVERIFIED_TX = False
        try:
            self.assertFalse(await b.set_ptt(True))
            self.assertFalse(sent)
            self.assertTrue(await b.set_ptt(False))
            self.assertEqual(sent, ["RX"])
            self.assertFalse(await b.set_tune(True))
            config.ALLOW_UNVERIFIED_TX = True
            self.assertTrue(await b.set_ptt(True))
            self.assertEqual(sent[-1], "TX")
        finally:
            config.ALLOW_UNVERIFIED_TX = old


def _recorder(sent):
    async def _send(cmd):
        sent.append(cmd)
        return True
    return _send


class DiagToolTests(unittest.TestCase):
    def test_diag_tool_names_the_kenwood_script(self):
        import server
        for key in KENWOOD_KEYS:
            caps = create_backend(key, "/dev/null").capabilities
            self.assertEqual(server.diag_tool_for(caps), "_diag_kenwood.py")


if __name__ == "__main__":
    unittest.main()
