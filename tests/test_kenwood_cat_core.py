"""Kenwood controller: scripted-serial protocol simulation (design §6).

No serial hardware: `_FakeSerial` (shared with the Yaesu core tests) serves
scripted answers, so framing, rejections, priority preemption, the rate ladder
and the profile-gated command forms are deterministic.
"""
import asyncio
import errno
import unittest
from typing import Any, Optional
from unittest.mock import patch

import serial

from backends.kenwood.cat_core import KenwoodCatController
from backends.kenwood.kenwood_profiles import get_profile

from tests.test_yaesu_cat_core import _FakeSerial   # 复用同一替身


class _ScriptedSerial(_FakeSerial):
    """Answers each written command from a dict (adds the reply on write)."""

    def __init__(self, script):
        super().__init__([])
        self.script = dict(script)

    def write(self, data):
        self.writes.append(bytes(data))
        cmd = data.decode("ascii").rstrip(";")
        reply = self.script.get(cmd)
        if reply:
            self._rx.extend(reply.encode("ascii"))
        return len(data)


def _controller(responses=(), model="ts590", fail_on_write=None):
    ctrl = KenwoodCatController("/dev/null", baudrate=None,
                                profile=get_profile(model))
    fake: Any = _FakeSerial(responses, fail_on_write=fail_on_write)
    ctrl._ser = fake
    ctrl._connected = True
    return ctrl, fake


class FramingTests(unittest.IsolatedAsyncioTestCase):
    async def test_query_returns_answer_without_terminator(self):
        ctrl, fake = _controller(["FA00007074000;"])
        self.assertEqual(await ctrl.query("FA"), "FA00007074000")
        self.assertEqual(fake.writes, [b"FA;"])

    async def test_question_mark_is_rejection_not_an_answer(self):
        ctrl, _ = _controller(["?;"])
        self.assertIsNone(await ctrl.query("PS", timeout=0.05))
        self.assertIn("PS", ctrl._rejections_logged)

    async def test_timeout_returns_none(self):
        ctrl, _ = _controller([])
        self.assertIsNone(await ctrl.query("FA", timeout=0.05))

    async def test_set_is_write_only_and_reports_rejection(self):
        ctrl, fake = _controller(["?;"])
        self.assertTrue(await ctrl.set("MD2"))
        self.assertEqual(fake.writes, [b"MD2;"])
        self.assertIn("MD2", ctrl._rejections_logged)


class PriorityTests(unittest.IsolatedAsyncioTestCase):
    async def test_priority_set_preempts_a_pending_poll(self):
        ctrl, fake = _controller(["FA00007074000;"])
        ctrl._timeout = 0.2
        poll = asyncio.create_task(ctrl.query("FA"))
        await asyncio.sleep(0.01)
        self.assertTrue(await ctrl.send_priority_set_command("TX"))
        await poll
        self.assertIn(b"TX;", fake.writes)
        self.assertFalse(ctrl._cancel_polls.is_set())

    async def test_ptt_uses_TX_and_RX(self):
        ctrl, fake = _controller([])
        self.assertTrue(await ctrl.set_ptt(True))
        self.assertTrue(await ctrl.set_ptt(False))
        self.assertEqual(fake.writes, [b"TX;", b"RX;"])

    async def test_tune_only_on_ts590(self):
        ctrl, fake = _controller([])
        self.assertTrue(await ctrl.set_tune(True))
        self.assertEqual(fake.writes, [b"AC111;"])
        self.assertTrue(await ctrl.set_tune(False))   # 不发 AC100（不关天调）
        self.assertEqual(fake.writes, [b"AC111;"])
        ctrl450, fake450 = _controller([], model="ts450")
        self.assertFalse(await ctrl450.set_tune(True))
        self.assertEqual(fake450.writes, [])


class ErrorClassificationTests(unittest.TestCase):
    def test_enxio_is_device_gone(self):
        self.assertTrue(KenwoodCatController._is_device_gone(
            OSError(errno.ENXIO, "Device not configured")))

    def test_serial_timeout_is_not_fatal(self):
        self.assertFalse(KenwoodCatController._is_device_fatal(
            serial.SerialTimeoutException("busy")))

    def test_serial_exception_is_fatal(self):
        self.assertTrue(KenwoodCatController._is_device_fatal(
            serial.SerialException("port not open")))

    def test_missing_profile_is_refused(self):
        with self.assertRaises(ValueError):
            KenwoodCatController("/dev/null", profile=None)


class FrequencyModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_frequency_is_11_digits(self):
        ctrl, fake = _controller([])
        self.assertTrue(await ctrl.set_frequency(7_074_000))
        self.assertEqual(fake.writes, [b"FA00007074000;"])

    async def test_get_frequency_parses_fa_fb(self):
        ctrl, _ = _controller(["FA00007074000;"])
        self.assertEqual(await ctrl.get_frequency("A"), 7_074_000)
        ctrl, _ = _controller(["FB00014270000;"])
        self.assertEqual(await ctrl.get_frequency("B"), 14_270_000)

    async def test_set_mode_uses_md_digit(self):
        ctrl, fake = _controller([])
        self.assertTrue(await ctrl.set_mode(2))
        self.assertEqual(fake.writes, [b"MD2;"])
        self.assertFalse(await ctrl.set_mode(99))
        self.assertEqual(fake.writes, [b"MD2;"])

    async def test_get_mode_ts590_reads_sf0(self):
        # SF0 + 11 位频率 + 模式字符 (15 chars)
        ctrl, _ = _controller(["SF0000070740002;"])
        self.assertEqual(await ctrl.get_mode(), 2)

    async def test_get_mode_ts590_falls_back_to_md(self):
        ctrl = KenwoodCatController("/dev/null", profile=get_profile("ts590"))
        fake: Any = _ScriptedSerial({"SF0": "?;", "MD": "MD7;"})
        ctrl._ser = fake
        ctrl._connected = True
        self.assertEqual(await ctrl.get_mode(), 7)
        self.assertIn(b"SF0;", fake.writes)

    async def test_get_mode_ts450_parses_if_field(self):
        # 37 字符 IF 帧（含前导 "IF"）：mode 在 info[29]
        frame = list("IF" + "0" * 35)
        frame[29] = "2"
        ctrl, fake = _controller(["".join(frame) + ";"], model="ts450")
        self.assertEqual(await ctrl.get_mode(), 2)
        self.assertIn(b"IF;", fake.writes)

    async def test_active_vfo_and_ptt_parse_if(self):
        frame = list("IF" + "0" * 35)
        frame[28] = "1"     # TX
        frame[30] = "1"     # VFO B
        resp = "".join(frame) + ";"
        ctrl, _ = _controller([resp], model="ts450")
        self.assertEqual(await ctrl.get_active_vfo(), "B")
        ctrl, _ = _controller([resp], model="ts450")
        self.assertEqual(await ctrl.get_ptt(), 1)


class FilterTests(unittest.IsolatedAsyncioTestCase):
    async def test_ts590_ssb_uses_sh_and_cw_uses_fw(self):
        ctrl, fake = _controller([])
        ctrl._mode = 2            # USB
        self.assertTrue(await ctrl.set_filter_width(7))
        self.assertEqual(fake.writes[-1], b"SH07;")
        ctrl._mode = 3            # CW-U
        self.assertTrue(await ctrl.set_filter_width(500))
        self.assertEqual(fake.writes[-1], b"FW0500;")

    async def test_ts590_get_filter(self):
        ctrl, _ = _controller(["SH07;"])
        ctrl._mode = 2
        self.assertEqual(await ctrl.get_filter_width(), 7)
        ctrl, _ = _controller(["FW0500;"])
        ctrl._mode = 3
        self.assertEqual(await ctrl.get_filter_width(), 500)

    async def test_ts450_fl_codes(self):
        ctrl, fake = _controller([], model="ts450")
        self.assertTrue(await ctrl.set_filter_width(2))
        self.assertEqual(fake.writes, [b"FL007007;"])
        ctrl, _ = _controller(["FL009009;"], model="ts450")
        self.assertEqual(await ctrl.get_filter_width(), 1)


class MeterGainTests(unittest.IsolatedAsyncioTestCase):
    async def test_s_meter_queries_sm0_on_ts590_and_sm_on_ts450(self):
        ctrl, fake = _controller(["SM0015;"])
        self.assertEqual(await ctrl.get_s_meter(), 15)
        self.assertEqual(fake.writes, [b"SM0;"])
        ctrl, fake = _controller(["SM0015;"], model="ts450")
        self.assertEqual(await ctrl.get_s_meter(), 15)
        self.assertEqual(fake.writes, [b"SM;"])

    async def test_rf_power_read_write_ts590_only(self):
        ctrl, fake = _controller(["PC050;"])
        self.assertEqual(await ctrl.get_rf_power(), 50)
        self.assertTrue(await ctrl.set_rf_power(75))
        self.assertEqual(fake.writes[-1], b"PC075;")
        ctrl450, fake450 = _controller([], model="ts450")
        self.assertFalse(await ctrl450.set_rf_power(50))
        self.assertEqual(fake450.writes, [])

    async def test_rf_gain_and_af_gain_gated_by_profile(self):
        ctrl, _ = _controller(["RG128;"])
        self.assertEqual(await ctrl.get_rf_gain(), 128)
        ctrl, _ = _controller(["AG120;"])
        self.assertEqual(await ctrl.get_af_gain(), 120)
        self.assertEqual(ctrl._ag_format, 1)
        # 探测出格式后，后续读取按该格式发命令
        ctrl._ag_format = 1
        ctrl._ser.feed("AG200;")  # type: ignore[union-attr]
        self.assertEqual(await ctrl.get_af_gain(), 200)
        ctrl450, fake450 = _controller([], model="ts450")
        self.assertIsNone(await ctrl450.get_rf_gain())
        self.assertIsNone(await ctrl450.get_af_gain())
        self.assertEqual(fake450.writes, [])


class RateLadderTests(unittest.IsolatedAsyncioTestCase):
    def test_serial_params_come_from_the_profile(self):
        ctrl = KenwoodCatController("/dev/null", profile=get_profile("ts450"))
        self.assertEqual(ctrl._stopbits_for(4800), 2)
        self.assertTrue(ctrl._rtscts)
        self.assertEqual(ctrl._timeout, 1.0)
        ctrl590 = KenwoodCatController("/dev/null", profile=get_profile("ts590"))
        self.assertFalse(ctrl590._rtscts)
        self.assertEqual(ctrl590._stopbits_for(115200), 1)
        self.assertEqual(ctrl590._stopbits_for(4800), 2)
        self.assertEqual(ctrl590._timeout, 0.5)

    async def test_adopt_rate_skips_ladder_when_answer(self):
        ctrl, _ = _controller([])
        ctrl._radio_answers = _ret_true
        await ctrl._adopt_cat_rate()
        self.assertEqual(ctrl.baudrate, 115200)

    async def test_adopt_rate_walks_ladder_on_silence(self):
        ctrl = KenwoodCatController("/dev/null", baudrate=115200,
                                    profile=get_profile("ts590"))
        opened = []

        async def _open(baud):
            opened.append(baud)
            return True

        async def _answers(timeout: Optional[float] = None):
            return bool(opened) and opened[-1] == 38400

        ctrl._open_port = _open
        ctrl._radio_answers = _answers
        await ctrl._adopt_cat_rate()
        self.assertEqual(ctrl.baudrate, 38400)
        self.assertEqual(opened, [57600, 38400])


async def _ret_true(timeout: Optional[float] = None):
    return True


if __name__ == "__main__":
    unittest.main()


class ModemLineTests(unittest.IsolatedAsyncioTestCase):
    """pyserial asserts DTR/RTS at open — the port must clear what it owns."""

    async def test_open_port_releases_both_lines_without_flow_control(self):
        ctrl = KenwoodCatController("/dev/null", baudrate=115200,
                                    profile=get_profile("ts590"))
        fake: Any = _FakeSerial([])
        with patch("backends.kenwood.cat_core.serial.Serial", return_value=fake):
            self.assertTrue(await ctrl._open_port(115200))
        self.assertFalse(fake.dtr)
        self.assertFalse(fake.rts)

    async def test_open_port_keeps_rts_for_ts450_handshake(self):
        # TS-450S needs RTS/CTS hardware handshake: the kernel drives RTS,
        # so clearing it by hand would stall the handshake.  DTR is ours.
        ctrl = KenwoodCatController("/dev/null", baudrate=4800,
                                    profile=get_profile("ts450"))
        fake: Any = _FakeSerial([])
        with patch("backends.kenwood.cat_core.serial.Serial", return_value=fake):
            self.assertTrue(await ctrl._open_port(4800))
        self.assertFalse(fake.dtr)
        self.assertTrue(fake.rts)
