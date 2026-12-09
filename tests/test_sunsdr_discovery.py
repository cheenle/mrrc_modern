"""SunSDR discovery: the radio's address changes, its MAC does not.

Field trigger (2026-12-09): the same DX answered on 192.168.16.200, then
192.168.1.52, then 192.168.1.53 within one afternoon.  Each move made the
backend log "cannot resolve device host" — which reads exactly like a broken
radio.  These tests pin the two mechanisms and, more importantly, the byte
layout of the vendor's probe/reply so a future capture can be diffed.
"""
import unittest
from typing import cast

from backends.sunsdr import discovery as disc

# Verbatim answer captured 2026-12-09 (radio at 192.168.1.52).  The capture
# shows a 20-byte body inside a 24-byte datagram; only the first 18 bytes are
# load-bearing here (magic, cmd, serial, then the device's own IPv4 twice).
REPLY_52 = bytes.fromhex("32ff011a6e4e00004225c0a80134c0a8013451c3")
# Same shape, radio moved to 192.168.1.53.
REPLY_53 = bytes.fromhex("32ff011a6e4e00004225c0a80135c0a8013551c3")


class ProbeFrameTests(unittest.TestCase):
    def test_probe_is_the_captured_vendor_frame(self):
        self.assertEqual(len(disc.PROBE_FRAME), 24)
        self.assertEqual(disc.PROBE_FRAME[:4], b"\x32\xff\x00\x1a")

    def test_probe_cmd_and_reply_cmd_are_byte_swapped(self):
        # The reply's command word is the probe's, swapped: 00 1A -> 01 1A.
        self.assertEqual(disc.PROBE_FRAME[2:4], b"\x00\x1a")
        self.assertEqual(disc.REPLY_CMD, b"\x01\x1a")


class ParseReplyTests(unittest.TestCase):
    def test_reads_serial_and_ip(self):
        dev = cast(disc.Device, disc.parse_reply(REPLY_52))
        self.assertEqual(dev.serial, 0x4E6E)
        self.assertEqual(dev.serial_hex, "4E6E")
        self.assertEqual(dev.source, "discovery")

    def test_non_discovery_datagrams_are_ignored(self):
        self.assertIsNone(disc.parse_reply(b""))
        self.assertIsNone(disc.parse_reply(b"\x32\xff\x1a\x00" + b"\x00" * 20))
        self.assertIsNone(disc.parse_reply(b"not a frame at all, but long"))


class MacNormalisationTests(unittest.TestCase):
    def test_macos_short_form(self):
        self.assertEqual(disc.normalize_mac("0:ee:0:0:4e:6e"),
                         "00:ee:00:00:4e:6e")

    def test_dashed_and_upper(self):
        self.assertEqual(disc.normalize_mac("00-EE-00-00-4E-6E"),
                         "00:ee:00:00:4e:6e")

    def test_garbage_is_empty(self):
        for bad in ("", "incomplete", "0:ee:0:0:4e", "zz:ee:00:4e:6e:6e"):
            self.assertEqual(disc.normalize_mac(bad), "")


class ArpTableTests(unittest.TestCase):
    def test_macos_format(self):
        table = disc.parse_arp_table(
            "? (192.168.1.53) at 0:ee:0:0:4e:6e on en0 ifscope [ethernet]\n"
            "? (192.168.1.1) at 5c:1b:f4:e0:55:d on en0 ifscope [ethernet]\n")
        self.assertEqual(table["00:ee:00:00:4e:6e"], "192.168.1.53")

    def test_linux_proc_format(self):
        table = disc.parse_arp_table(
            "IP address       HW type     Flags       HW address            Mask     Device\n"
            "192.168.1.53     0x1         0x2         00:ee:00:00:4e:6e        *        eth0\n")
        self.assertEqual(table["00:ee:00:00:4e:6e"], "192.168.1.53")

    def test_incomplete_rows_are_skipped(self):
        table = disc.parse_arp_table(
            "? (192.168.1.52) at (incomplete) on en0 ifscope [ethernet]\n")
        self.assertEqual(table, {})


class FindByMacTests(unittest.TestCase):
    def test_match_returns_device(self):
        swept = []
        dev = cast(disc.Device, disc.find_by_mac(
            "00:ee:00:00:4e:6e", settle_s=0,
            sweeper=swept.append,
            arp_reader=lambda: "? (192.168.1.53) at 0:ee:0:0:4e:6e "
                               "on en0 ifscope [ethernet]",
            prefix="192.168.1"))
        self.assertEqual(swept, ["192.168.1"])
        self.assertEqual(dev.ip, "192.168.1.53")
        self.assertEqual(dev.source, "arp")

    def test_absent_mac_returns_none(self):
        dev = cast(disc.Device, disc.find_by_mac(
            "00:ee:00:00:4e:6e", settle_s=0, sweeper=lambda _p: None,
            arp_reader=lambda: "? (192.168.1.1) at 5c:1b:f4:e0:55:d "
                               "on en0 ifscope [ethernet]",
            prefix="192.168.1"))
        self.assertIsNone(dev)

    def test_no_mac_configured_does_nothing(self):
        self.assertIsNone(disc.find_by_mac("", settle_s=0))


class DiscoverTests(unittest.TestCase):
    def test_probe_answer_wins(self):
        dev = cast(disc.Device, disc.discover(
            "00:ee:00:00:4e:6e",
            prober=lambda: [cast(disc.Device, disc.parse_reply(REPLY_52))],
            mac_finder=lambda _m: self.fail("ARP path must not run")))
        self.assertEqual(dev.ip, "192.168.1.52")

    def test_serial_filter_picks_the_named_radio(self):
        # Two radios on the bench: the operator named one by serial.
        other = disc.Device(ip="192.168.1.99", serial=0x1111)
        mine = disc.Device(ip="192.168.1.52", serial=0x4E6E)
        dev = cast(disc.Device, disc.discover(
            "", prefer_serial=0x4E6E, prober=lambda: [other, mine]))
        self.assertEqual(dev.ip, "192.168.1.52")

    def test_falls_back_to_mac_scan(self):
        # The radio is streaming to another client, so it never answers the
        # broadcast — only the ARP table knows where it is now.
        dev = cast(disc.Device, disc.discover(
            "00:ee:00:00:4e:6e", prober=lambda: [],
            mac_finder=lambda _m: disc.Device(ip="192.168.1.53", source="arp")))
        self.assertEqual(dev.ip, "192.168.1.53")

    def test_nothing_found_is_none(self):
        self.assertIsNone(disc.discover("", prober=lambda: []))


if __name__ == "__main__":
    unittest.main()
