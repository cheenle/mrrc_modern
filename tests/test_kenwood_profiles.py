"""Kenwood profile facts and registration (design 2026-12-16 §3/§4).

Hardware-independent: every assertion checks the profile data against the
offline sources recorded in `provenance`.
"""
import unittest

from backends.kenwood import kenwood_profiles as kp

EXPECTED_KEYS = ("ts590", "ts450")

# A provenance value must name an offline source file, or be an explicit
# TODO(hw-verify) marker — never a bare claim.
PROVENANCE_PATTERN = r"\.(c|h|md|txt)|manual|Hamlib|设计|TODO\(hw-verify\)"


class ProfileRegistryTests(unittest.TestCase):
    def test_known_models(self):
        self.assertEqual(kp.known_models(), EXPECTED_KEYS)

    def test_get_profile_round_trip(self):
        for key in EXPECTED_KEYS:
            self.assertIs(kp.get_profile(key), kp.PROFILES[key])
        with self.assertRaises(KeyError):
            kp.get_profile("ft710")


class Ts590FactsTests(unittest.TestCase):
    def setUp(self):
        self.p = kp.get_profile("ts590")

    def test_serial_shape(self):
        self.assertEqual(self.p.default_baud, 115200)
        self.assertEqual(self.p.stopbits, 1)
        self.assertEqual(self.p.stopbits_for(4800), 2)   # TS-590 manual baud table
        self.assertEqual(self.p.stopbits_for(115200), 1)
        self.assertFalse(self.p.rtscts)
        self.assertEqual(self.p.cat_rate_ladder[0], 115200)
        self.assertIn(4800, self.p.cat_rate_ladder)
        self.assertEqual(self.p.query_timeout_s, 0.5)
        self.assertFalse(self.p.retries_first_id)

    def test_read_paths_and_identity(self):
        self.assertEqual(self.p.id_answer, "021")
        self.assertEqual(self.p.sm_query, "SM0")
        self.assertEqual(self.p.mode_read_via, "sf")
        self.assertEqual(self.p.filter_mechanism, "sh_sl")
        self.assertEqual(self.p.cw_pitch_via, "ex040")

    def test_capabilities(self):
        self.assertTrue(self.p.has_atu)
        self.assertTrue(self.p.has_ps)
        self.assertTrue(self.p.has_power_set)
        self.assertTrue(self.p.has_data_submode)
        self.assertTrue(self.p.has_noise_reduction)
        self.assertTrue(self.p.has_noise_blanker)
        self.assertTrue(self.p.has_nr_level)
        self.assertTrue(self.p.has_nb_level)
        self.assertTrue(self.p.has_compressor)
        self.assertTrue(self.p.has_monitor)
        self.assertTrue(self.p.has_radio_power)
        self.assertTrue(self.p.has_mic_gain)
        self.assertTrue(self.p.has_agc)
        self.assertTrue(self.p.has_key_speed)
        self.assertTrue(self.p.has_cw_pitch)
        self.assertFalse(self.p.has_auto_notch)
        self.assertEqual(self.p.att_steps, (0, 12))
        self.assertEqual(self.p.preamp_labels, {0: "OFF", 1: "AMP1"})
        self.assertEqual(self.p.tune_via, "atu")
        self.assertEqual(self.p.tuner_tune_cmd, "AC111")
        self.assertEqual(self.p.tuner_on_cmd, "AC110")
        self.assertEqual(self.p.tuner_off_cmd, "AC100")
        self.assertEqual(self.p.power_max_w, 100)
        self.assertTrue(self.p.has_rm_meters)

    def test_bands_include_6m(self):
        names = [b[0] for b in self.p.bands]
        self.assertEqual(names[0], "160m")
        self.assertIn("6m", names)
        self.assertNotIn("2m", names)

    def test_modes(self):
        self.assertEqual(self.p.mode_numbers["USB"], 2)
        self.assertEqual(self.p.mode_numbers["CW-U"], 3)
        self.assertEqual(self.p.mode_numbers["CW-L"], 7)
        self.assertEqual(self.p.mode_numbers["RTTY-U"], 9)
        self.assertNotIn("DATA-U", self.p.mode_numbers)
        self.assertEqual(self.p.mode_codes[2], "2")
        self.assertEqual(self.p.ui_modes, ("LSB", "USB", "CW-U", "CW-L",
                                           "AM", "FM", "RTTY-L", "RTTY-U"))

    def test_s_meter_curve(self):
        cal = self.p.s_meter_cal
        self.assertEqual(round(cal.value(15), 1), 0.0)     # S9
        self.assertEqual(round(cal.value(30), 1), 60.0)
        self.assertEqual(round(cal.value(0), 1), -60.0)

    def test_verification_boundary(self):
        self.assertFalse(self.p.verified)
        self.assertTrue(self.p.tx_gated)


class Ts450FactsTests(unittest.TestCase):
    def setUp(self):
        self.p = kp.get_profile("ts450")

    def test_serial_shape(self):
        self.assertEqual(self.p.default_baud, 4800)
        self.assertEqual(self.p.stopbits, 2)
        self.assertEqual(self.p.stopbits_for(4800), 2)
        self.assertEqual(self.p.stopbits_for(1200), 2)
        self.assertTrue(self.p.rtscts)
        self.assertEqual(self.p.rtscts_override_env, "MRRC_TS450_RTSCTS")
        self.assertEqual(self.p.query_timeout_s, 1.0)
        self.assertTrue(self.p.retries_first_id)

    def test_read_paths_and_identity(self):
        self.assertEqual(self.p.id_answer, "010")
        self.assertEqual(self.p.sm_query, "SM")
        self.assertEqual(self.p.mode_read_via, "if")
        self.assertEqual(self.p.filter_mechanism, "fl")
        self.assertEqual(self.p.fl_codes[2], "007007")

    def test_capabilities_are_conservative(self):
        self.assertFalse(self.p.has_atu)
        self.assertFalse(self.p.has_ps)
        self.assertFalse(self.p.has_power_set)
        self.assertFalse(self.p.has_noise_reduction)
        self.assertFalse(self.p.has_noise_blanker)
        self.assertFalse(self.p.has_compressor)
        self.assertFalse(self.p.has_mic_gain)
        self.assertFalse(self.p.has_af_gain)      # TODO(hw-verify) 探明再开
        self.assertFalse(self.p.has_rf_gain)
        self.assertFalse(self.p.has_squelch)
        self.assertFalse(self.p.has_cw_pitch)
        self.assertTrue(self.p.has_split)
        self.assertTrue(self.p.has_vfo_b)
        self.assertEqual(self.p.att_steps, ())
        self.assertEqual(self.p.tuner_tune_cmd, "")

    def test_no_6m(self):
        self.assertNotIn("6m", [b[0] for b in self.p.bands])

    def test_fl_filter_ladder(self):
        self.assertEqual(len(self.p.filter_widths["USB"]), 5)
        self.assertEqual(self.p.filter_widths["USB"][0], (0, 250))
        self.assertEqual(self.p.fl_code_width[10], 250)
        self.assertEqual(self.p.fl_code_width[2], 12000)


class ProvenanceTests(unittest.TestCase):
    def test_provenance_is_recorded_and_never_bare(self):
        required = {"mode_numbers", "filter_widths", "s_meter_cal",
                    "bands", "serial", "model_overall"}
        for key in EXPECTED_KEYS:
            p = kp.get_profile(key)
            self.assertTrue(required <= set(p.provenance), key)
            for k, v in p.provenance.items():
                self.assertRegex(v, PROVENANCE_PATTERN, f"{key}.{k}")

    def test_stopbits_helper(self):
        p = kp.get_profile("ts590")
        self.assertEqual(p.stopbits_for(4800), 2)
        self.assertEqual(p.stopbits_for(9600), 1)
        self.assertEqual(p.stopbits_for(115200), 1)


if __name__ == "__main__":
    unittest.main()
