"""IC-705 / Icom CI-V control-surface regressions (2026-12-19 feedback PDF).

Three toast errors on IC-705 came from controls the server called on the CI-V
controller that were never implemented there:

* AGC-T slider -> ``'CivController' object has no attribute 'set_agc_threshold'``
  (and the slider was drawn on every radio because ``RadioState.agc_threshold``
  is always present in fullState — the Flex-only capability was never exposed).
* NR Level / NB Level -> ``'CivController' object has no attribute
  'get_nr_level'`` / ``'get_nb_level'``.  The level writes had landed; the
  post-write read-back raised, so the operator saw an error and the state
  was never updated.
"""

import dataclasses
import unittest

from backends.base import RadioCapabilities
from backends.ic7300.backend import IC705Backend, IC7300Backend
from backends.ic7300.civ_profiles import PROFILES


class _FakeCiv:
    """Minimal CivController double for the backend-level wiring."""

    def __init__(self):
        self.calls = []
        self.nb = 4
        self.nr = 8

    async def set_nb_level(self, level):
        self.calls.append(("set_nb_level", level))
        self.nb = level
        return True

    async def get_nb_level(self, timeout=None):
        self.calls.append(("get_nb_level", timeout))
        return self.nb

    async def set_nr_level(self, level):
        self.calls.append(("set_nr_level", level))
        self.nr = level
        return True

    async def get_nr_level(self, timeout=None):
        self.calls.append(("get_nr_level", timeout))
        return self.nr

    async def initial_state_sync(self):
        return {"vfo_a_freq": 14_074_000, "mode": 1, "filter_width": 1}

    async def get_model_id(self, timeout=0.5):
        return None


class IcomLevelReadbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.backend = IC705Backend(port="/dev/null")
        self.fake = _FakeCiv()
        self.backend._civ = self.fake

    async def test_backend_delegates_nb_and_nr_level_readers(self):
        self.assertEqual(await self.backend.get_nb_level(), 4)
        self.assertEqual(await self.backend.get_nr_level(), 8)
        await self.backend.set_nb_level(7)
        await self.backend.set_nr_level(11)
        self.assertEqual(await self.backend.get_nb_level(), 7)
        self.assertEqual(await self.backend.get_nr_level(), 11)

    def test_ic705_2s_poll_tier_includes_both_levels(self):
        fields = [field for field, _ in self.backend.settings_poll_items()]
        self.assertIn("nr_level", fields)
        self.assertIn("nb_level", fields)

    def test_g90_without_nr_nb_does_not_poll_them(self):
        from backends.xiegu.backend import G90Backend
        g90 = G90Backend(port="/dev/null")
        fields = [field for field, _ in g90.settings_poll_items()]
        self.assertNotIn("nr_level", fields)
        self.assertNotIn("nb_level", fields)

    async def test_initial_sync_carries_nb_and_nr_levels(self):
        data = await self.backend.initial_state_sync()
        self.assertEqual(data["nb_level"], 4)
        self.assertEqual(data["nr_level"], 8)
        # The controller's own sync fields are still merged in.
        self.assertEqual(data["mode"], 1)


class IcomModeTableTests(unittest.TestCase):
    """IC-705 的 WFM / DV（2026-12-28 现场反馈）：网页模式循环必须能选到它们，
    并且把正确的 CI-V mode 字节交给电台。"""

    def test_ic705_ui_modes_offer_wfm_and_dv(self):
        b = IC705Backend(port="/dev/null")
        self.assertIn("WFM", b.ui_modes)
        self.assertIn("DV", b.ui_modes)
        self.assertEqual(b.mode_name_to_num["WFM"], 0x06)
        self.assertEqual(b.mode_name_to_num["DV"], 0x17)

    def test_ic7300_ui_modes_are_unchanged(self):
        self.assertEqual(IC7300Backend(port="/dev/null").ui_modes,
                         ["LSB", "USB", "CW-U", "AM", "FM", "RTTY-L"])


class AgcThresholdCapabilityTests(unittest.TestCase):
    def test_capability_defaults_off_for_serial_radios(self):
        self.assertFalse(RadioCapabilities(
            model_name="ic705", display_name="IC-705",
            default_baud=115200, audio_rx_rate=48000, audio_tx_rate=48000,
        ).has_agc_threshold)
        self.assertFalse(IC705Backend(port="/dev/null").capabilities.has_agc_threshold)
        self.assertFalse(IC7300Backend(port="/dev/null").capabilities.has_agc_threshold)

    def test_flex_advertises_agc_threshold(self):
        from backends.flex.backend import FlexBackend
        self.assertTrue(FlexBackend().capabilities.has_agc_threshold)

    def test_capability_is_serialized_to_clients(self):
        caps = IC705Backend(port="/dev/null").capabilities
        self.assertIn("has_agc_threshold", caps.to_dict())


class FilterHzGuardTests(unittest.TestCase):
    def test_non_int_filter_index_returns_none_instead_of_raising(self):
        p = PROFILES["ic705"]
        self.assertIsNone(p.filter_hz("USB", None))
        self.assertIsNone(p.filter_hz("USB", True))
        self.assertEqual(p.filter_hz("USB", 1), 3000)

    def test_ic705_profile_still_matches_ic7300_filter_table(self):
        p = PROFILES["ic705"]
        self.assertEqual(p.filter_hz("USB", 3), 1800)
        self.assertEqual(p.filter_hz("CW-U", 2), 500)


if __name__ == "__main__":
    unittest.main()
