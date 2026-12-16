"""协谷 G90 后端（无真机）。

三件事在这里被钉住：

- **两个 wire form 是画像数据**：G90 的衰减器是开关（`11 01/00`）、设模式
  必须走 `26 <vfo> <mode> <data> <filter>`；其余 CI-V 机型的字节**一个不变**
  （默认值必须逐字节保持旧行为，否则这一轮就是在改 9 台已验证的机器）。
- **data 模式是功能前提**：G90 只有 data 模式下才把 ACC LINE IN 当发射输入，
  普通 USB 模式下电脑送去的音频不发射 —— 症状是「有载波、没声音」。
- **失败要说出来**：地址探测全不应答、固件没有 `0x26` 各有一条点名日志。

硬件无关：控制器用假 `send_set_command`，地址探测用假控制器。
"""
import asyncio
import unittest
from unittest import mock

import config
from backends import create_backend, known_models, model_verification
from backends.ic7300.civ_controller import CivController
from backends.ic7300.civ_profiles import CivModelProfile, MeterCal
from backends.xiegu import xiegu_profiles
from backends.xiegu.backend import G90Backend


def _profile(**kw) -> CivModelProfile:
    """A minimal CI-V profile; keyword arguments carry the wire-form flags."""
    base = dict(model_key="probe", display_name="Probe", source="test",
                civ_addr=0x70, transceive_item=b"")
    base.update(kw)
    return CivModelProfile(**base)


class WireFormTests(unittest.IsolatedAsyncioTestCase):
    """画像字段决定字节形状；默认值 = 旧行为。"""

    async def _capture(self, profile, **kwargs):
        civ = CivController("/dev/null", 19200, civ_addr=profile.civ_addr,
                            profile=profile, att_steps=profile.att_steps,
                            **kwargs)
        sent = []

        async def _send(cmd):
            sent.append(bytes(cmd) if not isinstance(cmd, int)
                        else bytes((cmd,)))
            return True

        civ.send_set_command = _send
        return civ, sent

    async def test_mode_set_with_data_carries_the_flag_only_on_ssb(self):
        prof = _profile(mode_set_with_data=True, ssb_data_mode=True)
        civ, sent = await self._capture(prof)
        await civ.set_mode(0x01)                      # USB ⇒ USB-D
        self.assertEqual(sent[-1], bytes((0x26, 0x00, 0x01, 0x01, civ._fil)))
        await civ.set_mode(0x00)                      # LSB ⇒ LSB-D
        self.assertEqual(sent[-1], bytes((0x26, 0x00, 0x00, 0x01, civ._fil)))
        await civ.set_mode(0x03)                      # CW 不带 data 位
        self.assertEqual(sent[-1], bytes((0x26, 0x00, 0x03, 0x00, civ._fil)))

    async def test_filter_change_keeps_the_data_mode(self):
        """`06` 会把电台踢出 data 模式，所以选滤波也必须走 26。"""
        prof = _profile(mode_set_with_data=True, ssb_data_mode=True)
        civ, sent = await self._capture(prof)
        civ.get_mode = mock.AsyncMock(return_value=0x01)
        await civ.set_filter_width(2)
        self.assertEqual(sent[-1], bytes((0x26, 0x00, 0x01, 0x01, 0x02)))

    async def test_attenuator_on_off_form(self):
        prof = _profile(att_is_on_off=True, att_steps=(0, 12))
        civ, sent = await self._capture(prof)
        await civ.set_attenuator(1)
        self.assertEqual(sent[-1], bytes((0x11, 0x01)))
        await civ.set_attenuator(0)
        self.assertEqual(sent[-1], bytes((0x11, 0x00)))
        # 读回也是开关：0x01 ⇒ index 1，不能按 dB 值去查表。
        civ._query_data = mock.AsyncMock(return_value=bytes((0x01,)))
        self.assertEqual(await civ._get_attenuator(), 1)

    async def test_ic7300_bytes_are_unchanged(self):
        """回归钉子：默认画像必须逐字节等于改动前。"""
        from backends.ic7300.civ_profiles import PROFILES as IC
        civ, sent = await self._capture(IC["ic7300"])
        await civ.set_mode(0x01)
        self.assertEqual(sent[-1], bytes((0x01, 0x01, civ._fil)))
        await civ.set_attenuator(1)
        self.assertEqual(sent[-1], bytes((0x11, 0x20)))

    async def test_a_radio_without_0x26_falls_back_to_0x06(self):
        prof = _profile(mode_set_with_data=True, ssb_data_mode=True)
        civ, sent = await self._capture(prof)
        civ._mode_with_data_ok = False
        await civ.set_mode(0x01)
        self.assertEqual(sent[-1], bytes((0x01, 0x01, civ._fil)))

    async def test_the_probe_caches_and_warns_once(self):
        prof = _profile(mode_set_with_data=True)
        civ, _sent = await self._capture(prof)
        civ._connected = True
        civ._ser = object()
        civ.transact = mock.AsyncMock(side_effect=RuntimeError("NG"))
        with self.assertLogs("ic7300.civ", level="WARNING") as logs:
            self.assertFalse(await civ._probe_mode_with_data())
            self.assertFalse(await civ._probe_mode_with_data())
        self.assertEqual(len([l for l in logs.output if "0x26" in l]), 1, logs.output)
        # 探测过就不再发：第二次调用直接吃缓存。
        self.assertEqual(civ.transact.await_count, 1)

    async def test_probe_is_skipped_while_disconnected(self):
        civ, _sent = await self._capture(_profile(mode_set_with_data=True))
        self.assertIsNone(await civ._probe_mode_with_data())
        self.assertIsNone(civ._mode_with_data_ok)


class G90ProfileTests(unittest.TestCase):
    def test_registered_and_reachable(self):
        self.assertIn("g90", known_models())
        self.assertEqual(model_verification()["g90"]["name"], "Xiegu G90")
        self.assertFalse(model_verification()["g90"]["verified"])

    def test_wire_facts(self):
        p = xiegu_profiles.get_profile("g90")
        self.assertEqual(p.civ_addr, 0x70)
        # 三个都有出处：0x70 实测、0x88 Hamlib 默认、0xA4 手册自己的前导码
        self.assertEqual(p.civ_addr_candidates, (0x70, 0x88, 0xA4))
        self.assertEqual(p.query_timeout_s, 1.0)
        self.assertTrue(p.att_is_on_off)
        self.assertTrue(p.mode_set_with_data)
        # data 位现在由模式号自己带（0x100|reg），不再全局强开
        self.assertFalse(p.ssb_data_mode)
        # 没有文档的 1A 05 项：空载荷让控制器跳过 Transceive，而不是猜一个。
        self.assertEqual(p.transceive_item, b"")

    def test_bands_and_modes_match_the_radio(self):
        p = xiegu_profiles.get_profile("g90")
        names = [b["name"] for b in p.bands]
        self.assertEqual(names[0], "160m")
        self.assertEqual(names[-1], "10m")
        for absent in ("6m", "4m", "2m", "70cm"):
            self.assertNotIn(absent, names)
        self.assertEqual(set(p.mode_num_to_name.values()),
                         {"LSB", "USB", "LSB-D", "USB-D", "AM", "CW-U", "CW-L", "FM"})
        # 手册 Table 3 的八行：0x00/0x01 配 data=0 是普通 SSB，配 data=1 是 -D
        from backends.ic7300.civ_codec import MODE_DATA_FLAG
        self.assertEqual(p.mode_name_to_num["LSB"], 0x00)
        self.assertEqual(p.mode_name_to_num["LSB-D"], MODE_DATA_FLAG | 0x00)
        self.assertEqual(p.mode_name_to_num["USB"], 0x01)
        self.assertEqual(p.mode_name_to_num["USB-D"], MODE_DATA_FLAG | 0x01)
        # -D 档也要有自己的滤波宽度，否则 UI 按名字查表会空
        for name in ("LSB-D", "USB-D"):
            self.assertEqual(p.fil_default_widths_hz[name],
                             p.fil_default_widths_hz[name[:-2]])

    def test_rated_power_and_s_meter_curve(self):
        p = xiegu_profiles.get_profile("g90")
        self.assertEqual(p.meter_cal.rated_power_w, 20.0)
        # Hamlib 给这台机器的是 X108G 那条 14 点曲线，不是 IC-7300 的 7 点表。
        self.assertEqual(len(p.meter_cal.s_meter), 14)
        self.assertEqual(p.meter_cal.s_meter[0], (0, -54.0))

    def test_the_fallback_mode_form_is_the_manual_preferred_06(self):
        """G90 扩展手册 0x06 行：「06 preferred over 01 as it updates the
        displayed mode on the radio」—— 老固件回落要用 06，不是 Icom 家族的 01。"""
        p = xiegu_profiles.get_profile("g90")
        self.assertEqual(p.fallback_mode_set_cmd, 0x06)
        from backends.ic7300.civ_profiles import PROFILES as IC
        self.assertEqual(IC["ic7300"].fallback_mode_set_cmd, 0x01)

    def test_power_is_not_a_meter_this_radio_has(self):
        """手册：15 11 恒回 255/000 —— 经 20 W 曲线就是恒定的 20.0 W 假读数。"""
        p = xiegu_profiles.get_profile("g90")
        self.assertNotIn("power", p.unverified_meters)
        self.assertIn("swr", p.unverified_meters)

    def test_default_baud_is_19200(self):
        self.assertEqual(config.default_baud_for("g90"), 19200)


class G90CapabilityTests(unittest.TestCase):
    def _backend(self) -> G90Backend:
        backend = create_backend("g90", "/dev/null")
        assert isinstance(backend, G90Backend)
        return backend

    def test_no_spectrum_means_the_s_meter_synthesiser(self):
        caps = self._backend().capabilities
        self.assertEqual(caps.scope_type, "none")
        self.assertEqual(caps.default_baud, 19200)

    def test_honest_capability_flags(self):
        caps = self._backend().capabilities
        self.assertFalse(caps.has_noise_reduction)
        self.assertFalse(caps.has_auto_notch)
        self.assertFalse(caps.has_radio_power)
        self.assertFalse(caps.has_mic_gain)
        self.assertFalse(caps.has_vfo_b)
        self.assertFalse(caps.has_split)
        self.assertTrue(caps.has_atu)
        self.assertEqual(caps.tune_via, "atu")
        self.assertEqual(caps.att_steps, (0, 12))
        self.assertEqual(tuple(caps.preamp_steps), ("OFF", "AMP"))

    def test_only_swr_is_a_tx_meter(self):
        fields = [f for _label, f, _g in self._backend().tx_meter_items()]
        self.assertEqual(fields, ["swr_meter"])
        slow = [k for k, _g in self._backend().slow_poll_items()]
        self.assertNotIn("mic_gain", slow)
        self.assertIn("squelch", slow)

    def test_unsupported_commands_are_not_polled(self):
        fields = [f for f, _ in self._backend().settings_poll_items()]
        self.assertNotIn("noise_reduction", fields)
        self.assertNotIn("scope_on", fields)
        for present in ("filter_width", "attenuator", "preamp", "rf_power"):
            self.assertIn(present, fields)

    def test_ui_modes_offer_plain_and_data_ssb(self):
        """面板/网页都能选：USB、USB-D、LSB、LSB-D，且没有 RTTY。"""
        self.assertEqual(self._backend().ui_modes,
                         ["LSB", "LSB-D", "USB", "USB-D", "CW-U", "CW-L", "AM", "FM"])

    def test_unverified_model_is_tx_gated(self):
        backend = self._backend()
        self.assertFalse(backend.capabilities.verified)
        self.assertTrue(backend.capabilities.tx_gated)

    def test_refused_ptt_never_writes(self):
        backend = self._backend()
        backend._civ.send_set_command = mock.AsyncMock(return_value=True)
        with mock.patch.object(config, "ALLOW_UNVERIFIED_TX", False, create=True):
            self.assertFalse(asyncio.run(backend.set_ptt(True)))
        backend._civ.send_set_command.assert_not_called()

    def test_the_controller_gets_the_profile_timeout(self):
        self.assertEqual(self._backend()._civ.query_timeout, 1.0)


def _attempted() -> list:
    """Which addresses were actually opened (not merely constructed)."""
    return [c.civ_addr for c in _FakeController.instances if c.connect_calls]


class StartupWarningTests(unittest.TestCase):
    def test_the_g90_is_pointed_at_the_civ_self_check(self):
        """没有 0x27 不等于不是 CI-V 机器。

        启动警告按 transport 选工具；曾经只看 `scope_type`，于是无频谱的 CI-V
        机型会被指去 `_diag_yaesu.py` —— 那是 Yaesu ASCII CAT，发给 G90 只会得到沉默。
        """
        import server
        caps = create_backend("g90", "/dev/null").capabilities
        self.assertEqual(server.diag_tool_for(caps), "_diag_civ.py")

    def test_the_yaesu_family_still_gets_its_own_tool(self):
        import server
        caps = create_backend("ft891", "/dev/null").capabilities
        self.assertEqual(server.diag_tool_for(caps), "_diag_yaesu.py")


class _FakeController:
    """CivController 的替身：记住地址，按需应答频率读取。"""

    instances: list = []
    answering_addr = None

    def __init__(self, port, baudrate, civ_addr, **kwargs):
        self.port, self.baudrate, self.civ_addr = port, baudrate, civ_addr
        self.kwargs = kwargs
        self.connected = False
        self.connect_calls = 0
        _FakeController.instances.append(self)

    async def connect(self):
        self.connected = True
        self.connect_calls += 1
        return True

    async def disconnect(self):
        self.connected = False

    async def get_frequency(self, vfo="A", timeout=None):
        if self.civ_addr == _FakeController.answering_addr:
            return 7_074_000
        raise TimeoutError("no answer")


class G90AddressProbeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        _FakeController.instances = []
        self._real = G90Backend.__dict__.get("_make_controller")
        G90Backend._make_controller = (
            lambda self, addr: _FakeController(self._port, self._baud, addr))

    def tearDown(self):
        if self._real is None:
            del G90Backend._make_controller
        else:                                              # pragma: no cover
            G90Backend._make_controller = self._real

    async def test_the_manual_default_is_probed_first(self):
        _FakeController.answering_addr = 0x70
        backend = create_backend("g90", "/dev/null")
        self.assertTrue(await backend.connect())
        self.assertEqual(backend.resolved_civ_addr, 0x70)
        self.assertEqual(_attempted(), [0x70])

    async def test_the_hamlib_default_is_the_second_candidate(self):
        _FakeController.answering_addr = 0x88
        backend = create_backend("g90", "/dev/null")
        self.assertTrue(await backend.connect())
        self.assertEqual(_attempted(), [0x70, 0x88])
        self.assertFalse(_FakeController.instances[0].connected)

    async def test_no_answer_names_the_cat_jack(self):
        _FakeController.answering_addr = None
        backend = create_backend("g90", "/dev/null")
        with self.assertLogs("xiegu.backend", level="ERROR") as logs:
            self.assertFalse(await backend.connect())
        text = "\n".join(logs.output)
        self.assertIn("0x70", text)
        self.assertIn("0x88", text)
        # 上手第一坑：CAT 在显示屏单元那个 IO 口，后背那个不带 CAT。
        self.assertIn("display unit", text)

    async def test_pinned_address_is_the_only_attempt(self):
        _FakeController.answering_addr = 0x88
        with mock.patch.object(config, "G90_CIV_ADDR", "0x88"):
            backend = create_backend("g90", "/dev/null")
            self.assertTrue(await backend.connect())
        self.assertEqual(_attempted(), [0x88])


class _FakeG90Radio:
    """Simulated G90: the documented CI-V subset, in memory.

    Every reply shape comes from the vendor manual's CAT tables (0x03/0x04
    frequency+mode, 0x15 02/11/12 meters, 0x11 attenuator switch, 0x16 02
    preamp, 0x26 mode+data+filter, 0x1C 00 PTT / 0x1C 01 ATU).  The point of
    the exercise is the wire, not the simulation: driving the real
    ``CivController`` through a byte pipe is what catches "the probe asked the
    wrong thing" or "the reply key never matched".
    """

    ADDR = 0x70

    def __init__(self, *, supports_26=True):
        from backends.ic7300.civ_codec import build_frame, encode_freq_bcd
        self._build = build_frame
        self._encode_freq = encode_freq_bcd
        self.supports_26 = supports_26
        self.freq = 7_074_000
        self.mode = 0x01
        self.data_mode = 0x00
        self.fil = 1
        self.att = 0
        self.preamp = 0
        self.ptt = 0
        self.tuner = 0
        self.toggle_tuner_quirk = True
        self.s_meter_raw = 120          # → "S9" on the X108G curve
        self.po_raw = 50
        self.swr_raw = 12
        #: Every frame the radio received, as (command, data).
        self.writes: list = []

    # ── Wire ───────────────────────────────────────────────────────
    def _bcd(self, value: int) -> bytes:
        if value < 100:
            return bytes((int(f"{value:02d}", 16),))
        return bytes((value // 100, int(f"{value % 100:02d}", 16)))

    def handle(self, frame: bytes) -> list:
        body = frame[2:]            # preamble is 2 bytes: then to, from, cmd
        cmd, data = body[2], body[3:-1]
        self.writes.append((cmd, data))
        reply = self._reply(cmd, data)
        if reply is None:
            return []
        return [self._build(reply[0], reply[1], to=0xE0, from_addr=self.ADDR)]

    def _reply(self, cmd: int, data: bytes):
        if cmd == 0x03:
            return 0x03, self._encode_freq(self.freq)
        if cmd == 0x04:
            return 0x04, bytes((self.mode, self.fil))
        if cmd == 0x15 and data[:1] == b"\x02":
            return 0x15, b"\x02" + self._bcd(self.s_meter_raw)
        if cmd == 0x15 and data[:1] == b"\x11":
            return 0x15, b"\x11" + self._bcd(self.po_raw)
        if cmd == 0x15 and data[:1] == b"\x12":
            return 0x15, b"\x12" + self._bcd(self.swr_raw)
        if cmd == 0x14 and data[:1] == b"\x0a":
            return 0x14, b"\x0a" + self._bcd(128)
        if cmd == 0x11:
            if len(data) == 0:
                return 0x11, bytes((self.att,))
            self.att = 1 if data[0] else 0
            return None
        if cmd == 0x16 and data[:1] == b"\x02":
            if len(data) > 1:                       # set 16 02 <0/1>
                self.preamp = data[1]
                return None
            return 0x16, b"\x02" + bytes((self.preamp,))
        if cmd == 0x26:
            if not self.supports_26:
                return None
            if len(data) == 1:                          # read: 26 <vfo>
                return 0x26, bytes((data[0], self.mode, self.data_mode, self.fil))
            self.mode, self.data_mode, self.fil = data[1], data[2], data[3]
            return None
        if cmd in (0x01, 0x06):                         # plain mode set
            self.mode, self.fil = data[0], data[1]
            self.data_mode = 0x00
            return None
        if cmd == 0x1C and data[:1] == b"\x00":
            self.ptt = data[1] if len(data) > 1 else self.ptt
            return None
        if cmd == 0x1C and data[:1] == b"\x01":
            if len(data) == 1:                          # read: 1C 01
                return 0x1C, bytes((0x01, self.tuner))
            # The G90 manual: a write TOGGLES the ATU state when the value
            # already matches ("otherwise this will toggle the state").
            if self.tuner == 2 or not self.toggle_tuner_quirk:
                self.tuner = data[1]
            else:
                self.tuner = 1 - self.tuner
            return None
        return None


class _LoopbackTransport:
    """The serial-port shape ``CivController`` reads and writes."""

    def __init__(self, radio: _FakeG90Radio):
        import threading
        self._radio = radio
        self._out = bytearray()
        self._lock = threading.Lock()

    def open(self):
        pass

    @property
    def is_open(self) -> bool:
        return True

    def flush(self):
        pass

    def reset_input_buffer(self):
        with self._lock:
            self._out.clear()

    def write(self, data: bytes) -> int:
        for reply in self._radio.handle(bytes(data)):
            with self._lock:
                self._out.extend(reply)
        return len(data)

    def read(self, n: int) -> bytes:
        import time
        deadline = time.monotonic() + 0.02
        while time.monotonic() < deadline:
            with self._lock:
                if self._out:
                    chunk = bytes(self._out[:n])
                    del self._out[:n]
                    return chunk
            time.sleep(0.002)
        return b""

    def close(self):
        pass


class SimulatedRadioTests(unittest.IsolatedAsyncioTestCase):
    """End-to-end over a byte pipe: the whole G90 path, offline."""

    async def _connected(self, *, supports_26=True, timeout=0.3):
        from backends.ic7300.civ_profiles import PROFILES as _  # noqa: F401
        radio = _FakeG90Radio(supports_26=supports_26)
        transport = _LoopbackTransport(radio)
        profile = xiegu_profiles.get_profile("g90")
        civ = CivController("sim", 19200, civ_addr=_FakeG90Radio.ADDR,
                            transceive_cmd=profile.transceive_cmd,
                            profile=profile, att_steps=profile.att_steps,
                            query_timeout=timeout, transport=transport)
        self.assertTrue(await civ.connect())
        return radio, civ

    async def test_connect_sends_no_guessed_transceive_item(self):
        """`transceive_item=b""` 的意思是「不发」，不是「发 1A 05 01」。"""
        radio, civ = await self._connected()
        try:
            self.assertEqual([w for w in radio.writes if w[0] == 0x1A], [])
        finally:
            await civ.disconnect()

    async def test_the_probe_asks_the_right_question(self):
        radio, civ = await self._connected()
        try:
            self.assertTrue(civ._mode_with_data_ok)
            self.assertIn((0x26, b"\x00"), radio.writes)
        finally:
            await civ.disconnect()

    async def test_mode_and_filter_keep_the_data_flag(self):
        radio, civ = await self._connected()
        try:
            from backends.ic7300.civ_codec import MODE_DATA_FLAG
            usb_d = MODE_DATA_FLAG | 0x01
            await civ.set_mode(usb_d)
            self.assertEqual(radio.writes[-1], (0x26, bytes((0x00, 0x01, 0x01, 1))))
            self.assertEqual((radio.mode, radio.data_mode), (0x01, 0x01))
            await civ.set_filter_width(2)
            self.assertEqual(radio.writes[-1], (0x26, bytes((0x00, 0x01, 0x01, 2))))
            self.assertEqual((radio.data_mode, radio.fil), (0x01, 2))
            await civ.set_mode(0x03)                     # CW 不带 data 位
            self.assertEqual(radio.writes[-1], (0x26, bytes((0x00, 0x03, 0x00, 2))))
            # 普通 USB 现在也走得到：data=0，不是 -D
            await civ.set_mode(0x01)
            self.assertEqual(radio.writes[-1], (0x26, bytes((0x00, 0x01, 0x00, 2))))
            self.assertEqual(radio.data_mode, 0x00)
            # 读回带 data 位：USB-D 回来还是 USB-D
            await civ.set_mode(usb_d)
            self.assertEqual(await civ.get_mode(), usb_d)
            await civ.set_mode(0x01)
            self.assertEqual(await civ.get_mode(), 0x01)
        finally:
            await civ.disconnect()

    async def test_attenuator_and_meters_round_trip(self):
        radio, civ = await self._connected()
        try:
            await civ.set_attenuator(1)
            self.assertEqual(radio.writes[-1], (0x11, b"\x01"))
            self.assertEqual(await civ._get_attenuator(), 1)
            await civ.set_attenuator(0)
            self.assertEqual(await civ._get_attenuator(), 0)
            self.assertEqual(await civ.get_s_meter(), 120)
            self.assertEqual(await civ.get_meter("po"), 50)
            self.assertEqual(await civ.get_meter("swr"), 12)
        finally:
            await civ.disconnect()

    async def test_ptt_and_atu_go_through_the_gate(self):
        radio, civ = await self._connected()
        try:
            backend = create_backend("g90", "/dev/null")
            backend._civ = civ
            with mock.patch.object(config, "ALLOW_UNVERIFIED_TX", False, create=True):
                self.assertFalse(await backend.set_ptt(True))
            self.assertNotIn((0x1C, b"\x00\x01"), radio.writes)
            with mock.patch.object(config, "ALLOW_UNVERIFIED_TX", True, create=True):
                self.assertTrue(await backend.set_ptt(True))
            self.assertEqual(radio.writes[-1], (0x1C, b"\x00\x01"))
            await civ.set_tune(True)
            self.assertEqual(radio.writes[-1], (0x1C, b"\x01\x02"))
        finally:
            await civ.disconnect()

    async def test_tuner_off_does_not_toggle_it_on(self):
        """G90 的 1C 01 00/01 是 toggle：ATU 已关时再发 00 会把它打开。

        手册原话：Should only be issued after ATU state is checked as being
        on, otherwise this will toggle the state. 所以写之前先读一次状态。
        """
        radio, civ = await self._connected()
        try:
            self.assertEqual(radio.tuner, 0)
            await civ.set_tune(False)                    # 已关 → 不该发
            self.assertEqual(radio.tuner, 0)
            self.assertNotIn((0x1C, b"\x01\x00"), radio.writes)
            await civ.set_tune(True)                     # 02：开始调谐
            self.assertEqual(radio.writes[-1], (0x1C, b"\x01\x02"))
            radio.tuner = 1                              # 调谐结束 ATU 是开
            await civ.set_tune(False)
            self.assertEqual(radio.writes[-1], (0x1C, b"\x01\x00"))
            self.assertEqual(radio.tuner, 0)
            # set_tuner(0) 在已经关的时候同样不发；set_tuner(1) 才发
            before = len(radio.writes)
            await civ.set_tuner(0)
            # 读状态本身会发一帧 1C 01，但「关」的写不能出现
            self.assertNotIn((0x1C, b"\x01\x00"), radio.writes[before:])
            await civ.set_tuner(1)
            self.assertEqual(radio.writes[-1], (0x1C, b"\x01\x01"))
            self.assertEqual(radio.tuner, 1)
        finally:
            await civ.disconnect()

    async def test_an_old_firmware_falls_back_to_the_manual_preferred_06(self):
        """回落是 06（手册说它会刷新面板显示），不是 Icom 家族的 01。"""
        radio, civ = await self._connected(supports_26=False)
        try:
            from backends.ic7300.civ_codec import MODE_DATA_FLAG
            self.assertFalse(civ._mode_with_data_ok)
            await civ.set_mode(MODE_DATA_FLAG | 0x01)   # USB-D 在旧固件上只能退成 USB
            self.assertEqual(radio.writes[-1], (0x06, bytes((0x01, 1))))
            self.assertEqual(radio.data_mode, 0x00)
        finally:
            await civ.disconnect()


class ModeReadbackTests(unittest.TestCase):
    """0x26 的读回帧有两种在外的形状，两种都得认。"""

    def test_icom_shape_with_vfo_echo(self):
        parsed = CivController._parse_mode_with_data(
            bytes((0x00, 0x01, 0x01, 0x02)))
        self.assertEqual(parsed, (0x01, 0x01, 0x02))

    def test_manual_shape_without_echo(self):
        parsed = CivController._parse_mode_with_data(bytes((0x01, 0x01, 0x02)))
        self.assertEqual(parsed, (0x01, 0x01, 0x02))

    def test_short_garbage_is_ignored(self):
        self.assertIsNone(CivController._parse_mode_with_data(b"\x01"))
        self.assertIsNone(CivController._parse_mode_with_data(b""))


class PlainSsbWarningTests(unittest.IsolatedAsyncioTestCase):
    async def test_plain_ssb_warns_once_and_usb_d_does_not(self):
        import logging
        from backends.ic7300.civ_codec import MODE_DATA_FLAG
        backend = create_backend("g90", "/dev/null")
        sent = []
        backend._civ.send_set_command = mock.AsyncMock(
            side_effect=lambda cmd: sent.append(bytes(cmd)) or True)
        with self.assertLogs("xiegu.backend", level="WARNING") as logs:
            await backend.set_mode(0x01)                 # plain USB → 警告
            await backend.set_mode(0x00)                 # 再来一次不重复
        hits = [l for l in logs.output if "Input setting is" in l]
        self.assertEqual(len(hits), 1, logs.output)
        self.assertEqual(sent[0], bytes((0x26, 0x00, 0x01, 0x00, backend._civ._fil)))
        backend._plain_ssb_warned = False
        logging.getLogger("xiegu.backend")
        with self.assertNoLogs("xiegu.backend", level="WARNING"):
            await backend.set_mode(MODE_DATA_FLAG | 0x01)
        self.assertEqual(sent[-1], bytes((0x26, 0x00, 0x01, 0x01, backend._civ._fil)))


class RegistryTests(unittest.TestCase):
    def test_every_registered_ci_v_model_declares_its_own_addresses(self):
        """画像缺候选的机型会在 19200 上白试别人的地址。"""
        for key in ("g7250", "g90"):
            p = xiegu_profiles.get_profile(key)
            self.assertTrue(p.civ_addr_candidates, key)
            self.assertEqual(p.civ_addr_candidates[0] is not None, True, key)


if __name__ == "__main__":
    unittest.main()
