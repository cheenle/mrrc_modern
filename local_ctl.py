"""
Local control surface — a Bluetooth/IR remote driving the radio on-box.
=======================================================================

The operator stands next to the box, points a remote at it and tunes: no
browser, no phone.  The remote is an ordinary Bluetooth HID device (a China
Mobile voice remote was the first one measured, see SDD AD-028), so the key
events arrive on ``/dev/input/eventN`` after bluez builds the HID device.

Two layers, deliberately separated:

* **pure logic** (no I/O, unit-testable): ``InputEvent`` decoding, ``KeyMap``,
  ``NumericEntry`` and ``Controller`` — a key press in, radio commands out.
* **I/O** (``LocalCtl.run``): open the evdev node and write one JSON line per
  command to the server's local control socket (``/run/mrrc/localctl.sock``,
  0600, same user as the server).  The socket's permission *is* the
  authentication: a physical button has no web password, and making the daemon
  log in instead tripped the server's five-logins-per-five-minutes guard.

Safety rules that are *not* negotiable (they mirror the browser's PTT rules,
SDD ch15 §15.6):

* a PTT release is sent on key release, on SIGTERM/SIGINT, and before any
  reconnect — a remote that dies must never leave the radio keyed;
* the hold is bounded by ``MRRC_PTT_MAX_TX_SECONDS`` (the server enforces the
  same limit, this is the local half).

Key identity
------------
evdev reports a *usage* (``MSC_SCAN``) and a *keycode*.  Three buttons on the
measured remote map to keycode 240 (``KEY_UNKNOWN``) — 设置 / M / # — so the
keymap keys on the **usage** and the reader hands it to the controller
together with the key event.  Standard keys keep a ``k:<code>`` fallback so a
different remote still works for the common buttons.

Environment
-----------
``MRRC_LOCALCTL_DEVICE``  explicit ``/dev/input/eventN`` (default: auto-find)
``MRRC_LOCALCTL_MATCH``   substring of the device name; **every** matching device
                          is read (empty = no name preference, and then every
                          Bluetooth device that reports keys is read)
``MRRC_LOCALCTL_KEYMAP``  JSON file overriding individual keys (path).  A flat
                          object overrides **every** remote; ``{"*": {…}, "18d1:9450":
                          {…}}`` overrides one HID ``vendor:product`` model only.
``MRRC_LOCALCTL_STEP``    frequency step in Hz (default 1000)
``MRRC_WEB_PORT``         server port on loopback (default 8888)
``MRRC_WEB_PASSWORD``     password used to obtain a session token
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

log = logging.getLogger("mrrc.localctl")

# ── evdev wire format ───────────────────────────────────────────────────────
# struct input_event on 64-bit Linux: time_t, suseconds_t, __u16, __u16, __s32
INPUT_EVENT = struct.Struct("=qqHHi")
EV_SYN, EV_KEY, EV_MSC = 0x00, 0x01, 0x04
MSC_SCAN = 0x04
KEY_RELEASE, KEY_PRESS, KEY_REPEAT = 0, 1, 2

# ── default keymap (measured 2026-10-17 on the China Mobile voice remote) ───
# Usage values are the HID usages from MSC_SCAN; ``k:`` entries are keycodes.
DEFAULT_KEYMAP: dict[str, str] = {
    "u:0x7003e": "ptt",        # 语音 ── KEY_F5
    "u:0x70066": "power",      # 电源 ── KEY_POWER
    "u:0x70052": "freq_up",    # ▲
    "u:0x70051": "freq_down",  # ▼
    "u:0x70050": "step_down",  # ◀  finer step (index −1)
    "u:0x7004f": "step_up",    # ▶  coarser step (index +1)
    "u:0xc0041": "enter",      # 确定 (consumer page; the measured remote sends this, not 0x70058)
    "u:0xc0223": "home",       # 首页
    "u:0xc0224": "cancel",     # 返回
    "u:0x70065": "menu",       # 菜单
    "u:0xc00eb": "mode_next",  # 设置
    "u:0xc00f0": "aux",        # M
    "u:0x7004b": "band_up",    # 频道 +
    "u:0x7004e": "band_down",  # 频道 −
    "u:0x70055": "star",       # *
    "u:0x700cc": "hash",       # #
    # Xiaomi Bluetooth Remote 2 (ATVV voice remote, measured 2026-11-10).  Its
    # OK/Back/Home use the keyboard page, not the consumer page the CMCC remote
    # sends, and 音量 only exists as the keyboard keycode fallback below.
    "u:0x70028": "enter",      # 确定 ── KEY_ENTER
    # 电视键（2026-11-14 实测）：它**发蓝牙**，不是移动那支只发红外 —— 实测
    # `u:0x70035` / keycode 41（KEY_GRAVE）。操作员指定它换波段。
    "u:0x70035": "band_next",  # 电视 ── 换到下一个波段
    "u:0x700f1": "cancel",     # 返回 ── KEY_BACK
    "u:0x7004a": "home",       # 主页 ── KEY_HOME
    # digits (USB HID keyboard page: 0x1E..0x26 = 1..9, 0x27 = 0)
    "u:0x7001e": "digit:1",
    "u:0x7001f": "digit:2",
    "u:0x70020": "digit:3",
    "u:0x70021": "digit:4",
    "u:0x70022": "digit:5",
    "u:0x70023": "digit:6",
    "u:0x70024": "digit:7",
    "u:0x70025": "digit:8",
    "u:0x70026": "digit:9",
    "u:0x70027": "digit:0",
    # keycode fallbacks (these report clean keycodes on the measured remote)
    "k:115": "vol_up",         # KEY_VOLUMEUP
    "k:114": "vol_down",       # KEY_VOLUMEDOWN
    "k:63": "ptt",             # KEY_F5, same button as the usage above
    "k:353": "enter",          # KEY_SELECT, the 确定 key when usage differs
    "k:172": "home",           # KEY_HOMEPAGE
    "k:158": "cancel",         # KEY_BACK
    "k:127": "menu",           # KEY_COMPOSE
}

#: 每支遥控器自己的键位，按 HID ``vendor:product`` 认，**不按名字**——名字是厂商
#: 随手起的，同一型号的两支写同一个名字，换固件还可能变。表里只写与
#: :data:`DEFAULT_KEYMAP` 不同的条目；未登在此的型号直接共用默认表。
#:
#: 为什么要分开：谷歌那支的「首页」是普通导航键，按一下就一键 CQ（发射）是事故，
#: 而小米那支的主页键是操作员 2026-11-14 亲自指定的 CQ。两支共用一个动作只能
#: 牺牲一支，所以从 2026-12-11 起按型号各管各的。
PROFILE_KEYMAPS: dict[str, dict[str, str]] = {
    # 小米蓝牙语音遥控器 2 / 2 Pro（实测 2026-11-10，盒子 217）。
    # 2026-12-28 按 IC-705 用户的现场反馈改键：上下调频、**左右换波段**、
    # **菜单键切模式**；音量 ± 不动。此前左右是换步进档（没有屏幕、看不出
    # 档位），菜单键切 VFO↔频道；而 UV 模式下上下键“换波段”不是本表的问题，
    # 是 `band_span`/钳位只认识短波（见 `BAND_EDGES_HZ` 注释）。
    "2717:32b8": {
        "u:0x70050": "band_prev",  # ◀ 上一个波段（替代电视键的换波段）
        "u:0x7004f": "band_next",  # ▶ 下一个波段
        "k:105": "band_prev",      # ◀ 的键码回退（自动重复只带键码）
        "k:106": "band_next",
        "u:0x70065": "mode_next",  # 菜单 → 模式循环（MODE）
        "k:127": "mode_next",      # 菜单键的键码回退（KEY_COMPOSE）
    },
    # Chromecast with Google TV remote (实测 2026-12-11，盒子 217）。它的方向键与
    # 语音在**消费页**（`0xc004x`），默认表里的键盘页箭头对它一条都不生效。
    "18d1:9450": {
        "u:0xc0042": "freq_up",    # ▲
        "u:0xc0043": "freq_down",  # ▼
        "u:0xc0044": "step_down",  # ◀
        "u:0xc0045": "step_up",    # ▶
        # 语音键 ``0xc0189``（hidraw 原始报告 ``02 89 01``）**故意不映射成 PTT**：
        # 这支遥控器按下语音键做的是**开 ATVV 语音会话**，发射由 `remote_mic.py`
        # 按会话键控（会话开始 = PTT on，结束 = PTT off）。若这里再绑一个 PTT，
        # 键的「松开」会比会话结束早，音频还在送、发射已经被掐掉。
        # **`0xc019e` 是电源**，曾被当成语音映射到 PTT —— 按电源就发射，靠 hidraw
        # 原始报告才发现（短按语音不报事件，两个键的先后顺序把标签弄反了）。
        # 首页 / Netflix → VFO ↔ 频道。这支遥控器**没有菜单键**，而频道模式只有
        # 菜单键能进出 —— 不补一个出口，一旦被另一支遥控器切进去就再也出不来。
        # 这两个键都不发射、不改频率，按错也只是换个显示模式（2026-12-11 操作员指定）。
        "u:0xc0223": "menu",       # 首页
        "u:0xc0078": "menu",       # Netflix
        "u:0xc0077": "mode_next",  # YouTube → 模式循环（LSB/USB/CW/…）
        # 电源 ``0xc019e`` 故意不映射：这支遥控器上它是**真的**按键事件，随手一按
        # 不能发射，也不能关盒子（盒子的 logind 已经 HandlePowerKey=ignore）。
    },
}

# Mode cycle order used by the 设置 key.  Only modes the current radio
# advertises are cycled — see Controller.set_available_modes().
MODE_CYCLE = ("LSB", "USB", "CW", "AM", "FM", "FT8")

STEP_LADDER_HZ = (100, 1000, 5000, 10000, 100000)

#: 「确定」键在没有待提交数字时的落点 —— 操作员指定的 40 m 常用频点（2026-11-14）：
#: 按一下就回到 7.050 LSB，不用先输入数字。
HOME_SPOT_HZ, HOME_SPOT_MODE = 7_050_000, "LSB"

#: 一键 CQ 的音频约 6.1 s。这个窗口内再按一次主页键就是**中止**这次呼叫；超过窗口
#: 再按就是新的一次 —— 遥控器没有屏幕，所以"同一个键第二次按下去会发生什么"必须
#: 由时间决定，而不是由它记不住的界面状态决定。
CQ_ABORT_WINDOW_S = 10.0

#: "边沿动作"（换波段、QSY、频道回放、模式循环、数字键…）的按下记忆时长。
#: 小米遥控器 2 **按住时以 PRESS(value=1) 连发**，约 250 ms 一次，而不是内核
#: autorepeat（value=2，`REPEATABLE` 已经挡住）。2026-11-14 现场（盒子 217）：
#: 按住电视键一秒，12 条 `band_next` 全部执行，电台从 10.14 MHz 一路跳到
#: 1.8455 MHz —— 操作员看到的就是"频率乱跳"。所以边沿动作自己要看"松手了
#: 没有"，而不是把每个 PRESS 都当成新按键。
#:
#: 它同时是**丢失 RELEASE 的兜底**：只发 PRESS 的固件不能把键永久锁死，超过
#: 这个时长之后的同一个动作照样生效。手机上人手连按（100–200 ms 一下）有
#: RELEASE，所以不会被吞掉 —— 不能用时间窗代替 RELEASE 判断。
HELD_STALE_S = 1.5

#: 多久重读一次 ``/proc/bus/input/devices``。BLE 遥控器空闲时会断链、按键时再连，
#: bluez 随之拆掉/重建节点，节点集合是**流动**的；两秒足够短（刚唤醒就按下的键
#: 仍会落到新节点上），也足够长（一次读 /proc 的开销可以忽略）。
RESCAN_INTERVAL_S = 2.0

#: The radio's AF gain is a **0-255 register** (`radio_state.af_gain`; Yaesu
#: `AG0xxx`, Icom `LVL_AF`), while a remote's volume key reads as a percentage.
#: The percentage has to be scaled on the way out: sending it raw topped the
#: radio out at 100/255 = 39 % of full scale, so "hold 音量 up" stopped short of
#: the loudest the set could do (2026-10-18).  The web UI does the same
#: conversion the other way for RF gain (`ft710_ui.js`, `/255*100`).
AF_GAIN_MAX = 255
VOLUME_STEP_PCT = 5

#: Radios without a radio-side AF gain (the SunSDR2DX reports
#: ``has_af_gain=False``) still have the box's RX fan-out level (AD-032), the
#: same number the web UI's 🔊 Vol slider writes.  Its range is the server's
#: ``audio_levels.RX_LIMITS``; a key press steps it by LEVEL_STEP_DB.
RX_DB_LIMITS = (-20.0, 30.0)
LEVEL_STEP_DB = 3.0


def gain_from_volume(pct: float) -> int:
    """Percentage of full volume → the radio's 0-255 AF gain register."""
    return max(0, min(AF_GAIN_MAX, round(pct / 100 * AF_GAIN_MAX)))


def volume_from_gain(gain: float) -> int:
    """The radio's 0-255 AF gain → the percentage the keys step in."""
    return max(0, min(100, round(gain / AF_GAIN_MAX * 100)))

BAND_EDGES_HZ = (
    (1_800_000, 2_000_000),      # 160 m
    (3_500_000, 4_000_000),      # 80 m
    (5_000_000, 5_500_000),      # 60 m
    (7_000_000, 7_300_000),      # 40 m
    (10_100_000, 10_150_000),    # 30 m
    (14_000_000, 14_350_000),    # 20 m
    (18_068_000, 18_168_000),    # 17 m
    (21_000_000, 21_450_000),    # 15 m
    (24_890_000, 24_990_000),    # 12 m
    (28_000_000, 29_700_000),    # 10 m
    (50_000_000, 54_000_000),    # 6 m
    # 这张表是**电台的调谐范围**，不是“短波表”：IC-705 的 4 m / 2 m / 70 cm
    # 就在这些频率上。少了它们，145.500 MHz 按上下键会落进“不在任何波段”的
    # 兜底分支，被 30 kHz–60 MHz 的钳位直接扔到 60 MHz 或 0.03 MHz
    # （2026-12-28 现场：UV 模式方向键“直接换波段”）。
    (70_000_000, 70_500_000),    # 4 m
    (144_000_000, 148_000_000),  # 2 m
    (430_000_000, 440_000_000),  # 70 cm
)

#: 遥控器的调谐范围（数字输入的上限与不在任何波段时的步进钳位）。60 MHz
#: 只够 HF+6 m；IC-705 的 2 m/70 cm 在 144/430 MHz（整机接收上限 470 MHz）。
#: 数字键最多 6 位 kHz（999.999 MHz），钳位留在 500 MHz —— 再往上电台也不收。
TUNING_MIN_HZ = 30_000
TUNING_MAX_HZ = 500_000_000

#: Where 频道 +/− lands.  Fixed spots, not "the same relative offset in the next
#: band": the remote has no display, so a landing point that depends on where
#: the operator happened to be is not a landing point an operator can predict.
#: Field plan (2026-10-18): 10 MHz and below → LSB, above → USB, 29.600 → FM.
#: Edit this table to change the channels — the mode travels with the frequency.
PRESET_CHANNELS = (
    (3_850_000, "LSB"),      # 80 m
    (7_050_000, "LSB"),      # 40 m
    (10_100_000, "USB"),     # 30 m
    (14_270_000, "USB"),     # 20 m
    (21_240_000, "USB"),     # 15 m
    (28_500_000, "USB"),     # 10 m
    (29_600_000, "FM"),      # 10 m FM calling
)


# ── pure layer ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class InputEvent:
    type: int
    code: int
    value: int


def parse_events(blob: bytes) -> Iterator[InputEvent]:
    """Decode a buffer of ``input_event`` structs (ignores a partial tail)."""
    count = len(blob) // INPUT_EVENT.size
    for i in range(count):
        _sec, _usec, ev_type, ev_code, ev_value = INPUT_EVENT.unpack_from(blob, i * INPUT_EVENT.size)
        yield InputEvent(ev_type, ev_code, ev_value)


def key_ids(scan_usage: Optional[int], keycode: int) -> tuple[str, ...]:
    """Candidate identities for one key press, most specific first."""
    ids = []
    if scan_usage is not None:
        ids.append(f"u:0x{scan_usage:x}")
    ids.append(f"k:{keycode}")
    return tuple(ids)


class KeyMap:
    """Usage/keycode → action name, with a JSON override file."""

    def __init__(self, mapping: Optional[dict[str, str]] = None):
        self._map = dict(DEFAULT_KEYMAP)
        if mapping:
            for key, action in mapping.items():
                key = str(key).lower()
                if action is None:          # 显式取消（例如「电源键不许发射」）
                    self._map.pop(key, None)
                else:
                    self._map[key] = action

    @classmethod
    def load(cls, path: Optional[str] = None) -> "KeyMap":
        if not path or not os.path.exists(path):
            return cls()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            log.warning("keymap %s unreadable (%s), using defaults", path, exc)
            return cls()
        if not isinstance(data, dict):
            log.warning("keymap %s is not an object, using defaults", path)
            return cls()
        return cls(data)

    def action_for(self, ids: Iterable[str]) -> Optional[str]:
        for key in ids:
            act = self._map.get(key.lower())
            if act:
                return act
        return None


class KeyMaps:
    """One :class:`KeyMap` per remote model, plus the shared default table.

    :data:`PROFILE_KEYMAPS` holds the shipped per-model differences (a Google TV
    remote's 首页 must not key the transmitter just because a Xiaomi's does) and
    the JSON file named by ``MRRC_LOCALCTL_KEYMAP`` overlays individual keys on
    top.  A **flat** file (every key starts with ``u:``/``k:``) applies to every
    remote — that is the shape which existed before per-model tables; a
    **nested** file ``{"*": {…}, "18d1:9450": {…}}`` targets one model, with
    ``*`` standing for all of them.
    """

    def __init__(self, overrides: Optional[dict] = None):
        self._overrides = overrides if isinstance(overrides, dict) else {}
        self._cache: dict[str, KeyMap] = {}

    @classmethod
    def load(cls, path: Optional[str] = None) -> "KeyMaps":
        if not path or not os.path.exists(path):
            return cls()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            log.warning("keymap %s unreadable (%s), using defaults", path, exc)
            return cls()
        if not isinstance(data, dict):
            log.warning("keymap %s is not an object, using defaults", path)
            return cls()
        flat = all(str(key).startswith(("u:", "k:")) for key in data)
        if flat:
            return cls({"*": data})
        # 型号 / 地址都按小写存：``U: Uniq=`` 给的是大写地址，用户手写的也是。
        return cls({str(k).lower(): v for k, v in data.items()})

    def for_model(self, model: str) -> KeyMap:
        """The map for one remote model (``""`` = unknown → shared default)."""
        return self.for_remote(model, "")

    def for_remote(self, model: str, address: str = "") -> KeyMap:
        """型号表 + 这一支的地址表（地址优先，同型号的多支才能各配各的）。"""
        model_key = (model or "").lower()
        address_key = (address or "").lower()
        cache_key = f"{model_key}|{address_key}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        # 叠加顺序：出厂表（KeyMap 自带）→ 型号差异 → "*" → 型号覆盖 → 地址覆盖。
        # "*" 必须在型号差异**之后**，否则它取消不掉出厂表里的动作（`null`）。
        mapping: dict[str, str] = {}
        mapping.update(PROFILE_KEYMAPS.get(model_key, {}))
        mapping.update(self._entries(self._overrides.get("*")))
        mapping.update(self._entries(self._overrides.get(model_key)))
        if address_key:
            mapping.update(self._entries(self._overrides.get(address_key)))
        # KeyMap 自己从 DEFAULT_KEYMAP 起步，所以这里只叠**差异**。
        self._cache[cache_key] = KeyMap(mapping)
        return self._cache[cache_key]

    @staticmethod
    def _entries(value) -> dict:
        return value if isinstance(value, dict) else {}


class NumericEntry:
    """Digits typed on the remote → a frequency in kHz → Hz.

    ``7 0 5 0`` on 确定 becomes 7 050 000 Hz.  A 3-decimal form (``7 0 5 0 0``)
    is read as kHz with a trailing 0 that would overflow, so the buffer is
    clamped to the highest plausible band and committed as-is: the operator
    sees the result on the dial and corrects, which beats silently guessing.
    """

    TIMEOUT_S = 3.0
    MAX_DIGITS = 6

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._digits = ""
        self._stamp = 0.0

    @property
    def pending(self) -> str:
        return self._digits

    def push(self, digit: str, now: Optional[float] = None) -> None:
        if not digit.isdigit():
            return
        now = self._clock() if now is None else now
        if self._digits and now - self._stamp > self.TIMEOUT_S:
            self._digits = ""
        if len(self._digits) < self.MAX_DIGITS:
            self._digits += digit
        self._stamp = now

    def clear(self) -> None:
        self._digits = ""

    def commit(self, now: Optional[float] = None) -> Optional[int]:
        """Return Hz, or None when the buffer is empty / stale."""
        now = self._clock() if now is None else now
        digits = self._digits
        self._digits = ""
        if not digits:
            return None
        if now - self._stamp > self.TIMEOUT_S:
            return None
        try:
            hz = int(digits) * 1000          # kHz on the remote, Hz on the wire
        except ValueError:                   # the buffer only ever holds 0-9
            return None
        if hz < 100_000 or hz > TUNING_MAX_HZ:
            return None
        return hz


def band_span(freq_hz: int) -> tuple[int, int]:
    """这次频率所在的波段边缘；不在任何业余波段里就给全段范围。"""
    for low, high in BAND_EDGES_HZ:
        if low <= freq_hz <= high:
            return low, high
    return TUNING_MIN_HZ, TUNING_MAX_HZ


def clamp_step(index: int) -> int:
    return max(0, min(len(STEP_LADDER_HZ) - 1, index))


def step_freq(freq_hz: int, step_hz: int, up: bool) -> int:
    """Step the dial, wrapping inside the band that contains the current spot."""
    target = freq_hz + (step_hz if up else -step_hz)
    low, high = band_span(freq_hz)
    if low <= freq_hz <= high:
        if target > high:
            return low
        if target < low:
            return high
        return target
    return max(TUNING_MIN_HZ, min(TUNING_MAX_HZ, target))


def next_channel(freq_hz: int, up: bool, presets=None):
    """Step 频道 +/− along the preset table, wrapping at both ends.

    Returns ``(frequency_hz, mode_name)``.  A bare frequency that sits on no
    preset starts from the nearest one, so the first press always lands on a
    known spot instead of somewhere between two.
    """
    table = PRESET_CHANNELS if presets is None else presets
    if not table:
        return freq_hz, ""
    idx = nearest_preset(freq_hz, table)
    return table[(idx + (1 if up else -1)) % len(table)]


def nearest_preset(freq_hz: int, presets=None) -> int:
    """Index of the preset a bare frequency belongs to (nearest by distance)."""
    table = PRESET_CHANNELS if presets is None else presets
    return min(range(len(table)), key=lambda i: abs(table[i][0] - freq_hz))


def next_mode(current: str, cycle=MODE_CYCLE) -> str:
    if not cycle:
        return current
    cur = (current or "").upper()
    try:
        idx = cycle.index(cur)
    except ValueError:
        return cycle[0]
    return cycle[(idx + 1) % len(cycle)]


@dataclass
@dataclass
class RadioView:
    """The radio's own truth — **shared** by every remote.

    多支遥控器架构（`docs/superpowers/specs/2026-12-12-multi-remote-architecture-design.md`）：
    这一份里的每个字段都来自服务器回读，所以第二支遥控器必须看到同一组值；
    它们**不属于任何一支遥控器**。
    """

    freq_hz: int = 7_050_000
    mode: str = "USB"
    #: Percent of the radio's AF gain (0-100), *not* the 0-255 register: press
    #: steps stay 5 % of travel either way.  Scaled by ``gain_from_volume`` on
    #: the way out, and seeded from the radio by ``LocalCtl._absorb``.
    volume: int = 50
    #: Box-level RX fan-out gain in dB (server ``audio_levels.rx_db``).
    rx_db: float = 0.0
    #: Does the connected backend have a radio-side AF gain?  The server sends
    #: ``af_gain_supported`` in its state line and every reply.  When it is
    #: false (SunSDR2DX, ...) the volume keys move the box's RX fan-out level
    #: instead — the same number the web UI's 🔊 Vol slider writes (AD-032).
    #: Start optimistic: an older server that does not send the flag keeps the
    #: pre-existing AF-gain behaviour.
    af_gain_supported: bool = True
    modes: tuple[str, ...] = MODE_CYCLE
    #: 电台真实的波段表 ``[(name, default_freq), …]``，服务端从 `backend.bands`
    #: 下发 —— 硬编码一张"业余波段"表会在 FT-891（只有 HF+6 m）或 IC-705 上撒谎。
    bands: tuple = ()
    #: 保存的频道 ``[(slot, freq, mode), …]``，服务端从 `mem_channels.json` 下发。
    #: **slot 是服务端的槽号**，不是这里的下标：中间的空槽会被丢掉，按序号回放
    #: 必须说服务端听得懂的那个号。
    channels: tuple = ()


class Controller:
    """One remote's key state + the shared radio view → radio commands.

    **每支私有的**（就在这个对象里）：步进档位、VFO/频道模式、数字输入缓冲、
    「这个键还按着」的记忆、CQ 中止窗口。**共享的**（`self.radio`）：频率、模式、
    AF 增益、RX 电平、波段表、保存的频道 —— 全部来自服务器回读，所以第二支遥控器
    必须看到同一组值。两支遥控器 = 两个 ``Controller`` 共用一份 ``RadioView``。
    """

    #: 共享字段（代理到 ``self.radio``）：写在这里是为了让 ``Controller(freq_hz=…)``
    #: 这种单支用法（测试与老的调用点）不用改。
    SHARED_FIELDS = ("freq_hz", "mode", "volume", "rx_db", "af_gain_supported",
                     "modes", "bands", "channels")

    def __init__(self, keymap: Optional[KeyMap] = None, *,
                 radio: Optional[RadioView] = None,
                 step_index: int = 1, channel_mode: bool = False,
                 channel_slot: Optional[int] = None,
                 **shared) -> None:
        self.radio = radio if radio is not None else RadioView()
        for key, value in shared.items():
            if key not in self.SHARED_FIELDS:
                raise TypeError(f"unexpected argument {key!r}")
            setattr(self.radio, key, value)
        self.keymap = keymap if keymap is not None else KeyMap()
        self.step_index = step_index
        self.channel_mode = channel_mode
        self.channel_slot = channel_slot
        self.numeric = NumericEntry()
        self._repeat_at: dict = {}
        self._held: dict = {}
        self.ptt_held = False
        self.cq_at: Optional[float] = None

    # -- shared truth (proxied, so the bodies below read as before) ----------
    @property
    def freq_hz(self) -> int:
        return self.radio.freq_hz

    @freq_hz.setter
    def freq_hz(self, value: int) -> None:
        self.radio.freq_hz = value

    @property
    def mode(self) -> str:
        return self.radio.mode

    @mode.setter
    def mode(self, value: str) -> None:
        self.radio.mode = value

    @property
    def volume(self) -> int:
        return self.radio.volume

    @volume.setter
    def volume(self, value: int) -> None:
        self.radio.volume = value

    @property
    def rx_db(self) -> float:
        return self.radio.rx_db

    @rx_db.setter
    def rx_db(self, value: float) -> None:
        self.radio.rx_db = value

    @property
    def af_gain_supported(self) -> bool:
        return self.radio.af_gain_supported

    @af_gain_supported.setter
    def af_gain_supported(self, value: bool) -> None:
        self.radio.af_gain_supported = value

    @property
    def modes(self) -> tuple[str, ...]:
        return self.radio.modes

    @modes.setter
    def modes(self, value: tuple[str, ...]) -> None:
        self.radio.modes = value

    @property
    def bands(self) -> tuple:
        return self.radio.bands

    @bands.setter
    def bands(self, value: tuple) -> None:
        self.radio.bands = value

    @property
    def channels(self) -> tuple:
        return self.radio.channels

    @channels.setter
    def channels(self, value: tuple) -> None:
        self.radio.channels = value

    REPEATABLE = frozenset({"freq_up", "freq_down", "vol_up", "vol_down",
                            "level_up", "level_down"})
    #: The measured remote repeats every ~44 ms (~23/s).  A 50 ms floor dropped
    #: every single repeat and made holding the key look dead; 40 ms lets them
    #: through, and the control socket's reply (the server answers after the CAT
    #: write) paces anything faster.
    REPEAT_MIN_INTERVAL_S = 0.04

    @property
    def step_hz(self) -> int:
        return STEP_LADDER_HZ[clamp_step(self.step_index)]

    def channel_index(self) -> int:
        """当前在**哪一条**保存的频道上。

        先信上一次回放的槽（``channel_slot``）—— 只要频率还停在那个槽的频点上。
        只有它不再成立（手拧旋钮、网页回放别处、直接输频）才退回「最近的那个」。

        为什么不能永远用「最近」：两个频道撞在同一个频点上很常见（7.050 LSB 存
        两次），最近者永远是**排在前面的那个**，于是 ▲▼ 在这两条之间来回，后面的
        频道永远轮不到 —— 2026-11-17 现场「遥控器不能轮转覆盖 6 个」就是这么来的。
        """
        freqs = [freq for _slot, freq, _mode in self.channels]
        if not freqs:
            return 0
        slot = self.channel_slot
        if (slot is not None and 0 <= slot < len(freqs)
                and freqs[slot] == self.freq_hz):
            return slot
        return min(range(len(freqs)), key=lambda i: abs(freqs[i] - self.freq_hz))

    def band_index(self) -> int:
        """当前所在的波段；不在任何波段里就用最近的那个。"""
        if not self.bands:
            return 0
        for i, (_name, freq) in enumerate(self.bands):
            low, high = band_span(freq)
            if low <= self.freq_hz <= high:
                return i
        return min(range(len(self.bands)),
                   key=lambda i: abs(self.bands[i][1] - self.freq_hz))

    def _step_channel(self, up: bool) -> list[dict]:
        """频道模式下 ▲▼：换下一个保存的频道（到底回绕）。"""
        index = (self.channel_index() + (1 if up else -1)) % len(self.channels)
        slot, freq, mode = self.channels[index]
        self.channel_slot = index
        self.freq_hz = freq
        if mode:
            self.mode = mode
        # `mem` 是服务端的**原子**回放（先频率、再模式、再补频率），不是两次 set：
        # 两次 set 之间的中间态会被轮询抓走，把模式改回波段栈里的旧值。
        return [{"type": "set", "field": "mem", "value": slot}]

    def _cycle_band(self, step: int = 1) -> list[dict]:
        """换到下一个 / 上一个波段（服务端下发的真实波段表，含默认频点）。

        TV 键走 ``band_next``；小米遥控器的 ◀ ▶ 分别是 ``band_prev`` / ``band_next``。
        """
        name, freq = self.bands[(self.band_index() + step) % len(self.bands)]
        self.numeric.clear()
        self.freq_hz = freq
        return [{"type": "set", "field": "band", "value": name}]

    def on_key(self, ids: Iterable[str], pressed: bool, now: Optional[float] = None,
               repeat: bool = False, keymap: Optional["KeyMap"] = None,
               source: str = "") -> list[dict]:
        """Translate one key event into protocol messages (possibly none).

        ``repeat`` marks an autorepeat event (the key is being held).  Only the
        continuous actions act on it, and no faster than REPEAT_MIN_INTERVAL_S.

        ``keymap`` is the map of the remote that sent the key (each modelled
        remote has its own, see :data:`PROFILE_KEYMAPS`), and ``source`` its
        node: the "has this key been held" memory is kept **per remote**, so a
        press on one remote can never swallow the next press on another.
        """
        action = (keymap or self.keymap).action_for(ids)
        if not action:
            return []
        held_key = (source, action)
        now = time.monotonic() if now is None else now
        if repeat:
            # An autorepeat arrives with pressed=False (evdev value 2), so
            # "held" is exactly what repeat means; requiring pressed=True here
            # threw away every repeat and made a held key look dead.
            if action not in self.REPEATABLE:
                return []
            last = self._repeat_at.get(held_key)
            if last is not None and now - last < self.REPEAT_MIN_INTERVAL_S:
                return []
            self._repeat_at[held_key] = now
            pressed = True

        # Edge debounce: one press, one action.  The Xiaomi remote repeats
        # **PRESS** (value 1) every ~250 ms while a key is down — not the
        # kernel's autorepeat (value 2, which REPEATABLE already filters) — so
        # without this a one-second hold on the TV key walks the whole band
        # table (2026-11-14, box 217: twelve `band_next`, twelve real CAT
        # changes, 10.14 MHz → 1.8455 MHz).
        if not pressed:
            # A release is the only honest "the operator lifted the key".
            self._held.pop(held_key, None)
        elif action not in self.REPEATABLE:
            since = self._held.get(held_key)
            if since is not None and now - since < HELD_STALE_S:
                return []                       # the firmware's own repeat
            self._held[held_key] = now

        if action.startswith("digit:"):
            if pressed:
                self.numeric.push(action.split(":", 1)[1], now)
            return []

        if action == "ptt":
            if pressed and not self.ptt_held:
                self.ptt_held = True
                return [{"type": "set", "field": "ptt", "value": True}]
            if not pressed and self.ptt_held:
                self.ptt_held = False
                return [{"type": "set", "field": "ptt", "value": False}]
            return []

        if not pressed:
            return []

        if action == "enter":
            hz = self.numeric.commit(now)
            if hz is None:
                # 没有待提交的数字 → 回到 40 m 常用频点（操作员 2026-11-14 指定）。
                # 频率和模式必须**一起**下发：分开两次 set 时，中间的半套状态会被
                # 轮询抓走、模式被波段栈改回旧的（`qsy` 就是服务端那条原子路径）。
                self.numeric.clear()
                self.freq_hz, self.mode = HOME_SPOT_HZ, HOME_SPOT_MODE
                return [{"type": "set", "field": "qsy",
                         "value": {"freq": HOME_SPOT_HZ, "mode": HOME_SPOT_MODE}}]
            self.freq_hz = hz
            return [{"type": "set", "field": "freq", "value": hz}]

        if action == "qsy":
            # 单独的动作名，给“不该发射”的遥控器（谷歌首页）用：与上面的确定键
            # 走同一条原子路径，但不会先提交一个半输入的数字。
            self.numeric.clear()
            self.freq_hz, self.mode = HOME_SPOT_HZ, HOME_SPOT_MODE
            return [{"type": "set", "field": "qsy",
                     "value": {"freq": HOME_SPOT_HZ, "mode": HOME_SPOT_MODE}}]

        if action == "menu":
            # VFO ↔ 频道。没有屏幕，所以"现在在哪个模式"只能由下一次 ▲▼ 的行为
            # 体现；两次切换之间频率不变，操作员不会因为按错键就丢掉频点。
            self.channel_mode = not self.channel_mode
            return []

        if action == "home":
            # 一键 CQ：按一下开始呼叫；窗口内再按一次是中止（CQ_ABORT_WINDOW_S）。
            if self.cq_at is not None and now - self.cq_at < CQ_ABORT_WINDOW_S:
                self.cq_at = None
                return [{"type": "set", "field": "cq", "value": False}]
            self.cq_at = now
            return [{"type": "set", "field": "cq", "value": True}]

        if action in ("band_next", "band_prev"):
            if not self.bands:
                return []
            return self._cycle_band(1 if action == "band_next" else -1)

        if action == "cancel":
            self.numeric.clear()
            return []

        if action == "freq_up" or action == "freq_down":
            if self.numeric.pending:
                # the dial keys also cancel a half-typed frequency
                self.numeric.clear()
            if self.channel_mode and self.channels:
                return self._step_channel(action == "freq_up")
            if action == "freq_up":
                self.freq_hz = step_freq(self.freq_hz, self.step_hz, True)
            else:
                self.freq_hz = step_freq(self.freq_hz, self.step_hz, False)
            return [{"type": "set", "field": "freq", "value": self.freq_hz}]

        if action in ("step_up", "step_down"):
            self.step_index = clamp_step(self.step_index + (1 if action == "step_up" else -1))
            return []

        if action in ("band_up", "band_down"):
            self.numeric.clear()
            self.freq_hz, mode = next_channel(self.freq_hz, action == "band_up")
            if mode:
                self.mode = mode
                # frequency first, then mode: the radio may re-pick a mode when
                # it changes band, and the preset's mode must be the last word.
                return [{"type": "set", "field": "freq", "value": self.freq_hz},
                        {"type": "set", "field": "mode", "value": mode}]
            return [{"type": "set", "field": "freq", "value": self.freq_hz}]

        if action == "mode_next":
            self.mode = next_mode(self.mode, self.modes)
            return [{"type": "set", "field": "mode", "value": self.mode}]

        if action in ("vol_up", "vol_down"):
            if self.af_gain_supported:
                delta = VOLUME_STEP_PCT if action == "vol_up" else -VOLUME_STEP_PCT
                self.volume = max(0, min(100, self.volume + delta))
                return [{"type": "set", "field": "af_gain",
                         "value": gain_from_volume(self.volume)}]
            # No radio-side AF gain: the same key steps the box's RX level.
            action = "level_up" if action == "vol_up" else "level_down"

        if action in ("level_up", "level_down"):
            lo, hi = RX_DB_LIMITS
            delta = LEVEL_STEP_DB if action == "level_up" else -LEVEL_STEP_DB
            self.rx_db = max(lo, min(hi, round(self.rx_db + delta, 1)))
            return [{"type": "set", "field": "rx_db", "value": self.rx_db}]

        return []

    def release_ptt(self) -> list[dict]:
        """Whatever happens, the radio must be told to stop transmitting."""
        # 掉线/退出时把"按着"的记忆一并清掉：重连后 1.5 s 内的第一次按下不该
        # 被当成固件连发丢掉（丢一次发射不危险，但没必要）。按下记忆自 2026-12-11
        # 起按遥控器分开（键是 ``(source, action)``），所以这里清的是**所有** PTT。
        for key in [k for k in self._held if isinstance(k, tuple) and k[1] == "ptt"]:
            self._held.pop(key, None)
        if not self.ptt_held:
            return []
        self.ptt_held = False
        return [{"type": "set", "field": "ptt", "value": False}]


# ── I/O layer ───────────────────────────────────────────────────────────────
def _event_node(block: str) -> str:
    for line in block.splitlines():
        if line.startswith("H: Handlers="):
            for token in line.split("=", 1)[1].split():
                if token.startswith("event"):
                    return token
    return ""


def _event_bits(block: str) -> int:
    """The ``B: EV=`` bitmask (``EV_KEY`` is 0x02) — 0 when unreadable."""
    for line in block.splitlines():
        if line.startswith("B: EV="):
            try:
                return int(line.split("=", 1)[1].strip(), 16)
            except ValueError:
                return 0
    return 0


@dataclass(frozen=True)
class Remote:
    """One input node: where it is, what it is called, and which model it is."""

    path: str
    name: str = ""
    model: str = ""             # HID vendor:product, lowercase ("18d1:9450")
    #: 这支遥控器的蓝牙地址（``U: Uniq=``，大写冒号分隔；取不到时为空）。
    #: 地址是**单支**级别的身份：同一型号的两支靠它区分。
    address: str = ""

    @property
    def label(self) -> str:
        return f"{os.path.basename(self.path)} {self.name}".strip()


def _blocks(proc_path: str) -> list[str]:
    try:
        with open(proc_path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().split("\n\n")
    except OSError:
        return []


def _name_of_block(block: str) -> str:
    for line in block.splitlines():
        if line.startswith("N: Name="):
            return line.split("=", 1)[1].strip().strip('"')
    return ""


def _address_of_block(block: str) -> str:
    """``U: Uniq=`` — the remote's own Bluetooth address ("" when absent)."""
    for line in block.splitlines():
        if line.startswith("U: Uniq="):
            return line.split("=", 1)[1].strip()
    return ""


def _model_of_block(block: str) -> str:
    """``vendor:product`` from the ``I:`` line — the model's real identity.

    A name is what the vendor felt like writing and can be identical for two
    different models; the HID ids are what the keymaps are keyed on.
    """
    for line in block.splitlines():
        if not line.startswith("I: "):
            continue
        fields = dict(part.split("=", 1) for part in line[3:].split() if "=" in part)
        vendor, product = fields.get("Vendor", ""), fields.get("Product", "")
        if vendor and product:
            return f"{vendor.lower()}:{product.lower()}"
    return ""


def scan_remotes(match: str = "Voice_Remote",
                 proc_path: str = "/proc/bus/input/devices") -> list[Remote]:
    """Return **every** remote that should drive the radio.

    A name is not the only way to find a remote. Every BLE HID remote bluez
    builds lands on the **Bluetooth** bus (``I: Bus=0005``) with key events, and
    its name belongs to the vendor, not to us (a Xiaomi one shows up as
    "Xiaomi Bluetooth Remote 2 Keyboard"). So when nothing matches the
    configured name, take every Bluetooth device that reports keys.

    Every, not the first: a box can have two remotes paired at once (2026-12-11,
    box 217: a Chromecast remote and a Xiaomi one), and bluez destroys and
    rebuilds the HID node of whichever remote was idle.  Taking "the first one in
    /proc" moved the reader onto the other remote at every reconnect — the
    operator's remote worked "sometimes", and the one that lost the race was
    dead until the winner went to sleep.  Reading all of them means any remote
    that is awake drives the radio, and a third/fourth remote needs no code.

    The name match still wins over the fallback and then only the matching
    devices are returned: a box configured for one remote must not be tuned by a
    paired Bluetooth keyboard.  An empty match means "no name preference".
    Multi-transport reports (a USB receiver that also claims Bluetooth, a C-Media
    codec exposing a phantom keyboard on Bus=0003) never qualify for the
    fallback.
    """
    needle = (match or "").lower()
    named: list[Remote] = []
    fallback: list[Remote] = []
    for block in _blocks(proc_path):
        node = _event_node(block)
        if not node:
            continue
        remote = Remote(f"/dev/input/{node}", _name_of_block(block),
                        _model_of_block(block), _address_of_block(block))
        if needle and needle in block.lower():
            named.append(remote)             # 名字命中优先，与文件里的先后无关
        elif "I: Bus=0005" in block and _event_bits(block) & 0x02:
            fallback.append(remote)
    return named or fallback


def find_devices(match: str = "Voice_Remote",
                 proc_path: str = "/proc/bus/input/devices") -> list[str]:
    """Just the ``/dev/input/eventN`` paths of :func:`scan_remotes`."""
    return [remote.path for remote in scan_remotes(match, proc_path)]


def find_device(match: str = "Voice_Remote",
                proc_path: str = "/proc/bus/input/devices") -> Optional[str]:
    """The first node :func:`find_devices` would read (kept for compatibility)."""
    nodes = find_devices(match, proc_path)
    return nodes[0] if nodes else None


def remote_at(path: str,
              proc_path: str = "/proc/bus/input/devices") -> Remote:
    """The :class:`Remote` behind one node (``MRRC_LOCALCTL_DEVICE`` mode)."""
    want = os.path.basename(path)
    for block in _blocks(proc_path):
        if _event_node(block) == want:
            return Remote(path, _name_of_block(block), _model_of_block(block),
                          _address_of_block(block))
    return Remote(path)


def device_name(path: str,
                proc_path: str = "/proc/bus/input/devices") -> str:
    """The kernel's name for an event node (``""`` when unknown).

    Used for the log line: with two or more remotes paired, ``key u:0xc0223``
    without a device name cannot be attributed — and "which remote did that" is
    the first question in every field report about a remote.
    """
    return remote_at(path, proc_path).name


class LocalCtl:
    """Reads the remote and drives the radio over the local control socket.

    The socket is a 0600 Unix socket owned by the same user as the server: the
    operating system's permission *is* the authentication.  A physical button
    has no web password, and giving it one (a login per reconnect) tripped the
    server's five-logins-per-five-minutes guard instead of doing anything.
    """

    def __init__(self, controller: Controller, device: Optional[str] = None,
                 match: str = "Voice_Remote", socket_path: Optional[str] = None,
                 keymaps: Optional["KeyMaps"] = None,
                 proc_path: Optional[str] = None):
        #: 共享的电台真相；每支遥控器的 ``Controller`` 都重叠在它上面。
        self.controller = controller          # 兼容：单支用法的那一份
        self.radio = controller.radio
        self.sessions: dict[str, Controller] = {}
        #: 当前按着 PTT 的遥控器（节点路径）。**引用计数**而不是锁：任意一支松手
        #: 只把它自己移出去，最后一支松手才真正释放。服务器的「持键客户端才能释放」
        #: 规则在这里用不上——盒子对服务器来说始终是同一个客户端。
        self._keyed: set[str] = set()
        self.device = device
        self.match = match
        self.ipc_path = os.environ.get("MRRC_LOCALCTL_IN", "/run/mrrc/localctl.in")
        self.keymaps = keymaps or KeyMaps.load(
            os.environ.get("MRRC_LOCALCTL_KEYMAP"))
        self.proc_path = proc_path or "/proc/bus/input/devices"
        self.socket_path = socket_path or os.environ.get(
            "MRRC_LOCALCTL_SOCKET", "/run/mrrc/localctl.sock")
        # 真实类型是 asyncio 的 StreamReader/StreamWriter；测试用假对象替换它们
        # （鸭子类型），所以注解写 Any —— 写死 StreamReader 会报“假对象不可赋值”。
        self._reader: Any = None
        self._writer: Any = None
        self._stop = asyncio.Event()

    @property
    def keymap(self) -> KeyMap:
        return self.controller.keymap

    def arbitrate_ptt(self, messages: list[dict], source: str) -> list[dict]:
        """Turn per-remote ``ptt`` intents into the radio's single PTT line.

        引用计数：第一个按下的发 ``true``，最后一个松开的发 ``false``；中间的
        只是把来源记进/移出集合。这样两支遥控器**不会互相锁住**，也不存在
        「谁持键谁才能释放」。
        """
        out: list[dict] = []
        for msg in messages:
            if msg.get("field") != "ptt":
                out.append(msg)
                continue
            if msg.get("value"):
                self._keyed.add(source)
                if len(self._keyed) == 1:
                    out.append(msg)
            else:
                self._keyed.discard(source)
                if not self._keyed:
                    out.append(msg)
        return out

    def release_source(self, source: str) -> list[dict]:
        """一支遥控器断开了：把它从 PTT 集合里去掉，必要时释放发射。"""
        if source not in self._keyed:
            return []
        self._keyed.discard(source)
        if self._keyed:
            return []
        return [{"type": "set", "field": "ptt", "value": False}]

    def session_for(self, remote: "Remote") -> Controller:
        """The (lazily created) per-remote controller sharing ``self.radio``.

        每支遥控器一份：步进、VFO/频道模式、数字输入、按下记忆都是它自己的；
        频率/模式/音量来自共享的 ``RadioView``，所以谁调完大家都看到。
        """
        session = self.sessions.get(remote.path)
        if session is None:
            session = Controller(
                self.keymaps.for_remote(remote.model, remote.address),
                radio=self.radio)
            self.sessions[remote.path] = session
        return session

    def candidates(self) -> list[Remote]:
        """The remotes to read right now: the pinned node, or every remote."""
        if self.device:
            return [remote_at(self.device, self.proc_path)]
        return scan_remotes(self.match, self.proc_path)

    # -- control socket -----------------------------------------------------
    async def _connect(self) -> bool:
        if self._writer is not None and not self._writer.is_closing():
            return True
        try:
            self._reader, self._writer = await asyncio.open_unix_connection(self.socket_path)
        except OSError as exc:
            log.debug("control socket %r unavailable: %s", self.socket_path, exc)
            return False
        log.info("control socket connected: %s", self.socket_path)
        try:
            line = await asyncio.wait_for(self._reader.readline(), timeout=5)
        except (asyncio.TimeoutError, OSError):
            return True
        if line:
            try:
                self._absorb(json.loads(line.decode()))
            except (ValueError, UnicodeDecodeError):
                pass
        return True

    def _absorb(self, msg: dict) -> None:
        """Follow the radio's own state so a step starts from where it is.

        两处会用到：连接时的那行 `state`（带波段表和频道表），以及**每一条**命令的
        回复（带电台真实的频率/模式）。后者不是装饰 —— 换波段时波段栈会自己挑模式，
        频道回放的顺序也由服务端决定，遥控器的游标只有跟着真值走才不会在下一步
        从错的起点算起（2026-11-14：小米遥控器没有屏幕，没有别的地方能看到真值）。
        """
        if not isinstance(msg, dict):
            return
        # 只认两种：连接时那行 `state`，以及**命令回复**（没有 type 字段）。
        # 别的 type 里带的 freq 是别人的字段，不是这一台电台的当前值 —— 猜错一次
        # 就会让下一步从错的起点算起（`{"type":"other","freq":1}` 这条测试）。
        if msg.get("type") not in (None, "state"):
            self._absorb_gain(msg)
            return
        freq = msg.get("freq")
        if isinstance(freq, int) and not isinstance(freq, bool) and freq > 0:
            self.radio.freq_hz = freq
        mode = msg.get("mode")
        if isinstance(mode, str) and mode:
            self.radio.mode = mode.upper()
        bands = msg.get("bands")
        if isinstance(bands, list):
            table = []
            for band in bands:
                if not isinstance(band, dict):
                    continue
                name, hz = band.get("name"), band.get("freq")
                if isinstance(name, str) and isinstance(hz, int):
                    table.append((name, hz))
            if table:
                self.radio.bands = tuple(table)
        channels = msg.get("channels")
        if isinstance(channels, list):
            table = []
            for channel in channels:
                if not isinstance(channel, dict):
                    continue
                slot, hz = channel.get("index"), channel.get("freq")
                if not isinstance(slot, int) or not isinstance(hz, int):
                    continue
                table.append((slot, hz, str(channel.get("mode") or "").upper()))
            self.radio.channels = tuple(table)
        self._absorb_gain(msg)

    def _absorb_gain(self, msg: dict) -> None:
        """Adopt the radio's AF gain and the box's RX level from any reply."""
        gain = msg.get("af_gain")
        # bool is an int in Python; a stray ``true`` must not look like 1.
        if isinstance(gain, int) and not isinstance(gain, bool):
            self.radio.volume = volume_from_gain(gain)
        rx_db = msg.get("rx_db")
        if isinstance(rx_db, (int, float)) and not isinstance(rx_db, bool):
            lo, hi = RX_DB_LIMITS
            try:
                level = float(rx_db)
            except (TypeError, ValueError, OverflowError):
                level = None
            if level is not None and level == level:        # NaN is not a level
                self.radio.rx_db = max(lo, min(hi, level))
        supported = msg.get("af_gain_supported")
        if isinstance(supported, bool):
            self.radio.af_gain_supported = supported

    def _drop(self) -> None:
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None:
            try:
                writer.close()
            except Exception:                           # noqa: BLE001
                pass

    async def send(self, messages: Iterable[dict]) -> None:
        for msg in messages:
            if not await self._connect():
                return                    # server not up yet; keep reading keys
            writer, reader = self._writer, self._reader
            if writer is None or reader is None:        # _connect() failed under us
                return
            line = json.dumps({"field": msg.get("field"), "value": msg.get("value")})
            try:
                writer.write(line.encode() + b"\n")
                await writer.drain()
                answer = None
                # 服务端在频道表变化时会**主动**推一行 `state`（网页上刚存的
                # 频道要能马上被遥控器轮到）。它不是这条命令的回复 —— 吸收掉、
                # 继续读，否则回复流会错位一格：下一次的 `ok:false` 会算到这条
                # 命令头上，而陈旧的 `freq` 会把游标拨回去。
                for _ in range(4):
                    reply = await asyncio.wait_for(reader.readline(), timeout=5)
                    if not reply:
                        break
                    try:
                        candidate = json.loads(reply.decode())
                    except (ValueError, UnicodeDecodeError):
                        continue
                    if "ok" in candidate:
                        answer = candidate
                        break
                    self._absorb(candidate)
            except Exception as exc:                    # noqa: BLE001 - drop the link
                log.warning("control socket send failed: %s", exc)
                self._drop()
                return
            if answer is not None:
                if not answer.get("ok", True):
                    log.info("%s refused: %s", msg.get("field"), answer.get("error"))
                # The reply carries the radio's AF gain **and** its real
                # frequency/mode: a knob turned by hand (or a band switch that
                # picked its own mode) must not leave the next key press
                # stepping from a stale cursor.
                self._absorb(answer)

    # -- input -------------------------------------------------------------
    # -- IPC: 别的盒子内进程（remote_mic）报「某支遥控器开/关了语音」 --------
    async def _ipc_server(self) -> None:
        """Listen on the box-internal socket that `remote_mic` reports sessions to.

        谷歌那支的语音键不发 HID、只开 ATVV 会话，所以它的发射意图只能由
        `remote_mic` 提供。若它直接写服务器那条 socket，服务器就会看到**第二个
        客户端**，「持键客户端才能释放」的仲裁立刻把两路语音搅在一起（2026-12-12
        现场：小米与谷歌互相锁）。所以这里把两条来源合并成**一个**客户端：
        `remote_mic` 把 ``{"source": 地址, "ptt": true|false}`` 交给本进程，
        由同一个引用计数决定发不发 ``ptt``。
        """
        path = self.ipc_path
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        except OSError:
            pass
        try:
            os.unlink(path)               # 上一次留下的死 socket
        except FileNotFoundError:
            pass
        server = await asyncio.start_unix_server(self._ipc_client, path=path)
        try:
            os.chmod(path, 0o600)         # 权限就是认证（同用户）
        except OSError:
            pass
        log.info("local control IPC listening on %s", path)
        try:
            await server.serve_forever()
        finally:
            server.close()
            try:
                os.unlink(path)
            except OSError:
                pass

    async def _ipc_client(self, reader: asyncio.StreamReader,
                          writer: asyncio.StreamWriter) -> None:
        source = ""
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode())
                except (ValueError, UnicodeDecodeError):
                    continue
                source = str(msg.get("source") or source or "ipc")
                if "ptt" in msg:
                    out = self.arbitrate_ptt(
                        [{"type": "set", "field": "ptt",
                          "value": bool(msg["ptt"])}], source)
                    if out:
                        log.info("ipc ptt %s from %s (holding: %d)",
                                 "on" if msg["ptt"] else "off", source,
                                 len(self._keyed))
                    await self.send(out)
        except (OSError, asyncio.CancelledError):
            pass
        finally:
            if source:
                # 那一路的会话/进程没了：撤掉它的那一票
                try:
                    await self.send(self.release_source(source))
                except Exception:                 # noqa: BLE001
                    pass
            try:
                writer.close()
            except Exception:                     # noqa: BLE001
                pass

    async def _pump(self) -> None:
        """Read **every** remote at once, re-scanning as bluez adds and drops nodes.

        One reader task per event node.  A node that disappears takes its reader
        with it (``_read_loop`` returns on ``OSError``) and the next scan picks it
        up again if bluez rebuilt it — under the same name, possibly under a
        different ``eventN``.  Nothing here arbitrates between remotes: two
        remotes are two remote controls.
        """
        readers: dict[str, asyncio.Task] = {}
        try:
            while not self._stop.is_set():
                for remote in self.candidates():
                    task = readers.get(remote.path)
                    if task is not None and not task.done():
                        continue
                    if task is not None:
                        readers.pop(remote.path, None)
                        if not task.cancelled():
                            task.exception()     # consume: a dead reader must not warn
                    if os.path.exists(remote.path):
                        readers[remote.path] = asyncio.create_task(
                            self._read_path(remote))
                await asyncio.sleep(RESCAN_INTERVAL_S)
        finally:
            for task in readers.values():
                task.cancel()
            await asyncio.gather(*readers.values(), return_exceptions=True)

    async def _read_path(self, remote: Remote) -> None:
        """One reader per node; returns when bluez removes the device."""
        try:
            fd = os.open(remote.path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            log.warning("open %s: %s", remote.path, exc)
            return
        log.info("reading %s", remote.label)
        try:
            source = remote.address or remote.path
            session = self.session_for(remote)
            await self._read_loop(fd, remote.label,
                                  keymap=session.keymap,
                                  source=source,
                                  controller=session)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
            # 这支遥控器（可能被拔走/走远/没电）如果正按着 PTT，释放它那一票。
            try:
                await self.send(self.release_source(remote.address or remote.path))
            except Exception:                       # noqa: BLE001 - 关麦时不必致命
                pass
            # bluez 重建节点会换一个 eventN（event3 → event7），旧 session 留着就是
            # 一份永远不会再被按到的状态（步进/频道模式/数字缓冲）——收掉。
            self.sessions.pop(remote.path, None)

    async def _read_loop(self, fd: int, label: str = "",
                         keymap: Optional[KeyMap] = None,
                         source: str = "",
                         controller: Optional[Controller] = None) -> None:
        keymap = keymap or self.keymap
        controller = controller or self.controller
        loop = asyncio.get_running_loop()
        scan: Optional[int] = None
        # 按下时内核带 MSC_SCAN，**自动重复和松开只带键码**。记住键码对应的扫描码，
        # 否则长按会掉进共享的 ``k:`` 回退——谷歌的「首页」一长按就变成 k:172 →
        # 一键 CQ（发射），而这正是分型号表要避免的事（2026-12-11）。
        scans: dict[int, int] = {}
        while not self._stop.is_set():
            try:
                blob = await loop.run_in_executor(None, os.read, fd, INPUT_EVENT.size * 64)
            except BlockingIOError:
                await asyncio.sleep(0.02)
                continue
            except OSError:
                return                     # device gone
            if not blob:
                await asyncio.sleep(0.02)
                continue
            for ev in parse_events(blob):
                if ev.type == EV_MSC and ev.code == MSC_SCAN:
                    scan = ev.value
                    continue
                if ev.type != EV_KEY:
                    continue
                if scan is not None:
                    scans[ev.code] = scan
                usage = scan if scan is not None else scans.get(ev.code)
                if ev.value == KEY_RELEASE:
                    scans.pop(ev.code, None)
                ids = key_ids(usage, ev.code)
                scan = None
                pressed = ev.value == KEY_PRESS
                repeat = ev.value == KEY_REPEAT
                action = keymap.action_for(ids)
                msgs = controller.on_key(ids, pressed, repeat=repeat,
                                         keymap=keymap, source=source)
                msgs = self.arbitrate_ptt(msgs, source)
                # 遥控器没有屏幕：**每一条认出来的键都要落一行**，包括那些不发
                # 命令的（步进档位、清输入、VFO/频道切换）。以前只记"产生了命令"
                # 的键，于是 ◀/▶/返回 在日志里根本不存在，验收时无从判断它们到底
                # 有没有被读到（2026-12-11）。
                # 按下必记（哪怕不发命令：步进/清输入/切模式），自动重复只记那些
                # 真产生命令的 —— 否则按住语音键会给日志刷出几十行空 ptt。
                if action and (pressed or msgs):
                    log.info("%skey %s → %s %s%s",
                             f"[{label}] " if label else "", ids[0], action, msgs,
                             " channel_mode=%s" % controller.channel_mode
                             if action == "menu" else "")
                elif pressed and not action:
                    log.debug("%skey %s unmapped", f"[{label}] " if label else "",
                              ids[0])
                await self.send(msgs)

    # -- lifecycle ---------------------------------------------------------
    def request_stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        pump = asyncio.create_task(self._pump())
        ipc = asyncio.create_task(self._ipc_server())
        try:
            await pump
        finally:
            pump.cancel()
            ipc.cancel()
            self._keyed.clear()
            for session in list(self.sessions.values()):
                await self.send(session.release_ptt())
            self._drop()


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(
        level=os.environ.get("MRRC_LOCALCTL_LOGLEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    keymap = KeyMap.load(os.environ.get("MRRC_LOCALCTL_KEYMAP"))
    controller = Controller(keymap=keymap)
    step = os.environ.get("MRRC_LOCALCTL_STEP")
    if step:
        try:
            controller.step_index = min(range(len(STEP_LADDER_HZ)),
                                        key=lambda i: abs(STEP_LADDER_HZ[i] - int(step)))
        except ValueError:
            log.warning("MRRC_LOCALCTL_STEP=%r is not a number", step)

    ctl = LocalCtl(
        controller,
        device=os.environ.get("MRRC_LOCALCTL_DEVICE") or None,
        match=os.environ.get("MRRC_LOCALCTL_MATCH", "Voice_Remote"),
    )

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, ctl.request_stop)
            except NotImplementedError:                 # non-unix
                pass
        await ctl.run()

    try:
        asyncio.run(_runner())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
