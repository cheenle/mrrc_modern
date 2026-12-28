"""Unit tests for local_ctl (SDD AD-028): remote key → radio command.

Everything here is the pure layer — no evdev node, no WebSocket.  The wire
format is pinned because it is the only part that cannot be re-derived from
the source: 24-byte ``input_event`` structs on 64-bit Linux.
"""

import asyncio
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import local_ctl as lc

#: 控制 socket 用 AF_UNIX（Unix 域套接字）+ 路径权限，两者都只存在于 POSIX。
_POSIX = os.name == "posix"


def _ev(ev_type: int, code: int, value: int) -> bytes:
    return lc.INPUT_EVENT.pack(0, 0, ev_type, code, value)


def digit(d: str) -> tuple:
    """Usage id for a digit key on the measured remote (HID 0x1E..0x27)."""
    usage = 0x70027 if d == "0" else 0x7001E + (int(d) - 1)
    return (f"u:0x{usage:x}",)


def tap(ctl, ids, now: float = 0.0):
    """One real key press: down, then up.

    The Xiaomi remote's PRESS repeat only exists while the key is **down**
    (value 1, every ~250 ms).  "Press the same key three times" therefore has
    to be modelled as three PRESS/RELEASE pairs — three PRESSes with no
    release in between is the firmware's own repeat, which must be ignored
    (see ``test_a_held_band_key_switches_one_band_not_the_whole_table``).
    """
    messages = ctl.on_key(ids, True, now=now)
    ctl.on_key(ids, False, now=now + 0.01)
    return messages


class TestEventParsing(unittest.TestCase):
    def test_struct_size_is_24_bytes(self):
        self.assertEqual(lc.INPUT_EVENT.size, 24)

    def test_decodes_multiple_events(self):
        blob = _ev(lc.EV_MSC, lc.MSC_SCAN, 0x7001E) + _ev(lc.EV_KEY, 2, 1)
        events = list(lc.parse_events(blob))
        self.assertEqual([(e.type, e.code, e.value) for e in events],
                         [(lc.EV_MSC, lc.MSC_SCAN, 0x7001E), (lc.EV_KEY, 2, 1)])

    def test_partial_tail_is_ignored(self):
        blob = _ev(lc.EV_KEY, 2, 1) + b"\x00" * 10
        self.assertEqual(len(list(lc.parse_events(blob))), 1)

    def test_key_ids_prefers_usage_then_keycode(self):
        self.assertEqual(lc.key_ids(0x7001E, 2), ("u:0x7001e", "k:2"))
        self.assertEqual(lc.key_ids(None, 63), ("k:63",))


class TestKeyMap(unittest.TestCase):
    def test_default_maps_measured_remote(self):
        km = lc.KeyMap()
        self.assertEqual(km.action_for(("u:0x7003e", "k:63")), "ptt")
        self.assertEqual(km.action_for(("u:0x70066", "k:116")), "power")
        # three buttons share keycode 240, only the usage tells them apart
        self.assertEqual(km.action_for(("u:0xc00eb", "k:240")), "mode_next")
        self.assertEqual(km.action_for(("u:0xc00f0", "k:240")), "aux")
        self.assertEqual(km.action_for(("u:0x700cc", "k:240")), "hash")

    def test_enter_is_a_consumer_usage_with_keycode_fallback(self):
        # measured 2026-10-17: 确定 sends 0xc0041 (consumer page), not 0x70058
        self.assertEqual(lc.KeyMap().action_for(("u:0xc0041", "k:353")), "enter")
        self.assertEqual(lc.KeyMap().action_for(("u:0xdead", "k:353")), "enter")

    def test_volume_uses_are_measured_consumer_codes(self):
        self.assertEqual(lc.KeyMap().action_for(("u:0xc00e9", "k:115")), "vol_up")
        self.assertEqual(lc.KeyMap().action_for(("u:0xc00ea", "k:114")), "vol_down")

    def test_keycode_fallback_for_unknown_usage(self):
        self.assertEqual(lc.KeyMap().action_for(("u:0xffff", "k:115")), "vol_up")

    def test_xiaomi_voice_remote_usages_are_mapped(self):
        # measured 2026-11-10 on a Xiaomi Bluetooth Remote 2 (ATVV voice
        # remote): OK/Back/Home are keyboard-page usages, not the consumer
        # codes the CMCC remote sends.
        km = lc.KeyMap()
        self.assertEqual(km.action_for(("u:0x70028", "k:28")), "enter")
        self.assertEqual(km.action_for(("u:0x700f1", "k:158")), "cancel")
        self.assertEqual(km.action_for(("u:0x7004a", "k:102")), "home")
        self.assertEqual(km.action_for(("u:0x70080", "k:115")), "vol_up")
        self.assertEqual(km.action_for(("u:0x70081", "k:114")), "vol_down")

    def test_chromecast_remote_has_its_own_table(self):
        """Chromecast with Google TV remote (measured 2026-12-11, box 217).

        Its 方向键 and 语音 sit on the **consumer** page, so every keyboard-page
        arrow entry misses it; and its 首页 is a navigation key, so it gets its
        own action (``qsy``) instead of the Xiaomi's one-touch CQ.
        """
        km = lc.KeyMaps().for_model("18d1:9450")
        self.assertEqual(km.action_for(("u:0xc0042", "k:103")), "freq_up")
        self.assertEqual(km.action_for(("u:0xc0043", "k:108")), "freq_down")
        self.assertEqual(km.action_for(("u:0xc0044", "k:105")), "step_down")
        self.assertEqual(km.action_for(("u:0xc0045", "k:106")), "step_up")
        # 语音 0xc0189 不绑 PTT（发射由 ATVV 会话驱动）；0xc019e 是**电源**
        self.assertIsNone(km.action_for(("u:0xc0189", "k:426")))
        self.assertIsNone(km.action_for(("u:0xc019e", "k:152")))
        # 首页/Netflix 是这台的「菜单」：没有菜单键就出不了频道模式；都不发射
        self.assertEqual(km.action_for(("u:0xc0223", "k:172")), "menu")
        self.assertEqual(km.action_for(("u:0xc0078", "k:589")), "menu")
        self.assertEqual(km.action_for(("u:0xc0077", "k:588")), "mode_next")
        self.assertEqual(km.action_for(("u:0xc00e9", "k:115")), "vol_up")
        self.assertEqual(km.action_for(("u:0xc00ea", "k:114")), "vol_down")
        # 电源键不产生按键事件（厂商 HID），所以没有任何条目能吞掉它
        self.assertIsNone(km.action_for(("u:0xc0030", "k:116")))

    def test_unmapped_key_returns_none(self):
        self.assertIsNone(lc.KeyMap().action_for(("u:0x7ffff", "k:199")))

    def test_json_override_wins_and_bad_file_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.json"
            path.write_text(json.dumps({"u:0x70066": "ptt"}), encoding="utf-8")
            self.assertEqual(lc.KeyMap.load(str(path)).action_for(("u:0x70066",)), "ptt")
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(lc.KeyMap.load(str(path)).action_for(("u:0x70066",)), "power")


class TestPerModelKeymap(unittest.TestCase):
    """每支遥控器一张表：谷歌的首页不是小米的一键 CQ，改一边不碰另一边。"""

    def test_other_remotes_keep_the_shared_table(self):
        km = lc.KeyMaps().for_model("2717:32b8")            # 小米
        self.assertEqual(km.action_for(("u:0x7004a", "k:102")), "home")   # CQ
        self.assertEqual(km.action_for(("u:0x7003e", "k:63")), "ptt")

    def test_xiaomi_remote_has_the_operators_layout(self):
        """小米遥控器（2717:32b8，2026-12-28 现场指定）：上下调频、左右换波段（替代
        电视键）、菜单键切模式（MODE）；音量 ± 保持默认表的 vol_up/vol_down。"""
        km = lc.KeyMaps().for_model("2717:32b8")
        self.assertEqual(km.action_for(("u:0x70052", "k:103")), "freq_up")
        self.assertEqual(km.action_for(("u:0x70051", "k:108")), "freq_down")
        self.assertEqual(km.action_for(("u:0x70050", "k:105")), "band_prev")
        self.assertEqual(km.action_for(("u:0x7004f", "k:106")), "band_next")
        self.assertEqual(km.action_for(("u:0x70065", "k:127")), "mode_next")
        self.assertEqual(km.action_for(("u:0x70080", "k:115")), "vol_up")
        self.assertEqual(km.action_for(("u:0x70081", "k:114")), "vol_down")
        # 别的遥控器（CMCC / 谷歌）不受影响：默认表里 ◀ ▶ 仍是步进档、菜单仍切 VFO↔频道
        self.assertEqual(lc.KeyMap().action_for(("u:0x70050",)), "step_down")
        self.assertEqual(lc.KeyMap().action_for(("u:0x70065",)), "menu")

    def test_an_unknown_remote_falls_back_to_the_shared_table(self):
        self.assertEqual(lc.KeyMaps().for_model("").action_for(("u:0xc0223", "k:172")),
                         "home")
        # 没有 profile 的型号也拿默认表（新遥控器不改代码就能先跑起来）
        self.assertEqual(lc.KeyMaps().for_model("045e:02e0").action_for(("u:0x70052",)),
                         "freq_up")

    def test_a_flat_override_file_still_applies_to_every_remote(self):
        # 旧格式（扁平）就是“所有遥控器共用的覆盖”，不能因为加了分型号而失效
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps({"u:0x70066": "ptt"}), encoding="utf-8")
            maps = lc.KeyMaps.load(str(path))
            self.assertEqual(maps.for_model("2717:32b8").action_for(("u:0x70066",)), "ptt")
            self.assertEqual(maps.for_model("18d1:9450").action_for(("u:0x70066",)), "ptt")

    def test_a_nested_override_file_targets_one_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps({
                "*": {"u:0x70066": "ptt"},
                "18d1:9450": {"u:0xc0223": "menu"},
            }), encoding="utf-8")
            maps = lc.KeyMaps.load(str(path))
            self.assertEqual(maps.for_model("18d1:9450").action_for(("u:0xc0223",)), "menu")
            self.assertEqual(maps.for_model("2717:32b8").action_for(("u:0xc0223",)), "home")
            self.assertEqual(maps.for_model("2717:32b8").action_for(("u:0x70066",)), "ptt")

    def test_a_broken_file_falls_back_to_shipped_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text("{not json", encoding="utf-8")
            maps = lc.KeyMaps.load(str(path))
            self.assertEqual(maps.for_model("18d1:9450").action_for(("u:0xc0223",)), "menu")

    def test_the_qsy_action_needs_no_pending_digits(self):
        ctl = lc.Controller(freq_hz=14_074_000, mode="USB")
        keymap = lc.KeyMap({"u:0xc0223": "qsy"})
        self.assertEqual(ctl.on_key(("u:0xc0223",), True, keymap=keymap),
                         [{"type": "set", "field": "qsy",
                           "value": {"freq": 7_050_000, "mode": "LSB"}}])
        self.assertEqual((ctl.freq_hz, ctl.mode), (7_050_000, "LSB"))


class TestRemoteScopedPress(unittest.TestCase):
    """按下记忆按**遥控器**分开：一支的连发不能吞掉另一支的按键。"""

    def test_a_press_on_another_remote_is_not_treated_as_a_firmware_repeat(self):
        ctl = lc.Controller()
        ctl.bands = (("40m", 7_050_000), ("20m", 14_270_000))
        first = ctl.on_key(("u:0x70035",), True, now=10.0, source="/dev/input/event3")
        second = ctl.on_key(("u:0x70035",), True, now=10.1, source="/dev/input/event4")
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)     # 不是 "还在按着" 的重复

    def test_the_same_remote_still_has_its_repeat_swallowed(self):
        ctl = lc.Controller()
        ctl.bands = (("40m", 7_050_000), ("20m", 14_270_000))
        ctl.on_key(("u:0x70035",), True, now=10.0, source="/dev/input/event3")
        self.assertEqual(ctl.on_key(("u:0x70035",), True, now=10.1,
                                    source="/dev/input/event3"), [])


class TestNumericEntry(unittest.TestCase):
    def test_khz_typing_commits_to_hz(self):
        ne = lc.NumericEntry()
        for d in "7050":
            ne.push(d, now=1.0)
        self.assertEqual(ne.commit(now=1.2), 7_050_000)

    def test_commit_clears_buffer(self):
        ne = lc.NumericEntry()
        for d in "7050":
            ne.push(d, now=1.0)
        self.assertIsNotNone(ne.commit(now=1.1))
        self.assertEqual(ne.pending, "")
        self.assertIsNone(ne.commit(now=1.2))

    def test_stale_buffer_is_discarded(self):
        ne = lc.NumericEntry()
        ne.push("7", now=1.0)
        self.assertIsNone(ne.commit(now=1.0 + lc.NumericEntry.TIMEOUT_S + 0.1))

    def test_new_digit_after_timeout_starts_over(self):
        ne = lc.NumericEntry()
        ne.push("7", now=1.0)
        ne.push("0", now=1.0 + lc.NumericEntry.TIMEOUT_S + 0.5)
        self.assertEqual(ne.pending, "0")

    def test_out_of_range_is_rejected(self):
        ne = lc.NumericEntry()
        for d in "999999":
            ne.push(d, now=1.0)
        self.assertIsNone(ne.commit(now=1.1))

    def test_typed_uv_frequency_commits(self):
        # 60 MHz 上限会把 145.500 判成非法 —— IC-705 的 2 m 必须能输入。
        ne = lc.NumericEntry()
        for d in "145500":
            ne.push(d, now=1.0)
        self.assertEqual(ne.commit(now=1.1), 145_500_000)

    def test_max_digits_enforced(self):
        ne = lc.NumericEntry()
        for d in "1234567890":
            ne.push(d, now=1.0)
        self.assertEqual(len(ne.pending), lc.NumericEntry.MAX_DIGITS)


class TestTuning(unittest.TestCase):
    def test_step_within_band(self):
        self.assertEqual(lc.step_freq(7_050_000, 1000, True), 7_051_000)
        self.assertEqual(lc.step_freq(7_050_000, 1000, False), 7_049_000)

    def test_step_wraps_inside_the_band(self):
        self.assertEqual(lc.step_freq(7_300_000, 1000, True), 7_000_000)
        self.assertEqual(lc.step_freq(7_000_000, 1000, False), 7_300_000)

    def test_step_outside_any_band_still_moves(self):
        self.assertEqual(lc.step_freq(60_000_000, 1000, False), 59_999_000)

    def test_uv_bands_step_inside_the_band(self):
        """IC-705 UV 模式（2026-12-28 现场反馈）：145.500 按上下键要按步进走，
        不能直接跳到 60 MHz / 0.03 MHz —— 旧表只有短波，2 m/70 cm “不在任何波段”
        就被 30 kHz–60 MHz 的钳位砸到边界。"""
        self.assertEqual(lc.step_freq(145_500_000, 1000, True), 145_501_000)
        self.assertEqual(lc.step_freq(145_500_000, 1000, False), 145_499_000)
        self.assertEqual(lc.step_freq(433_500_000, 5000, True), 433_505_000)
        # 回绕只在 2 m 波段内
        self.assertEqual(lc.step_freq(148_000_000, 1000, True), 144_000_000)
        self.assertEqual(lc.step_freq(144_000_000, 1000, False), 148_000_000)

    def test_channel_keys_walk_the_fixed_presets(self):
        # 频道 +/− 的落点是固定的（现场约定 2026-10-18）：遥控器没有显示屏，
        # 同一个波段里“按相对位置跳”会落在哪儿取决于从哪儿来。
        self.assertEqual(lc.next_channel(3_850_000, True), (7_050_000, "LSB"))
        self.assertEqual(lc.next_channel(14_270_000, True), (21_240_000, "USB"))
        self.assertEqual(lc.next_channel(29_600_000, True), (3_850_000, "LSB"))   # 到底回绕
        self.assertEqual(lc.next_channel(3_850_000, False), (29_600_000, "FM"))

    def test_channel_keys_start_from_the_nearest_preset(self):
        # 当前不在任何一个信道频点上时，先归到最近的，再走一步
        self.assertEqual(lc.next_channel(7_100_000, True), (10_100_000, "USB"))
        self.assertEqual(lc.next_channel(14_074_000, False), (10_100_000, "USB"))
        self.assertEqual(lc.next_channel(50_500_000, True), (3_850_000, "LSB"))

    def test_channel_modes_follow_the_band_plan(self):
        # 10 MHz 以下 LSB、以上 USB，29.600 用 FM
        expected = {
            3_850_000: "LSB", 7_050_000: "LSB", 10_100_000: "USB",
            14_270_000: "USB", 21_240_000: "USB", 28_500_000: "USB",
            29_600_000: "FM",
        }
        self.assertEqual({hz: mode for hz, mode in lc.PRESET_CHANNELS}, expected)

    def test_mode_cycle_wraps_and_handles_unknown(self):
        self.assertEqual(lc.next_mode("USB"), "CW")
        self.assertEqual(lc.next_mode("FT8"), "LSB")
        self.assertEqual(lc.next_mode("???"), "LSB")


class TestController(unittest.TestCase):
    def _ctl(self, **kw):
        return lc.Controller(**kw)

    def test_digits_then_enter_sets_frequency(self):
        ctl = self._ctl()
        for d in "1407":
            ctl.on_key(digit(d), True, now=1.0)
        msgs = ctl.on_key(("u:0xc0041",), True, now=1.1)
        self.assertEqual(msgs, [{"type": "set", "field": "freq", "value": 1_407_000}])

    def test_enter_without_digits_goes_to_7050_lsb(self):
        """确定键没有待提交的数字时，一步回到 40 m 常用频点（2026-11-14 现场要求）。

        频率和模式必须**一条**命令下发（`qsy`）：分成两次 set 时，中间那段半套
        状态会被轮询抓走，模式被波段栈改回旧的。
        """
        ctl = self._ctl(freq_hz=14_270_000, mode="USB")
        self.assertEqual(
            ctl.on_key(("u:0x70028",), True),
            [{"type": "set", "field": "qsy",
              "value": {"freq": 7_050_000, "mode": "LSB"}}])
        self.assertEqual((ctl.freq_hz, ctl.mode), (7_050_000, "LSB"))

    def test_menu_toggles_vfo_and_channels(self):
        """菜单键切「VFO / 频道」；频道模式下 ▲▼ 直接换保存的频道。

        麦克风遥控器没有屏幕，所以「现在在哪个模式」只能由下一次 ▲▼ 的行为体现；
        切换本身不改频率 —— 按错了不会丢掉频点。
        """
        ctl = self._ctl(freq_hz=7_050_000, mode="LSB")
        ctl.channels = ((0, 7_050_000, "LSB"), (2, 3_850_000, "LSB"),
                        (3, 14_270_000, "USB"))
        self.assertEqual(tap(ctl, ("k:127",)), [])
        self.assertTrue(ctl.channel_mode)
        self.assertEqual(tap(ctl, ("u:0x70052",)),
                         [{"type": "set", "field": "mem", "value": 2}])
        self.assertEqual((ctl.freq_hz, ctl.mode), (3_850_000, "LSB"))
        self.assertEqual(tap(ctl, ("u:0x70052",)),
                         [{"type": "set", "field": "mem", "value": 3}])
        # 到底回绕
        self.assertEqual(tap(ctl, ("u:0x70051",)),
                         [{"type": "set", "field": "mem", "value": 2}])
        # 再按一次菜单回到 VFO：▲ 又只是步进
        tap(ctl, ("k:127",))
        self.assertFalse(ctl.channel_mode)
        self.assertEqual(tap(ctl, ("u:0x70052",)),
                         [{"type": "set", "field": "freq", "value": 3_851_000}])

    def test_channels_are_vfo_when_no_channel_is_saved(self):
        ctl = self._ctl(freq_hz=7_050_000, mode="LSB")
        ctl.on_key(("k:127",), True)
        self.assertEqual(ctl.on_key(("u:0x70052",), True),
                         [{"type": "set", "field": "freq", "value": 7_051_000}])

    def test_home_starts_a_cq_and_a_second_press_aborts_it(self):
        """主页键 = 一键 CQ；呼叫窗口内再按一次是中止（遥控器没有屏幕）。"""
        ctl = self._ctl()
        self.assertEqual(ctl.on_key(("u:0x7004a",), True, now=100.0),
                         [{"type": "set", "field": "cq", "value": True}])
        self.assertEqual(ctl.on_key(("u:0x7004a",), True, now=103.0),
                         [{"type": "set", "field": "cq", "value": False}])
        self.assertEqual(ctl.on_key(("u:0x7004a",), True,
                                    now=103.0 + lc.CQ_ABORT_WINDOW_S + 1),
                         [{"type": "set", "field": "cq", "value": True}])

    def test_xiaomi_left_right_switch_bands_in_uv_mode(self):
        """小米遥控器的 ◀ ▶ 换波段；回到 2 m 之后 ▲▼ 仍是步进（不再“换波段”）。"""
        ctl = self._ctl(freq_hz=145_500_000, mode="FM",
                        bands=(("2m", 145_500_000), ("70cm", 433_500_000)))
        km = lc.KeyMaps().for_model("2717:32b8")
        self.assertEqual(ctl.on_key(("u:0x7004f",), True, now=1.0, keymap=km),
                         [{"type": "set", "field": "band", "value": "70cm"}])
        self.assertEqual(ctl.freq_hz, 433_500_000)
        ctl.on_key(("u:0x7004f",), False, now=1.05, keymap=km)
        self.assertEqual(ctl.on_key(("u:0x70050",), True, now=1.10, keymap=km),
                         [{"type": "set", "field": "band", "value": "2m"}])
        self.assertEqual(ctl.freq_hz, 145_500_000)
        ctl.on_key(("u:0x70050",), False, now=1.15, keymap=km)
        self.assertEqual(ctl.on_key(("u:0x70052",), True, now=1.20, keymap=km),
                         [{"type": "set", "field": "freq", "value": 145_501_000}])

    def test_band_key_cycles_the_radios_own_band_table(self):
        """TV 键换波段：用服务端下发的 `backend.bands`，不是写死的一张表。

        FT-891 只有 HF+6 m、IC-705 还有 VHF/UHF —— 同一份代码在两台地方必须走
        两张表，所以波段表来自电台自己。
        """
        ctl = self._ctl(freq_hz=7_050_000,
                        bands=(("160m", 1_900_000), ("80m", 3_800_000),
                               ("40m", 7_050_000)))
        self.assertEqual(ctl.on_key(("u:0x70035",), True),
                         [{"type": "set", "field": "band", "value": "160m"}])
        self.assertEqual(ctl.freq_hz, 1_900_000)
        # A real press is PRESS → RELEASE → PRESS.  The release is what says
        # "the operator lifted the key"; without it the second PRESS is the
        # remote's own repeat (see the held-key tests below).
        ctl.on_key(("u:0x70035",), False)
        self.assertEqual(ctl.on_key(("u:0x70035",), True),
                         [{"type": "set", "field": "band", "value": "80m"}])

    def test_a_held_band_key_switches_one_band_not_the_whole_table(self):
        """2026-11-14 现场（盒子 217，小米遥控器 2）：按住电视键换掉了整张波段表。

        实测日志（12:57:04–12:57:07）：12 条 `key u:0x70035 → band_next`，服务端
        12 条 `Band change applied … OK`，电台从 10.14 MHz 一路跳到 1.8455 MHz。
        每条的 msgs 都非空 ⇒ 那不是内核 autorepeat（value=2 会在 REPEATABLE 检查
        处返回空表），而是**固件自己以 PRESS(value=1) 连发**，约 250 ms 一次。

        边沿动作（换波段、QSY、频道回放、模式循环…）必须“按一下执行一次”，
        ==“按住多少次就执行多少次”。
        """
        ctl = self._ctl(freq_hz=7_050_000,
                        bands=(("40m", 7_050_000), ("20m", 14_270_000),
                               ("15m", 21_400_000)))
        self.assertEqual(ctl.on_key(("u:0x70035",), True, now=100.0),
                         [{"type": "set", "field": "band", "value": "20m"}])
        # The firmware repeats PRESS every ~250 ms while the key is down.
        self.assertEqual(ctl.on_key(("u:0x70035",), True, now=100.25), [])
        self.assertEqual(ctl.on_key(("u:0x70035",), True, now=100.50), [])
        self.assertEqual(ctl.freq_hz, 14_270_000)

    def test_the_next_press_after_a_release_is_a_new_press(self):
        """去抖不能把键锁死：松手再按必须照样生效。

        人手连按（100–200 ms 一下）也是这个形状 —— 所以去抖只能看“有没有
        收到 RELEASE”，不能用一个时间窗把人手的快速连按吞掉。
        """
        ctl = self._ctl(freq_hz=7_050_000,
                        bands=(("40m", 7_050_000), ("20m", 14_270_000),
                               ("15m", 21_400_000)))
        self.assertEqual(len(ctl.on_key(("u:0x70035",), True, now=100.0)), 1)
        ctl.on_key(("u:0x70035",), False, now=100.05)
        self.assertEqual(len(ctl.on_key(("u:0x70035",), True, now=100.10)), 1)

    def test_a_remote_that_never_sends_a_release_does_not_lock_the_key(self):
        """只发 PRESS 不发的固件不能把键永久锁死。

        两半都要成立：按住时的连发被挡掉，而超过 `HELD_STALE_S` 之后同一个
        动作仍能再次生效（当作上一次的 RELEASE 丢了）。
        """
        ctl = self._ctl(freq_hz=7_050_000,
                        bands=(("40m", 7_050_000), ("20m", 14_270_000),
                               ("15m", 21_400_000)))
        self.assertEqual(len(ctl.on_key(("u:0x70035",), True, now=100.0)), 1)
        self.assertEqual(ctl.on_key(("u:0x70035",), True, now=100.25), [])
        self.assertEqual(
            len(ctl.on_key(("u:0x70035",), True, now=100.0 + lc.HELD_STALE_S + 0.1)), 1)

    def test_a_held_digit_key_types_the_digit_once(self):
        """数字键同样不能因为固件连发把同一个数字按两遍。"""
        ctl = self._ctl()
        ctl.on_key(digit("7"), True, now=100.0)
        ctl.on_key(digit("7"), True, now=100.25)
        ctl.on_key(digit("0"), True, now=100.50)
        self.assertEqual(ctl.numeric.pending, "70")

    def test_holding_the_dial_key_still_steps_continuously(self):
        """保护性用例：方向键是**连续**动作，按住必须继续走（ADR-028）。

        去抖只适用于“按一下执行一次”的动作；把这一条也管住就等于把长按调频
        功能删掉了。
        """
        ctl = self._ctl(freq_hz=7_050_000)
        first = ctl.on_key(("u:0x70052",), True, now=200.0)
        repeat = ctl.on_key(("u:0x70052",), True, now=200.05, repeat=True)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(repeat), 1)

    def test_ptt_press_and_release_are_edge_triggered(self):
        ctl = self._ctl()
        self.assertEqual(ctl.on_key(("u:0x7003e",), True),
                         [{"type": "set", "field": "ptt", "value": True}])
        self.assertEqual(ctl.on_key(("u:0x7003e",), True), [])       # autorepeat
        self.assertEqual(ctl.on_key(("u:0x7003e",), False),
                         [{"type": "set", "field": "ptt", "value": False}])
        self.assertEqual(ctl.on_key(("u:0x7003e",), False), [])

    def test_release_ptt_is_idempotent(self):
        ctl = self._ctl()
        ctl.on_key(("u:0x7003e",), True)
        self.assertEqual(len(ctl.release_ptt()), 1)
        self.assertEqual(ctl.release_ptt(), [])

    def test_a_link_drop_does_not_swallow_the_next_ptt_press(self):
        """掉线时 `release_ptt()` 清掉按下记忆，重连后第一下 PTT 立刻生效。"""
        ctl = self._ctl()
        ctl.on_key(("u:0x7003e",), True, now=100.0)
        ctl.release_ptt()
        self.assertEqual(ctl.on_key(("u:0x7003e",), True, now=100.05),
                         [{"type": "set", "field": "ptt", "value": True}])

    def test_freq_keys_step_by_current_step(self):
        ctl = self._ctl(freq_hz=7_050_000, step_index=1)
        self.assertEqual(ctl.on_key(("u:0x70052",), True),
                         [{"type": "set", "field": "freq", "value": 7_051_000}])
        self.assertEqual(ctl.on_key(("u:0x70051",), True),
                         [{"type": "set", "field": "freq", "value": 7_050_000}])

    def test_step_keys_change_ladder(self):
        ctl = self._ctl(step_index=0)
        tap(ctl, ("u:0x7004f",))                # ▶ coarser
        self.assertEqual(ctl.step_hz, 1000)
        for _ in range(3):
            tap(ctl, ("u:0x7004f",))
        self.assertEqual(ctl.step_hz, lc.STEP_LADDER_HZ[-1])
        tap(ctl, ("u:0x70050",))                # ◀ finer
        self.assertEqual(ctl.step_hz, lc.STEP_LADDER_HZ[-2])

    def test_channel_key_sets_frequency_and_mode(self):
        ctl = self._ctl(freq_hz=7_050_000, mode="USB")
        self.assertEqual(ctl.on_key(("u:0x7004b",), True),
                         [{"type": "set", "field": "freq", "value": 10_100_000},
                          {"type": "set", "field": "mode", "value": "USB"}])
        self.assertEqual(ctl.freq_hz, 10_100_000)
        self.assertEqual(ctl.mode, "USB")

    def test_channel_key_brings_its_own_mode(self):
        ctl = self._ctl(freq_hz=28_500_000, mode="USB")
        self.assertEqual(ctl.on_key(("u:0x7004b",), True)[-1],
                         {"type": "set", "field": "mode", "value": "FM"})
        self.assertEqual(ctl.mode, "FM")
        ctl = self._ctl(freq_hz=3_850_000, mode="USB")
        self.assertEqual(ctl.on_key(("u:0x7004b",), True)[-1],
                         {"type": "set", "field": "mode", "value": "LSB"})

    def test_channel_key_clears_a_half_typed_frequency(self):
        ctl = self._ctl(freq_hz=7_050_000)
        ctl.on_key(("u:0x7001e",), True, now=1.0)          # 1
        ctl.on_key(("u:0x7004b",), True, now=1.1)          # 频道 +
        self.assertFalse(ctl.numeric.pending)

    def test_mode_key_cycles_available_modes(self):
        ctl = self._ctl(mode="LSB", modes=("LSB", "USB", "FT8"))
        self.assertEqual(tap(ctl, ("u:0xc00eb",)),
                         [{"type": "set", "field": "mode", "value": "USB"}])
        self.assertEqual(tap(ctl, ("u:0xc00eb",)),
                         [{"type": "set", "field": "mode", "value": "FT8"}])

    def test_volume_keys_span_the_radios_whole_af_gain_register(self):
        # ``af_gain`` is a 0-255 register (``radio_state.af_gain``, Yaesu
        # ``AG0xxx``), while the remote's step is a percentage.  Sending the
        # percentage raw capped the radio at 100/255 = 39 % of full scale
        # (2026-10-18: "音量键按到底也不够大声").
        ctl = self._ctl(volume=95)
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "af_gain", "value": 255}])
        self.assertEqual(ctl.volume, 100)
        # already at the top: still a full-scale write, never a bare 100
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "af_gain", "value": 255}])

    def test_volume_step_is_a_percentage_of_the_register(self):
        ctl = self._ctl(volume=50)
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "af_gain", "value": 140}])
        self.assertEqual(ctl.on_key(("u:0xc00ea", "k:114"), True),
                         [{"type": "set", "field": "af_gain", "value": 128}])

    def test_volume_bottom_is_silence(self):
        ctl = self._ctl(volume=2)
        self.assertEqual(ctl.on_key(("u:0xc00ea", "k:114"), True),
                         [{"type": "set", "field": "af_gain", "value": 0}])

    def test_volume_keys_move_the_rx_level_when_the_radio_has_no_af_gain(self):
        # SunSDR2DX reports has_af_gain=False; sending af_gain is refused by the
        # server, so the same key steps the box RX level (the web UI's 🔊 Vol).
        ctl = self._ctl(af_gain_supported=False)
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "rx_db", "value": 3.0}])
        self.assertEqual(ctl.on_key(("u:0xffff", "k:114"), True),
                         [{"type": "set", "field": "rx_db", "value": 0.0}])

    def test_rx_level_steps_by_three_db_and_clamps_at_both_ends(self):
        ctl = self._ctl(af_gain_supported=False)
        for _ in range(20):
            ctl.on_key(("u:0xffff", "k:115"), True)
        self.assertEqual(ctl.rx_db, lc.RX_DB_LIMITS[1])
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "rx_db", "value": 30.0}])
        last: list = []
        for _ in range(30):
            last = ctl.on_key(("u:0xffff", "k:114"), True)
        self.assertEqual(last,
                         [{"type": "set", "field": "rx_db", "value": -20.0}])

    def test_level_actions_are_repeatable(self):
        ctl = self._ctl(af_gain_supported=False)
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), False, repeat=True),
                         [{"type": "set", "field": "rx_db", "value": 3.0}])

    def test_cancel_drops_half_typed_frequency(self):
        ctl = self._ctl(freq_hz=14_000_000)
        ctl.on_key(("u:0x7001e",), True, now=1.0)
        ctl.on_key(("u:0xc0224",), True, now=1.1)
        # 返回之后那半个数字不算数：确定键走「回 7.050 LSB」，不会提交成 1 kHz。
        self.assertEqual(ctl.on_key(("u:0xc0041",), True, now=1.2),
                         [{"type": "set", "field": "qsy",
                           "value": {"freq": 7_050_000, "mode": "LSB"}}])
        self.assertEqual(ctl.freq_hz, 7_050_000)

    def test_holding_the_dial_key_keeps_stepping(self):
        # the field report "不太灵敏": a held key's autorepeat was thrown away,
        # so only the first step ever happened.
        ctl = self._ctl(freq_hz=7_050_000, step_index=0)
        first = ctl.on_key(("u:0x70052",), True, now=1.00)
        second = ctl.on_key(("u:0x70052",), False, now=1.10, repeat=True)
        self.assertEqual(first, [{"type": "set", "field": "freq", "value": 7_050_100}])
        self.assertEqual(second, [{"type": "set", "field": "freq", "value": 7_050_200}])

    def test_repeat_is_rate_limited_but_the_measured_rate_passes(self):
        # the field remote repeats every ~44 ms; a 50 ms floor swallowed every
        # repeat and holding the key did nothing at all
        ctl = self._ctl(step_index=0)
        ctl.on_key(("u:0x70052",), False, now=1.00, repeat=True)
        self.assertEqual(len(ctl.on_key(("u:0x70052",), False, now=1.044, repeat=True)), 1)
        self.assertEqual(ctl.on_key(("u:0x70052",), False, now=1.050, repeat=True), [])

    def test_only_continuous_actions_repeat(self):
        ctl = self._ctl()
        self.assertEqual(ctl.on_key(("u:0xc00eb",), False, now=1.0, repeat=True), [])   # 设置
        self.assertEqual(ctl.on_key(("u:0x7003e",), False, now=1.0, repeat=True), [])   # 语音
        self.assertEqual(ctl.on_key(digit("7"), False, now=1.0, repeat=True), [])        # 数字
        self.assertEqual(ctl.on_key(("u:0x7004f",), False, now=1.0, repeat=True), [])   # 步进

    def test_repeat_never_unkeys(self):
        ctl = self._ctl()
        ctl.on_key(("u:0x7003e",), True)                       # keyed
        ctl.on_key(("u:0x7003e",), False, repeat=True)         # held: nothing
        self.assertTrue(ctl.ptt_held)

    def test_unknown_key_is_inert(self):
        self.assertEqual(self._ctl().on_key(("u:0x0",), True), [])


class TestIOLayerAttributes(unittest.TestCase):
    """The I/O layer's attribute names must exist (a field test caught
    ``self.keymap`` where only ``self.controller.keymap`` did)."""

    def test_localctl_exposes_keymap(self):
        ctl = lc.Controller()
        io = lc.LocalCtl(ctl)
        self.assertIs(io.keymap, ctl.keymap)

    def test_socket_path_has_a_default(self):
        io = lc.LocalCtl(lc.Controller())
        self.assertTrue(io.socket_path.endswith(".sock"))

    def test_candidates_are_every_remote_unless_one_node_is_pinned(self):
        ctl = lc.Controller()
        pinned = lc.LocalCtl(ctl, device="/dev/input/event9").candidates()
        self.assertEqual([r.path for r in pinned], ["/dev/input/event9"])
        found = [lc.Remote("/dev/input/event4", "Chromecast Remote Keyboard", "18d1:9450"),
                 lc.Remote("/dev/input/event3", "MI RC", "2717:32b8")]
        with mock.patch.object(lc, "scan_remotes", return_value=found):
            self.assertEqual(lc.LocalCtl(ctl).candidates(), found)


class TestStateAbsorption(unittest.TestCase):
    """The daemon must follow the radio, not a stale default: the operator may
    be tuning from the web at the same time.  The server sends one ``state``
    line when the control socket opens."""

    def test_state_line_moves_the_dial(self):
        ctl = lc.Controller(freq_hz=7_000_000, mode="USB")
        lc.LocalCtl(ctl)._absorb({"type": "state", "freq": 14_074_000, "mode": "cw"})
        self.assertEqual(ctl.freq_hz, 14_074_000)
        self.assertEqual(ctl.mode, "CW")

    def test_state_line_brings_the_volume_to_where_the_radio_is(self):
        # The daemon's own default (50 %) used to overwrite whatever the
        # operator had set on the radio on the first key press.
        ctl = lc.Controller(volume=50)
        io = lc.LocalCtl(ctl)
        io._absorb({"type": "state", "freq": 14_074_000, "mode": "USB",
                    "af_gain": 255})
        self.assertEqual(ctl.volume, 100)
        io._absorb({"type": "state", "af_gain": 0})
        self.assertEqual(ctl.volume, 0)
        io._absorb({"type": "state", "af_gain": 200})
        self.assertEqual(ctl.volume, 78)          # round(200 / 255 * 100)

    def test_state_line_carries_the_af_gain_capability_and_rx_level(self):
        """The volume key's meaning is the backend's answer, not a model name."""
        ctl = lc.Controller(volume=50)
        io = lc.LocalCtl(ctl)
        io._absorb({"type": "state", "freq": 7_074_000, "mode": "USB",
                    "af_gain_supported": False, "rx_db": -6.0})
        self.assertFalse(ctl.af_gain_supported)
        self.assertEqual(ctl.rx_db, -6.0)
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "rx_db", "value": -3.0}])
        # A reply from a Yaesu/Icom (or a reconnect) flips it back to af_gain.
        io._absorb({"ok": True, "af_gain_supported": True, "rx_db": -3.0})
        self.assertEqual(ctl.on_key(("u:0xffff", "k:115"), True),
                         [{"type": "set", "field": "af_gain", "value": 140}])

    def test_state_line_ignores_a_junk_volume(self):
        ctl = lc.Controller(volume=60)
        io = lc.LocalCtl(ctl)
        for gain in ("x", None, True, 1.5):
            io._absorb({"type": "state", "af_gain": gain})
        self.assertEqual(ctl.volume, 60)

    def test_junk_is_ignored(self):
        ctl = lc.Controller(freq_hz=7_000_000)
        io = lc.LocalCtl(ctl)
        for msg in ({"type": "state"}, {"type": "state", "freq": "x"},
                    {"type": "other", "freq": 1}, None, []):
            io._absorb(msg) if isinstance(msg, dict) else None
        self.assertEqual(ctl.freq_hz, 7_000_000)


@unittest.skipUnless(_POSIX, "控制 socket 是 AF_UNIX + 路径权限，Windows 上没有")
class TestControlSocket(unittest.TestCase):
    """End-to-end over a real Unix socket: what the box actually does."""

    def _serve(self, path, received, reply=b'{"ok":true}\n'):
        async def handler(reader, writer):
            writer.write(b'{"type":"state","freq":14070000,"mode":"USB"}\n')
            await writer.drain()
            while True:
                line = await reader.readline()
                if not line:
                    break
                received.append(json.loads(line.decode()))
                writer.write(reply)
                await writer.drain()
            writer.close()

        async def serve():
            server = await lc.asyncio.start_unix_server(handler, path=path)
            return server
        return serve

    def test_commands_go_over_the_socket_as_json_lines(self):
        import asyncio
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "ctl.sock")
            received: list = []

            async def run():
                server = await self._serve(path, received)()
                ctl = lc.Controller(freq_hz=7_000_000)
                io = lc.LocalCtl(ctl, socket_path=path)
                await io.send([{"type": "set", "field": "freq", "value": 7_051_000}])
                await io.send([{"type": "set", "field": "ptt", "value": True}])
                io._drop()
                server.close()
                await server.wait_closed()

            asyncio.run(run())
            self.assertEqual(received, [{"field": "freq", "value": 7_051_000},
                                        {"field": "ptt", "value": True}])

    def test_state_line_is_absorbed_on_connect(self):
        import asyncio
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "ctl.sock")
            received: list = []

            async def run():
                server = await self._serve(path, received)()
                ctl = lc.Controller(freq_hz=7_000_000)
                io = lc.LocalCtl(ctl, socket_path=path)
                await io._connect()
                io._drop()
                server.close()
                await server.wait_closed()
                return ctl

            ctl = asyncio.run(run())
            self.assertEqual(ctl.freq_hz, 14_070_000)
            self.assertEqual(ctl.mode, "USB")

    def test_a_reply_brings_the_gain_back(self):
        # The operator can also turn the knob on the radio itself.  Every reply
        # carries the AF gain, so the daemon re-syncs instead of stepping from
        # a percentage that has since gone stale.
        import asyncio
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "ctl.sock")
            received: list = []

            async def run():
                serve = self._serve(path, received, reply=b'{"ok":true,"af_gain":255}\n')
                server = await serve()
                ctl = lc.Controller(volume=10)
                io = lc.LocalCtl(ctl, socket_path=path)
                await io.send([{"type": "set", "field": "af_gain", "value": 26}])
                io._drop()
                server.close()
                await server.wait_closed()
                return ctl

            self.assertEqual(asyncio.run(run()).volume, 100)

    def test_missing_socket_is_not_fatal(self):
        import asyncio
        io = lc.LocalCtl(lc.Controller(), socket_path="/nonexistent/ctl.sock")
        asyncio.run(io.send([{"type": "set", "field": "freq", "value": 1}]))  # no raise


class TestDeviceLookup(unittest.TestCase):
    def test_finds_event_node_by_name(self):
        sample = (
            'I: Bus=0005 Vendor=0416 Product=0300 Version=0001\n'
            'N: Name="CMCC_Voice_Remote Keyboard"\n'
            'H: Handlers=sysrq kbd event3 leds \n\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "devices"
            path.write_text(sample, encoding="utf-8")
            self.assertEqual(lc.find_device("Voice_Remote", str(path)), "/dev/input/event3")
            self.assertIsNone(lc.find_device("Nothing", str(path)))

    #: A box with a USB audio codec (Bus=0003, phantom keyboard), the IR receiver
    #: and one arbitrary BLE HID remote — the shape that matters for "can the
    #: local control surface read a remote nobody configured by name".
    MIXED = (
        'I: Bus=0003 Vendor=0d8c Product=0013 Version=0100\n'
        'N: Name="C-Media Electronics Inc. USB Audio Device"\n'
        'B: EV=1b\n'
        'H: Handlers=kbd event1 \n\n'
        'I: Bus=0019 Vendor=0000 Product=0000 Version=0000\n'
        'N: Name="meson-ir"\n'
        'B: EV=100003\n'
        'H: Handlers=kbd event2 \n\n'
        'I: Bus=0005 Vendor=2717 Product=32b8 Version=0010\n'
        'N: Name="Xiaomi Bluetooth Remote 2 Keyboard"\n'
        'B: EV=100013\n'
        'H: Handlers=sysrq kbd event5 leds \n\n'
    )

    def _write(self, tmp, text):
        path = Path(tmp) / "devices"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_a_bluetooth_device_with_keys_is_found_without_a_name_match(self):
        """遥控器叫什么名字由厂商决定 —— 认“蓝牙 + 有按键”比认名字可靠。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self.MIXED)
            self.assertEqual(lc.find_device("Voice_Remote", path), "/dev/input/event5")
            self.assertEqual(lc.find_device("xiaomi", path), "/dev/input/event5")

    def test_the_configured_name_still_wins_over_the_fallback(self):
        both = self.MIXED + (
            'I: Bus=0005 Vendor=0416 Product=0300 Version=0001\n'
            'N: Name="CMCC_Voice_Remote Keyboard"\n'
            'B: EV=100013\n'
            'H: Handlers=sysrq kbd event7 leds \n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(lc.find_device("Voice_Remote", self._write(tmp, both)),
                             "/dev/input/event7")

    def test_a_bluetooth_device_without_key_events_is_not_a_remote(self):
        """蓝牙音箱、心率带之类也在 Bus=0005 上 —— 没有 EV_KEY 就不是按键设备。"""
        speaker = (
            'I: Bus=0005 Vendor=0001 Product=0002 Version=0001\n'
            'N: Name="Speaker"\n'
            'B: EV=100001\n'
            'H: Handlers=event9 \n\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, speaker)
            self.assertIsNone(lc.find_device("Voice_Remote", path))

    def test_a_usb_keyboard_is_not_picked_as_the_remote(self):
        """USB 那一路（Bus=0003）不进回落 —— 盒子上就是那颗录音声卡的 kbd 节点。"""
        usb = self.MIXED.split('I: Bus=0019')[0]
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, usb)
            self.assertIsNone(lc.find_device("Voice_Remote", path))

    GOOGLE = (
        'I: Bus=0005 Vendor=18d1 Product=9450 Version=011b\n'
        'N: Name="Chromecast Remote Keyboard"\n'
        'B: EV=12001f\n'
        'H: Handlers=sysrq kbd leds event4 \n\n'
    )

    def _two_remotes(self):
        return self.MIXED + self.GOOGLE

    def test_every_bluetooth_remote_is_read_not_just_the_first(self):
        """两支遥控器都在按的时候，另一支不能因为枚举顺序靠后就变成哑巴。

        2026-12-11 现场（盒子 217）：谷歌遥控器先能被读，小米一醒来 bluez 重建
        节点，重扫时的“第一个”换成了小米，谷歌随即全部失效 —— 操作员看到的是
        “有时灵有时不灵”。
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self._two_remotes())
            self.assertEqual(lc.find_devices("Voice_Remote", path),
                             ["/dev/input/event5", "/dev/input/event4"])

    def test_a_configured_name_limits_the_set_to_that_remote(self):
        """名字命中时不再顺带读别的 —— 配了遥控器的盒子不该被蓝牙键盘调频。"""
        both = self._two_remotes() + (
            'I: Bus=0005 Vendor=05ac Product=0255 Version=0111\n'
            'N: Name="Bluetooth Keyboard"\n'
            'B: EV=12001f\n'
            'H: Handlers=sysrq kbd event8 \n\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, both)
            self.assertEqual(lc.find_devices("Xiaomi", path), ["/dev/input/event5"])

    def test_two_remotes_with_the_same_name_are_both_read(self):
        """同一型号的两支（名字一样、地址不同）也是两支，不是一支。"""
        twin = (
            'I: Bus=0005 Vendor=0416 Product=0300 Version=0001\n'
            'N: Name="CMCC_Voice_Remote Keyboard"\n'
            'B: EV=100013\n'
            'H: Handlers=sysrq kbd event%d leds \n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, (twin % 3) + "\n" + (twin % 7))
            self.assertEqual(lc.find_devices("Voice_Remote", path),
                             ["/dev/input/event3", "/dev/input/event7"])

    def test_an_empty_match_means_no_name_preference(self):
        """``MRRC_LOCALCTL_MATCH=`` 不能变成“匹配一切”（那会把 USB 声卡也读进来）。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self._two_remotes())
            self.assertEqual(lc.find_devices("", path),
                             ["/dev/input/event5", "/dev/input/event4"])

    def test_device_name_comes_from_proc(self):
        """日志里必须能看出是**哪一支**发的键 —— 两支都配对时这是第一问题。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self._two_remotes())
            self.assertEqual(lc.device_name("/dev/input/event4", path),
                             "Chromecast Remote Keyboard")
            self.assertEqual(lc.device_name("/dev/input/event5", path),
                             "Xiaomi Bluetooth Remote 2 Keyboard")
            self.assertEqual(lc.device_name("/dev/input/event9", path), "")

    def test_find_device_stays_the_first_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self._two_remotes())
            self.assertEqual(lc.find_device("Voice_Remote", path), "/dev/input/event5")


class _FifoRemotes(unittest.TestCase):
    """两支遥控器同时驱动电台 —— 端到端走 `_pump`，并且**各用各的键位表**。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _fifo(self, name):
        path = os.path.join(self.tmp.name, name)
        os.mkfifo(path)
        return path

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFOs only")
    def test_two_remotes_use_their_own_maps_in_one_run(self):
        google = lc.Remote(self._fifo("google"), "Chromecast Remote Keyboard", "18d1:9450")
        xiaomi = lc.Remote(self._fifo("xiaomi"), "MI RC", "2717:32b8")
        ctl = lc.Controller(freq_hz=7_050_000)
        io = lc.LocalCtl(ctl, socket_path=os.path.join(self.tmp.name, "ctl.sock"))
        sent: list = []

        async def capture(messages):
            sent.extend(messages)

        io.send = capture

        def press(remote, scan, code, hold=False):
            fd = os.open(remote.path, os.O_WRONLY)
            try:
                os.write(fd, _ev(0x04, 0x04, scan))     # MSC_SCAN
                os.write(fd, _ev(0x01, code, 1))        # KEY press
                if hold:
                    os.write(fd, _ev(0x01, code, 2))    # autorepeat: 只有键码
            finally:
                os.close(fd)

        def release(remote, code):
            fd = os.open(remote.path, os.O_WRONLY)
            try:
                os.write(fd, _ev(0x01, code, 0))        # release: 只有键码
            finally:
                os.close(fd)

        async def run():
            with mock.patch.object(io, "candidates", return_value=[google, xiaomi]), \
                 mock.patch.object(lc, "RESCAN_INTERVAL_S", 0.05):
                pump = asyncio.create_task(io._pump())
                await asyncio.sleep(0.15)               # 两个节点都打开
                press(google, 0xc0223, 172, hold=True)  # 谷歌首页 → qsy（不发射）
                await asyncio.sleep(0.1)
                release(google, 172)                    # 松开只带键码
                press(xiaomi, 0x7004a, 102)             # 小米主页 → 一键 CQ
                await asyncio.sleep(0.5)
                io.request_stop()
                await asyncio.wait_for(pump, timeout=5)

        with self.assertLogs("mrrc.localctl", level="INFO") as captured:
            asyncio.run(run())
        logged = "\n".join(captured.output)
        # 谷歌的首页 -> 菜单（VFO/频道），小米的主页 -> 一键 CQ：同一个键码页
        # 上互不相干的两种动作，各走各的表。
        self.assertIn("[google Chromecast Remote Keyboard] key u:0xc0223 → menu", logged)
        self.assertIn("[xiaomi MI RC] key u:0x7004a → home", logged)
        # 自动重复没有 MSC_SCAN，**不能**掉进共享的 k:172 → 一键 CQ（发射）：
        # 全程只有小米那一下产生命令。
        self.assertEqual([m["field"] for m in sent], ["cq"])


if __name__ == "__main__":
    unittest.main()


class ChannelCycleCoverageTests(unittest.TestCase):
    """频道模式的 ▲▼ 必须能走到**每一个**保存的频道。

    现场（2026-11-17）：「储存的频率频道现在遥控器为啥不能轮转覆盖 6 个了」。
    游标原来是「离当前频率最近的那个频道」—— 一旦两个频道撞在同一个频点上
    （7.050 LSB 存两次很常见），最近者永远是**排在前面的那个**，于是循环
    在那两个之间来回，后面的频道永远轮不到。
    """

    def _ctl(self, **kw):
        return lc.Controller(**kw)

    SIX = ((0, 7_050_000, "LSB"), (1, 3_850_000, "LSB"), (2, 14_270_000, "USB"),
           (3, 7_050_000, "LSB"), (4, 21_240_000, "USB"), (5, 28_500_000, "USB"))

    def test_a_duplicate_frequency_does_not_trap_the_cursor(self):
        ctl = self._ctl(freq_hz=7_050_000, mode="LSB")
        ctl.channels = self.SIX
        tap(ctl, ("k:127",))                      # 菜单键 → 频道模式
        visited = []
        for _ in range(6):
            msgs = tap(ctl, ("u:0x70052",))       # ▲
            self.assertEqual(msgs[0]["field"], "mem")
            visited.append(msgs[0]["value"])
        self.assertEqual(sorted(visited), [0, 1, 2, 3, 4, 5],
                         f"轮转没覆盖全部 6 个：{visited}")

    def test_the_cursor_follows_a_channel_recalled_from_the_web(self):
        """网页上回放了别的频道：遥控器下一条 ▲ 要从**那个**频道往下走。"""
        ctl = self._ctl(freq_hz=7_050_000, mode="LSB")
        ctl.channels = self.SIX
        tap(ctl, ("k:127",))
        ctl.freq_hz = 21_240_000          # 模拟 _absorb 把电台真值写进来
        self.assertEqual(tap(ctl, ("u:0x70052",))[0]["value"], 5)

    def test_a_knob_turn_breaks_the_slot_and_falls_back_to_nearest(self):
        ctl = self._ctl(freq_hz=3_850_000, mode="LSB")
        ctl.channels = self.SIX
        tap(ctl, ("k:127",))
        tap(ctl, ("u:0x70052",))                  # → 14.270
        ctl.freq_hz = 3_860_000                        # 手拧了一下
        self.assertEqual(tap(ctl, ("u:0x70052",))[0]["value"], 2)


class PushedStateLineTests(unittest.TestCase):
    """服务端主动推的 `state` 行不能吃掉下一条命令的回复。

    频道表在网页上被改过之后，服务端会推一行 `state`（否则遥控器要等重连才
    轮得到新频道）。守护进程是「发一条、读一行」的，推送落在空档里就会先读到
    它 —— 必须吸收掉继续读，否则回复流整体错位一格。
    """

    class _FakeWriter:
        def write(self, data):
            pass

        async def drain(self):
            pass

        def is_closing(self):
            return False

        def close(self):
            pass

    class _FakeReader:
        def __init__(self, lines):
            self._lines = list(lines)

        async def readline(self):
            return self._lines.pop(0) if self._lines else b""

    def _daemon(self, lines):
        state = json.dumps({"type": "state", "freq": 21_240_000, "mode": "USB",
                            "channels": [{"index": 0, "freq": 7_050_000,
                                          "mode": "LSB"}]}).encode() + b"\n"
        reply = json.dumps({"ok": False, "error": "no such channel"}).encode() + b"\n"
        daemon = lc.LocalCtl(lc.Controller(freq_hz=7_050_000, mode="LSB"),
                             match="x")
        daemon._writer = self._FakeWriter()
        daemon._reader = self._FakeReader([state] + lines + [reply])
        return daemon

    def test_a_pushed_state_is_absorbed_and_the_real_reply_still_wins(self):
        daemon = self._daemon([])
        asyncio.run(daemon.send([{"field": "mem", "value": 9}]))
        # 推送里带来的真值被吸收（频道表 / 频率），而不是被当成「回复」
        self.assertEqual(daemon.controller.freq_hz, 21_240_000)
        self.assertEqual(len(daemon.controller.channels), 1)

    def test_the_reader_is_drained_exactly_up_to_the_answer(self):
        daemon = self._daemon([])
        asyncio.run(daemon.send([{"field": "mem", "value": 9}]))
        # 推送 + 真正的回复都被读走，缓冲区里不再剩行（剩下的会被下一条命令
        # 当成它自己的回复）
        self.assertEqual(daemon._reader._lines, [])


class TestPerRemoteIsolation(unittest.TestCase):
    """多支遥控器：私有的各管各的，共享的（电台真相）只有一份。

    设计见 docs/superpowers/specs/2026-12-12-multi-remote-architecture-design.md
    """

    def _pair(self, **shared):
        radio = lc.RadioView(**shared)
        a = lc.Controller(lc.KeyMap({"u:0x70028": "menu"}), radio=radio)
        b = lc.Controller(lc.KeyMap({"u:0x70028": "menu"}), radio=radio)
        return a, b, radio

    def test_each_remote_has_its_own_channel_mode(self):
        a, b, _ = self._pair(freq_hz=7_050_000)
        a.on_key(("u:0x70028",), True, now=1.0)          # A 进频道模式
        self.assertTrue(a.channel_mode)
        self.assertFalse(b.channel_mode)                 # B 不受影响
        # B 的 ▲ 仍是步进
        b.bands = (("40m", 7_000_000), ("40m", 7_100_000))
        self.assertEqual(b.on_key(("u:0x70052",), True, now=1.1),
                         [{"type": "set", "field": "freq", "value": 7_051_000}])

    def test_the_numeric_buffer_is_per_remote(self):
        a, b, _ = self._pair(freq_hz=14_000_000)
        for d in "705":
            a.on_key(digit(d), True, now=1.0)
        self.assertEqual(b.on_key(("u:0xc0041",), True, now=1.1),
                         [{"type": "set", "field": "qsy",
                           "value": {"freq": 7_050_000, "mode": "LSB"}}])

    def test_the_step_ladder_is_per_remote(self):
        a, b, _ = self._pair(freq_hz=7_050_000)
        a.on_key(("u:0x7004f",), True, now=1.0)          # A 变粗一档
        self.assertNotEqual(a.step_hz, b.step_hz)
        self.assertEqual(b.step_hz, lc.STEP_LADDER_HZ[1])

    def test_the_radio_truth_is_shared(self):
        a, b, radio = self._pair(freq_hz=7_050_000)
        a.on_key(("u:0x70052",), True, now=1.0)          # A 调频
        self.assertEqual(b.freq_hz, a.freq_hz)           # B 立刻看到
        radio.mode = "CW"
        self.assertEqual(a.mode, "CW")
        self.assertEqual(b.mode, "CW")

    def test_two_remotes_do_not_swallow_each_others_press(self):
        a, b, _ = self._pair(freq_hz=7_050_000)
        a.bands = b.bands = (("40m", 7_050_000), ("20m", 14_270_000))
        self.assertTrue(a.on_key(("u:0x70035",), True, now=1.0, source="/dev/a"))
        self.assertTrue(b.on_key(("u:0x70035",), True, now=1.0, source="/dev/b"))


class TestAddressOverrides(unittest.TestCase):
    """同一型号的两支要能各配各的：地址级覆盖优先于型号级。"""

    def _maps(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return lc.KeyMaps.load(str(path))

    def test_the_address_wins_over_the_model(self):
        maps = self._maps({
            "18d1:9450": {"u:0xc0223": "menu"},
            "AA:02:48:D4:40:4B": {"u:0xc0223": "qsy"},
        })
        self.assertEqual(maps.for_remote("18d1:9450", "AA:02:48:D4:40:4B")
                         .action_for(("u:0xc0223",)), "qsy")
        self.assertEqual(maps.for_remote("18d1:9450", "11:22:33:44:55:66")
                         .action_for(("u:0xc0223",)), "menu")

    def test_null_removes_an_action(self):
        maps = self._maps({"*": {"u:0xc0223": None}})
        self.assertIsNone(maps.for_remote("18d1:9450").action_for(("u:0xc0223",)))

    def test_an_address_without_overrides_gets_the_model_table(self):
        maps = self._maps({"18d1:9450": {"u:0xc0223": "menu"}})
        self.assertEqual(maps.for_remote("18d1:9450", "AA:BB:CC:DD:EE:FF")
                         .action_for(("u:0xc0223",)), "menu")


class TestSessionPerRemote(unittest.TestCase):
    def test_a_recreated_node_does_not_leave_a_stale_session(self):
        """bluez 重建节点会换 eventN：旧的 session 必须收掉，别留一份死状态。"""
        io = lc.LocalCtl(lc.Controller(), socket_path="/nonexistent/ctl.sock")
        old = lc.Remote("/dev/input/event3", "MI RC", "2717:32b8", "e8:55:40:ee:54:46")
        new = lc.Remote("/dev/input/event7", "MI RC", "2717:32b8", "e8:55:40:ee:54:46")
        io.session_for(old)
        io.sessions.pop(old.path, None)          # _read_path 的 finally 做的正是这一句
        io.session_for(new)
        self.assertEqual(list(io.sessions), ["/dev/input/event7"])

    def test_each_remote_gets_its_own_controller_over_one_view(self):
        io = lc.LocalCtl(lc.Controller(), socket_path="/nonexistent/ctl.sock")
        google = lc.Remote("/dev/input/event4", "Chromecast Remote Keyboard", "18d1:9450")
        mi = lc.Remote("/dev/input/event3", "MI RC", "2717:32b8")
        a, b = io.session_for(google), io.session_for(mi)
        self.assertIsNot(a, b)
        self.assertIs(a.radio, b.radio)                 # 共享电台真相
        self.assertIs(io.session_for(google), a)        # 同一个节点复用同一个 session


class TestPttRefCount(unittest.TestCase):
    """PTT 是引用计数，不是锁：任意一支松手都不影响别的支。"""

    ON = {"type": "set", "field": "ptt", "value": True}
    OFF = {"type": "set", "field": "ptt", "value": False}

    def _io(self):
        return lc.LocalCtl(lc.Controller(), socket_path="/nonexistent/ctl.sock")

    def test_two_remotes_do_not_lock_each_other(self):
        io = self._io()
        self.assertEqual(io.arbitrate_ptt([self.ON], "/dev/a"), [self.ON])
        self.assertEqual(io.arbitrate_ptt([self.ON], "/dev/b"), [])      # 已经按着
        self.assertEqual(io.arbitrate_ptt([self.OFF], "/dev/a"), [])     # B 还按着
        self.assertEqual(io.arbitrate_ptt([self.OFF], "/dev/b"), [self.OFF])

    def test_a_remote_that_disappears_releases_only_its_own_vote(self):
        io = self._io()
        io.arbitrate_ptt([self.ON], "/dev/a")
        io.arbitrate_ptt([self.ON], "/dev/b")
        self.assertEqual(io.release_source("/dev/a"), [])
        self.assertEqual(io.release_source("/dev/b"), [self.OFF])
        self.assertEqual(io.release_source("/dev/b"), [])    # 幂等

    def test_a_release_from_a_remote_that_never_keyed_is_ignored(self):
        io = self._io()
        self.assertEqual(io.arbitrate_ptt([self.OFF], "/dev/x"), [self.OFF])

    def test_non_ptt_commands_pass_through_untouched(self):
        io = self._io()
        msgs = [{"type": "set", "field": "freq", "value": 7_100_000}]
        self.assertEqual(io.arbitrate_ptt(msgs, "/dev/a"), msgs)


class TestIpcPtt(unittest.TestCase):
    """remote_mic 通过盒内 IPC 报语音会话：服务器那边始终只有一个 PTT 客户端。"""

    @unittest.skipUnless(_POSIX, "unix sockets only")
    def test_two_sources_share_one_refcount(self):
        with tempfile.TemporaryDirectory() as tmp:
            io = lc.LocalCtl(lc.Controller(), socket_path=os.path.join(tmp, "srv.sock"))
            io.ipc_path = os.path.join(tmp, "ctl.in")
            sent: list = []

            async def capture(messages):
                sent.extend(messages)

            io.send = capture

            async def run():
                server = asyncio.create_task(io._ipc_server())
                await asyncio.sleep(0.05)
                ra, wa = await asyncio.open_unix_connection(io.ipc_path)
                rb, wb = await asyncio.open_unix_connection(io.ipc_path)
                wa.write(b'{"source": "AA", "ptt": true}\n'); await wa.drain()
                wb.write(b'{"source": "BB", "ptt": true}\n'); await wb.drain()
                await asyncio.sleep(0.1)
                wa.write(b'{"source": "AA", "ptt": false}\n'); await wa.drain()
                await asyncio.sleep(0.1)
                wb.write(b'{"source": "BB", "ptt": false}\n'); await wb.drain()
                await asyncio.sleep(0.1)
                wa.close(); wb.close()
                await asyncio.sleep(0.1)
                server.cancel()
                try:
                    await server
                except asyncio.CancelledError:
                    pass

            asyncio.run(run())
            values = [m["value"] for m in sent if m.get("field") == "ptt"]
            self.assertEqual(values, [True, False])

    @unittest.skipUnless(_POSIX, "unix sockets only")
    def test_a_source_that_disconnects_drops_only_its_vote(self):
        with tempfile.TemporaryDirectory() as tmp:
            io = lc.LocalCtl(lc.Controller(), socket_path=os.path.join(tmp, "srv.sock"))
            io.ipc_path = os.path.join(tmp, "ctl.in")
            sent: list = []

            async def capture(messages):
                sent.extend(messages)

            io.send = capture

            async def run():
                server = asyncio.create_task(io._ipc_server())
                await asyncio.sleep(0.05)
                ra, wa = await asyncio.open_unix_connection(io.ipc_path)
                rb, wb = await asyncio.open_unix_connection(io.ipc_path)
                wa.write(b'{"source": "AA", "ptt": true}\n'); await wa.drain()
                wb.write(b'{"source": "BB", "ptt": true}\n'); await wb.drain()
                await asyncio.sleep(0.1)
                wa.close()                       # AA 的进程没了（掉线/退出）
                await asyncio.sleep(0.15)
                self.assertIn(True, [m["value"] for m in sent if m.get("field") == "ptt"])
                wb.close()
                await asyncio.sleep(0.15)
                server.cancel()
                try:
                    await server
                except asyncio.CancelledError:
                    pass

            asyncio.run(run())
            values = [m["value"] for m in sent if m.get("field") == "ptt"]
            self.assertEqual(values, [True, False])   # 只有全部走光才 False
