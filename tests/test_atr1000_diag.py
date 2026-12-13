"""
Tests for _diag_atr1000 — the ATR-1000 field self-check.

Only the hardware-independent half is tested here (frame capture, the power
verdict, the relay offset cross-check and report rendering). The socket loop
needs a tuner and is exercised by running the script.
"""

import struct
import types
import unittest

from _diag_atr1000 import (
    ADC_UNMEASURED,
    POWER_ABSENT_MAX,
    POWER_SCALE_THRESHOLD,
    Capture,
    env_file_value,
    fmt_relay_offsets,
    format_report,
)
from atr_frames import SCMD_METER, SCMD_RELAY, SCMD_SYS_INFO, SCMD_TUNE_BYPASS


def meter_frame(swr_raw, fwd_raw, max_fwd=0, rvs=0, adc=0):
    payload = (b"\x00" + struct.pack("<HHH", swr_raw, fwd_raw, max_fwd)
               + struct.pack("<HH", rvs, adc))
    return bytes([0xFF, SCMD_METER, len(payload)]) + payload


def relay_frame(sw, ind, cap, l_raw, c_raw):
    payload = bytes([sw, ind, cap]) + struct.pack("<HH", l_raw, c_raw)
    return bytes([0xFF, SCMD_RELAY, len(payload)]) + payload


def sys_info_frame(version=b"1.2.3", model=b"ATR-1000"):
    payload = (version.ljust(20, b"\x00")
               + struct.pack("<HI H", 1, 2, 3) + b"\x04"
               + model.ljust(20, b"\x00"))
    return bytes([0xFF, SCMD_SYS_INFO, len(payload)]) + payload


def bypass_frame(in_line):
    return bytes([0xFF, SCMD_TUNE_BYPASS, 1, in_line])


class CaptureTests(unittest.TestCase):
    def test_captures_identity_and_state(self):
        cap = Capture()
        cap.feed(sys_info_frame())
        cap.feed(relay_frame(0, 45, 32, 1234, 150))
        cap.feed(bypass_frame(1))
        cap.feed(meter_frame(152, 1000))

        self.assertEqual(cap.sys_info["version"], "1.2.3")
        self.assertEqual(cap.sys_info["model"], "ATR-1000")
        self.assertAlmostEqual(cap.relay["ind_uh"], 12.34)
        self.assertTrue(cap.in_line)
        self.assertEqual(cap.meter_power_raw, [1000])
        self.assertEqual(cap.rejects, [])

    def test_counts_rejected_frames_instead_of_decoding_them(self):
        cap = Capture()
        cap.feed(bytes([0xFF, SCMD_METER, 7, 0]) + struct.pack("<HH", 150, 50))
        self.assertEqual(len(cap.rejects), 1)
        self.assertEqual(cap.meter_power_raw, [])

    def test_relay_bytes_are_kept_for_the_offset_cross_check(self):
        cap = Capture()
        raw = relay_frame(0, 45, 32, 1234, 150)
        cap.feed(raw)
        self.assertEqual(cap.relay_bytes, raw)


class PowerVerdictTests(unittest.TestCase):
    """The whole point of the tool: settle /10 versus plain watts."""

    def test_tenths_of_a_watt_is_confirmed_above_the_threshold(self):
        cap = Capture()
        cap.feed(meter_frame(150, 1002, 100, 0, 360))
        self.assertIn("u16 / 10", cap.power_verdict())
        self.assertIn("100.2 W", cap.power_verdict())

    def test_unmeasured_sync_placeholder_is_excluded_from_the_peak(self):
        # Firmware v2.26.alpha6 sends this in the SYNC burst: adc all ones and
        # a forward field no transmitter can produce (22216 = 2221.6 W).
        cap = Capture()
        cap.feed(meter_frame(100, 22216, 100, 0, ADC_UNMEASURED))
        cap.feed(meter_frame(110, 946, 100, 3, 359))
        self.assertEqual(cap.placeholders, 1)
        self.assertIn("u16 / 10", cap.power_verdict())
        self.assertIn("94.6 W", cap.power_verdict())
        self.assertNotIn("2221", cap.power_verdict())

    def test_plain_watts_is_reported_as_a_contradiction(self):
        cap = Capture()
        cap.feed(meter_frame(150, 100))
        verdict = cap.power_verdict()
        self.assertIn("plain watts", verdict)
        self.assertIn("10.0 W", verdict)

    def test_tiny_readings_are_inconclusive_not_a_verdict(self):
        cap = Capture()
        cap.feed(meter_frame(150, 2))
        self.assertIn("inconclusive", cap.power_verdict())

    def test_no_meter_frames(self):
        self.assertIn("no METER frames", Capture().power_verdict())

    def test_thresholds_are_ordered(self):
        self.assertLess(POWER_ABSENT_MAX, POWER_SCALE_THRESHOLD)


class RelayOffsetTests(unittest.TestCase):
    def test_shows_documented_and_legacy_readings(self):
        raw = relay_frame(0, 45, 32, 1234, 150) + b"\x00"  # 11 B for the old read
        text = fmt_relay_offsets(raw)
        self.assertIn("document: L=12.34", text)
        self.assertIn("C=150", text)
        self.assertIn("old code", text)

    def test_short_frame_renders_a_dash(self):
        self.assertEqual(fmt_relay_offsets(b"\xff\x05\x00"), "—")


class ReportTests(unittest.TestCase):
    def _args(self):
        return types.SimpleNamespace(host="10.0.0.5", port=60001)

    def test_report_renders_a_populated_capture(self):
        cap = Capture()
        cap.feed(sys_info_frame())
        cap.feed(relay_frame(0, 45, 32, 1234, 150))
        cap.feed(bypass_frame(0))
        cap.feed(meter_frame(250, 1000))
        report = format_report(cap, self._args(), 5.0)
        self.assertIn("# ATR-1000 protocol self-check", report)
        self.assertIn("10.0.0.5:60001", report)
        self.assertIn("bypassed", report)
        self.assertIn("u16 / 10", report)

    def test_report_renders_an_empty_capture_without_crashing(self):
        report = format_report(Capture(), self._args(), 1.0)
        self.assertIn("No SYS_INFO frame", report)
        self.assertIn("no METER frames", report)

    def test_report_lists_rejected_frames(self):
        cap = Capture()
        cap.feed(bytes([0xFF, 0x99, 8, 1, 2]))
        report = format_report(cap, self._args(), 1.0)
        self.assertIn("Rejected frames", report)


class EnvFileTests(unittest.TestCase):
    """The tool must find the tuner without a --host flag on a checkout."""

    def _write(self, text):
        import tempfile
        from pathlib import Path
        tmp = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False,
                                          encoding="utf-8")
        tmp.write(text)
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return Path(tmp.name)

    def test_reads_a_plain_value(self):
        path = self._write("FT710_ATR1000_HOST=192.168.1.6\n")
        self.assertEqual(env_file_value(path, "FT710_ATR1000_HOST"), "192.168.1.6")

    def test_last_occurrence_wins_like_systemd(self):
        path = self._write("FT710_ATR1000_HOST=10.0.0.1\nFT710_ATR1000_HOST=10.0.0.9\n")
        self.assertEqual(env_file_value(path, "FT710_ATR1000_HOST"), "10.0.0.9")

    def test_comments_and_blank_values_are_ignored(self):
        path = self._write("# FT710_ATR1000_HOST=1.2.3.4\nFT710_ATR1000_HOST=\n")
        self.assertIsNone(env_file_value(path, "FT710_ATR1000_HOST"))

    def test_missing_file_is_not_an_error(self):
        from pathlib import Path
        self.assertIsNone(env_file_value(Path("/nonexistent/.env"), "X"))

    def test_quotes_are_stripped(self):
        path = self._write('FT710_ATR1000_HOST="192.168.1.6"\n')
        self.assertEqual(env_file_value(path, "FT710_ATR1000_HOST"), "192.168.1.6")


if __name__ == "__main__":
    unittest.main()
