"""Rated RF power is a capability, not a model-name guess.

The Android S-meter draws a PO (power out) scale on its arc and needs the
radio's rated maximum watts to label it (design 2026-12-25 Instrument Blue).
Every backend derives it from the same place its power meter already uses:
Icom/Xiegu `MeterCal.rated_power_w`, Yaesu/Kenwood `profile.power_max_w`,
Flex `POWER_RATED_W`, the rest default to 100 W.
"""
from __future__ import annotations

import unittest

from backends import create_backend
from backends.base import RadioCapabilities


def _caps(key: str) -> RadioCapabilities:
    return create_backend(key, port="/dev/null").capabilities


class PowerMaxCapabilityTests(unittest.TestCase):
    def test_default_is_100(self):
        self.assertEqual(100, RadioCapabilities(
            model_name="x", display_name="X", default_baud=9600,
            audio_rx_rate=48000, audio_tx_rate=48000).power_max_w)

    def test_the_field_is_serialised_for_clients(self):
        self.assertEqual(100, _caps("ft710").to_dict()["power_max_w"])

    def test_ft710_is_100w(self):
        self.assertEqual(100, _caps("ft710").power_max_w)

    def test_icom_family_uses_rated_power(self):
        self.assertEqual(100, _caps("ic7300").power_max_w)
        self.assertEqual(100, _caps("ic7300mk2").power_max_w)
        self.assertEqual(100, _caps("ic7610").power_max_w)
        self.assertEqual(10, _caps("ic705").power_max_w)
        self.assertEqual(200, _caps("ic7760").power_max_w)

    def test_yaesu_profiles_follow_power_max_w(self):
        self.assertEqual(100, _caps("ftdx10").power_max_w)
        self.assertEqual(100, _caps("ftx1").power_max_w)
        self.assertEqual(100, _caps("ft891").power_max_w)
        self.assertEqual(100, _caps("ft991a").power_max_w)
        self.assertEqual(200, _caps("ftdx101mp").power_max_w)

    def test_kenwood_profile_is_100w(self):
        self.assertEqual(100, _caps("ts590").power_max_w)
        self.assertEqual(100, _caps("ts450").power_max_w)

    def test_xiegu_rated_power_differs(self):
        self.assertEqual(100, _caps("g7250").power_max_w)
        self.assertEqual(20, _caps("g90").power_max_w)

    def test_network_radios_report_100w(self):
        self.assertEqual(100, _caps("flex").power_max_w)
        self.assertEqual(100, _caps("sunsdr2dx").power_max_w)


if __name__ == "__main__":
    unittest.main()
