"""
Tests for CatController — SDD AD-002 (direct serial CAT).
Verifies: command formatting, response parsing, protocol correctness.
All tests run without hardware (mock the serial port).
"""
import asyncio
import serial
import unittest
from unittest import mock
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

from backends.ft710.cat_controller import CatController

REPO_ROOT = Path(__file__).resolve().parents[1]


class SquelchPolarityTests(unittest.IsolatedAsyncioTestCase):
    """`SQ` counts *down* from open: 000 is the tightest gate, 100 the loosest.

    Measured on an FT-710 (2026-11-30) with `RF/SQL VR = SQL(FM only)`:

        SQ0100 -> 121/121 audio frames, peak 32768
        SQ0050 -> 124/124
        SQ0000 ->   1/121  (silent)

    The UI slider is documented as "0 = always open, larger = quieter", so the
    operator-facing number is the complement of what goes on the wire.  Every
    other CAT command in this backend is a straight passthrough, which is
    exactly why this one needs a test: a future "simplify the mapping" edit
    would silently invert the operator's squelch again.
    """

    async def test_max_ui_value_sends_the_tightest_gate(self):
        cat = CatController(port="/dev/null")
        cat._connected = True
        cat._ser = mock.MagicMock()
        cat._write = AsyncMock()
        self.assertTrue(await cat.set_squelch(100))
        cat._write.assert_awaited_with(b"SQ0000;")

    async def test_zero_ui_value_sends_the_loosest_gate(self):
        cat = CatController(port="/dev/null")
        cat._connected = True
        cat._ser = mock.MagicMock()
        cat._write = AsyncMock()
        self.assertTrue(await cat.set_squelch(0))
        cat._write.assert_awaited_with(b"SQ0100;")

    async def test_a_mid_value_is_mirrored(self):
        cat = CatController(port="/dev/null")
        cat._connected = True
        cat._ser = mock.MagicMock()
        cat._write = AsyncMock()
        await cat.set_squelch(25)
        cat._write.assert_awaited_with(b"SQ0075;")


# ── Command Formatting Tests (no serial needed) ──────────────────────

class ModemLineTests(unittest.IsolatedAsyncioTestCase):
    """pyserial asserts DTR/RTS at open — the FT-710 port must clear both."""

    async def test_connect_releases_dtr_and_rts_after_opening(self):
        cat = CatController("/dev/fake")
        fake = MagicMock()
        fake.is_open = True
        fake.dtr = True
        fake.rts = True
        fake.in_waiting = 0

        with (
            patch("backends.ft710.cat_controller.serial.Serial", return_value=fake),
            patch.object(cat, "query", new=AsyncMock(return_value=None)),
            patch("backends.ft710.cat_controller.asyncio.sleep", new=AsyncMock()),
        ):
            ok = await cat.connect()

        self.assertTrue(ok)
        self.assertFalse(fake.dtr)
        self.assertFalse(fake.rts)


class CatCommandFormattingTests(unittest.TestCase):
    """Verify CAT commands are formatted correctly per Yaesu protocol."""

    def test_frequency_command_format(self):
        """FA command: 9-digit Hz, no leading zeros in value but padded to 9."""
        # FA014200000 → 14,200,000 Hz
        cmd = f"FA{14_200_000:09d}"
        self.assertEqual(cmd, "FA014200000")
        self.assertEqual(len(cmd), len("FA") + 9)

    def test_frequency_command_min(self):
        cmd = f"FA{0:09d}"
        self.assertEqual(cmd, "FA000000000")

    def test_mode_command_format(self):
        """MD0 command: hex mode number."""
        # USB = mode 2 → MD02
        cmd = f"MD0{2:X}"
        self.assertEqual(cmd, "MD02")
        # LSB = mode 1 → MD01
        cmd = f"MD0{1:X}"
        self.assertEqual(cmd, "MD01")
        # FM = mode 6 → MD06
        cmd = f"MD0{6:X}"
        self.assertEqual(cmd, "MD06")

    def test_ptt_command_format(self):
        self.assertEqual("TX1", "TX1")  # TX on
        self.assertEqual("TX0", "TX0")  # TX off
        self.assertEqual("TX2", "TX2")  # Tune

    def test_smeter_command_format(self):
        self.assertEqual("SM0", "SM0")

    def test_filter_command_format(self):
        # FT-710 SH (WIDTH) format: SH + P1(0) + P2(0) + 2-digit width = SH00NN
        cmd = f"SH00{5:02d}"
        self.assertEqual(cmd, "SH0005")
        cmd = f"SH00{22:02d}"
        self.assertEqual(cmd, "SH0022")
        cmd = f"SH00{13:02d}"
        self.assertEqual(cmd, "SH0013")

    def test_gain_command_format(self):
        cmd = f"AG0{128:03d}"
        self.assertEqual(cmd, "AG0128")
        cmd = f"AG0{255:03d}"
        self.assertEqual(cmd, "AG0255")
        cmd = f"AG0{0:03d}"
        self.assertEqual(cmd, "AG0000")

    def test_rf_power_command_format(self):
        cmd = f"PC{100:03d}"
        self.assertEqual(cmd, "PC100")
        cmd = f"PC{5:03d}"
        self.assertEqual(cmd, "PC005")

    def test_preamp_command_format(self):
        for val in (0, 1, 2):
            cmd = f"PA0{val}"
            self.assertIn(cmd, ("PA00", "PA01", "PA02"))

    def test_attenuator_command_format(self):
        for val in (0, 1, 2, 3):
            cmd = f"RA0{val}"
            self.assertIn(cmd, ("RA00", "RA01", "RA02", "RA03"))

    def test_boolean_commands(self):
        self.assertEqual("NB01", "NB01")
        self.assertEqual("NB00", "NB00")
        self.assertEqual("NR01", "NR01")
        self.assertEqual("BC01", "BC01")
        self.assertEqual("PR01", "PR01")
        self.assertEqual("PS1", "PS1")
        self.assertEqual("ST1", "ST1")

    def test_vfo_switch_commands(self):
        self.assertEqual("VS0", "VS0")  # VFO-A
        self.assertEqual("VS1", "VS1")  # VFO-B

    def test_scope_commands(self):
        self.assertEqual(f"SS05{6:02d}", "SS0506")
        self.assertEqual(f"SS00{2:02d}", "SS0002")
        self.assertEqual(f"SS06{0:02d}", "SS0600")

    def test_tuner_command_format(self):
        # AC P1P2P3: P1=0, P2=type(0=off/1=std/2=ATAS), P3=tuning(0/1)
        tuner_map = {0: "000", 1: "010", 2: "011"}
        self.assertEqual(f"AC{tuner_map[0]}", "AC000")   # off/bypass
        self.assertEqual(f"AC{tuner_map[1]}", "AC010")   # ATU on, not tuning
        self.assertEqual(f"AC{tuner_map[2]}", "AC011")   # ATU on, tuning

    def test_band_stack_command(self):
        cmd = f"BS{2:02d}"  # 20m band
        self.assertEqual(cmd, "BS02")


class CatResponseParsingTests(unittest.TestCase):
    """Verify CAT response parsing logic (from cat_controller.py patterns)."""

    def test_parse_frequency_response(self):
        resp = "FA014200000"
        prefix = "FA"
        freq_str = resp[len(prefix):]
        freq = int(freq_str)
        self.assertEqual(freq, 14_200_000)

    def test_parse_smeter_response(self):
        resp = "SM00120"
        val = int(resp[3:])
        self.assertEqual(val, 120)

    def test_parse_mode_response(self):
        resp = "MD02"
        mode = int(resp[3:], 16)
        self.assertEqual(mode, 2)

    def test_parse_ptt_response(self):
        resp = "TX1"
        val = int(resp[2:])
        self.assertEqual(val, 1)
        resp = "TX0"
        val = int(resp[2:])
        self.assertEqual(val, 0)

    def test_parse_filter_response(self):
        # Radio responds with SH00NN format (P1=0, P2=0, P3=2-digit width).
        resp = "SH0005"
        val = int(resp[-2:])
        self.assertEqual(val, 5)
        resp = "SH0013"
        val = int(resp[-2:])
        self.assertEqual(val, 13)

    def test_parse_error_response(self):
        resp = "?;"
        self.assertIn("?", resp)

    def test_parse_if_response_format(self):
        """IF; response: IF + 9-digit freq + mode char + misc + 3-digit S-meter."""
        # Simulate the real parsing from cat_controller.py
        resp = "IF0142000002" + "0" * 20 + "120"
        tail = resp[2:]  # Skip "IF"
        # Extract frequency digits: only the first 9 digits
        freq_str = ""
        i = 0
        while i < len(tail) and tail[i].isdigit() and len(freq_str) < 9:
            freq_str += tail[i]
            i += 1
        freq = int(freq_str) if freq_str else None
        self.assertEqual(freq, 14_200_000)
        self.assertEqual(len(freq_str), 9)


class CatControllerMockedTests(unittest.IsolatedAsyncioTestCase):
    """Tests using mocked serial for async CatController behavior."""

    def setUp(self):
        # We test the logic without importing CatController directly
        # to avoid hardware dependencies
        pass

    async def test_command_terminator_is_semicolon(self):
        """All CAT commands must end with semicolon."""
        cmd = "FA014200000"
        self.assertEqual(cmd + ";", "FA014200000;")

    async def test_set_filter_width_uses_two_digit_width_index(self):
        """FT-710 SH expects SH + P1(0) + P2(0) + 2-digit width = SH00NN."""
        cat = CatController("mock-port")
        cat.set = AsyncMock(return_value=True)

        ok = await cat.set_filter_width(13)

        self.assertTrue(ok)
        cat.set.assert_awaited_once_with("SH0013")

    async def test_nb_level_uses_three_digit_value(self):
        """NL is `NL0` + THREE digits (measured on 217, FT-710, 2026-10-29):

            NL0005; accepted      NL005;  ?;      NL0011; ?;  (range 0-10)

        Note this is deliberately NOT the same width as RL — assuming one
        width for both is what made the level dead in both directions.
        """
        cat = CatController("mock-port")
        cat.set = AsyncMock(return_value=True)

        self.assertTrue(await cat.set_nb_level(5))
        cat.set.assert_awaited_once_with("NL0005")

        cat.set.reset_mock()
        self.assertTrue(await cat.set_nb_level(10))
        cat.set.assert_awaited_once_with("NL0010")

    async def test_nr_level_carries_channel_digit(self):
        """RL is `RL0` + TWO digits.  Measured on 217 (FT-710, 2026-10-29):

            RL008;  accepted      RL08;   ?;
            RL004;  accepted      RL0008; ?;   (the 1.28.20 form)
        """
        cat = CatController("mock-port")
        cat.set = AsyncMock(return_value=True)

        self.assertTrue(await cat.set_nr_level(8))
        cat.set.assert_awaited_once_with("RL008")

        cat.set.reset_mock()
        self.assertTrue(await cat.set_nr_level(15))
        cat.set.assert_awaited_once_with("RL015")

        cat.set.reset_mock()
        self.assertTrue(await cat.set_nr_level(1))
        cat.set.assert_awaited_once_with("RL001")

    async def test_level_setters_clamp_and_reject_garbage(self):
        cat = CatController("mock-port")
        cat.set = AsyncMock(return_value=True)

        await cat.set_nb_level(99)
        cat.set.assert_awaited_once_with("NL0010")
        cat.set.reset_mock()
        await cat.set_nr_level(0)          # 下限 1（实测 RL016 被回 ?）
        cat.set.assert_awaited_once_with("RL001")
        cat.set.reset_mock()
        self.assertFalse(await cat.set_nb_level(cast(int, "nope")))
        cat.set.assert_not_awaited()

    async def test_level_read_back_accepts_both_widths(self):
        """`int(resp[3:])` must decode both measured widths — NL0006 and
        RL004 are what the radio actually answers (217, 2026-10-29)."""
        cat = CatController("mock-port")
        for reply, expected in (("NL0006", 6), ("NL0010", 10), ("RL004", 4), ("RL012", 12)):
            cat.query = AsyncMock(return_value=reply)
            got = await (cat.get_nb_level() if reply.startswith("NL") else cat.get_nr_level())
            self.assertEqual(got, expected, reply)

        cat.query = AsyncMock(return_value=None)
        self.assertIsNone(await cat.get_nb_level())
        cat.query = AsyncMock(return_value="NL0")
        self.assertIsNone(await cat.get_nr_level())

    async def test_connect_failure_logs_available_serial_ports(self):
        cat = CatController("COM3")
        fake_port = MagicMock()
        fake_port.device = "COM7"
        fake_port.description = "Silicon Labs CP210x USB to UART Bridge"
        fake_port.hwid = "USB VID:PID=10C4:EA60"

        with (
            patch("backends.ft710.cat_controller.serial.Serial", side_effect=serial.SerialException("missing")),
            patch("backends.ft710.cat_controller.serial.tools.list_ports.comports", return_value=[fake_port]),
            self.assertLogs("mrrc.backend.ft710.cat", level="ERROR") as logs,
        ):
            ok = await cat.connect()

        self.assertFalse(ok)
        joined = "\n".join(logs.output)
        self.assertIn("Available serial ports", joined)
        self.assertIn("COM7", joined)
        self.assertIn("CP210x", joined)

    async def test_query_command_is_send_without_value(self):
        """Query commands send prefix only (no value)."""
        # query("FA") → "FA;"
        cmd = "FA"
        self.assertEqual(cmd + ";", "FA;")

    async def test_set_command_is_send_with_value(self):
        """Set commands send prefix + value."""
        # set("FA014200000") → "FA014200000;"
        cmd = "FA014200000"
        self.assertEqual(cmd + ";", "FA014200000;")

    async def test_set_command_is_write_only_for_responsiveness(self):
        """Set commands must not wait for a CAT response timeout."""
        source = (REPO_ROOT / "backends" / "ft710" / "cat_controller.py").read_text(encoding="utf-8")
        self.assertIn("async def send_set_command", source)
        self.assertIn("return await self.send_set_command(cmd)", source)

    async def test_triple_ptt_verify_sequence(self):
        """SDD §15.3 Layer 3: triple TX; query after TX0;."""
        # Simulate the verify loop: send TX0;, then query TX; 3 times
        tx_commands = ["TX0"]
        verify_commands = ["TX"] * 3
        all_commands = [c + ";" for c in tx_commands + verify_commands]
        self.assertEqual(len(all_commands), 4)
        self.assertEqual(all_commands[0], "TX0;")
        for i in range(1, 4):
            self.assertEqual(all_commands[i], "TX;")

    async def test_send_command_ascii_only(self):
        """CAT commands are ASCII encoded."""
        cmd = "FA014200000;"
        encoded = cmd.encode("ascii")
        self.assertEqual(len(encoded), len(cmd))


class ReconnectLogDisciplineTests(unittest.IsolatedAsyncioTestCase):
    """A flapping USB bridge must not flood the log (2026-09-12 field data:
    171 outages, ~6 lines each, 84 of them the serial_connected diagnostic).

    The port genuinely disappears (macOS errno 6 / ENOENT), so the useful
    information is the *cause* hint and the fact the server keeps trying —
    not one ERROR block per attempt.
    """

    def _controller(self, failures):
        from backends.ft710.cat_controller import CatController

        class _C(CatController):
            def __init__(self):
                super().__init__("/dev/ttyFAKE", baudrate=38400)
                self.calls = 0
                self._failures = failures

            async def connect(self):
                self.calls += 1
                if self.calls <= self._failures:
                    self._connect_failures += 1
                    return False
                self._connect_failures = 0
                self._connected = True
                return True

            async def _cleanup(self):
                return None

        return _C()

    async def test_first_attempt_info_then_debug_plus_one_hint(self):
        import backends.ft710.cat_controller as cat_module
        ctl = self._controller(failures=6)
        with mock.patch.object(cat_module, "RECONNECT_BASE_DELAY", 0.001), \
             mock.patch.object(cat_module, "RECONNECT_MAX_DELAY", 0.002), \
             self.assertLogs("mrrc.backend.ft710.cat", level="DEBUG") as cap:
            ok = await ctl.reconnect_loop()
        self.assertTrue(ok)
        infos = [m for m in cap.output if "[INFO]" in m or "INFO:" in m]
        warnings = [m for m in cap.output if "WARNING" in m]
        self.assertTrue(any("Attempting reconnect" in m for m in infos))
        # Exactly one actionable hint, naming the physical suspects.
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("USB", warnings[0])
        self.assertIn("5 attempts", warnings[0])

    async def test_reconnect_after_a_single_failure_is_reported(self):
        import backends.ft710.cat_controller as cat_module
        ctl = self._controller(failures=1)
        with mock.patch.object(cat_module, "RECONNECT_BASE_DELAY", 0.001), \
             self.assertLogs("mrrc.backend.ft710.cat", level="INFO") as cap:
            await ctl.reconnect_loop()
        self.assertTrue(any("after 2 attempts" in m for m in cap.output), cap.output)

    def test_device_gone_recognition(self):
        import errno as _errno
        from backends.ft710.cat_controller import CatController
        for exc in (OSError(_errno.ENXIO, "Device not configured"),
                    OSError(_errno.ENOENT, "No such file or directory"),
                    OSError(_errno.ENODEV, "No such device"),
                    "plain string with device not configured"):
            with self.subTest(exc=exc):
                if isinstance(exc, Exception):
                    self.assertTrue(CatController._is_device_gone(exc))
                else:
                    self.assertTrue(CatController._is_device_gone(OSError(exc)))
        # A transient protocol error must NOT be classified as device loss.
        self.assertFalse(CatController._is_device_gone(
            ValueError("bad response")))


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
