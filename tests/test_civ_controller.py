"""
Tests for CivController — the IC-7300 CI-V async controller.
All tests run without hardware: a FakeSerial with an in-memory RX
buffer stands in for the radio (bus echo + scripted responses).
"""
import asyncio
import threading
import unittest
from typing import Callable, Optional
from unittest.mock import patch

import serial

import backends.ic7300.civ_controller as civ_module
from backends.ic7300.civ_controller import (
    CivController, CivTimeoutError, CivNakError,
    SETMODE_CIV_TRANSCEIVE_ON, SETMODE_CIV_TRANSCEIVE_MK2,
)
from backends.ic7300.civ_codec import (
    build_frame, encode_freq_bcd, encode_level_bcd,
    CONTROLLER_ADDR, RADIO_ADDR,
)
from backends.ic7300.config_ic7300 import MK2_CIV_ADDR


class FakeSerial:
    """In-memory serial port: captures writes, auto-echoes them (CI-V
    bus behaviour), and feeds scripted responder bytes back via read()."""

    def __init__(self):
        self.is_open = True
        # pyserial opens every port with DTR/RTS asserted (SerialBase defaults
        # True) — the controller must clear them right after open.
        self.dtr = True
        self.rts = True
        self.written = bytearray()
        self._rx = bytearray()
        self._cond = threading.Condition()
        self.responder: Optional[Callable[[bytes], Optional[bytes]]] = None
        self.echo = True
        self.fail_writes = False
        self.fail_reads = False

    def write(self, data):
        if self.fail_writes:
            raise serial.SerialException("device gone")
        self.written += data
        if self.echo:
            self.feed(bytes(data))  # simplex CI-V bus echo
        if self.responder is not None:
            resp = self.responder(bytes(data))
            if resp:
                self.feed(resp)
        return len(data)

    def feed(self, data: bytes):
        with self._cond:
            self._rx += data
            self._cond.notify_all()

    def read(self, n=1):
        if self.fail_reads:
            raise serial.SerialException("read: device gone")
        with self._cond:
            if not self._rx:
                self._cond.wait(timeout=0.05)
            out = bytes(self._rx[:n])
            del self._rx[:n]
            return out

    def flush(self):
        pass

    def reset_input_buffer(self):
        with self._cond:
            self._rx.clear()

    def close(self):
        self.is_open = False


def radio_frame(command: int, data: bytes = b"") -> bytes:
    """A frame as the radio sends it: to=controller, from=radio."""
    return build_frame(command, data, to=CONTROLLER_ADDR, from_addr=RADIO_ADDR)


def broadcast_frame(command: int, data: bytes = b"") -> bytes:
    """A transceive broadcast frame (to=0x00)."""
    return build_frame(command, data, to=0x00, from_addr=RADIO_ADDR)


class CivControllerTestBase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeSerial()
        self.ctl = CivController("/dev/fake", query_timeout=0.05)
        with patch("backends.ic7300.civ_controller.serial.Serial",
                   return_value=self.fake):
            ok = await self.ctl.connect()
        self.assertTrue(ok)
        self.assertTrue(self.ctl.connected)

    async def asyncTearDown(self):
        await self.ctl.disconnect()

    def written_frames(self) -> list[bytes]:
        """Split captured writes into individual CI-V frames."""
        frames = []
        buf = bytes(self.fake.written)
        for part in buf.split(b"\xfe\xfe"):
            if part:
                frames.append(b"\xfe\xfe" + part)
        return frames


class ConnectTests(CivControllerTestBase):
    async def test_connect_enables_civ_transceive(self):
        expected = build_frame(SETMODE_CIV_TRANSCEIVE_ON[0],
                               SETMODE_CIV_TRANSCEIVE_ON[1:])
        self.assertIn(expected, self.written_frames())

    async def test_connect_releases_dtr_and_rts(self):
        # pyserial asserts DTR/RTS at open.  An Icom whose menu [Connectors →
        # CI-V] sets USB SEND=RTS (or USB Keying CW/RTTY=DTR/RTS) keys the
        # transmitter off the line alone — no CI-V frame is involved, so the
        # radio is in TX the instant the port opens (2026-12-21 IC-7610
        # field report «接上就发射»).  Both lines must be driven low at open.
        self.assertFalse(self.fake.dtr)
        self.assertFalse(self.fake.rts)

    async def test_custom_mk2_address_keeps_mk2_transceive_item(self):
        # Model identity chooses item 0089 even when the operator changes
        # the MK2 from its factory 0xB6 CI-V address.
        self.fake.written.clear()
        ctl = CivController(
            "/dev/fake",
            civ_addr=0xA2,
            transceive_cmd=SETMODE_CIV_TRANSCEIVE_MK2,
            query_timeout=0.05,
        )
        with patch("backends.ic7300.civ_controller.serial.Serial",
                   return_value=self.fake):
            ok = await ctl.connect()
        self.assertTrue(ok)
        expected = build_frame(
            SETMODE_CIV_TRANSCEIVE_MK2[0],
            SETMODE_CIV_TRANSCEIVE_MK2[1:],
            to=0xA2,
        )
        self.assertIn(expected, bytes(self.fake.written))
        self.assertNotIn(b"\x00\x71", bytes(self.fake.written))
        await ctl.disconnect()

    async def test_regular_model_does_not_infer_mk2_from_address(self):
        self.fake.written.clear()
        ctl = CivController(
            "/dev/fake",
            civ_addr=MK2_CIV_ADDR,
            transceive_cmd=SETMODE_CIV_TRANSCEIVE_ON,
            query_timeout=0.05,
        )
        with patch("backends.ic7300.civ_controller.serial.Serial",
                   return_value=self.fake):
            ok = await ctl.connect()
        self.assertTrue(ok)
        expected = build_frame(
            SETMODE_CIV_TRANSCEIVE_ON[0],
            SETMODE_CIV_TRANSCEIVE_ON[1:],
            to=MK2_CIV_ADDR,
        )
        self.assertIn(expected, bytes(self.fake.written))
        self.assertNotIn(b"\x00\x89", bytes(self.fake.written))
        await ctl.disconnect()


class FrequencyTests(CivControllerTestBase):
    async def test_get_frequency_with_echo_and_broadcast_interleaved(self):
        """Echo frames + a transceive broadcast arriving between request
        and response must not disturb the pending query."""
        seen_broadcasts = []
        self.ctl.set_broadcast_callback(
            lambda field, value: seen_broadcasts.append((field, value)))

        def responder(data: bytes):
            if data == build_frame(0x03):
                # Broadcast first (stale-ish freq), then the real answer.
                return (broadcast_frame(0x00, encode_freq_bcd(7_050_000))
                        + radio_frame(0x03, encode_freq_bcd(14_074_000)))
            return None

        self.fake.responder = responder
        freq = await self.ctl.get_frequency()
        self.assertEqual(freq, 14_074_000)
        # The interleaved broadcast still reached the callback.
        self.assertEqual(seen_broadcasts, [("vfo_a_freq", 7_050_000)])

    async def test_set_frequency_frame_format(self):
        ok = await self.ctl.set_frequency(14_074_000)
        self.assertTrue(ok)
        # 0x00 = "send frequency data".  0x05 (what this asserted until
        # 2026-11-14) is the *read* command: the radio answers nothing and the
        # VFO never moves — measured on the G7250's LAN tunnel.
        self.assertIn(build_frame(0x00, encode_freq_bcd(14_074_000)),
                      self.written_frames())

    async def test_set_frequency_selects_vfo_first(self):
        """A bare `00 <freq>` is dropped while the radio shows a memory channel.

        Measured on the G7250 (2026-11-14): after a memory recall the frequency
        write was ignored and the next poll put the old value back ("调了又跳
        回去"); `07 00` + `00 <freq>` took 4/4.  So the controller selects VFO A
        before every write — idempotent, one extra frame.
        """
        self.assertTrue(await self.ctl.set_frequency(14_074_000))
        frames = self.written_frames()
        vfo = frames.index(build_frame(0x07, b"\x00"))
        freq = frames.index(build_frame(0x00, encode_freq_bcd(14_074_000)))
        self.assertLess(vfo, freq, "07 00 must go out before the frequency write")

    async def test_set_frequency_vfo_b_rejected(self):
        # vfo_b_direct=False: no swap-read-swap emulation.
        self.assertFalse(await self.ctl.set_frequency(7_050_000, vfo="B"))


class PowerCommandTests(CivControllerTestBase):
    def test_power_on_preamble_counts_match_icom_table(self):
        counts = {
            115200: 150,
            57600: 75,
            38400: 50,
            19200: 25,
            9600: 13,
            4800: 7,
        }
        for baud, expected_count in counts.items():
            with self.subTest(baud=baud):
                raw = civ_module.build_power_on_frame(baud, 0x94)
                actual_count = len(raw) - len(raw.lstrip(b"\xfe"))
                self.assertEqual(actual_count, expected_count)
                self.assertTrue(raw.endswith(bytes.fromhex("94 E0 18 01 FD")))

    def test_unknown_baud_uses_standard_frame(self):
        self.assertEqual(
            civ_module.build_power_on_frame(230400, 0x94),
            build_frame(0x18, b"\x01", to=0x94),
        )

    async def test_power_on_writes_documented_preamble(self):
        self.fake.written.clear()
        self.assertTrue(await self.ctl.set_power(True))
        self.assertEqual(
            bytes(self.fake.written),
            civ_module.build_power_on_frame(self.ctl.baudrate, self.ctl.civ_addr),
        )

    async def test_power_off_keeps_standard_frame(self):
        self.fake.written.clear()
        self.assertTrue(await self.ctl.set_power(False))
        self.assertEqual(
            bytes(self.fake.written),
            build_frame(0x18, b"\x00", to=self.ctl.civ_addr),
        )


class ModeTests(CivControllerTestBase):
    async def test_get_mode_decodes_mode_and_fil(self):
        def responder(data: bytes):
            if data == build_frame(0x04):
                return radio_frame(0x04, bytes((0x01, 0x02)))  # USB, FIL2
            return None

        self.fake.responder = responder
        mode = await self.ctl.get_mode()
        self.assertEqual(mode, 0x01)
        self.assertEqual(self.ctl._fil, 2)

    async def test_set_mode_resends_current_fil(self):
        self.ctl._fil = 3
        ok = await self.ctl.set_mode(0x03)  # CW-U
        self.assertTrue(ok)
        # 0x01 = "send mode data" (<mode> <filter>).  0x06 selects a whole VFO
        # mode (freq+mode+filter) and ignores a two-byte payload — measured on
        # the G7250: `06 <mode> <fil>` moved nothing, `01 <mode> <fil>` applied.
        self.assertIn(build_frame(0x01, bytes((0x03, 0x03))),
                      self.written_frames())


class AckTests(CivControllerTestBase):
    async def test_ng_raises_civ_nak(self):
        def responder(data: bytes):
            # Radio answers the mode-set with NG.
            if data.startswith(b"\xfe\xfe") and data[4] == 0x06:
                return radio_frame(0xFA)
            return None

        self.fake.responder = responder
        with self.assertRaises(CivNakError):
            await self.ctl.set_with_ack(0x06, bytes((0x01, 0x01)))

    async def test_ok_resolves_set_with_ack(self):
        def responder(data: bytes):
            if data[4] == 0x16:  # any 0x16 switch set
                return radio_frame(0xFB)
            return None

        self.fake.responder = responder
        self.assertTrue(await self.ctl.set_with_ack(0x16, bytes((0x22, 0x01))))


class TimeoutTests(CivControllerTestBase):
    async def test_timeout_retries_once_then_raises(self):
        self.fake.responder = lambda data: None  # radio stays silent
        before = len(self.fake.written)
        with self.assertRaises(CivTimeoutError):
            await self.ctl.transact(0x03)
        # Exactly two attempts (initial + one retry).
        frame = build_frame(0x03)
        self.assertEqual(bytes(self.fake.written[before:]).count(frame), 2)

    async def test_send_command_returns_none_on_timeout(self):
        """Poll-path parity with the FT-710: no raise, just None."""
        self.fake.responder = lambda data: None
        self.assertIsNone(await self.ctl.get_frequency())


class ScopeDemuxTests(CivControllerTestBase):
    async def test_scope_segment_between_request_and_response(self):
        """0x27 0x00 segments interleaved in a query exchange must land
        on scope_queue while the query still resolves correctly."""
        scope_segment = radio_frame(
            0x27, bytes((0x00, 0x00, 0x01, 0x11)) + b"\x00" * 12)

        def responder(data: bytes):
            if data == build_frame(0x15, bytes((0x02,))):
                return scope_segment + radio_frame(
                    0x15, bytes((0x02,)) + encode_level_bcd(120))
            return None

        self.fake.responder = responder
        smeter = await self.ctl.get_s_meter()
        self.assertEqual(smeter, 120)
        seg = self.ctl.scope_queue.get_nowait()
        self.assertEqual(seg.sequence, 1)
        self.assertEqual(seg.sequence_max, 11)


class ScopeGeometryTests(CivControllerTestBase):
    """`27 15` carries mode + centre + half-span in one frame.

    Measured on the G7250 (2026-11-14): `27 12 <idx>` is only echoed and the
    pushed waveform's geometry never moves, while `27 15 00 <centre> <half>`
    changed it immediately.  A partial frame (no mode/centre) is mis-parsed by
    the radio, which is why the UI showed a span the radio had not taken.
    """

    async def test_span_write_sends_the_whole_geometry(self):
        self.ctl._last_freq_hz = 14_074_000
        self.assertTrue(await self.ctl.set_scope_span(5))   # ±100 kHz
        self.assertIn(
            build_frame(0x27, bytes((0x15, 0x00))
                        + encode_freq_bcd(14_074_000)
                        + encode_freq_bcd(100_000)),
            self.written_frames())

    async def test_mode_write_keeps_the_span(self):
        self.ctl._last_freq_hz = 7_050_000
        self.assertTrue(await self.ctl.set_scope_span(3))   # ±25 kHz
        self.assertTrue(await self.ctl.set_scope_mode(1))   # fixed
        self.assertIn(
            build_frame(0x27, bytes((0x15, 0x01))
                        + encode_freq_bcd(7_050_000)
                        + encode_freq_bcd(25_000)),
            self.written_frames())

    async def test_span_write_without_a_centre_is_refused(self):
        self.ctl._last_freq_hz = 0
        self.assertFalse(await self.ctl.set_scope_span(5))


class PendingFifoTests(CivControllerTestBase):
    async def test_same_key_pending_futures_resolve_in_order(self):
        loop = asyncio.get_running_loop()
        key = (0x15, 0x02)
        fut1 = self.ctl._register_pending(key)
        fut2 = self.ctl._register_pending(key)
        self.fake.feed(radio_frame(0x15, bytes((0x02,)) + encode_level_bcd(10)))
        self.fake.feed(radio_frame(0x15, bytes((0x02,)) + encode_level_bcd(200)))
        r1 = await asyncio.wait_for(fut1, 1.0)
        r2 = await asyncio.wait_for(fut2, 1.0)
        from backends.ic7300.civ_codec import decode_level_bcd
        self.assertEqual(decode_level_bcd(r1.data[1:]), 10)
        self.assertEqual(decode_level_bcd(r2.data[1:]), 200)
        self.assertNotIn(key, self.ctl._pending)
        self.assertIs(loop, asyncio.get_running_loop())


class FatalErrorTests(CivControllerTestBase):
    async def test_fatal_write_error_flips_connected_false(self):
        self.fake.fail_writes = True
        ok = await self.ctl.send_set_command(bytes((0x05,)) + encode_freq_bcd(1))
        self.assertFalse(ok)
        self.assertFalse(self.ctl.connected)

    async def test_fatal_read_error_flips_connected_false(self):
        self.fake.fail_reads = True
        for _ in range(50):
            await asyncio.sleep(0.02)
            if not self.ctl.connected:
                break
        self.assertFalse(self.ctl.connected)


class PriorityTests(CivControllerTestBase):
    async def test_set_ptt_uses_priority_path(self):
        ok = await self.ctl.set_ptt(True)
        self.assertTrue(ok)
        self.assertIn(build_frame(0x1C, bytes((0x00, 0x01))),
                      self.written_frames())
        # The preemption flag is cleared after the priority write.
        self.assertFalse(self.ctl._cancel_polls.is_set())

    async def test_send_command_yields_when_polls_cancelled(self):
        self.ctl._cancel_polls.set()
        try:
            self.assertIsNone(await self.ctl.send_command(0x03))
        finally:
            self.ctl._cancel_polls.clear()


class ConnectFailureDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    """连不上时要把「为什么」写进日志 —— 空端口要在日志里点名。

    2026-10-26 现场（包 20261026-194408-16d0）：`MRRC_SERIAL_PORT` 生效值为空，
    日志只有 `Opening CI-V port  at 115200 baud` 与
    `Failed to connect to : [Errno 2] could not open port : ...: ''` —— 端口名是空的，
    看上去像日志缺字，不像「配置里没有端口」。同一份日志里 FT-710 后端会打印
    「Available serial ports: …」，IC-7300 这一侧什么都不打，于是那台盒子上到底有
    没有 /dev/ttyACM0 谁也看不出来。
    """

    async def test_an_empty_port_is_named_in_the_log(self):
        ctl = CivController("", query_timeout=0.05)
        with self.assertLogs("ic7300.civ", level="ERROR") as logs:
            with patch("backends.ic7300.civ_controller.serial.Serial",
                       side_effect=serial.SerialException("could not open port")):
                ok = await ctl.connect()
        self.assertFalse(ok)
        text = "\n".join(logs.output)
        self.assertIn("MRRC_SERIAL_PORT", text)
        self.assertIn("Available serial ports", text)

    async def test_the_port_list_is_printed_once_per_outage(self):
        ctl = CivController("/dev/nope", query_timeout=0.05)
        with self.assertLogs("ic7300.civ", level="DEBUG") as logs:
            for _ in range(3):
                with patch("backends.ic7300.civ_controller.serial.Serial",
                           side_effect=serial.SerialException("nope")):
                    await ctl.connect()
        hits = [line for line in logs.output if "Available serial ports" in line]
        self.assertEqual(len(hits), 1, "反复失败不能把日志刷满（桥会一天掉 30 次）")


class CivControllerProfileTests(unittest.IsolatedAsyncioTestCase):
    """Profile-supplied address / queue / attenuator steps (task 4)."""

    def test_default_construction_matches_legacy_behaviour(self):
        civ = CivController("/dev/null")
        self.assertEqual(civ.civ_addr, 0x94)
        self.assertEqual(civ._att_steps, (0, 20))
        self.assertEqual(civ._model, "IC-7300")
        self.assertEqual(civ.scope_queue.maxsize, 44)   # 4 x 11 segments

    def test_profile_supplies_address_transceive_and_queue(self):
        from backends.ic7300.civ_profiles import PROFILES
        profile = PROFILES["ic7760"]
        civ = CivController("/dev/null", 115200, civ_addr=profile.civ_addr,
                            transceive_cmd=profile.transceive_cmd,
                            profile=profile, att_steps=profile.att_steps)
        self.assertEqual(civ.civ_addr, 0xB2)
        self.assertEqual(civ.scope_queue.maxsize, 60)   # 4 x 15 segments
        self.assertEqual(civ._att_steps[-1], 45)
        self.assertIn("IC-7760", civ._model)

    def test_explicit_kwargs_beat_profile(self):
        from backends.ic7300.civ_profiles import PROFILES
        civ = CivController("/dev/null", 115200, civ_addr=0x99,
                            profile=PROFILES["ic7300"])
        self.assertEqual(civ.civ_addr, 0x99)

    async def test_set_attenuator_writes_db_from_profile_steps(self):
        from backends.ic7300.civ_profiles import PROFILES
        civ = CivController("/dev/null", 115200,
                            att_steps=PROFILES["ic7760"].att_steps)
        sent = []

        async def fake_send(cmd):
            sent.append(cmd)
            return True

        civ.send_set_command = fake_send
        self.assertTrue(await civ.set_attenuator(0))
        self.assertTrue(await civ.set_attenuator(5))
        self.assertFalse(await civ.set_attenuator(16))   # out of range
        # Wire bytes are packed BCD: 0 dB -> 0x00, 15 dB -> 0x15.
        self.assertEqual(sent, [bytes((0x11, 0x00)), bytes((0x11, 0x15))])

    async def test_set_attenuator_legacy_steps_unchanged(self):
        civ = CivController("/dev/null")
        sent = []

        async def fake_send(cmd):
            sent.append(cmd)
            return True

        civ.send_set_command = fake_send
        self.assertTrue(await civ.set_attenuator(1))
        self.assertFalse(await civ.set_attenuator(2))
        # 20 dB is BCD 0x20 on the wire (not decimal 20 = 0x14) — the
        # IC-7300MK2 CI-V reference documents "00/20" and wfview encodes
        # this byte with its BCD helpers.
        self.assertEqual(sent, [bytes((0x11, 0x20))])

    async def test_get_attenuator_returns_index_for_3db_steps(self):
        from backends.ic7300.civ_profiles import PROFILES
        civ = CivController("/dev/null", 115200,
                            att_steps=PROFILES["ic7760"].att_steps)

        async def fake_query(command, sub=None, timeout=None):
            return bytes((0x15,))          # BCD 15 dB

        civ._query_data = fake_query
        self.assertEqual(await civ._get_attenuator(), 5)

    async def test_get_attenuator_legacy_and_unknown_values(self):
        civ = CivController("/dev/null")

        async def fake_query(command, sub=None, timeout=None):
            return bytes((0x20,))          # BCD 20 dB -> index 1

        civ._query_data = fake_query
        self.assertEqual(await civ._get_attenuator(), 1)

        async def fake_unknown(command, sub=None, timeout=None):
            return bytes((0x07,))          # not a step -> index 0 (off)

        civ._query_data = fake_unknown
        self.assertEqual(await civ._get_attenuator(), 0)

    async def test_get_model_id_reads_19_00(self):
        civ = CivController("/dev/null")
        seen = []

        async def fake_query(command, sub=None, timeout=None):
            seen.append((command, sub))
            return bytes((0xB2,))

        civ._query_data = fake_query
        self.assertEqual(await civ.get_model_id(), bytes((0xB2,)))
        self.assertEqual(seen, [(0x19, 0x00)])

    async def test_get_model_id_none_when_radio_does_not_answer(self):
        civ = CivController("/dev/null")

        async def fake_query(command, sub=None, timeout=None):
            return None

        civ._query_data = fake_query
        self.assertIsNone(await civ.get_model_id())

    async def test_get_model_id_none_when_reply_is_empty(self):
        civ = CivController("/dev/null")

        async def fake_query(command, sub=None, timeout=None):
            return b""

        civ._query_data = fake_query
        self.assertIsNone(await civ.get_model_id())


class LevelReadbackTests(CivControllerTestBase):
    """NB/NR level read-back on the Icom CI-V family.

    Field, 2026-12-19 (IC-705 feedback PDF): dragging the NR/NB level sliders
    on an IC-705 answered ``'CivController' object has no attribute
    'get_nr_level'`` / ``'get_nb_level'``.  The write itself was
    fire-and-forget and had landed; the post-write read-back (which the
    server uses to catch a rejected width) blew up and the UI showed an error.
    """

    @staticmethod
    def _responder(nb_raw: int, nr_raw: int):
        def responder(data: bytes):
            if len(data) > 5 and data[2] != 0xE0 and data[4] == 0x14:
                sub = data[5]
                if sub == 0x12:
                    return radio_frame(0x14, bytes((0x12,)) + encode_level_bcd(nb_raw))
                if sub == 0x06:
                    return radio_frame(0x14, bytes((0x06,)) + encode_level_bcd(nr_raw))
            return None
        return responder

    async def test_set_nb_level_writes_the_95_scale_and_reads_back_0_10(self):
        self.fake.responder = self._responder(nb_raw=102, nr_raw=0)
        self.assertTrue(await self.ctl.set_nb_level(4))
        self.assertIn(
            build_frame(0x14, bytes((0x12,)) + encode_level_bcd(102)),
            self.written_frames())
        self.assertEqual(await self.ctl.get_nb_level(), 4)

    async def test_set_nr_level_writes_the_15_scale_and_reads_back_1_15(self):
        self.fake.responder = self._responder(nb_raw=0, nr_raw=136)
        self.assertTrue(await self.ctl.set_nr_level(8))
        self.assertIn(
            build_frame(0x14, bytes((0x06,)) + encode_level_bcd(136)),
            self.written_frames())
        self.assertEqual(await self.ctl.get_nr_level(), 8)

    async def test_every_ui_level_round_trips_exactly(self):
        for level in range(0, 11):
            raw = round(level * 255 / 10)
            self.fake.responder = self._responder(nb_raw=raw, nr_raw=raw)
            self.assertEqual(await self.ctl.get_nb_level(), level, f"NB {level}")
        for level in range(1, 16):
            raw = round(level * 255 / 15)
            self.fake.responder = self._responder(nb_raw=0, nr_raw=raw)
            self.assertEqual(await self.ctl.get_nr_level(), level, f"NR {level}")

    async def test_reader_returns_none_when_the_radio_stays_silent(self):
        self.ctl.query_timeout = 0.02
        self.fake.responder = lambda data: None
        self.assertIsNone(await self.ctl.get_nb_level())
        self.assertIsNone(await self.ctl.get_nr_level())


class ModeCacheTests(CivControllerTestBase):
    """set_filter_width uses the cached mode instead of a fresh 0x04 query.

    The FT8 mode switch calls set_mode(USB) and immediately
    set_filter_width(3000 Hz) -> FIL1.  On a CI-V bus busy with scope data an
    extra mode query could time out, and the whole FT8 switch failed with
    "set_filter_width(3000 Hz) refused" / 500 mode_switch_failed.
    """

    async def test_set_filter_width_uses_the_mode_set_mode_just_wrote(self):
        self.assertTrue(await self.ctl.set_mode(0x01))       # USB
        self.fake.written.clear()
        self.assertTrue(await self.ctl.set_filter_width(2))  # FIL2
        frames = self.written_frames()
        self.assertIn(build_frame(0x01, bytes((0x01, 0x02))), frames)
        self.assertNotIn(build_frame(0x04), frames)

    async def test_query_when_unknown_then_cached(self):
        def responder(data: bytes):
            if data == build_frame(0x04):
                # Newer radios answer [mode, data flag, filter].
                return radio_frame(0x04, bytes((0x01, 0x00, 0x02)))
            return None

        self.fake.responder = responder
        self.assertTrue(await self.ctl.set_filter_width(3))
        self.assertEqual(self.ctl._last_mode, 0x01)
        self.assertEqual(self.ctl._fil, 3)
        self.assertIn(build_frame(0x01, bytes((0x01, 0x03))),
                      self.written_frames())
        self.fake.written.clear()
        self.assertTrue(await self.ctl.set_filter_width(1))
        self.assertNotIn(build_frame(0x04), self.written_frames())

    async def test_get_mode_reads_the_filter_from_the_last_byte(self):
        def responder(data: bytes):
            if data == build_frame(0x04):
                return radio_frame(0x04, bytes((0x01, 0x01, 0x01)))
            return None

        self.fake.responder = responder
        # [mode=USB, data_flag=1, filter=FIL1] — the data flag is not a FIL.
        self.assertEqual(await self.ctl.get_mode(), 0x01)
        self.assertEqual(self.ctl._fil, 1)

    async def test_mode_broadcast_with_data_flag_reads_filter_last(self):
        seen = []
        self.ctl.set_broadcast_callback(lambda f, v: seen.append((f, v)))
        self.fake.feed(broadcast_frame(0x01, bytes((0x01, 0x00, 0x02))))
        await asyncio.sleep(0.05)
        self.assertEqual(self.ctl._fil, 2)
        self.assertEqual(self.ctl._last_mode, 0x01)
        self.assertIn(("filter_width", 2), seen)
        self.assertIn(("mode", 0x01), seen)


if __name__ == "__main__":
    unittest.main()
