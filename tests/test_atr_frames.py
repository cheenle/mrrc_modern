"""
Tests for atr_frames — the ATR-1000 wire codec.

Every expectation here is transcribed from the vendor protocol browser
(``dev.html``: ``SCMD`` table, per-command byte tables, ``REPLY_SIZES``),
not from our previous decoder — the points where the two disagree are
exactly the regressions these tests exist to pin.
"""

import struct
import unittest

from atr_frames import (
    METER_ADC_UNMEASURED,
    build_reboot_frame,
    decode_rom_recorder,
    SCMD_CALIBRATE_LOGISTIC_CFG,
    SCMD_METER,
    SCMD_PING,
    SCMD_PING_REPLY,
    SCMD_RADIO_FREQ,
    SCMD_RELAY,
    SCMD_SYNC,
    SCMD_SYS_INFO,
    SCMD_TUNE_BYPASS,
    SCMD_TUNE_MODE,
    SCMD_MEM_STATUS,
    SCMD_RADIO_STATUS,
    TUNE_MODE_FULL,
    build_frame,
    build_mem_select_frame,
    build_ping_frame,
    build_radio_freq_frame,
    build_set_relay_frame,
    build_sync_frame,
    build_tune_bypass_frame,
    build_tune_frame,
    decode_mem_status,
    decode_meter,
    decode_radio_status,
    decode_relay,
    decode_sys_info,
    decode_tune_bypass,
    decode_tune_mode,
    parse_frame,
)


def frame(cmd: int, payload: bytes = b"") -> bytes:
    return bytes([0xFF, cmd, len(payload)]) + payload


def meter_payload(swr_raw, fwd_raw, max_fwd=0, rvs_raw=None, adc=None):
    """METER payload: status, <H swr, <H fwd, <H maxFwd [, <H rvs [, <H adc]]"""
    body = b"\x00" + struct.pack("<HHH", swr_raw, fwd_raw, max_fwd)
    if rvs_raw is not None:
        body += struct.pack("<H", rvs_raw)
    if adc is not None:
        body += struct.pack("<H", adc)
    return body


class RebootAndRecorderTests(unittest.TestCase):
    """Reboot frame + ROM_RECORDER boot count (auto-recovery evidence)."""

    def test_alpha7_ping_reply_with_from_id_is_accepted(self):
        # v2.26.0.alpha7: ``ff fd 01 ff`` (1-byte payload, from_id 0xFF).
        parsed = parse_frame(bytes.fromhex("ff fd 01 ff"))
        self.assertEqual(parsed, (SCMD_PING_REPLY, b"\xff"))
        # The legacy empty reply is still accepted.
        self.assertEqual(parse_frame(frame(SCMD_PING_REPLY)), (SCMD_PING_REPLY, b""))

    def test_reboot_frame_is_the_vendor_ui_bytes(self):
        self.assertEqual(build_reboot_frame(), bytes([0xFF, 0x13, 0x01, 0x01]))

    def test_rom_recorder_decodes_the_boot_count(self):
        # Field capture from 2026-12-17 (firmware v2.26.alpha6).
        raw = bytes.fromhex("00 00 17 00 ae 08 00 00 be")
        decoded = decode_rom_recorder(raw)
        self.assertEqual(decoded["power_on_times"], 23)
        self.assertEqual(decoded["max_fwd"], 0x08AE)
        self.assertEqual(decoded["unlock"], 0)
        self.assertIsNone(decode_rom_recorder(raw[:8]))


class FrameBuilderTests(unittest.TestCase):
    """Outbound frames must be byte-identical to the document's examples."""

    def test_sync_frame(self):
        self.assertEqual(build_sync_frame(), bytes([0xFF, 0x01, 0x00]))

    def test_ping_frame(self):
        self.assertEqual(build_ping_frame(), bytes([0xFF, 0xFE, 0x00]))

    def test_set_relay_frame(self):
        self.assertEqual(build_set_relay_frame(1, 47, 79),
                         bytes([0xFF, 0x05, 0x03, 1, 47, 79]))

    def test_tune_mode_default_is_full(self):
        self.assertEqual(build_tune_frame(), bytes([0xFF, 0x04, 0x01, 2]))

    def test_tune_bypass_frames(self):
        self.assertEqual(build_tune_bypass_frame(True),
                         bytes([0xFF, 0x03, 0x01, 0x01]))
        self.assertEqual(build_tune_bypass_frame(False),
                         bytes([0xFF, 0x03, 0x01, 0x00]))

    def test_radio_freq_frame_matches_the_documents_example(self):
        # The document's own test frame for setRadioFreq(nc=0, 7050 kHz).
        self.assertEqual(build_radio_freq_frame(7050),
                         bytes.fromhex("FF1503008A1B"))

    def test_radio_freq_rejects_non_numeric(self):
        with self.assertRaises(ValueError):
            build_radio_freq_frame("7.050")  # type: ignore[arg-type]

    def test_mem_select_frame(self):
        self.assertEqual(build_mem_select_frame(3), bytes([0xFF, 0x08, 0x01, 3]))

    def test_build_frame_rejects_out_of_range(self):
        with self.assertRaises(ValueError):
            build_frame(255)
        with self.assertRaises(ValueError):
            build_frame(1, b"\x00" * 256)


class FrameValidationTests(unittest.TestCase):
    """A half frame is not data.  ``REPLY_LENGTHS`` is the authority."""

    def test_valid_frame_splits_cmd_and_payload(self):
        cmd, payload = parse_frame(frame(SCMD_PING_REPLY))
        self.assertEqual(cmd, SCMD_PING_REPLY)
        self.assertEqual(payload, b"")

    def test_rejects_wrong_flag(self):
        self.assertIsNone(parse_frame(bytes([0xFE, SCMD_SYNC, 0])))

    def test_rejects_short(self):
        self.assertIsNone(parse_frame(b"\xff\x01"))

    def test_rejects_length_field_mismatch(self):
        # Declares 7 payload bytes, carries 5.
        self.assertIsNone(parse_frame(bytes([0xFF, SCMD_METER, 7, 0, 100, 0, 1, 0])))

    def test_rejects_undocumented_meter_length(self):
        # The old fixtures: 8 bytes with LEN=7.  The document allows 10/12/14.
        self.assertIsNone(parse_frame(frame(SCMD_METER, meter_payload(150, 100)[:5])))

    def test_accepts_unknown_command_with_valid_structure(self):
        # The document falls back to "any structurally valid frame" for
        # commands it does not list a length for.
        parsed = parse_frame(bytes([0xFF, 0x99, 2, 1, 2]))
        self.assertEqual(parsed, (0x99, b"\x01\x02"))

    def test_calibrate_logistic_length_field_firmware_bug(self):
        # Documented firmware defect: 18-byte frame declared LEN=1.
        data = bytes([0xFF, SCMD_CALIBRATE_LOGISTIC_CFG, 1]) + b"\x00" * 15
        parsed = parse_frame(data)
        self.assertIsNotNone(parsed)
        self.assertEqual(len(parsed[1]), 15)
        # The same command with any other size is still invalid.
        self.assertIsNone(parse_frame(bytes([0xFF, SCMD_CALIBRATE_LOGISTIC_CFG, 1])))


class MeterDecodeTests(unittest.TestCase):
    """``swr = u16/100``, ``fwd = u16/10`` — the /10 is the whole point."""

    def test_power_is_tenths_of_a_watt(self):
        decoded = decode_meter(meter_payload(150, 1000))
        self.assertAlmostEqual(decoded["power"], 100.0)
        self.assertEqual(decoded["power_raw"], 1000)  # field-check evidence

    def test_swr_is_hundredths(self):
        self.assertAlmostEqual(decode_meter(meter_payload(152, 500))["swr"], 1.52)

    def test_swr_zero_reads_as_perfect_match(self):
        self.assertEqual(decode_meter(meter_payload(0, 0))["swr"], 1.0)

    def test_legacy_small_swr_is_plain_units(self):
        # Below 1.00 a x100 encoding is impossible; keep the field-proven read.
        self.assertEqual(decode_meter(meter_payload(2, 500))["swr"], 2 * 1.0)

    def test_max_fwd_is_decoded(self):
        self.assertEqual(decode_meter(meter_payload(110, 100, max_fwd=250))["max_fwd"], 250)

    def test_ten_byte_frame_has_no_reverse_power(self):
        decoded = decode_meter(meter_payload(110, 100, max_fwd=250))
        self.assertIsNone(decoded["rvs"])
        self.assertIsNone(decoded["fwd_adc"])

    def test_twelve_byte_frame_adds_reverse_power(self):
        decoded = decode_meter(meter_payload(200, 100, 250, rvs_raw=50))
        self.assertAlmostEqual(decoded["rvs"], 5.0)

    def test_fourteen_byte_frame_adds_forward_adc(self):
        decoded = decode_meter(meter_payload(200, 100, 250, rvs_raw=50, adc=1234))
        self.assertEqual(decoded["fwd_adc"], 1234)

    def test_unpopulated_adc_sentinel_is_none(self):
        decoded = decode_meter(meter_payload(200, 100, 250, rvs_raw=50, adc=0xFFFF))
        self.assertIsNone(decoded["fwd_adc"])

    def test_placeholder_meter_keeps_the_unmeasured_marker(self):
        # Verbatim SYNC-burst placeholder from firmware v2.26.alpha6:
        # adc = 0x7FF (all eleven bits) and fwd = 22216 (2221.6 W).
        raw = bytes.fromhex("ff 02 0b 00 00 00 c8 56 64 00 00 00 ff 07")
        cmd, payload = parse_frame(raw)
        self.assertEqual(cmd, SCMD_METER)
        decoded = decode_meter(payload)
        self.assertEqual(decoded["fwd_adc"], METER_ADC_UNMEASURED)
        self.assertEqual(METER_ADC_UNMEASURED, 0x7FF)

    def test_rejects_undocumented_payload_length(self):
        self.assertIsNone(decode_meter(b"\x00" * 5))


class RelayDecodeTests(unittest.TestCase):
    """L/C live at frame offsets 6 and 8 — reading 7 and 9 was the bug."""

    def test_offsets_match_the_document(self):
        payload = bytes([0, 45, 32]) + struct.pack("<HH", 1234, 150)
        self.assertEqual(len(payload), 7)  # 10-byte frame
        decoded = decode_relay(payload)
        self.assertEqual(decoded["sw"], 0)
        self.assertEqual(decoded["ind"], 45)
        self.assertEqual(decoded["cap"], 32)
        self.assertAlmostEqual(decoded["ind_uh"], 12.34)
        self.assertEqual(decoded["cap_pf"], 150)

    def test_rejects_the_old_eleven_byte_shape(self):
        # Payload 8 (frame 11) was never a documented RELAY reply.
        self.assertIsNone(decode_relay(bytes(8)))


class StateDecodeTests(unittest.TestCase):
    def test_tune_bypass_is_in_line(self):
        self.assertIs(decode_tune_bypass(b"\x01"), True)
        self.assertIs(decode_tune_bypass(b"\x00"), False)
        self.assertIsNone(decode_tune_bypass(b"\x01\x00"))

    def test_tune_mode_four_byte_frame(self):
        decoded = decode_tune_mode(bytes([TUNE_MODE_FULL]))
        self.assertEqual(decoded["mode"], 2)
        self.assertEqual(decoded["mode_name"], "full")
        self.assertIsNone(decoded["trigger"])

    def test_tune_mode_five_byte_frame_carries_the_trigger(self):
        self.assertEqual(decode_tune_mode(bytes([2, 1]))["trigger"], 1)

    def test_unknown_mode_is_labelled_not_crashed(self):
        self.assertEqual(decode_tune_mode(b"\x09")["mode_name"], "unknown(9)")

    def test_mem_status(self):
        decoded = decode_mem_status(bytes([1]) + struct.pack("<H", 7050) + bytes([20]))
        self.assertEqual(decoded["id"], 1)
        self.assertEqual(decoded["freq_khz"], 7050)
        self.assertAlmostEqual(decoded["freq_mhz"], 7.05)
        self.assertEqual(decoded["max_count"], 20)

    def test_radio_status_without_frequency(self):
        payload = bytes([2]) + b"FT-710".ljust(20, b"\x00") + bytes([1, 0, 3])
        decoded = decode_radio_status(payload)
        self.assertEqual(decoded["name"], "FT-710")
        self.assertEqual(decoded["brand"], 1)
        self.assertEqual(decoded["power_level"], 3)
        self.assertIsNone(decoded["freq_khz"])

    def test_radio_status_with_frequency(self):
        payload = (bytes([2]) + b"FT-710".ljust(20, b"\x00")
                   + bytes([1, 0, 3]) + struct.pack("<H", 7050) + bytes([7]))
        decoded = decode_radio_status(payload)
        self.assertEqual(decoded["freq_khz"], 7050)
        self.assertEqual(decoded["band"], 7)

    def test_sys_info_legacy_30_byte_frame(self):
        payload = b"1.2.3".ljust(20, b"\x00") + struct.pack("<HHH", 1, 2, 3) + b"\x04"
        decoded = decode_sys_info(payload)
        self.assertEqual(decoded["version"], "1.2.3")
        self.assertEqual(decoded["sys_main"], 1)
        self.assertEqual(decoded["sys_sub"], 2)
        self.assertEqual(decoded["hardware"], 3)
        self.assertEqual(decoded["config"], 4)
        self.assertIsNone(decoded["model"])

    def test_sys_info_current_52_byte_frame(self):
        payload = (b"2.0.0".ljust(20, b"\x00")
                   + struct.pack("<HI H", 10, 70000, 3) + b"\x05"
                   + b"ATR-1000".ljust(20, b"\x00"))
        self.assertEqual(len(payload), 49)  # 52-byte frame
        decoded = decode_sys_info(payload)
        self.assertEqual(decoded["sys_main"], 10)
        self.assertEqual(decoded["sys_sub"], 70000)
        self.assertEqual(decoded["hardware"], 3)
        self.assertEqual(decoded["model"], "ATR-1000")

    def test_sys_info_unpopulated_version_field(self):
        decoded = decode_sys_info(b"\x00" * 20)
        self.assertEqual(decoded["version"], "")

    def test_documented_reply_lengths_are_enforced_end_to_end(self):
        # 7-byte SYS_INFO frame is not in {23,30,32,52}.
        self.assertIsNone(parse_frame(frame(SCMD_SYS_INFO, b"\x00" * 4)))
        # 30-byte RADIO_STATUS is, 27 is too.
        self.assertIsNotNone(parse_frame(bytes([0xFF, SCMD_RADIO_STATUS, 27]) + bytes(27)))


if __name__ == "__main__":
    unittest.main()
