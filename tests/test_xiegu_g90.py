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
        self.assertEqual(p.civ_addr_candidates, (0x70, 0x88))
        self.assertEqual(p.query_timeout_s, 1.0)
        self.assertTrue(p.att_is_on_off)
        self.assertTrue(p.mode_set_with_data)
        self.assertTrue(p.ssb_data_mode)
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
                         {"LSB", "USB", "AM", "CW-U", "CW-L", "FM"})

    def test_rated_power_and_s_meter_curve(self):
        p = xiegu_profiles.get_profile("g90")
        self.assertEqual(p.meter_cal.rated_power_w, 20.0)
        # Hamlib 给这台机器的是 X108G 那条 14 点曲线，不是 IC-7300 的 7 点表。
        self.assertEqual(len(p.meter_cal.s_meter), 14)
        self.assertEqual(p.meter_cal.s_meter[0], (0, -54.0))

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

    def test_unsupported_commands_are_not_polled(self):
        fields = [f for f, _ in self._backend().settings_poll_items()]
        self.assertNotIn("noise_reduction", fields)
        self.assertNotIn("scope_on", fields)
        for present in ("filter_width", "attenuator", "preamp", "rf_power"):
            self.assertIn(present, fields)

    def test_ui_modes_have_no_rtty(self):
        self.assertEqual(self._backend().ui_modes,
                         ["LSB", "USB", "CW-U", "AM", "FM"])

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


class RegistryTests(unittest.TestCase):
    def test_every_registered_ci_v_model_declares_its_own_addresses(self):
        """画像缺候选的机型会在 19200 上白试别人的地址。"""
        for key in ("g7250", "g90"):
            p = xiegu_profiles.get_profile(key)
            self.assertTrue(p.civ_addr_candidates, key)
            self.assertEqual(p.civ_addr_candidates[0] is not None, True, key)


if __name__ == "__main__":
    unittest.main()
