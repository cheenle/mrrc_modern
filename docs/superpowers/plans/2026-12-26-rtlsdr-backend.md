# RTL-SDR 电台后端（`rtlsdr`，RX-only）实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 把 W103D 盒子上的 RTL-SDR（RTL2832U）做成 MRRC 的一个只收电台后端（`MRRC_RADIO_MODEL=rtlsdr`），主控制页与手机端照常用：瀑布、S 表、调谐、模式/带宽、RX 音频；无发射。

**架构：** 新包 `backends/rtlsdr/`：`rtl.py`（ctypes → `librtlsdr.so.0` + 纯函数）、`engine.py`（单工作线程：`read_sync` → FFT 850-bin 快照 + `sdr_dsp` 单通道解调 → 48 kHz PCM 队列）、`audio.py`（AudioHandler 同形，TX 永久拒绝）、`scope.py`（`keeps_running()=True` 的 ScopeProducer）、`backend.py`（`RTLSDRController` + `RTLSDRBackend`，表/能力/RX-only 硬语义）。`model_connection` 新增 `"usb"` transport；打包加 `librtlsdr0` + udev + DVB 黑名单，`libsdr_dsp.so` 移出 `MRRC_SDR` 门。

**技术栈：** Python 3.11/3.13、ctypes（librtlsdr 0.6.0）、NumPy、既有 `sdr_dsp.c`（C，ctypes 绑定 `sdr_dsp_binding.Channelizer`）、既有 `opus_rx`、unittest。

**Spec:** `docs/superpowers/specs/2026-12-26-rtlsdr-backend-design.md`

## Global Constraints

- **RX-only 是硬语义**：`capabilities.tx_gated = True` 无条件（`MRRC_ALLOW_UNVERIFIED_TX=1` 也打不开）；`set_ptt(True)` / `set_tune(True)` 永远 `False`；释放永远 `True`；`tx_audio_available = False`。
- **不改** `/sdr`（AD-029）、`sdr_pipe.py`、SDRplay 厂商栈、任何 `/WSradio` `/WSspectrum` `/WSaudioRX` 协议字节；不改客户端（Web/Android/iOS）。
- **`sdr_dsp` 硬约束**：`fs/96000` 与 WFM 的 `fs/480000` 都必须是整数；SPAN 阶梯只能是 960k/1.44M/1.92M/2.4M/2.88M。
- **DSP 状态只碰一个线程**：设备读 + `Channelizer` 只在一个工作线程里；配置走命令队列在块边界生效；事件循环只读快照 / 取 PCM 队列。
- **S 表与静噪用 pre-AGC 通带功率**（`sdr_dsp` 的 `rms` 在 AGC 之后，不能当绝对电平）。
- **每个任务只 `git add` 自己列出的路径**（工作区有无关改动：`atr1000_tuner.json`、`audio-levels.json`、`static/ft710.css`、`website/board/index.html` 等，不要动它们）。
- 测试命令用 `venv/bin/python -m unittest …`（系统 `python3` 没装依赖）。
- 禁用占位符；每步的代码就是最终代码。

---

### Task 1: `rtl.py` —— librtlsdr ctypes 层与纯函数

**Files:**

- 创建：`backends/rtlsdr/__init__.py`
- 创建：`backends/rtlsdr/rtl.py`
- 测试：`tests/test_rtlsdr_rtl.py`

**Interfaces:**

- Produces: `SPAN_LADDER_HZ = (960_000, 1_440_000, 1_920_000, 2_400_000, 2_880_000)`、`SPAN_NAMES`、`DEFAULT_SPAN_INDEX = 3`、`TUNER_NAMES`、`DS_OFF/DS_I/DS_Q`、`valid_sample_rate(fs)`、`span_ladder_index(fs, default=3)`、`span_ladder_fs(index)`、`pick_gain_step(gains, want_db)`、`ui_gain_to_tenths(gains, ui)`、`ui_gain_from_tenths(gains, tenths)`、`ds_setting(value)`、`tune_center(dev, hz, ds, in_direct) -> (ok, now_in_direct)`、`RTLError`、`RTLDevice`（`open(device="", lib=None)` 类方法 + `name`、`index`、`tuner_type()`、`tuner_name()`、`gains()`、`set_sample_rate/get_sample_rate/set_center_freq/get_center_freq/set_gain_mode/set_gain/get_gain/set_freq_correction/set_direct_sampling/reset_buffer/read_sync/close`）。

- [x] **步骤 1：创建包标记与失败的结构测试**

创建 `backends/rtlsdr/__init__.py`：

```python
"""RTL-SDR 电台后端（model key ``rtlsdr``，RX-only）。

设计：docs/superpowers/specs/2026-12-26-rtlsdr-backend-design.md
"""
```

创建 `tests/test_rtlsdr_rtl.py`：

```python
"""rtl.py 的离线单测：纯函数 + 假 librtlsdr 库对象（不需要硬件）。"""
import unittest

from backends.rtlsdr import rtl


class GainSelectionTests(unittest.TestCase):
    def test_pick_gain_step_is_nearest_tenth_db(self):
        gains = [0, 66, 99, 132, 164, 197]
        self.assertEqual(rtl.pick_gain_step(gains, 19.7), 197)
        self.assertEqual(rtl.pick_gain_step(gains, 10.0), 99)
        self.assertEqual(rtl.pick_gain_step(gains, 5.0), 66)
        self.assertEqual(rtl.pick_gain_step([], 10.0), 0)

    def test_ui_gain_round_trips_through_the_ladder(self):
        gains = [0, 66, 99, 132, 164, 197]
        for ui in (0, 20, 40, 60, 80, 100):
            self.assertIn(rtl.ui_gain_to_tenths(gains, ui), gains)
        self.assertEqual(rtl.ui_gain_to_tenths(gains, 0), 0)
        self.assertEqual(rtl.ui_gain_to_tenths(gains, 100), 197)
        self.assertEqual(rtl.ui_gain_from_tenths(gains, 197), 100)
        self.assertEqual(rtl.ui_gain_from_tenths([], 0), 0)
        self.assertEqual(rtl.ui_gain_from_tenths([120], 120), 100)


class SpanLadderTests(unittest.TestCase):
    def test_ladder_rates_satisfy_both_sdr_dsp_constraints(self):
        for fs in rtl.SPAN_LADDER_HZ:
            self.assertEqual(fs % 96000, 0, fs)
            self.assertEqual(fs % 480000, 0, fs)
            self.assertTrue(900001 <= fs <= 3200000, fs)

    def test_valid_sample_rate_rejects_512k(self):
        self.assertFalse(rtl.valid_sample_rate(512_000))
        self.assertTrue(rtl.valid_sample_rate(2_400_000))
        self.assertEqual(rtl.span_ladder_fs(3), 2_400_000)
        self.assertIsNone(rtl.span_ladder_fs(9))
        self.assertEqual(rtl.span_ladder_index(1_440_000), 1)
        self.assertEqual(rtl.span_ladder_index(123), rtl.DEFAULT_SPAN_INDEX)

    def test_ds_setting_normalizes_unknown_to_auto(self):
        self.assertEqual(rtl.ds_setting(" Q "), "q")
        self.assertEqual(rtl.ds_setting("bogus"), "auto")
        self.assertEqual(rtl.ds_setting(""), "auto")


class FakeTuneDevice:
    """只实现 tune_center 用到的三个调用；记录调用顺序。"""

    def __init__(self, tuner_min_hz=13_500_000):
        self.calls = []
        self.freq = 0
        self.ds = 0
        self.tuner_min_hz = tuner_min_hz

    def set_center_freq(self, hz):
        self.calls.append(("freq", int(hz)))
        if self.ds == 0 and hz < self.tuner_min_hz:
            return -1
        self.freq = int(hz)
        return 0

    def get_center_freq(self):
        return self.freq

    def set_direct_sampling(self, mode):
        self.calls.append(("ds", int(mode)))
        self.ds = int(mode)
        return 0


class DirectSamplingTests(unittest.TestCase):
    def test_auto_switches_to_direct_sampling_below_tuner_min(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 7_074_000, "auto", False)
        self.assertTrue(ok)
        self.assertTrue(in_ds)
        self.assertEqual(dev.calls[-2:], [("ds", 2), ("freq", 7_074_000)])

    def test_auto_stays_on_the_tuner_above_the_limit(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "auto", False)
        self.assertTrue(ok)
        self.assertFalse(in_ds)
        self.assertNotIn(("ds", 2), dev.calls)

    def test_auto_returns_to_tuner_by_tuning_before_disabling_ds(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 7_074_000, "auto", False)
        self.assertTrue(ok and in_ds)
        dev.calls.clear()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "auto", True)
        self.assertTrue(ok)
        self.assertFalse(in_ds)
        self.assertEqual(dev.calls[0], ("freq", 14_270_000))
        self.assertEqual(dev.calls[1], ("ds", 0))

    def test_off_never_touches_direct_sampling(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "off", False)
        self.assertTrue(ok)
        self.assertFalse(in_ds)
        self.assertNotIn(("ds", 2), dev.calls)
        self.assertFalse(rtl.tune_center(dev, 7_074_000, "off", False)[0])

    def test_forced_q_always_enables_q_first(self):
        dev = FakeTuneDevice()
        ok, in_ds = rtl.tune_center(dev, 14_270_000, "q", False)
        self.assertTrue(ok)
        self.assertTrue(in_ds)
        self.assertEqual(dev.calls[0], ("ds", 2))


class _FakeLib:
    """最小假 librtlsdr：函数是普通函数对象，可被 _bind 设 argtypes。"""

    def __init__(self, count=1):
        self.count = count
        gains = [0, 66, 99, 132, 164, 197]
        self.rtlsdr_get_device_count = lambda: self.count
        self.rtlsdr_get_device_name = lambda idx: b"RTL2832U FC0013"
        self.rtlsdr_get_device_usb_strings = lambda i, m, p, s: 0
        self.rtlsdr_open = lambda devp, idx: 0
        self.rtlsdr_close = lambda dev: 0
        self.rtlsdr_get_tuner_type = lambda dev: 3
        self.rtlsdr_get_tuner_gains = self._make_gains(gains)
        self.rtlsdr_set_tuner_gain_mode = lambda dev, manual: 0
        self.rtlsdr_set_tuner_gain = lambda dev, g: 0
        self.rtlsdr_get_tuner_gain = lambda dev: 0
        self.rtlsdr_set_sample_rate = lambda dev, fs: 0
        self.rtlsdr_get_sample_rate = lambda dev: 2400000
        self.rtlsdr_set_center_freq = lambda dev, hz: 0
        self.rtlsdr_get_center_freq = lambda dev: 14270000
        self.rtlsdr_set_freq_correction = lambda dev, ppm: 0
        self.rtlsdr_set_direct_sampling = lambda dev, mode: 0
        self.rtlsdr_reset_buffer = lambda dev: 0
        self.rtlsdr_read_sync = lambda dev, buf, n, n_read: 0
        self.rtlsdr_cancel_async = lambda dev: 0

    @staticmethod
    def _make_gains(gains):
        def fn(dev, arr):
            if arr is None:
                return len(gains)
            for i, g in enumerate(gains):
                arr[i] = g
            return len(gains)
        return fn


class RTLDeviceOpenTests(unittest.TestCase):
    def test_open_reads_name_tuner_and_gains(self):
        dev = rtl.RTLDevice.open("", lib=_FakeLib())
        self.assertEqual(dev.name, "RTL2832U FC0013")
        self.assertEqual(dev.tuner_name(), "FC0013")
        self.assertEqual(dev.gains(), [0, 66, 99, 132, 164, 197])

    def test_open_raises_when_no_device(self):
        with self.assertRaises(rtl.RTLError):
            rtl.RTLDevice.open("", lib=_FakeLib(count=0))

    def test_open_rejects_missing_index(self):
        with self.assertRaises(rtl.RTLError):
            rtl.RTLDevice.open("5", lib=_FakeLib(count=1))


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行测试确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_rtl -v`
预期：`ERROR ... ModuleNotFoundError: No module named 'backends.rtlsdr.rtl'`

- [x] **步骤 3：实现 `backends/rtlsdr/rtl.py`**

```python
"""librtlsdr ctypes 层 —— 唯一接触 librtlsdr.so.0 的代码。

设计见 docs/superpowers/specs/2026-12-26-rtlsdr-backend-design.md（D2/D4/D10）。

为什么不像 SDRplay 那样写 C shim（sdr_api_shim.c）：librtlsdr 的 API 是十来个
扁平函数、没有嵌套结构体，ctypes 直接调用是安全且零构建的；镜像只需要多一个
apt 包 `librtlsdr0`。纯函数（增益档选择、采样率合法性、SPAN 阶梯、调频时序）与
ctypes 类分开，测试可注入假库对象，不需要硬件。
"""
from __future__ import annotations

import ctypes
import logging
import os
from typing import Optional, Sequence

logger = logging.getLogger(__name__)

#: SPAN 阶梯 = 采样率：必须同时满足 librtlsdr 的合法率（0.9–3.2 MS/s）与
#: sdr_dsp_create 的整数抽取（fs/96000 与 WFM 的 fs/480000 都要是整数）。
SPAN_LADDER_HZ: tuple[int, ...] = (960_000, 1_440_000, 1_920_000, 2_400_000, 2_880_000)
SPAN_NAMES: tuple[str, ...] = ("960 kHz", "1.44 MHz", "1.92 MHz", "2.4 MHz", "2.88 MHz")
DEFAULT_SPAN_INDEX = 3                      # 2.4 MHz

TUNER_NAMES = {0: "unknown", 1: "E4000", 2: "FC0012", 3: "FC0013",
               4: "FC0016", 5: "FC2580", 6: "R820T", 7: "R828D"}

DS_OFF, DS_I, DS_Q = 0, 1, 2
_DIRECT_SETTINGS = ("auto", "off", "i", "q")


def valid_sample_rate(fs: int) -> bool:
    """是否在本项目的 SPAN 阶梯里（阶梯外的率要么被 librtlsdr 拒、要么 sdr_dsp 建不起来）。"""
    return int(fs) in SPAN_LADDER_HZ


def span_ladder_index(fs: int, default: int = DEFAULT_SPAN_INDEX) -> int:
    try:
        return SPAN_LADDER_HZ.index(int(fs))
    except ValueError:
        return int(default)


def span_ladder_fs(index: int) -> Optional[int]:
    if 0 <= int(index) < len(SPAN_LADDER_HZ):
        return int(SPAN_LADDER_HZ[int(index)])
    return None


def pick_gain_step(gains: Sequence[int], want_db: float) -> int:
    """从 librtlsdr 增益表（单位 0.1 dB）里挑离 want_db 最近的一档。"""
    if not gains:
        return 0
    target = int(round(float(want_db) * 10.0))
    return int(min(gains, key=lambda g: (abs(int(g) - target), int(g))))


def ui_gain_to_tenths(gains: Sequence[int], ui: int) -> int:
    """UI 滑块 0..100 → 增益表里的一档（按索引线性映射）。"""
    if not gains:
        return 0
    v = max(0, min(100, int(ui)))
    idx = int(round(v / 100.0 * (len(gains) - 1)))
    return int(gains[idx])


def ui_gain_from_tenths(gains: Sequence[int], tenths: int) -> int:
    """增益表里的一档 → UI 0..100（ui_gain_to_tenths 的逆）。"""
    if not gains:
        return 0
    if len(gains) == 1:
        return 100
    try:
        idx = list(gains).index(int(tenths))
    except ValueError:
        idx = min(range(len(gains)),
                  key=lambda i: abs(int(gains[i]) - int(tenths)))
    return int(round(idx * 100.0 / (len(gains) - 1)))


def ds_setting(value: str) -> str:
    """规范化 MRRC_RTLSDR_DIRECT_SAMPLING；未知值当成 auto。"""
    s = str(value or "").strip().lower()
    return s if s in _DIRECT_SETTINGS else "auto"


def tune_center(dev, hz: int, ds: str, in_direct: bool) -> tuple[bool, bool]:
    """调中心频率，返回 (ok, now_in_direct)。

    顺序是 OpenWebRX orderChanges() 补丁的同一条教训（2026-12-25 部署记录）：
    **开 direct sampling 要在设频之前，关它要在设频之后** —— 顺序反了，中间那次
    调谐会让 FC0013 的 PLL 报错。
    """
    setting = ds_setting(ds)
    hz = int(hz)

    def _set_and_check() -> bool:
        if dev.set_center_freq(hz) != 0:
            return False
        try:
            got = int(dev.get_center_freq())
        except Exception:                    # noqa: BLE001 - 读回失败不判死
            return True
        return abs(got - hz) <= max(1000, hz // 10000)

    if setting == "i":
        return (dev.set_direct_sampling(DS_I) == 0 and _set_and_check()), True
    if setting == "q":
        return (dev.set_direct_sampling(DS_Q) == 0 and _set_and_check()), True
    if setting == "off":
        ok = _set_and_check()
        if ok and in_direct:
            dev.set_direct_sampling(DS_OFF)
        return ok, (in_direct and not ok)

    # auto
    if in_direct:
        # 先设频（此时直采还开着，RTL2832 的 PLL 接得住），再关直采让 tuner 试锁；
        # 锁不上就把直采放回去（回到 DS 前再设一次频，保持有效中心）。
        if _set_and_check():
            if dev.set_direct_sampling(DS_OFF) == 0 and _set_and_check():
                return True, False
            dev.set_direct_sampling(DS_Q)
        return _set_and_check(), True

    if _set_and_check():
        return True, False
    # tuner 锁不上（如 FC0013 低于 13.5 MHz）：先开 Q 支路，再设频
    if dev.set_direct_sampling(DS_Q) == 0 and _set_and_check():
        return True, True
    dev.set_direct_sampling(DS_OFF)
    return False, False


class RTLError(RuntimeError):
    """librtlsdr 调用失败（open / 读 / 配置）。"""


class RTLDevice:
    """一个打开的 RTL-SDR 设备。薄封装：只做参数转换与错误检查。"""

    def __init__(self, lib, index: int = 0, *, name: str = ""):
        self._lib = lib
        self._index = int(index)
        self._name = name
        self._dev = ctypes.c_void_p()
        self._bind(lib)

    # ── 加载 / 打开 ──────────────────────────────────────────────
    @staticmethod
    def load_library(path: str = "") -> ctypes.CDLL:
        name = path or os.environ.get("MRRC_RTLSDR_LIB") or "librtlsdr.so.0"
        try:
            return ctypes.CDLL(name)
        except OSError as exc:
            raise RTLError(f"librtlsdr not found ({name}): {exc}") from exc

    @classmethod
    def open(cls, device: str = "", lib=None) -> "RTLDevice":
        lib = lib if lib is not None else cls.load_library()
        cls._bind(lib)
        try:
            count = int(lib.rtlsdr_get_device_count())
        except Exception as exc:             # noqa: BLE001
            raise RTLError(f"librtlsdr call failed: {exc}") from exc
        if count <= 0:
            raise RTLError("no RTL-SDR device found")
        want = str(device or "").strip()
        index = 0
        if want:
            if want.isdigit():
                index = int(want)
            else:
                index = cls._find_serial(lib, count, want)
        if not 0 <= index < count:
            raise RTLError(f"RTL-SDR device {want!r} not found ({count} present)")
        raw = lib.rtlsdr_get_device_name(ctypes.c_uint32(index))
        name = raw.decode(errors="replace") if raw else "RTL-SDR"
        dev = cls(lib, index, name=name)
        rc = lib.rtlsdr_open(ctypes.byref(dev._dev), ctypes.c_uint32(index))
        if rc != 0:
            raise RTLError(f"rtlsdr_open({index}) failed ({rc}) — "
                           "device busy or no permission")
        return dev

    @staticmethod
    def _find_serial(lib, count: int, serial: str) -> int:
        for i in range(count):
            man = ctypes.create_string_buffer(256)
            prod = ctypes.create_string_buffer(256)
            ser = ctypes.create_string_buffer(256)
            try:
                rc = lib.rtlsdr_get_device_usb_strings(
                    ctypes.c_uint32(i), man, prod, ser)
            except Exception:                # noqa: BLE001
                continue
            if rc == 0 and ser.value.decode(errors="replace").strip() == serial:
                return i
        return -1

    @staticmethod
    def _bind(lib) -> None:
        lib.rtlsdr_open.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32]
        lib.rtlsdr_open.restype = ctypes.c_int
        lib.rtlsdr_close.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_close.restype = ctypes.c_int
        lib.rtlsdr_get_device_count.restype = ctypes.c_uint32
        lib.rtlsdr_get_device_name.argtypes = [ctypes.c_uint32]
        lib.rtlsdr_get_device_name.restype = ctypes.c_char_p
        lib.rtlsdr_get_device_usb_strings.argtypes = [
            ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.rtlsdr_get_device_usb_strings.restype = ctypes.c_int
        lib.rtlsdr_get_tuner_type.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_get_tuner_type.restype = ctypes.c_int
        lib.rtlsdr_get_tuner_gains.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_int)]
        lib.rtlsdr_get_tuner_gains.restype = ctypes.c_int
        lib.rtlsdr_set_tuner_gain_mode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.rtlsdr_set_tuner_gain_mode.restype = ctypes.c_int
        lib.rtlsdr_set_tuner_gain.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.rtlsdr_set_tuner_gain.restype = ctypes.c_int
        lib.rtlsdr_get_tuner_gain.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_get_tuner_gain.restype = ctypes.c_int
        lib.rtlsdr_set_sample_rate.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.rtlsdr_set_sample_rate.restype = ctypes.c_int
        lib.rtlsdr_get_sample_rate.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_get_sample_rate.restype = ctypes.c_uint32
        lib.rtlsdr_set_center_freq.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.rtlsdr_set_center_freq.restype = ctypes.c_int
        lib.rtlsdr_get_center_freq.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_get_center_freq.restype = ctypes.c_uint32
        lib.rtlsdr_set_freq_correction.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.rtlsdr_set_freq_correction.restype = ctypes.c_int
        lib.rtlsdr_set_direct_sampling.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.rtlsdr_set_direct_sampling.restype = ctypes.c_int
        lib.rtlsdr_reset_buffer.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_reset_buffer.restype = ctypes.c_int
        lib.rtlsdr_read_sync.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                         ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
        lib.rtlsdr_read_sync.restype = ctypes.c_int
        lib.rtlsdr_cancel_async.argtypes = [ctypes.c_void_p]
        lib.rtlsdr_cancel_async.restype = ctypes.c_int

    # ── 属性 / 设备信息 ──────────────────────────────────────────
    @property
    def name(self) -> str:
        return self._name or "RTL-SDR"

    @property
    def index(self) -> int:
        return self._index

    def tuner_type(self) -> int:
        return int(self._lib.rtlsdr_get_tuner_type(self._dev))

    def tuner_name(self) -> str:
        return TUNER_NAMES.get(self.tuner_type(), "unknown")

    def gains(self) -> list[int]:
        n = int(self._lib.rtlsdr_get_tuner_gains(self._dev, None))
        if n <= 0:
            return []
        arr = (ctypes.c_int * n)()
        got = int(self._lib.rtlsdr_get_tuner_gains(self._dev, arr))
        return [int(arr[i]) for i in range(max(0, min(n, got)))]

    # ── 配置 ─────────────────────────────────────────────────────
    def set_sample_rate(self, fs: int) -> int:
        return int(self._lib.rtlsdr_set_sample_rate(self._dev, ctypes.c_uint32(int(fs))))

    def get_sample_rate(self) -> int:
        return int(self._lib.rtlsdr_get_sample_rate(self._dev))

    def set_center_freq(self, hz: int) -> int:
        return int(self._lib.rtlsdr_set_center_freq(self._dev, ctypes.c_uint32(int(hz))))

    def get_center_freq(self) -> int:
        return int(self._lib.rtlsdr_get_center_freq(self._dev))

    def set_gain_mode(self, manual: bool) -> int:
        return int(self._lib.rtlsdr_set_tuner_gain_mode(self._dev, 1 if manual else 0))

    def set_gain(self, tenths_db: int) -> int:
        return int(self._lib.rtlsdr_set_tuner_gain(self._dev, ctypes.c_int(int(tenths_db))))

    def get_gain(self) -> int:
        return int(self._lib.rtlsdr_get_tuner_gain(self._dev))

    def set_freq_correction(self, ppm: int) -> int:
        return int(self._lib.rtlsdr_set_freq_correction(self._dev, ctypes.c_int(int(ppm))))

    def set_direct_sampling(self, mode: int) -> int:
        return int(self._lib.rtlsdr_set_direct_sampling(self._dev, ctypes.c_int(int(mode))))

    def reset_buffer(self) -> int:
        return int(self._lib.rtlsdr_reset_buffer(self._dev))

    def read_sync(self, buf, nbytes: int) -> int:
        """阻塞读 nbytes 到 buf；返回实际字节数，出错返回 -1。"""
        n_read = ctypes.c_int(0)
        rc = int(self._lib.rtlsdr_read_sync(self._dev, buf,
                                            ctypes.c_int(int(nbytes)),
                                            ctypes.byref(n_read)))
        if rc != 0:
            return -1
        return int(n_read.value)

    def close(self) -> None:
        if self._dev and self._dev.value:
            try:
                self._lib.rtlsdr_close(self._dev)
            except Exception:                # noqa: BLE001
                pass
            self._dev = ctypes.c_void_p()
```

- [x] **步骤 4：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_rtl -v`
预期：全部 `ok`（约 14 项）。

- [x] **步骤 5：Commit**

```bash
git add backends/rtlsdr/__init__.py backends/rtlsdr/rtl.py tests/test_rtlsdr_rtl.py
git commit -m "feat(rtlsdr): librtlsdr ctypes 层与增益/采样率/直采时序纯函数"
```

---

### Task 2: `engine.py` —— `RTLSDRService`

**Files:**

- 创建：`backends/rtlsdr/engine.py`
- 创建：`tests/rtlsdr_fakes.py`（共享假设备，后面的测试也要用）
- 测试：`tests/test_rtlsdr_engine.py`

**Interfaces:**

- Consumes：Task 1 的 `backends.rtlsdr.rtl`；`sdr_dsp_binding.Channelizer/MODE_*`。
- Produces：
  - `Config(device="", sample_rate=2_400_000, gain_db=None, ppm=0, direct_sampling="auto")`
  - `Snapshot(spectrum=b"", center_hz=0, span_hz=0, s_meter_raw=0, connected=False, device="", tuner="", sample_rate=0)`
  - `RTLSDRService(cfg=None, *, open_device=None, mode=MODE_USB, bw_hz=3000.0)`，方法：
    `start() -> bool`、`stop()`、`connected`、`last_error`、`sample_rate`、`center_hz`、`mode`、`bandwidth`、`gains_list`、`gain_tenths`、`direct_sampling_active`、`device_name`、`tuner_name`、`set_center_freq(hz) -> bool`、`set_mode(dsp_mode, bw_hz) -> bool`、`set_bandwidth(bw_hz) -> bool`、`set_squelch(ui_0_100) -> bool`、`set_af_gain(ui_0_100) -> bool`、`set_rf_gain_ui(ui_0_100) -> bool`、`set_sample_rate(fs) -> bool`、`clear_pcm()`、`read_pcm() -> Optional[bytes]`、`snapshot() -> Snapshot`、`info() -> dict`、`stalled`?（无）
  - 模块常量：`RX_RATE = 48000`、`SPEC_BINS = 850`、`DEFAULT_CENTER_HZ = 14_270_000`、`S_METER_MIN_DBM = -140.0`、`S_METER_MAX_DBM = -20.0`、`S_METER_DBFS_OFFSET = -20.0`。
- `tests/rtlsdr_fakes.py` 提供 `FakeDevice`（引擎、controller 集成测试共用）。

- [x] **步骤 1：写失败的引擎测试与假设备**

创建 `tests/rtlsdr_fakes.py`：

```python
"""RTL-SDR 测试用的假设备（不需要硬件 / librtlsdr）。"""
from __future__ import annotations

import ctypes
import time

import numpy as np


class FakeDevice:
    """假 RTL-SDR：read_sync 用合成 IQ 填缓冲（+1 kHz 单音），带 FC0013 的 13.5 MHz 下限。"""

    def __init__(self, fs: int = 2_400_000, tuner_min_hz: int = 13_500_000):
        self.fs = int(fs)
        self.hz = 0
        self.calls = []
        self.ds = 0
        self.gains_list = [0, 66, 99, 132, 164, 197]
        self.gain_tenths = 0
        self.gain_manual = False
        self.closed = False
        self.tuner_min_hz = tuner_min_hz
        self.name = "Fake RTL2832U"
        self.fail_after = None          # 读多少次后返回 -1（模拟拔出）
        self.reads = 0
        self._phase = 0.0
        self.block_delay_s = 0.001

    # 设备信息
    def tuner_name(self):
        return "FC0013"

    def gains(self):
        return list(self.gains_list)

    # 配置
    def set_sample_rate(self, fs):
        self.fs = int(fs)
        self.calls.append(("fs", int(fs)))
        return 0

    def get_sample_rate(self):
        return self.fs

    def set_center_freq(self, hz):
        self.calls.append(("freq", int(hz)))
        if self.ds == 0 and hz < self.tuner_min_hz:
            return -1
        self.hz = int(hz)
        return 0

    def get_center_freq(self):
        return self.hz

    def set_gain_mode(self, manual):
        self.gain_manual = bool(manual)
        self.calls.append(("gain_mode", bool(manual)))
        return 0

    def set_gain(self, tenths):
        self.gain_tenths = int(tenths)
        self.calls.append(("gain", int(tenths)))
        return 0

    def get_gain(self):
        return self.gain_tenths

    def set_freq_correction(self, ppm):
        return 0

    def set_direct_sampling(self, mode):
        self.ds = int(mode)
        self.calls.append(("ds", int(mode)))
        return 0

    def reset_buffer(self):
        return 0

    def close(self):
        self.closed = True

    def read_sync(self, buf, nbytes):
        time.sleep(self.block_delay_s)
        self.reads += 1
        if self.fail_after is not None and self.reads > self.fail_after:
            return -1
        n = int(nbytes) // 4
        t = (np.arange(n, dtype=np.float64) + self._phase) / self.fs
        self._phase += n
        z = 8000.0 * np.exp(2j * np.pi * 1000.0 * t)
        iq = np.empty(n * 2, dtype=np.int16)
        iq[0::2] = np.real(z).astype(np.int16)
        iq[1::2] = np.imag(z).astype(np.int16)
        ctypes.memmove(buf, iq.tobytes(), int(nbytes))
        return int(nbytes)


def wait_for(pred, timeout: float = 3.0, step: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(step)
    return False
```

创建 `tests/test_rtlsdr_engine.py`：

```python
"""RTLSDRService 的离线测试：假设备 + 真 sdr_dsp（不需要 SDR 硬件）。"""
import os
import unittest

from backends.rtlsdr import rtl
from backends.rtlsdr.engine import (
    Config, RTLSDRService, RX_RATE, SPEC_BINS, DEFAULT_CENTER_HZ,
    S_METER_DBFS_OFFSET, S_METER_MIN_DBM, S_METER_MAX_DBM,
)
from sdr_dsp_binding import MODE_AM, MODE_USB
from tests.rtlsdr_fakes import FakeDevice, wait_for
from tests.test_sdr_dsp import build_lib_path


class EngineTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = build_lib_path()
        if path is None:
            raise unittest.SkipTest("no C compiler / libsdr_dsp")
        cls._old_dsp = os.environ.get("MRRC_SDR_DSP_LIB")
        os.environ["MRRC_SDR_DSP_LIB"] = path

    @classmethod
    def tearDownClass(cls):
        if cls._old_dsp is None:
            os.environ.pop("MRRC_SDR_DSP_LIB", None)
        else:
            os.environ["MRRC_SDR_DSP_LIB"] = cls._old_dsp

    def _engine(self, fake=None, **cfg):
        fake = fake or FakeDevice()
        eng = RTLSDRService(Config(**cfg), open_device=lambda device: fake)
        self.addCleanup(eng.stop)
        return eng, fake


class StartTests(EngineTestBase):
    def test_start_opens_device_at_configured_rate_and_center(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.connected)
        self.assertEqual(eng.sample_rate, 2_400_000)
        self.assertEqual(eng.center_hz, DEFAULT_CENTER_HZ)
        self.assertIn(("fs", 2_400_000), fake.calls)
        self.assertIn(("freq", DEFAULT_CENTER_HZ), fake.calls)
        self.assertFalse(fake.gain_manual)          # 默认自动增益模式
        eng.stop()
        self.assertTrue(fake.closed)

    def test_missing_device_reports_reason(self):
        def _raise(device):
            raise rtl.RTLError("no RTL-SDR device found")
        eng = RTLSDRService(Config(), open_device=_raise)
        self.addCleanup(eng.stop)
        self.assertFalse(eng.start())
        self.assertFalse(eng.connected)
        self.assertIn("no RTL-SDR device found", eng.last_error)

    def test_configured_gain_enters_manual_mode_with_nearest_step(self):
        eng, fake = self._engine(gain_db=10.0)
        self.assertTrue(eng.start())
        self.assertTrue(fake.gain_manual)
        self.assertEqual(eng.gain_tenths, 99)
        eng.stop()

    def test_bad_configured_rate_falls_back_to_default(self):
        eng, fake = self._engine(sample_rate=512_000)
        self.assertEqual(eng.sample_rate, 2_400_000)
        eng.stop()


class StreamingTests(EngineTestBase):
    def test_worker_publishes_850_bin_spectrum(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: len(eng.snapshot().spectrum) == SPEC_BINS),
                        "spectrum snapshot never filled")
        snap = eng.snapshot()
        self.assertEqual(len(snap.spectrum), SPEC_BINS)
        self.assertEqual(snap.center_hz, DEFAULT_CENTER_HZ)
        self.assertEqual(snap.span_hz, 2_400_000)
        self.assertTrue(snap.connected)
        self.assertEqual(snap.tuner, "FC0013")
        self.assertGreater(max(snap.spectrum), 0)
        eng.stop()

    def test_worker_produces_48k_pcm_blocks(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: eng.read_pcm() is not None), "no PCM")
        eng.stop()

    def test_pcm_is_20ms_at_48k_after_warmup(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(wait_for(lambda: fake.reads > 8))
        pcm = None
        for _ in range(20):
            pcm = eng.read_pcm()
            if pcm and len(pcm) >= 1900:
                break
        self.assertIsNotNone(pcm)
        self.assertEqual(len(pcm) % 2, 0)
        self.assertEqual(RX_RATE, 48000)
        eng.stop()


class CommandQueueTests(EngineTestBase):
    def test_set_mode_and_bandwidth_reach_the_channelizer(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_mode(MODE_AM, 6000.0))
        self.assertEqual(eng.mode, MODE_AM)
        self.assertEqual(eng.bandwidth, 6000.0)
        self.assertTrue(eng.set_bandwidth(9000.0))
        self.assertEqual(eng.bandwidth, 9000.0)
        eng.stop()

    def test_set_frequency_tunes_device(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_center_freq(21_000_000))
        self.assertEqual(eng.center_hz, 21_000_000)
        self.assertEqual(fake.hz, 21_000_000)
        self.assertIn(("freq", 21_000_000), fake.calls)
        self.assertFalse(eng.set_center_freq(5))          # 10 kHz 以下拒绝
        eng.stop()

    def test_set_frequency_below_tuner_min_goes_direct_sampling(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_center_freq(7_074_000))
        self.assertTrue(eng.direct_sampling_active)
        self.assertEqual(fake.ds, 2)
        self.assertEqual(eng.center_hz, 7_074_000)
        eng.stop()

    def test_sample_rate_change_rebuilds_the_channelizer(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_sample_rate(1_440_000))
        self.assertEqual(eng.sample_rate, 1_440_000)
        self.assertEqual(fake.fs, 1_440_000)
        self.assertTrue(wait_for(lambda: eng.snapshot().span_hz == 1_440_000))
        eng.stop()

    def test_invalid_sample_rate_is_rejected_without_touching_device(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertFalse(eng.set_sample_rate(512_000))
        self.assertEqual(eng.sample_rate, 2_400_000)
        self.assertEqual(fake.fs, 2_400_000)
        eng.stop()

    def test_rf_gain_ui_maps_to_a_ladder_step(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        self.assertTrue(eng.set_rf_gain_ui(100))
        self.assertTrue(fake.gain_manual)
        self.assertEqual(fake.gain_tenths, 197)
        self.assertEqual(eng.gain_tenths, 197)
        self.assertTrue(eng.set_rf_gain_ui(0))
        self.assertEqual(fake.gain_tenths, 0)
        eng.stop()


class FailureTests(EngineTestBase):
    def test_read_failure_marks_disconnected(self):
        fake = FakeDevice()
        eng, _ = self._engine(fake=fake)
        self.assertTrue(eng.start())
        fake.fail_after = 3
        self.assertTrue(wait_for(lambda: not eng.connected, timeout=3.0))
        self.assertIn("read failed", eng.last_error)
        eng.stop()

    def test_commands_after_stop_fail_cleanly(self):
        eng, fake = self._engine()
        self.assertTrue(eng.start())
        eng.stop()
        self.assertFalse(eng.set_center_freq(14_100_000))


class MeterAndSquelchTests(unittest.TestCase):
    def test_squelch_threshold_compares_passband_dbm(self):
        eng = RTLSDRService(Config())
        eng._squelch = 0
        eng._passband_dbfs = -100.0
        self.assertFalse(eng._below_squelch())
        eng._squelch = 50           # threshold = -80 dBm
        eng._passband_dbfs = -70.0  # -70 + (-20) = -90 dBm < -80 → muted
        self.assertTrue(eng._below_squelch())
        eng._passband_dbfs = -50.0  # -70 dBm >= -80 → open
        self.assertFalse(eng._below_squelch())

    def test_af_gain_scales_pcm(self):
        import numpy as np
        eng = RTLSDRService(Config())
        data = np.full(64, 1000, dtype=np.int16).tobytes()
        eng._af_gain = 50
        out = np.frombuffer(eng._scale_af(data), dtype=np.int16)
        self.assertTrue((out == 500).all())
        eng._af_gain = 100
        self.assertEqual(eng._scale_af(data), data)

    def test_dbfs_to_dbm_offset_is_the_documented_estimate(self):
        self.assertEqual(S_METER_DBFS_OFFSET, -20.0)
        self.assertEqual(S_METER_MIN_DBM, -140.0)
        self.assertEqual(S_METER_MAX_DBM, -20.0)


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行测试确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_engine -v`
预期：`ModuleNotFoundError: No module named 'backends.rtlsdr.engine'`

- [x] **步骤 3：实现 `backends/rtlsdr/engine.py`**

```python
"""RTLSDRService —— RTL-SDR 设备、工作线程、解调与频谱快照。

设计见 docs/superpowers/specs/2026-12-26-rtlsdr-backend-design.md（D3/D5/D9/D10）。

数据流：
    RTLDevice.read_sync → 20 ms IQ 块 ─┬─ FFT（~10 fps）→ 850-bin 快照（0..255）
                                        └─ sdr_dsp Channelizer(offset=0) → 48 kHz PCM → deque

线程模型（D5）：设备读 + DSP 只在一个工作线程里；配置（频率/模式/带宽/静噪/
增益/采样率）走命令队列，在块边界由工作线程应用；事件循环侧只读快照、
取 PCM 队列——DSP 状态从不跨线程碰。
"""
from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from backends.rtlsdr import rtl
from sdr_dsp_binding import Channelizer, MODE_USB

logger = logging.getLogger(__name__)

RX_RATE = 48000
BLOCK_MS = 20
SPEC_BINS = 850                    # backends.ft710.scope_frame.WF_SIZE
FFT_N = 8192
SPECTRUM_EVERY_S = 0.10            # ~10 fps
DB_FLOOR, DB_CEIL = -100.0, -10.0
S_METER_MIN_DBM, S_METER_MAX_DBM = -140.0, -20.0
S_METER_DBFS_OFFSET = -20.0        # dBFS → dBm 的估计偏移（未校准）
PCM_QUEUE_MAX = 12                 # ~240 ms；丢旧保新
DEFAULT_CENTER_HZ = 14_270_000     # 20m（FC0013 的 tuner 13.5 MHz 以上才锁得上）
CMD_TIMEOUT_S = 1.5


@dataclass
class Config:
    device: str = ""
    sample_rate: int = rtl.SPAN_LADDER_HZ[rtl.DEFAULT_SPAN_INDEX]
    gain_db: Optional[float] = None       # None = 自动增益模式
    ppm: int = 0
    direct_sampling: str = "auto"


@dataclass(frozen=True)
class Snapshot:
    spectrum: bytes = b""
    center_hz: int = 0
    span_hz: int = 0
    s_meter_raw: int = 0
    connected: bool = False
    device: str = ""
    tuner: str = ""
    sample_rate: int = 0


class RTLSDRService:
    def __init__(self, cfg: Optional[Config] = None, *,
                 open_device: Optional[Callable[[str], object]] = None,
                 mode: int = MODE_USB, bw_hz: float = 3000.0):
        self.cfg = cfg or Config()
        self._open_device = open_device or rtl.RTLDevice.open
        self._dev = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._cmds: "queue.Queue[tuple[str, tuple, Optional[dict]]]" = queue.Queue()
        self._pcm: deque[bytes] = deque(maxlen=PCM_QUEUE_MAX)
        self._pcm_lock = threading.Lock()
        self._snap = Snapshot()
        self._snap_lock = threading.Lock()
        self._hz = DEFAULT_CENTER_HZ
        self._fs = (int(self.cfg.sample_rate)
                    if rtl.valid_sample_rate(self.cfg.sample_rate)
                    else rtl.SPAN_LADDER_HZ[rtl.DEFAULT_SPAN_INDEX])
        self._mode = int(mode)
        self._bw = float(bw_hz)
        self._squelch = 0
        self._af_gain = 100
        self._gains: list[int] = []
        self._gain_tenths = 0
        self._manual_gain = False
        self._in_direct = False
        self._s_meter_raw = 0
        self._passband_dbfs = -140.0
        self._cz: Optional[Channelizer] = None
        self._window = np.hanning(FFT_N).astype(np.float32)
        self._connected = False
        self._last_error = ""
        self._device_name = ""
        self._tuner_name = ""

    # ── 只读属性（事件循环可读） ─────────────────────────────────
    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def sample_rate(self) -> int:
        return int(self._fs)

    @property
    def center_hz(self) -> int:
        return int(self._hz)

    @property
    def mode(self) -> int:
        return int(self._mode)

    @property
    def bandwidth(self) -> float:
        return float(self._bw)

    @property
    def gains_list(self) -> list:
        return list(self._gains)

    @property
    def gain_tenths(self) -> int:
        return int(self._gain_tenths)

    @property
    def direct_sampling_active(self) -> bool:
        return bool(self._in_direct)

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def tuner_name(self) -> str:
        return self._tuner_name

    # ── 生命周期 ────────────────────────────────────────────────
    def start(self) -> bool:
        """打开设备并起工作线程（幂等：已连接直接 True）。"""
        if self._connected and self._thread is not None and self._thread.is_alive():
            return True
        if self._thread is not None and self._thread.is_alive():
            return False
        self._last_error = ""
        try:
            dev = self._open_device(self.cfg.device)
        except Exception as exc:                 # noqa: BLE001 - RTLError 或假设备异常
            self._last_error = str(exc) or exc.__class__.__name__
            logger.warning("RTLSDR open failed: %s", self._last_error)
            self._connected = False
            return False
        try:
            self._configure_device(dev)
        except Exception as exc:                 # noqa: BLE001
            self._last_error = str(exc)
            logger.warning("RTLSDR configure failed: %s", exc)
            try:
                dev.close()
            except Exception:                    # noqa: BLE001
                pass
            self._connected = False
            return False
        self._dev = dev
        self._connected = True
        self._running = True
        self._thread = threading.Thread(target=self._worker, name="rtlsdr-worker",
                                        daemon=True)
        self._thread.start()
        return True

    def _configure_device(self, dev) -> None:
        rc = dev.set_sample_rate(self._fs)
        got = int(dev.get_sample_rate())
        if rc != 0 or abs(got - self._fs) > max(1000, self._fs // 1000):
            raise rtl.RTLError(f"sample rate {self._fs} rejected (got {got}, rc={rc})")
        self._gains = list(dev.gains() or [])
        if self.cfg.gain_db is not None and self._gains:
            self._manual_gain = True
            self._gain_tenths = rtl.pick_gain_step(self._gains, self.cfg.gain_db)
            dev.set_gain_mode(True)
            dev.set_gain(self._gain_tenths)
        else:
            self._manual_gain = False
            dev.set_gain_mode(False)             # 自动增益模式
            try:
                self._gain_tenths = int(dev.get_gain())
            except Exception:                    # noqa: BLE001
                self._gain_tenths = 0
        if self.cfg.ppm:
            dev.set_freq_correction(int(self.cfg.ppm))
        ok, now_ds = rtl.tune_center(dev, self._hz, self.cfg.direct_sampling,
                                     self._in_direct)
        if not ok:
            raise rtl.RTLError(f"cannot tune {self._hz} Hz")
        self._in_direct = now_ds
        self._device_name = getattr(dev, "name", "") or "RTL-SDR"
        try:
            self._tuner_name = dev.tuner_name()
        except Exception:                        # noqa: BLE001
            self._tuner_name = ""
        self._build_dsp(self._fs)
        try:
            dev.reset_buffer()
        except Exception:                        # noqa: BLE001
            pass
        self._publish_snapshot()
        logger.info(
            "RTLSDR opened: %s (%s), fs=%d, gain=%s, center=%d, direct_sampling=%s",
            self._device_name, self._tuner_name or "?", self._fs,
            (f"{self._gain_tenths / 10:.1f} dB" if self._manual_gain else "auto"),
            self._hz, "on" if self._in_direct else "off")

    def stop(self) -> None:
        self._running = False
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=3.0)
            if t.is_alive():
                logger.warning("RTLSDR worker did not stop within 3 s")
                return
        self._thread = None
        self._connected = False
        self._publish_snapshot()

    # ── 工作线程 ────────────────────────────────────────────────
    def _worker(self) -> None:
        dev = self._dev
        bufs: dict[int, object] = {}
        try:
            next_spec = 0.0
            while self._running:
                self._drain_commands()
                if not self._running:
                    break
                block_samples = max(1, int(self._fs * BLOCK_MS / 1000))
                raw = bufs.get(block_samples)
                if raw is None:
                    raw = (ctypes.c_short * (block_samples * 2))()
                    bufs[block_samples] = raw
                got = dev.read_sync(raw, block_samples * 4)
                if got < 0:
                    self._last_error = "device read failed (unplugged?)"
                    logger.warning("RTLSDR read failed — marking disconnected")
                    break
                if got == 0:
                    continue
                nsamp = min(block_samples, got // 4)
                iq = np.frombuffer(raw, dtype=np.int16, count=nsamp * 2).copy()
                now = time.monotonic()
                if now >= next_spec:
                    next_spec = now + SPECTRUM_EVERY_S
                    self._update_spectrum(iq)
                self._demod(iq)
        except Exception as exc:                 # noqa: BLE001
            self._last_error = f"worker failed: {exc}"
            logger.exception("RTLSDR worker failed")
        finally:
            try:
                dev.close()
            except Exception:                    # noqa: BLE001
                pass
            self._dev = None
            self._running = False
            self._connected = False
            self._publish_snapshot()

    def _drain_commands(self) -> None:
        while True:
            try:
                name, args, slot = self._cmds.get_nowait()
            except queue.Empty:
                return
            try:
                ok = bool(getattr(self, "_apply_" + name)(*args))
            except Exception as exc:             # noqa: BLE001
                logger.warning("RTLSDR command %s failed: %s", name, exc)
                ok = False
            if slot is not None:
                slot["ok"] = ok
                slot["ev"].set()

    def _build_dsp(self, fs: int) -> None:
        if self._cz is not None:
            try:
                self._cz.close()
            except Exception:                    # noqa: BLE001
                pass
            self._cz = None
        cz = Channelizer(float(fs), float(RX_RATE), max_ch=1)
        cz.set_channel(0, 0.0, int(self._mode), float(self._bw))
        self._cz = cz

    def _publish_snapshot(self) -> None:
        with self._snap_lock:
            prev = self._snap
            self._snap = Snapshot(spectrum=prev.spectrum,
                                  center_hz=int(self._hz),
                                  span_hz=int(self._fs),
                                  s_meter_raw=int(self._s_meter_raw),
                                  connected=bool(self._connected),
                                  device=self._device_name,
                                  tuner=self._tuner_name,
                                  sample_rate=int(self._fs))

    # ── 命令应用（只在工作线程执行） ─────────────────────────────
    def _apply_set_center_freq(self, hz: int) -> bool:
        dev = self._dev
        if dev is None:
            return False
        ok, in_direct = rtl.tune_center(dev, hz, self.cfg.direct_sampling,
                                        self._in_direct)
        if not ok:
            return False
        self._in_direct = in_direct
        self._hz = int(hz)
        if self._cz is not None:                 # 重设通道 = 复位滤波器历史
            self._cz.set_channel(0, 0.0, int(self._mode), float(self._bw))
        self.clear_pcm()
        self._publish_snapshot()
        return True

    def _apply_set_mode(self, mode: int, bw: float) -> bool:
        if self._cz is None:
            return False
        self._cz.set_channel(0, 0.0, int(mode), float(bw))
        self._mode = int(mode)
        self._bw = float(bw)
        return True

    def _apply_set_bandwidth(self, bw: float) -> bool:
        if self._cz is None:
            return False
        self._cz.set_channel(0, 0.0, int(self._mode), float(bw))
        self._bw = float(bw)
        return True

    def _apply_set_squelch(self, ui: int) -> bool:
        self._squelch = max(0, min(100, int(ui)))
        return True

    def _apply_set_af_gain(self, ui: int) -> bool:
        self._af_gain = max(0, min(100, int(ui)))
        return True

    def _apply_set_rf_gain_ui(self, ui: int) -> bool:
        dev = self._dev
        if dev is None or not self._gains:
            return False
        tenths = rtl.ui_gain_to_tenths(self._gains, int(ui))
        dev.set_gain_mode(True)
        if dev.set_gain(tenths) != 0:
            return False
        self._manual_gain = True
        self._gain_tenths = tenths
        return True

    def _apply_set_sample_rate(self, fs: int) -> bool:
        dev = self._dev
        if dev is None or not rtl.valid_sample_rate(fs):
            return False
        old = self._fs
        rc = dev.set_sample_rate(int(fs))
        got = int(dev.get_sample_rate())
        if rc != 0 or abs(got - int(fs)) > max(1000, int(fs) // 1000):
            return False
        try:
            self._build_dsp(int(fs))
        except Exception as exc:                 # noqa: BLE001
            dev.set_sample_rate(old)
            self._build_dsp(old)
            logger.warning("RTLSDR sample rate %s unusable: %s", fs, exc)
            return False
        self._fs = int(fs)
        self.clear_pcm()
        self._publish_snapshot()
        return True

    # ── 公共 setter（事件循环线程调用；排队等工作线程） ──────────
    def _call(self, name: str, *args, timeout: float = CMD_TIMEOUT_S) -> bool:
        if not self._running or self._thread is None or not self._thread.is_alive():
            return False
        slot = {"ev": threading.Event(), "ok": False}
        self._cmds.put((name, args, slot))
        if not slot["ev"].wait(timeout):
            return False
        return bool(slot["ok"])

    def set_center_freq(self, hz: int) -> bool:
        if not (10_000 <= int(hz) <= 2_000_000_000):
            return False
        return self._call("set_center_freq", int(hz))

    def set_mode(self, dsp_mode: int, bw_hz: float) -> bool:
        return self._call("set_mode", int(dsp_mode), float(bw_hz))

    def set_bandwidth(self, bw_hz: float) -> bool:
        return self._call("set_bandwidth", float(bw_hz))

    def set_squelch(self, ui_0_100: int) -> bool:
        return self._call("set_squelch", int(ui_0_100))

    def set_af_gain(self, ui_0_100: int) -> bool:
        return self._call("set_af_gain", int(ui_0_100))

    def set_rf_gain_ui(self, ui_0_100: int) -> bool:
        return self._call("set_rf_gain_ui", int(ui_0_100))

    def set_sample_rate(self, fs: int) -> bool:
        return self._call("set_sample_rate", int(fs))

    # ── 快照 / PCM 队列（事件循环可读） ──────────────────────────
    def clear_pcm(self) -> None:
        with self._pcm_lock:
            self._pcm.clear()

    def read_pcm(self) -> Optional[bytes]:
        with self._pcm_lock:
            if not self._pcm:
                return None
            return self._pcm.popleft()

    def snapshot(self) -> Snapshot:
        with self._snap_lock:
            return self._snap

    def info(self) -> dict:
        return {
            "device": self._device_name,
            "tuner": self._tuner_name,
            "sample_rate": int(self._fs),
            "center_hz": int(self._hz),
            "gains_tenths_db": list(self._gains),
            "gain_tenths_db": int(self._gain_tenths),
            "gain_mode": "manual" if self._manual_gain else "auto",
            "direct_sampling": bool(self._in_direct),
            "connected": bool(self._connected),
            "error": self._last_error,
        }

    # ── 解调 / 频谱 / 电平 ──────────────────────────────────────
    def _below_squelch(self) -> bool:
        if self._squelch <= 0:
            return False
        span = S_METER_MAX_DBM - S_METER_MIN_DBM
        thresh = S_METER_MIN_DBM + span * (self._squelch / 100.0)
        return (self._passband_dbfs + S_METER_DBFS_OFFSET) < thresh

    def _scale_af(self, data: bytes) -> bytes:
        g = self._af_gain / 100.0
        arr = (np.frombuffer(data, dtype=np.int16).astype(np.float32) * g)
        return np.clip(arr, -32768, 32767).astype(np.int16).tobytes()

    def _demod(self, iq: np.ndarray) -> None:
        cz = self._cz
        if cz is None:
            return
        try:
            pcm, _rms = cz.process(iq, 1)
        except Exception as exc:                 # noqa: BLE001
            logger.warning("RTLSDR demod failed: %s", exc)
            return
        data = pcm[0] if pcm else b""
        if not data:
            return
        if self._below_squelch():
            data = bytes(len(data))
        elif self._af_gain != 100:
            data = self._scale_af(data)
        with self._pcm_lock:
            self._pcm.append(data)

    def _update_spectrum(self, iq: np.ndarray) -> None:
        if iq.size < FFT_N * 2:
            return
        z = iq[:FFT_N * 2].astype(np.float32)
        z = z[0::2] + 1j * z[1::2]
        z *= self._window
        spec = np.fft.fftshift(np.fft.fft(z))
        power = (spec.real ** 2 + spec.imag ** 2) / float(FFT_N * FFT_N)
        db = 10.0 * np.log10(power + 1e-12)
        # 850 bin：按等宽边界分组平均，覆盖整个 span（不丢尾部 bin）
        edges = np.linspace(0, FFT_N, SPEC_BINS + 1).astype(int)
        bins = np.add.reduceat(db, edges[:-1]) / np.diff(edges)
        norm = np.clip((bins - DB_FLOOR) / (DB_CEIL - DB_FLOOR), 0.0, 1.0)
        u8 = (norm * 255.0).astype(np.uint8).tobytes()
        # S 表 / 静噪测度：中心通带内的总功率（pre-AGC）
        bin_hz = self._fs / float(FFT_N)
        half = max(1, int(round((self._bw * 0.5) / max(bin_hz, 1.0))))
        c = FFT_N // 2
        lo = max(0, c - half)
        hi = min(FFT_N, c + half + 1)
        band_power = float(power[lo:hi].sum())
        self._passband_dbfs = 10.0 * float(np.log10(band_power + 1e-15))
        dbm = self._passband_dbfs + S_METER_DBFS_OFFSET
        raw = ((min(S_METER_MAX_DBM, max(S_METER_MIN_DBM, dbm)) - S_METER_MIN_DBM)
               / (S_METER_MAX_DBM - S_METER_MIN_DBM) * 255.0)
        self._s_meter_raw = int(round(raw))
        with self._snap_lock:
            self._snap = Snapshot(spectrum=u8, center_hz=int(self._hz),
                                  span_hz=int(self._fs),
                                  s_meter_raw=int(self._s_meter_raw),
                                  connected=bool(self._connected),
                                  device=self._device_name,
                                  tuner=self._tuner_name,
                                  sample_rate=int(self._fs))
```

- [x] **步骤 4：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_engine -v`
预期：全部 `ok`（约 17 项）。

- [x] **步骤 5：Commit**

```bash
git add backends/rtlsdr/engine.py tests/rtlsdr_fakes.py tests/test_rtlsdr_engine.py
git commit -m "feat(rtlsdr): RTLSDRService 引擎（设备+工作线程+解调+850-bin 频谱）"
```

---

### Task 3: `audio.py` —— `RTLSRDAudioHandler`（RX-only）

**Files:**

- 创建：`backends/rtlsdr/audio.py`
- 测试：`tests/test_rtlsdr_audio.py`

**Interfaces:**

- Consumes：`backends.rtlsdr.engine.RTLSDRService`（只用 `read_pcm()` / `clear_pcm()`）；`opus_rx`（`RxOpusEncoder`、`AUDIO_TAG_OPUS`、`AUDIO_TAG_PCM`、`DEFAULT_BITRATE`）。
- Produces：`RTLSRDAudioHandler(engine, *, bitrate=DEFAULT_BITRATE)`，类属性 `tx_audio_available = False`；方法 `start_rx()/stop_rx()/restart_rx()/read_rx_chunk()/note_rx_chunk(pcm)/rx_silent_seconds()/encode_rx_audio(pcm)/start_tx()/stop_tx(graceful=False)/feed_tx_audio(pcm, input_rate=48000)/write_tx_chunk()/tx_stats()/tx_queue_frames()/has_pending_tx_audio()/close()`，属性 `device_rates`（`{"rx": 48000, "tx": 48000}`）、`opus_enabled`、`_rx_running`、`_rx_last_peak`、`_rx_dev_rate`。

- [x] **步骤 1：写失败的测试**

创建 `tests/test_rtlsdr_audio.py`：

```python
"""RTLSRDAudioHandler 表面测试（与 AudioHandler / SunSDR / Flex 同形）。"""
import unittest
from collections import deque

from backends.rtlsdr.audio import RTLSRDAudioHandler
from opus_rx import AUDIO_TAG_OPUS, AUDIO_TAG_PCM


class _FakeEngine:
    def __init__(self):
        self.q = deque()

    def read_pcm(self):
        return self.q.popleft() if self.q else None

    def clear_pcm(self):
        self.q.clear()


class RxSurfaceTests(unittest.TestCase):
    def _handler(self):
        eng = _FakeEngine()
        return RTLSRDAudioHandler(eng), eng

    def test_read_rx_chunk_drains_the_engine_queue(self):
        h, eng = self._handler()
        eng.q.append(b"\x01\x00" * 960)
        self.assertIsNone(h.read_rx_chunk())          # not started yet
        self.assertTrue(h.start_rx())
        self.assertEqual(h.read_rx_chunk(), b"\x01\x00" * 960)
        self.assertIsNone(h.read_rx_chunk())
        h.stop_rx()
        eng.q.append(b"zz")
        self.assertIsNone(h.read_rx_chunk())

    def test_restart_rx_drops_stale_blocks(self):
        h, eng = self._handler()
        eng.q.append(b"stale")
        h.start_rx()
        h.restart_rx()
        self.assertIsNone(h.read_rx_chunk())

    def test_note_rx_chunk_tracks_silence(self):
        h, _eng = self._handler()
        h.note_rx_chunk(b"\x00\x00" * 960)
        self.assertEqual(h._rx_last_peak, 0)
        self.assertGreater(h.rx_silent_seconds(), 0.0)
        h.note_rx_chunk(b"\x10\x00" * 960)
        self.assertEqual(h._rx_last_peak, 16)
        self.assertEqual(h.rx_silent_seconds(), 0.0)

    def test_encode_rx_audio_tags_every_frame(self):
        h, _eng = self._handler()
        frames = h.encode_rx_audio(b"\x00\x00" * 960)
        self.assertTrue(frames)
        for f in frames:
            self.assertIn(f[0], (AUDIO_TAG_OPUS, AUDIO_TAG_PCM))
        self.assertEqual(h.encode_rx_audio(b"\x00" * 10), [])


class TxRefusalTests(unittest.TestCase):
    def _handler(self):
        eng = _FakeEngine()
        return RTLSRDAudioHandler(eng), eng

    def test_tx_audio_is_permanently_unavailable(self):
        h, _eng = self._handler()
        self.assertFalse(RTLSRDAudioHandler.tx_audio_available)
        self.assertFalse(h.tx_audio_available)
        self.assertFalse(h.start_tx())
        self.assertFalse(h.has_pending_tx_audio())
        self.assertEqual(h.tx_queue_frames(), 0)

    def test_feed_tx_audio_is_counted_and_dropped(self):
        h, _eng = self._handler()
        h.feed_tx_audio(b"\x01\x02" * 100)
        h.feed_tx_audio(b"\x01\x02" * 100, input_rate=16000)
        stats = h.tx_stats()
        self.assertEqual(stats["written"], 0)
        self.assertEqual(stats["write_err"], 2)
        self.assertEqual(set(stats), {"written", "write_err", "peak", "queued",
                                      "queue_drops"})

    def test_device_rates_is_a_property(self):
        h, _eng = self._handler()
        rates = h.device_rates
        self.assertEqual(rates, {"rx": 48000, "tx": 48000})
        self.assertIsInstance(RTLSRDAudioHandler.device_rates, property)

    def test_close_is_idempotent(self):
        h, _eng = self._handler()
        h.close()
        h.close()
        self.assertFalse(h.start_rx())


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行测试确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_audio -v`
预期：`ModuleNotFoundError: No module named 'backends.rtlsdr.audio'`

- [x] **步骤 3：实现 `backends/rtlsdr/audio.py`**

```python
"""RTLSDR 音频适配器 —— AudioHandler 同形的 RX-only 表面。

RX 从引擎的 PCM 队列取块（48 kHz int16、20 ms）；TX 一侧永久拒绝
（``tx_audio_available = False``），不碰声卡。设计 D6。
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import numpy as np

from backends.rtlsdr.engine import RX_RATE
from opus_rx import (
    AUDIO_TAG_OPUS,
    AUDIO_TAG_PCM,
    DEFAULT_BITRATE,
    RxOpusEncoder,
)

logger = logging.getLogger(__name__)

RX_CHUNK_MS = 20
RX_CHUNK_SAMPLES = RX_RATE * RX_CHUNK_MS // 1000       # 960
RX_CHUNK_BYTES = RX_CHUNK_SAMPLES * 2


class RTLSRDAudioHandler:
    """AudioHandler-compatible surface over the shared RTLSDRService."""

    #: server._pcm16_tx_supported() / audio caps 协商读它 —— 恒 False。
    tx_audio_available = False

    def __init__(self, engine, *, bitrate: int = DEFAULT_BITRATE):
        self._engine = engine
        self._rx_dev_rate = RX_RATE
        self._tx_dev_rate = RX_RATE
        self._rx_running = False
        self._rx_zero_since: Optional[float] = None
        self._rx_last_peak = 0
        self._tx_written = 0
        self._tx_write_err = 0
        self._tx_peak = 0
        self._tx_lock = threading.Lock()
        self._closed = False
        self.opus_enabled = True
        self.opus_encoder: Optional[RxOpusEncoder] = None
        try:
            self.opus_encoder = RxOpusEncoder(bitrate=bitrate)
        except Exception as exc:                 # noqa: BLE001
            logger.warning("RTLSDR Opus encoder unavailable: %s", exc)
            self.opus_enabled = False

    # ── RX ───────────────────────────────────────────────────────
    def start_rx(self) -> bool:
        if self._closed:
            return False
        self._rx_running = True
        return True

    def stop_rx(self) -> None:
        self._rx_running = False

    def restart_rx(self) -> None:
        self._engine.clear_pcm()

    def read_rx_chunk(self) -> Optional[bytes]:
        if not self._rx_running:
            return None
        return self._engine.read_pcm()

    def note_rx_chunk(self, pcm: Optional[bytes]) -> None:
        peak = 0
        if pcm:
            arr = np.frombuffer(pcm, dtype=np.int16)
            if arr.size:
                peak = int(np.abs(arr.astype(np.int32)).max())
        self._rx_last_peak = peak
        if peak > 0:
            self._rx_zero_since = None
        elif self._rx_zero_since is None:
            self._rx_zero_since = time.monotonic()

    def rx_silent_seconds(self) -> float:
        if self._rx_zero_since is None:
            return 0.0
        return time.monotonic() - self._rx_zero_since

    def encode_rx_audio(self, pcm: bytes) -> list[bytes]:
        if len(pcm) < 64:
            return []
        if self.opus_enabled and self.opus_encoder is not None:
            try:
                return [bytes([AUDIO_TAG_OPUS]) + pkt
                        for pkt in self.opus_encoder.push(pcm)]
            except Exception as exc:              # noqa: BLE001
                logger.warning("Opus encode failed, sending PCM: %s", exc)
                return [bytes([AUDIO_TAG_PCM]) + pcm]
        return [bytes([AUDIO_TAG_PCM]) + pcm]

    # ── TX（永久拒绝：RX-only） ─────────────────────────────────
    def start_tx(self) -> bool:
        return False

    def stop_tx(self, graceful: bool = False) -> None:
        return None

    def feed_tx_audio(self, pcm: bytes, input_rate: int = RX_RATE) -> None:
        with self._tx_lock:
            self._tx_write_err += 1

    def write_tx_chunk(self) -> None:
        return None

    @property
    def device_rates(self) -> dict:
        return {"rx": self._rx_dev_rate, "tx": self._tx_dev_rate}

    def tx_stats(self) -> dict:
        with self._tx_lock:
            err = self._tx_write_err
        return {
            "written": 0,
            "write_err": err,
            "peak": 0,
            "queued": 0,
            "queue_drops": 0,
        }

    def tx_queue_frames(self) -> int:
        return 0

    def has_pending_tx_audio(self) -> bool:
        return False

    # ── 清理 ────────────────────────────────────────────────────
    def close(self) -> None:
        self._closed = True
        self.stop_rx()
        enc = self.opus_encoder
        self.opus_encoder = None
        if enc is not None:
            try:
                enc.close()
            except Exception:                    # noqa: BLE001
                pass
```

- [x] **步骤 4：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_audio -v`
预期：全部 `ok`（约 9 项）。

- [x] **步骤 5：Commit**

```bash
git add backends/rtlsdr/audio.py tests/test_rtlsdr_audio.py
git commit -m "feat(rtlsdr): RTLSRDAudioHandler（RX-only 音频表面，TX 永久拒绝）"
```

---

### Task 4: `scope.py` —— `RTLSDRScopeProducer`

**Files:**

- 创建：`backends/rtlsdr/scope.py`
- 测试：`tests/test_rtlsdr_scope.py`

**Interfaces:**

- Consumes：`backends.rtlsdr.engine.RTLSDRService`（`snapshot()`、`sample_rate`、`set_sample_rate(fs)`）、`backends.ft710.scope_frame.WF_SIZE`（850）、`backends.rtlsdr.rtl`。
- Produces：`RTLSDRScopeProducer(engine, scope=None, on_frame=None, *, fps=10.0)`；`start()/stop()/notify_tx(tx)/set_on_frame(cb)/keeps_running() -> True/set_span(index) -> bool/span_hz`；字段 `span_index`、`frames_emitted`。

- [x] **步骤 1：写失败的测试**

创建 `tests/test_rtlsdr_scope.py`：

```python
"""RTLSDRScopeProducer：引擎快照 → ScopeHandler 850 bin 字段（无硬件）。"""
import asyncio
import unittest

from backends.ft710.scope_frame import WF_SIZE
from backends.rtlsdr.engine import Snapshot
from backends.rtlsdr.scope import RTLSDRScopeProducer


class _FakeEngine:
    def __init__(self):
        self.snap = Snapshot(spectrum=bytes(range(256)) * 4,
                             center_hz=14_270_000, span_hz=2_400_000,
                             s_meter_raw=120, connected=True,
                             device="Fake", tuner="FC0013",
                             sample_rate=2_400_000)
        self.sample_rate = 2_400_000
        self.rates = []

    def snapshot(self):
        return self.snap

    def set_sample_rate(self, fs):
        self.rates.append(int(fs))
        return int(fs) in (960_000, 1_440_000, 1_920_000, 2_400_000, 2_880_000)


class _FakeScope:
    def __init__(self):
        self.spectrum_rx1 = [0] * WF_SIZE
        self.spectrum_rx2 = [0] * WF_SIZE
        self.scope_mode = -1
        self.scope_span = -1
        self.scope_start_freq = -1
        self.last_update = 0.0
        self._frame_count = 0
        self._connected = False
        self.s_meter = -1


class EmitOnceTests(unittest.TestCase):
    def test_emit_once_fills_the_scope_handler(self):
        eng, scope = _FakeEngine(), _FakeScope()
        prod = RTLSDRScopeProducer(eng, scope, None)
        ok = asyncio.run(prod._emit_once())
        self.assertTrue(ok)
        self.assertTrue(scope._connected)
        self.assertEqual(len(scope.spectrum_rx1), WF_SIZE)
        self.assertEqual(scope.spectrum_rx1[:255], bytes(range(255)))
        self.assertEqual(scope.scope_mode, 0)
        self.assertEqual(scope.scope_span, 3)            # 2.4 MHz = index 3
        self.assertEqual(scope.scope_start_freq, 14_270_000 - 1_200_000)
        self.assertGreater(scope.last_update, 0)
        self.assertEqual(scope._frame_count, 1)
        self.assertEqual(prod.frames_emitted, 1)
        self.assertEqual(scope.s_meter, -1)              # S 表由 poll 提供，不抢

    def test_on_frame_callback_receives_the_scope(self):
        eng, scope = _FakeEngine(), _FakeScope()
        seen = []

        async def cb(sc):
            seen.append(sc)

        prod = RTLSDRScopeProducer(eng, scope, cb)
        asyncio.run(prod._emit_once())
        self.assertEqual(seen, [scope])

    def test_no_spectrum_yet_means_no_frame(self):
        eng, scope = _FakeEngine(), _FakeScope()
        eng.snap = Snapshot(connected=True)
        prod = RTLSDRScopeProducer(eng, scope, None)
        self.assertFalse(asyncio.run(prod._emit_once()))
        self.assertEqual(scope._frame_count, 0)

    def test_disconnected_snapshot_marks_scope_disconnected(self):
        eng, scope = _FakeEngine(), _FakeScope()
        eng.snap = Snapshot(spectrum=b"\x01" * WF_SIZE, connected=False)
        prod = RTLSDRScopeProducer(eng, scope, None)
        asyncio.run(prod._emit_once())
        self.assertFalse(scope._connected)


class SpanAndContractTests(unittest.TestCase):
    def test_keeps_running_because_rx_audio_shares_the_engine(self):
        prod = RTLSDRScopeProducer(_FakeEngine(), _FakeScope(), None)
        self.assertTrue(prod.keeps_running())

    def test_set_span_switches_the_sample_rate(self):
        eng = _FakeEngine()
        prod = RTLSDRScopeProducer(eng, _FakeScope(), None)
        self.assertTrue(asyncio.run(prod.set_span(1)))
        self.assertEqual(eng.rates, [1_440_000])
        self.assertEqual(prod.span_index, 1)
        self.assertEqual(prod.span_hz, 1_440_000)
        self.assertFalse(asyncio.run(prod.set_span(99)))
        self.assertEqual(prod.span_index, 1)

    def test_set_span_failure_keeps_the_old_index(self):
        eng = _FakeEngine()
        prod = RTLSDRScopeProducer(eng, _FakeScope(), None)
        eng.set_sample_rate = lambda fs: False
        self.assertFalse(asyncio.run(prod.set_span(0)))
        self.assertEqual(prod.span_index, 3)

    def test_notify_tx_is_a_noop(self):
        prod = RTLSDRScopeProducer(_FakeEngine(), _FakeScope(), None)
        prod.notify_tx(True)
        prod.notify_tx(False)


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行测试确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_scope -v`
预期：`ModuleNotFoundError: No module named 'backends.rtlsdr.scope'`

- [x] **步骤 3：实现 `backends/rtlsdr/scope.py`**

```python
"""RTLSDR 频谱生产者 —— 引擎快照 → ScopeHandler.850 bin。

* ``keeps_running()`` 返回 True：RX 音频与频谱同源，最后一个 /WSspectrum
  断开不能停引擎（D5；照 backends/yaesu/scu_lan/scope.py 的先例）。
* ``scope.s_meter`` 保持 -1（scope 源不带 S 表字节）：S 表由 PollScheduler 的
  ``get_s_meter`` 提供，避免 scope 帧在 10 fps 上抢写（_on_scope_frame 的
  >=0 门槛跳过 -1）。
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable, Optional

from backends.ft710.scope_frame import WF_SIZE
from backends.rtlsdr import rtl
from backends.rtlsdr.engine import RTLSDRService

logger = logging.getLogger(__name__)

OnFrameCallback = Callable[[object], Awaitable[None]]
DEFAULT_FPS = 10.0


class RTLSDRScopeProducer:
    """ScopeProducer over the engine's latest FFT snapshot."""

    def __init__(self, engine: RTLSDRService, scope=None,
                 on_frame: Optional[OnFrameCallback] = None,
                 *, fps: float = DEFAULT_FPS):
        self._engine = engine
        self._scope = scope
        self._on_frame = on_frame
        self._period = 1.0 / max(1.0, float(fps))
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self.span_index = rtl.span_ladder_index(engine.sample_rate)
        self.frames_emitted = 0

    # ── ScopeProducer protocol ───────────────────────────────────
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._emit_loop(), name="rtlsdr-scope")

    async def stop(self) -> None:
        self._running = False
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):   # noqa: BLE001
                pass

    def notify_tx(self, tx: bool) -> None:
        return None

    def set_on_frame(self, cb: Optional[OnFrameCallback]) -> None:
        self._on_frame = cb

    def keeps_running(self) -> bool:
        """RX 音频与频谱同源：关最后一个瀑布不能让引擎停下（D5）。"""
        return True

    # ── span ─────────────────────────────────────────────────────
    @property
    def span_hz(self) -> int:
        fs = rtl.span_ladder_fs(self.span_index)
        return int(fs if fs is not None else self._engine.sample_rate)

    async def set_span(self, index: int) -> bool:
        fs = rtl.span_ladder_fs(index)
        if fs is None:
            return False
        ok = await asyncio.to_thread(self._engine.set_sample_rate, int(fs))
        if ok:
            self.span_index = int(index)
        return bool(ok)

    # ── emit loop ────────────────────────────────────────────────
    async def _emit_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self._period)
            try:
                await self._emit_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:             # noqa: BLE001
                logger.warning("RTLSDR scope emit error: %s", exc)

    async def _emit_once(self) -> bool:
        scope = self._scope
        snap = self._engine.snapshot()
        if scope is None:
            return False
        scope._connected = bool(snap.connected)
        if not snap.spectrum or len(snap.spectrum) < WF_SIZE:
            return False
        scope.spectrum_rx1 = snap.spectrum[:WF_SIZE]
        scope.spectrum_rx2 = [0] * WF_SIZE
        scope.scope_mode = 0
        scope.scope_span = int(self.span_index)
        scope.scope_start_freq = max(0, int(snap.center_hz - snap.span_hz // 2))
        scope.last_update = time.time()
        scope._frame_count += 1
        self.frames_emitted += 1
        if self._on_frame is not None:
            await self._on_frame(scope)
        return True
```

- [x] **步骤 4：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_scope -v`
预期：全部 `ok`（约 9 项）。

- [x] **步骤 5：Commit**

```bash
git add backends/rtlsdr/scope.py tests/test_rtlsdr_scope.py
git commit -m "feat(rtlsdr): RTLSDRScopeProducer（850-bin 快照 → ScopeHandler，keeps_running）"
```

---

### Task 5: `MRRC_RTLSDR_*` 配置项与 `rtlsdr.env` 画像

**Files:**

- 修改：`config.py`（`_DEFAULT_BAUD_BY_MODEL` 加 `"rtlsdr": 115200`；新增 `MRRC_RTLSDR_*` 常量段）
- 创建：`packaging/common/profiles/rtlsdr.env`
- 测试：`tests/test_rtlsdr_config.py`

**Interfaces:**

- Produces：`config.RTLSDR_DEVICE`（str，默认 `""`）、`config.RTLSDR_SAMPLE_RATE`（int，默认 `2400000`，只接受 `(960000, 1440000, 1920000, 2400000, 2880000)`）、`config.RTLSDR_GAIN_DB`（`float | None`，默认 `None`＝自动增益）、`config.RTLSDR_PPM`（int，默认 0）、`config.RTLSDR_DIRECT_SAMPLING`（str，默认 `"auto"`）；`default_baud_for("rtlsdr") == 115200`。

- [x] **步骤 1：写失败的测试**

创建 `tests/test_rtlsdr_config.py`：

```python
"""MRRC_RTLSDR_* 的环境解析（与 FLEX_*/SUNSDR_* 同一套 _env* 约定）。"""
import os
import unittest
from unittest import mock

import config


class RtlsdrConfigTests(unittest.TestCase):
    def test_defaults(self):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("MRRC_RTLSDR_") and not k.startswith("FT710_RTLSDR_")}
        with mock.patch.dict(os.environ, env, clear=True):
            import importlib
            importlib.reload(config)
            self.assertEqual(config.RTLSDR_DEVICE, "")
            self.assertEqual(config.RTLSDR_SAMPLE_RATE, 2_400_000)
            self.assertIsNone(config.RTLSDR_GAIN_DB)
            self.assertEqual(config.RTLSDR_PPM, 0)
            self.assertEqual(config.RTLSDR_DIRECT_SAMPLING, "auto")
        importlib.reload(config)

    def test_bad_sample_rate_falls_back_to_default(self):
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_SAMPLE_RATE": "512000"}):
            import importlib
            importlib.reload(config)
            self.assertEqual(config.RTLSDR_SAMPLE_RATE, 2_400_000)
        importlib.reload(config)

    def test_gain_parses_float_and_bad_value_is_none(self):
        import importlib
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_GAIN_DB": "12.5"}):
            importlib.reload(config)
            self.assertEqual(config.RTLSDR_GAIN_DB, 12.5)
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_GAIN_DB": "abc"}):
            importlib.reload(config)
            self.assertIsNone(config.RTLSDR_GAIN_DB)
        importlib.reload(config)

    def test_baud_table_has_rtlsdr(self):
        self.assertEqual(config._DEFAULT_BAUD_BY_MODEL["rtlsdr"], 115200)
        self.assertEqual(config.default_baud_for("rtlsdr"), 115200)


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行测试确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_config -v`
预期：`AttributeError: module 'config' has no attribute 'RTLSDR_DEVICE'`

- [x] **步骤 3：改 `config.py`**

在 `_DEFAULT_BAUD_BY_MODEL` 的 `"ts450": 4800,` 之后、（`}` 之前）加：

```python
    # RTL-SDR (design 2026-12-26): USB SDR, no serial port.  The value is inert;
    # the entry exists because this table is registry-derived.
    "rtlsdr": 115200,
```

在 `FLEX_TX_TIMEOUT_WARN_S` 那一块之后、`# ── Plausibility window` 注释之前，加：

```python
# ── RTL-SDR radio backend (design 2026-12-26) ─────────────────────────
#: Device selector for librtlsdr: "" = first device, a number = index, else
#: a serial number (rtlsdr_get_device_usb_strings).
RTLSDR_DEVICE = (_env("MRRC_RTLSDR_DEVICE", "") or "").strip()
#: Initial sample rate = SPAN.  Must be one of the ladder rungs: every rung
#: satisfies librtlsdr's valid range AND sdr_dsp_create's integer decimation
#: (fs/96000 and the WFM fs/480000 both integral).
RTLSDR_SAMPLE_RATE = _env_choice(
    "MRRC_RTLSDR_SAMPLE_RATE", 2400000,
    (960000, 1440000, 1920000, 2400000, 2880000))
#: unset = automatic gain mode (rtlsdr_set_tuner_gain_mode(0)); a number =
#: manual mode at the nearest valid step from rtlsdr_get_tuner_gains().
RTLSDR_GAIN_DB = None
_rtlsdr_gain_raw = (_env("MRRC_RTLSDR_GAIN_DB", "") or "").strip()
if _rtlsdr_gain_raw:
    try:
        RTLSDR_GAIN_DB = float(_rtlsdr_gain_raw)
    except ValueError:
        _warn("Warning: MRRC_RTLSDR_GAIN_DB is not a number — using auto gain")
RTLSDR_PPM = _env_int("MRRC_RTLSDR_PPM", 0)
#: auto / off / i / q (auto = switch to Q branch when the tuner PLL refuses)
RTLSDR_DIRECT_SAMPLING = (
    (_env("MRRC_RTLSDR_DIRECT_SAMPLING", "auto") or "auto").strip().lower())
```

- [x] **步骤 4：创建 `packaging/common/profiles/rtlsdr.env`**

```env
# rtlsdr.env — one profile per registry key (backends.known_models()).
#
# RTL-SDR (RTL2832U) as a receive-only radio backend (design 2026-12-26).
# No serial port, no USB sound card: the device is the receiver, and the box
# demodulates/serves it through the shared sdr_dsp channelizer.
#
# Unverified model (no whole-radio hardware acceptance yet): transmit stays
# gated and says so, per AD-019 / NFR-067 — this device has no transmitter at
# all, so the gate is permanent.
MRRC_RADIO_MODEL=rtlsdr
MRRC_ALLOW_UNVERIFIED_TX=0
```

- [x] **步骤 5：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_config tests.test_box_profiles -v`
预期：`tests.test_rtlsdr_config` 全绿；`test_box_profiles` 里 `test_registry_and_profiles_agree_exactly` 与 `test_unverified_set_matches_the_backend_registries` 此时仍会红（`rtlsdr` 还没进 `known_models()` / UNVERIFIED 集合 —— Task 7 处理）。本步骤只需确认 `tests.test_rtlsdr_config` 全绿：

`venv/bin/python -m unittest tests.test_rtlsdr_config -v`

- [x] **步骤 6：Commit**

```bash
git add config.py packaging/common/profiles/rtlsdr.env tests/test_rtlsdr_config.py
git commit -m "feat(rtlsdr): MRRC_RTLSDR_* 配置项与 rtlsdr.env 画像"
```

---

### Task 6: `backend.py` —— `RTLSDRController` + `RTLSDRBackend` + 能力表

**Files:**

- 创建：`backends/rtlsdr/backend.py`
- 测试：`tests/test_rtlsdr_backend.py`

**Interfaces:**

- Consumes：Task 1–5 的全部。
- Produces：`backends.rtlsdr.backend`：`MODEL_KEY = "rtlsdr"`、`DISPLAY_NAME = "RTL-SDR (RTL2832U)"`、`VERIFIED = False`、`MODE_NUMBERS`、`MODE_NUM_TO_NAME`、`UI_MODES`、`DSP_MODE`、`DEFAULT_BW`、`VOICE_FILTER_WIDTHS`、`NARROW_FILTER_WIDTHS`、`NARROW_UI_MODES`、`FIXED_WIDTHS`、`DEFAULT_FILTER`、`BANDS`、`SCOPE_SPANS`、`_raw_to_dbm(raw)`、`_raw_to_s_unit(raw)`、`_band_for_frequency(hz)`、`_filter_hz(mode, idx)`、`RTLSDRController`、`RTLSDRBackend(RadioBackend)`。

- [x] **步骤 1：写失败的测试**

创建 `tests/test_rtlsdr_backend.py`：

```python
"""rtlsdr 后端的表、能力与 RX-only 硬语义（离线；不需要硬件/librtlsdr）。"""
import asyncio
import os
import unittest
from unittest import mock

import config
from backends.base import RadioBackend
from backends.rtlsdr import rtl
from backends.rtlsdr.backend import (
    BANDS, DISPLAY_NAME, FIXED_WIDTHS, MODE_NUMBERS, MODEL_KEY, SCOPE_SPANS,
    UI_MODES, VERIFIED, RTLSDRBackend, RTLSDRController, _band_for_frequency,
    _filter_hz, _raw_to_dbm, _raw_to_s_unit,
)
from tests.rtlsdr_fakes import FakeDevice
from tests.test_sdr_dsp import build_lib_path


class ConstructionTests(unittest.TestCase):
    def test_backend_is_a_radio_backend_with_a_controller(self):
        backend = RTLSDRBackend()
        self.assertIsInstance(backend, RadioBackend)
        self.assertIsInstance(backend.cat, RTLSDRController)
        self.assertEqual(backend.model, MODEL_KEY)
        self.assertEqual(MODEL_KEY, "rtlsdr")
        self.assertFalse(backend.connected)
        # ABC 的抽象面全部被 _make_delegate 补齐
        self.assertEqual(RTLSDRBackend.__abstractmethods__, frozenset())

    def test_required_server_surface_exists(self):
        backend = RTLSDRBackend()
        for name in ("cat", "capabilities", "bands", "ui_modes", "mode_name_to_num",
                     "filter_tables", "state_tables", "settings_poll_items",
                     "slow_poll_items", "tx_meter_items", "always_meter_items",
                     "connected", "model", "init_scope", "boot_verify",
                     "initial_state_sync", "create_scope_producer",
                     "create_audio_handler"):
            self.assertTrue(hasattr(backend, name), name)


class CapabilityTests(unittest.TestCase):
    def test_capabilities_are_receive_only(self):
        caps = RTLSDRBackend().capabilities
        self.assertEqual(caps.model_name, "rtlsdr")
        self.assertEqual(caps.display_name, DISPLAY_NAME)
        self.assertFalse(caps.verified)
        self.assertTrue(caps.tx_gated)
        self.assertEqual(caps.audio_rx_rate, 48000)
        self.assertEqual(caps.audio_tx_rate, 48000)
        self.assertEqual(caps.scope_type, "rtlsdr")
        self.assertEqual(caps.unverified_meters, ("s_meter",))
        self.assertEqual(caps.filter_model, "width_table")
        self.assertTrue(caps.has_squelch)
        self.assertTrue(caps.has_rf_gain)
        self.assertTrue(caps.has_af_gain)
        for flag in ("has_atu", "has_auto_notch", "has_noise_reduction",
                     "has_noise_blanker", "has_compressor", "has_split",
                     "has_vfo_b", "has_radio_power", "has_mic_gain",
                     "has_nr_level", "has_nb_level", "has_agc_threshold",
                     "has_monitor", "has_vd_id_meters", "has_swr_scan",
                     "scope_axis_from_pan"):
            self.assertFalse(getattr(caps, flag), flag)

    def test_tx_gate_cannot_be_opened_by_the_env_override(self):
        backend = RTLSDRBackend()
        with mock.patch.object(config, "ALLOW_UNVERIFIED_TX", True):
            self.assertTrue(backend.capabilities.tx_gated)

    def test_scope_spans_are_the_sample_rate_ladder(self):
        caps = RTLSDRBackend().capabilities
        self.assertEqual(sorted(caps.scope_spans), [0, 1, 2, 3, 4])
        for idx, fs in enumerate(rtl.SPAN_LADDER_HZ):
            self.assertEqual(caps.scope_spans[idx]["freq"], fs)
        self.assertEqual(caps.scope_spans[3]["name"], "2.4 MHz")


class TableTests(unittest.TestCase):
    def setUp(self):
        self.backend = RTLSDRBackend()

    def test_ui_modes_and_mode_numbers(self):
        self.assertEqual(self.backend.ui_modes, ["LSB", "USB", "CW-U", "AM", "FM", "WFM"])
        self.assertEqual(UI_MODES, ["LSB", "USB", "CW-U", "AM", "FM", "WFM"])
        self.assertEqual(set(self.backend.mode_name_to_num), set(UI_MODES))
        self.assertEqual(MODE_NUMBERS["WFM"], 6)

    def test_bands_cover_hf_to_uhf_and_adsb(self):
        names = [b["name"] for b in self.backend.bands]
        for name in ("160m", "80m", "40m", "20m", "10m", "6m", "2m", "70cm",
                     "FM 广播", "航空", "1090"):
            self.assertIn(name, names)
        self.assertEqual(_band_for_frequency(14_270_000)["name"], "20m")
        self.assertIsNone(_band_for_frequency(1_000_000))
        # PollScheduler 的合理频率窗 = bands 的 max(end)：必须盖住 1090 MHz
        from config import plausible_freq_range
        self.assertGreaterEqual(plausible_freq_range(self.backend.bands)[1],
                                1_090_000_000)

    def test_filter_tables_carry_per_mode_fixed_widths(self):
        t = self.backend.filter_tables()
        self.assertEqual(t["voice"], [(0, 1800), (1, 2400), (2, 3000), (3, 3600)])
        self.assertEqual(t["narrow"], [(0, 200), (1, 500), (2, 1000)])
        self.assertEqual(t["narrowModes"], ["CW-U"])
        self.assertEqual(t["voiceCycle"], [0, 1, 2, 3])
        self.assertEqual(t["narrowCycle"], [0, 1, 2])
        self.assertEqual(t["fixed"], {"AM": 6000, "FM": 12500, "WFM": 200000})
        self.assertEqual(FIXED_WIDTHS["WFM"], 200000)

    def test_state_tables_map_modes_bands_and_the_s_meter(self):
        st = self.backend.state_tables()
        self.assertEqual(st["mode_num_to_name"][MODE_NUMBERS["USB"]], "USB")
        self.assertEqual(st["get_filter_hz"]("USB", 2), 3000)
        self.assertEqual(st["get_filter_hz"]("CW-U", 1), 500)
        self.assertEqual(st["get_filter_hz"]("WFM", 0), 200000)
        self.assertEqual(st["get_band_for_frequency"](7_074_000)["name"], "40m")
        self.assertAlmostEqual(_raw_to_dbm(255), -20.0)
        # S9 = -73 dBm, 6 dB per S unit (same scale as FlexRadio)
        self.assertEqual(_raw_to_s_unit(255), 18)
        self.assertEqual(_raw_to_s_unit(142), 9)
        self.assertEqual(_raw_to_s_unit(0), 0)
        self.assertEqual(_filter_hz("USB", 99), None)

    def test_poll_tables_are_empty(self):
        self.assertEqual(self.backend.settings_poll_items(), [])
        self.assertEqual(self.backend.slow_poll_items(), [])
        self.assertEqual(self.backend.tx_meter_items(), [])
        self.assertEqual(self.backend.always_meter_items(), [])


class RefusalTests(unittest.TestCase):
    def setUp(self):
        self.backend = RTLSDRBackend()
        self.cat = self.backend.cat

    def test_ptt_and_tune_are_always_refused_release_allowed(self):
        async def go():
            self.assertFalse(await self.cat.set_ptt(True))
            self.assertTrue(await self.cat.set_ptt(False))
            self.assertFalse(await self.cat.set_tune(True))
            self.assertTrue(await self.cat.set_tune(False))
            self.assertEqual(await self.cat.get_ptt(), 0)
        asyncio.run(go())

    def test_raw_command_escape_hatches_are_inert(self):
        async def go():
            self.assertIsNone(await self.cat.send_command("FA"))
            self.assertIsNone(await self.cat.query("FA"))
            self.assertFalse(await self.cat.send_set_command("FA"))
            self.assertFalse(await self.cat.set("FA"))
            self.assertFalse(await self.cat.send_priority_set_command("FA"))
        asyncio.run(go())

    def test_unsupported_controls_report_false_or_none(self):
        async def go():
            for name, args in (
                ("set_rf_power", (50,)), ("set_preamp", (1,)),
                ("set_attenuator", (1,)), ("set_noise_blanker", (True,)),
                ("set_noise_reduction", (True,)), ("set_auto_notch", (True,)),
                ("set_compressor", (True,)), ("set_tuner", (1,)),
                ("set_vfo", ("B",)), ("set_split", (True,)),
                ("set_power", (True,)), ("set_mic_gain", (50,)),
                ("set_band_stack", (1,)), ("set_antenna", (1,)),
                ("set_agc", (1,)), ("set_dnr", (1,)), ("set_contour", (1,)),
                ("set_drive", (50,)), ("set_rit", (True,)),
                ("set_rit_freq", (10,)), ("set_xit", (True,)),
                ("set_vox", (True,)), ("set_break_in", (True,)),
                ("set_key_speed", (20,)), ("set_cw_pitch", (600,)),
                ("set_monitor", (True,)), ("set_monitor_gain", (50,)),
                ("set_meter_display", (1,)), ("set_amc_level", (50,)),
                ("set_nb_level", (3,)), ("set_nr_level", (3,)),
                ("set_compressor_level", (50,)),
            ):
                with self.subTest(method=name):
                    self.assertFalse(await getattr(self.cat, name)(*args))
            self.assertIsNone(await self.cat.get_antenna())
            self.assertIsNone(await self.cat.get_agc())
            self.assertIsNone(await self.cat.get_dnr())
            self.assertIsNone(await self.cat.get_contour())
            self.assertIsNone(await self.cat.get_meter_display())
            self.assertIsNone(await self.cat.get_amc_level())
        asyncio.run(go())


class ControllerConnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = build_lib_path()
        if path is None:
            raise unittest.SkipTest("no C compiler / libsdr_dsp")
        cls._old = os.environ.get("MRRC_SDR_DSP_LIB")
        os.environ["MRRC_SDR_DSP_LIB"] = path

    @classmethod
    def tearDownClass(cls):
        if cls._old is None:
            os.environ.pop("MRRC_SDR_DSP_LIB", None)
        else:
            os.environ["MRRC_SDR_DSP_LIB"] = cls._old

    def test_connect_exposes_state_and_mode_filter_frequency(self):
        backend = RTLSDRBackend()
        fake = FakeDevice()
        backend.engine._open_device = lambda device: fake
        cat = backend.cat

        async def go():
            self.assertTrue(await cat.connect())
            self.assertTrue(cat.connected)
            self.assertEqual(await cat.get_active_vfo(), "A")
            self.assertEqual(await cat.get_frequency(), 14_270_000)
            self.assertEqual(await cat.get_mode(), MODE_NUMBERS["USB"])
            self.assertTrue(await cat.set_mode(MODE_NUMBERS["AM"]))
            self.assertEqual(await cat.get_mode(), MODE_NUMBERS["AM"])
            self.assertFalse(await cat.set_filter_width(1))     # AM 固定带宽
            self.assertTrue(await cat.set_mode(MODE_NUMBERS["USB"]))
            self.assertTrue(await cat.set_filter_width(1))      # 2400 Hz
            self.assertEqual(await cat.get_filter_width(), 1)
            self.assertFalse(await cat.set_filter_width(99))
            self.assertTrue(await cat.set_frequency(21_000_000))
            self.assertEqual(await cat.get_frequency(), 21_000_000)
            self.assertTrue(await cat.set_squelch(30))
            self.assertTrue(await cat.set_rf_gain(255))
            self.assertEqual(backend.engine.gain_tenths, 197)
            self.assertTrue(await cat.set_af_gain(128))
            sync = await cat.initial_state_sync()
            self.assertEqual(sync["vfo_a_freq"], 21_000_000)
            self.assertEqual(sync["active_vfo"], "A")
            self.assertEqual(sync["mode"], MODE_NUMBERS["USB"])
            self.assertEqual(sync["squelch"], 30)
            self.assertEqual(sync["scope_span"], 3)
            await cat.disconnect()
            self.assertFalse(cat.connected)
            self.assertTrue(fake.closed)

        asyncio.run(go())

    def test_set_scope_span_goes_through_the_scope_producer(self):
        from backends.rtlsdr.scope import RTLSDRScopeProducer
        backend = RTLSDRBackend()
        fake = FakeDevice()
        backend.engine._open_device = lambda device: fake
        backend.scope_producer = RTLSDRScopeProducer(backend.engine, None, None)
        cat = backend.cat

        async def go():
            self.assertTrue(await cat.connect())
            self.assertTrue(await cat.set_scope_span(1))
            self.assertEqual(backend.engine.sample_rate, 1_440_000)
            self.assertFalse(await cat.set_scope_span(42))
            self.assertTrue(await cat.set_scope_mode(0))
            self.assertFalse(await cat.set_scope_mode(1))
            await cat.disconnect()

        asyncio.run(go())

    def test_get_s_meter_reads_the_engine_snapshot(self):
        backend = RTLSDRBackend()
        backend.engine._open_device = lambda device: FakeDevice()
        cat = backend.cat

        async def go():
            from tests.rtlsdr_fakes import wait_for
            self.assertTrue(await cat.connect())
            self.assertTrue(wait_for(
                lambda: backend.engine.snapshot().s_meter_raw >= 0, timeout=2.0))
            self.assertIsNotNone(await cat.get_s_meter())
            await cat.disconnect()

        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行测试确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_backend -v`
预期：`ModuleNotFoundError: No module named 'backends.rtlsdr.backend'`

- [x] **步骤 3：实现 `backends/rtlsdr/backend.py`**

```python
"""RTLSDRBackend / RTLSDRController —— RTL-SDR 只收电台后端（model key ``rtlsdr``）。

设计：docs/superpowers/specs/2026-12-26-rtlsdr-backend-design.md。

* RX-only 是硬语义（D6）：`tx_gated` 恒真（不读 MRRC_ALLOW_UNVERIFIED_TX）、
  `set_ptt(True)/set_tune(True)` 永远 False、`tx_audio_available=False`。
* `VERIFIED = False`：整机验收前照 AD-019 的惯例标。
* 设备访问/解调在引擎（backends/rtlsdr/engine.py）；本模块只做表格、能力与
  controller 代理（与 Flex 的 `_make_delegate` 同一套路）。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

import config
from backends.base import RadioBackend, RadioCapabilities
from backends.rtlsdr import rtl
from backends.rtlsdr.audio import RTLSRDAudioHandler
from backends.rtlsdr.engine import Config, RTLSDRService, RX_RATE
from backends.rtlsdr.scope import RTLSDRScopeProducer
from sdr_dsp_binding import (
    MODE_AM, MODE_CW, MODE_LSB, MODE_NFM, MODE_USB, MODE_WFM,
)

logger = logging.getLogger(__name__)

MODEL_KEY = "rtlsdr"
DISPLAY_NAME = "RTL-SDR (RTL2832U)"
VERIFIED = False
DEFAULT_BAUD_RATE = 115200              # 注册表表项；这台设备没有串口

MODE_NUMBERS: dict[str, int] = {
    "LSB": 1, "USB": 2, "CW-U": 3, "AM": 4, "FM": 5, "WFM": 6,
}
MODE_NAME_TO_NUM = dict(MODE_NUMBERS)
MODE_NUM_TO_NAME = {num: name for name, num in MODE_NUMBERS.items()}
UI_MODES: list[str] = ["LSB", "USB", "CW-U", "AM", "FM", "WFM"]

#: UI 模式 → sdr_dsp 模式
DSP_MODE = {"LSB": MODE_LSB, "USB": MODE_USB, "CW-U": MODE_CW,
            "AM": MODE_AM, "FM": MODE_NFM, "WFM": MODE_WFM}
DEFAULT_BW = {"LSB": 3000.0, "USB": 3000.0, "CW-U": 500.0,
              "AM": 6000.0, "FM": 12500.0, "WFM": 200000.0}

VOICE_FILTER_WIDTHS = [(0, 1800), (1, 2400), (2, 3000), (3, 3600)]
NARROW_FILTER_WIDTHS = [(0, 200), (1, 500), (2, 1000)]
NARROW_UI_MODES = ("CW-U",)
FIXED_WIDTHS = {"AM": 6000, "FM": 12500, "WFM": 200000}
DEFAULT_FILTER = {"LSB": 2, "USB": 2, "CW-U": 1}

BANDS: list[dict] = [
    {"name": "160m", "start": 1_800_000, "end": 2_000_000, "default_freq": 1_845_000},
    {"name": "80m", "start": 3_500_000, "end": 4_000_000, "default_freq": 3_800_000},
    {"name": "60m", "start": 5_250_000, "end": 5_450_000, "default_freq": 5_350_000},
    {"name": "40m", "start": 7_000_000, "end": 7_300_000, "default_freq": 7_100_000},
    {"name": "30m", "start": 10_100_000, "end": 10_150_000, "default_freq": 10_136_000},
    {"name": "20m", "start": 14_000_000, "end": 14_350_000, "default_freq": 14_270_000},
    {"name": "17m", "start": 18_068_000, "end": 18_168_000, "default_freq": 18_100_000},
    {"name": "15m", "start": 21_000_000, "end": 21_450_000, "default_freq": 21_300_000},
    {"name": "12m", "start": 24_890_000, "end": 24_990_000, "default_freq": 24_915_000},
    {"name": "10m", "start": 28_000_000, "end": 29_700_000, "default_freq": 28_500_000},
    {"name": "6m", "start": 50_000_000, "end": 54_000_000, "default_freq": 50_313_000},
    {"name": "2m", "start": 144_000_000, "end": 148_000_000, "default_freq": 145_500_000},
    {"name": "70cm", "start": 430_000_000, "end": 440_000_000, "default_freq": 433_920_000},
    {"name": "FM 广播", "start": 87_500_000, "end": 108_000_000, "default_freq": 97_400_000},
    {"name": "航空", "start": 118_000_000, "end": 137_000_000, "default_freq": 121_500_000},
    # 1090 MHz 的顶端同时把 PollScheduler 的合理频率窗（bands 的 max end）撑到
    # 1.766 GHz = R820T2 的上限；没有这一段，调谐到 1 GHz 以上的读数会被当成
    # 「不合理」丢弃（config.plausible_freq_range）。
    {"name": "1090", "start": 950_000_000, "end": 1_766_000_000,
     "default_freq": 1_090_000_000},
]

SCOPE_SPANS: dict[int, dict] = {
    i: {"name": name, "freq": int(fs)}
    for i, (fs, name) in enumerate(zip(rtl.SPAN_LADDER_HZ, rtl.SPAN_NAMES))
}

S_METER_MIN_DBM = -140.0
S_METER_MAX_DBM = -20.0


def _raw_to_dbm(raw: int) -> float:
    span = S_METER_MAX_DBM - S_METER_MIN_DBM
    return max(0, min(255, int(raw))) * span / 255.0 + S_METER_MIN_DBM


def _raw_to_s_unit(raw: int) -> int:
    """S9 = -73 dBm，6 dB/S 单位（与 Flex/FT-710 同一口径）。"""
    return max(0, int(round((_raw_to_dbm(raw) + 127.0) / 6.0)))


def _band_for_frequency(freq_hz: int) -> Optional[dict]:
    for band in BANDS:
        if band["start"] <= freq_hz <= band["end"]:
            return {"name": band["name"], "low": band["start"],
                    "high": band["end"]}
    return None


def _filter_widths(mode_name: str) -> list:
    if mode_name in NARROW_UI_MODES:
        return NARROW_FILTER_WIDTHS
    return VOICE_FILTER_WIDTHS


def _filter_hz(mode_name: str, index: int) -> Optional[int]:
    if mode_name in FIXED_WIDTHS:
        return FIXED_WIDTHS[mode_name]
    for idx, hz in _filter_widths(mode_name):
        if idx == int(index):
            return int(hz)
    return None


class RTLSDRController:
    """``cat`` 代理：server/poll_scheduler 的电台控制面。"""

    def __init__(self, backend: "RTLSDRBackend") -> None:
        self._backend = backend
        self._engine = backend.engine
        self._connected = False
        self._mode_num = MODE_NUMBERS["USB"]
        self._filter_index = dict(DEFAULT_FILTER)
        self._scope_span = rtl.span_ladder_index(self._engine.sample_rate)
        self._scope_speed = 0
        self._af_gain = 255                       # UI 0..255（与 RadioState 一致）
        self._rf_gain = 255                       # UI 0..255
        self._squelch = 0

    # ── connection ───────────────────────────────────────────────
    @property
    def connected(self) -> bool:
        return bool(self._connected and self._engine.connected)

    async def connect(self) -> bool:
        ok = await asyncio.to_thread(self._engine.start)
        self._connected = bool(ok)
        if ok:
            await self.set_mode(MODE_NUMBERS["USB"])
            gains = self._engine.gains_list
            self._rf_gain = (int(round(rtl.ui_gain_from_tenths(
                gains, self._engine.gain_tenths) * 255 / 100))
                if gains else 255)
            logger.info("RTLSDR connected: %s", self._engine.device_name)
        return self.connected

    async def disconnect(self) -> None:
        self._connected = False
        await asyncio.to_thread(self._engine.stop)

    async def reconnect_loop(self) -> bool:
        if self.connected:
            return True
        ok = await asyncio.to_thread(self._engine.start)
        self._connected = bool(ok)
        return self.connected

    # ── raw command escape hatch（无反汇编通路） ─────────────────
    async def send_command(self, cmd: str, timeout: Optional[float] = None) -> Optional[str]:
        return None

    async def query(self, cmd: str, timeout: Optional[float] = None) -> Optional[str]:
        return None

    async def send_set_command(self, cmd: str) -> bool:
        return False

    async def send_priority_set_command(self, cmd: str) -> bool:
        return False

    async def set(self, cmd: str) -> bool:
        return False

    # ── frequency / mode / filter ────────────────────────────────
    async def set_frequency(self, freq_hz: int, vfo: str = "A") -> bool:
        if str(vfo).upper() != "A":
            return False
        return await asyncio.to_thread(self._engine.set_center_freq, int(freq_hz))

    async def get_active_vfo(self, timeout: Optional[float] = None) -> Optional[str]:
        return "A"

    async def get_frequency(self, vfo: str = "A", timeout: Optional[float] = None) -> Optional[int]:
        if not self.connected:
            return None
        return int(self._engine.center_hz)

    async def set_mode(self, mode_num: int) -> bool:
        name = MODE_NUM_TO_NAME.get(int(mode_num))
        if name is None:
            return False
        if name in FIXED_WIDTHS:
            bw = float(FIXED_WIDTHS[name])
            idx = 0
        else:
            idx = int(self._filter_index.get(name, DEFAULT_FILTER.get(name, 0)))
            hz = _filter_hz(name, idx)
            if hz is None:
                idx = int(DEFAULT_FILTER.get(name, 0))
                hz = _filter_hz(name, idx) or DEFAULT_BW[name]
            bw = float(hz)
        ok = await asyncio.to_thread(self._engine.set_mode, DSP_MODE[name], bw)
        if ok:
            self._mode_num = int(mode_num)
            if name not in FIXED_WIDTHS:
                self._filter_index[name] = idx
        return ok

    async def get_mode(self, timeout: Optional[float] = None) -> Optional[int]:
        return int(self._mode_num)

    async def set_filter_width(self, index: int) -> bool:
        name = MODE_NUM_TO_NAME.get(self._mode_num, "USB")
        if name in FIXED_WIDTHS:
            return False
        hz = _filter_hz(name, int(index))
        if hz is None:
            return False
        ok = await asyncio.to_thread(self._engine.set_bandwidth, float(hz))
        if ok:
            self._filter_index[name] = int(index)
        return ok

    async def get_filter_width(self) -> Optional[int]:
        name = MODE_NUM_TO_NAME.get(self._mode_num, "USB")
        if name in FIXED_WIDTHS:
            return 0
        return int(self._filter_index.get(name, DEFAULT_FILTER.get(name, 0)))

    # ── PTT / TUNE（RX-only：按键永远拒绝，释放永远允许） ────────
    async def set_ptt(self, tx: bool) -> bool:
        return not bool(tx)

    async def set_tune(self, tune: bool) -> bool:
        return not bool(tune)

    async def get_ptt(self, timeout: Optional[float] = None) -> Optional[int]:
        return 0

    # ── meters / info ────────────────────────────────────────────
    async def get_s_meter(self, timeout: Optional[float] = None) -> Optional[int]:
        return int(self._engine.snapshot().s_meter_raw)

    async def get_meter(self, meter: str, timeout: Optional[float] = None) -> Optional[int]:
        return None

    async def get_info(self) -> Optional[dict]:
        return self._engine.info()

    async def get_radio_info(self, timeout: Optional[float] = None) -> Optional[dict]:
        return self._engine.info()

    # ── gains / squelch ──────────────────────────────────────────
    async def set_af_gain(self, value: int) -> bool:
        v = max(0, min(255, int(value)))
        ui = int(round(v * 100.0 / 255.0))
        ok = await asyncio.to_thread(self._engine.set_af_gain, ui)
        if ok:
            self._af_gain = v
        return ok

    async def set_rf_gain(self, value: int) -> bool:
        v = max(0, min(255, int(value)))
        ui = int(round(v * 100.0 / 255.0))
        ok = await asyncio.to_thread(self._engine.set_rf_gain_ui, ui)
        if ok:
            self._rf_gain = v
        return ok

    async def get_rf_gain(self) -> Optional[int]:
        return int(self._rf_gain)

    async def set_squelch(self, value: int) -> bool:
        v = max(0, min(100, int(value)))
        ok = await asyncio.to_thread(self._engine.set_squelch, v)
        if ok:
            self._squelch = v
        return ok

    # ── scope ────────────────────────────────────────────────────
    async def set_scope_on(self, on: bool) -> bool:
        return True

    async def get_scope_on(self) -> Optional[int]:
        return 1 if self._engine.connected else 0

    async def set_scope_span(self, span: int) -> bool:
        producer = self._backend.scope_producer
        if producer is None:
            return False
        ok = await producer.set_span(int(span))
        if ok:
            self._scope_span = int(span)
        return bool(ok)

    async def set_scope_speed(self, speed: int) -> bool:
        self._scope_speed = max(0, min(5, int(speed)))
        return True

    async def set_scope_mode(self, mode: int) -> bool:
        return int(mode) == 0

    # ── poll tables ──────────────────────────────────────────────
    def settings_poll_items(self) -> list:
        return []

    def slow_poll_items(self) -> list:
        return []

    def tx_meter_items(self) -> list:
        return []

    def always_meter_items(self) -> list:
        return []

    async def initial_state_sync(self) -> dict:
        name = MODE_NUM_TO_NAME.get(self._mode_num, "USB")
        return {
            "vfo_a_freq": int(self._engine.center_hz),
            "active_vfo": "A",
            "mode": int(self._mode_num),
            "filter_width": int(self._filter_index.get(
                name, DEFAULT_FILTER.get(name, 0))),
            "af_gain": int(self._af_gain),
            "rf_gain": int(self._rf_gain),
            "squelch": int(self._squelch),
            "scope_span": int(self._scope_span),
            "s_meter": await self.get_s_meter(),
        }

    # ── 没有实机的控制：一律干净地拒绝 ─────────────────────────
    async def set_rf_power(self, value: int) -> bool:
        return False

    async def set_preamp(self, value: int) -> bool:
        return False

    async def set_attenuator(self, value: int) -> bool:
        return False

    async def set_noise_blanker(self, on: bool) -> bool:
        return False

    async def set_noise_reduction(self, on: bool) -> bool:
        return False

    async def set_auto_notch(self, on: bool) -> bool:
        return False

    async def set_compressor(self, on: bool) -> bool:
        return False

    async def set_compressor_level(self, level: int) -> bool:
        return False

    async def set_tuner(self, value: int) -> bool:
        return False

    async def set_vfo(self, vfo: str) -> bool:
        return False

    async def set_split(self, on: bool) -> bool:
        return False

    async def set_power(self, on: bool) -> bool:
        return False

    async def set_mic_gain(self, value: int) -> bool:
        return False

    async def set_band_stack(self, bsr: int) -> bool:
        return False

    async def set_antenna(self, ant: int) -> bool:
        return False

    async def get_antenna(self) -> Optional[int]:
        return None

    async def set_agc(self, value: int) -> bool:
        return False

    async def get_agc(self) -> Optional[int]:
        return None

    async def set_dnr(self, value: int) -> bool:
        return False

    async def get_dnr(self) -> Optional[int]:
        return None

    async def set_contour(self, value: int) -> bool:
        return False

    async def get_contour(self) -> Optional[int]:
        return None

    async def set_drive(self, value: int) -> bool:
        return False

    async def set_meter_display(self, meter: int) -> bool:
        return False

    async def get_meter_display(self, timeout: Optional[float] = None) -> Optional[int]:
        return None

    async def set_amc_level(self, level: int) -> bool:
        return False

    async def get_amc_level(self, timeout: Optional[float] = None) -> Optional[int]:
        return None

    async def set_nb_level(self, level: int) -> bool:
        return False

    async def set_nr_level(self, level: int) -> bool:
        return False

    async def set_monitor(self, on: bool) -> bool:
        return False

    async def set_monitor_gain(self, value: int) -> bool:
        return False

    async def set_vox(self, on: bool) -> bool:
        return False

    async def set_break_in(self, on: bool) -> bool:
        return False

    async def set_key_speed(self, speed: int) -> bool:
        return False

    async def set_cw_pitch(self, pitch: int) -> bool:
        return False

    async def set_rit(self, on: bool) -> bool:
        return False

    async def set_rit_freq(self, freq: int) -> bool:
        return False

    async def set_xit(self, on: bool) -> bool:
        return False


class RTLSDRBackend(RadioBackend):
    """RadioBackend for one RTL-SDR device (receive only)."""

    def __init__(self, port: str = "", baud_rate: int = DEFAULT_BAUD_RATE, *,
                 host: Optional[str] = None) -> None:
        del port, baud_rate, host           # 无串口、无网络主机
        self.engine = RTLSDRService(Config(
            device=config.RTLSDR_DEVICE,
            sample_rate=config.RTLSDR_SAMPLE_RATE,
            gain_db=config.RTLSDR_GAIN_DB,
            ppm=config.RTLSDR_PPM,
            direct_sampling=config.RTLSDR_DIRECT_SAMPLING,
        ))
        self._controller = RTLSDRController(self)
        self._audio_handler: Optional[RTLSRDAudioHandler] = None
        self.scope_producer: Optional[RTLSDRScopeProducer] = None
        self._broadcast = None

    @property
    def cat(self) -> RTLSDRController:
        return self._controller

    @property
    def connected(self) -> bool:
        return self.engine.connected

    @property
    def model(self) -> str:
        return MODEL_KEY

    def set_broadcast_callback(self, cb) -> None:
        self._broadcast = cb

    async def boot_verify(self, cat, timeout: float = 0.4) -> bool:
        return self.engine.connected

    def create_audio_handler(self):
        if self._audio_handler is None:
            self._audio_handler = RTLSRDAudioHandler(self.engine)
        return self._audio_handler

    def create_scope_producer(self, scope_handler=None, on_frame=None):
        if self.scope_producer is None:
            self.scope_producer = RTLSDRScopeProducer(
                self.engine, scope_handler, on_frame)
        return self.scope_producer

    async def init_scope(self) -> None:
        return None

    @property
    def capabilities(self) -> RadioCapabilities:
        return RadioCapabilities(
            model_name=MODEL_KEY,
            display_name=DISPLAY_NAME,
            default_baud=DEFAULT_BAUD_RATE,
            audio_rx_rate=RX_RATE,
            audio_tx_rate=RX_RATE,
            audio_name_hints=(),
            power_max_w=0,
            has_atu=False,
            has_auto_notch=False,
            has_noise_reduction=False,
            has_noise_blanker=False,
            has_compressor=False,
            has_squelch=True,
            has_rf_gain=True,
            has_split=False,
            has_vfo_b=False,
            has_radio_power=False,
            has_af_gain=True,
            has_mic_gain=False,
            has_nr_level=False,
            has_nb_level=False,
            has_agc_threshold=False,
            has_vd_id_meters=False,
            has_swr_scan=False,
            vfo_b_direct=False,
            filter_model="width_table",
            att_steps=(),
            preamp_steps=(),
            scope_type="rtlsdr",
            scope_spans={index: dict(entry) for index, entry in SCOPE_SPANS.items()},
            scope_speeds=(),
            tune_via="tx2",
            verified=VERIFIED,
            tx_gated=True,                   # 恒真：这块硬件没有发射
            dual_rx=False,
            scope_axis_from_pan=False,
            unverified_meters=("s_meter",),
            audio_gain_boost=1.0,
        )

    @property
    def bands(self) -> list:
        return [dict(band) for band in BANDS]

    @property
    def ui_modes(self) -> list:
        return list(UI_MODES)

    @property
    def mode_name_to_num(self) -> dict:
        return dict(MODE_NAME_TO_NUM)

    def filter_tables(self) -> dict:
        return {"voice": list(VOICE_FILTER_WIDTHS),
                "narrow": list(NARROW_FILTER_WIDTHS),
                "voiceCycle": [0, 1, 2, 3],
                "narrowCycle": [0, 1, 2],
                "narrowModes": sorted(NARROW_UI_MODES),
                "fixed": dict(FIXED_WIDTHS)}

    def state_tables(self) -> dict:
        return {
            "mode_num_to_name": dict(MODE_NUM_TO_NAME),
            "preamp_labels": {},
            "attenuator_labels": {},
            "get_band_for_frequency": _band_for_frequency,
            "get_filter_hz": _filter_hz,
            "raw_to_dbm": _raw_to_dbm,
            "raw_to_s_unit": _raw_to_s_unit,
            "raw_to_power": lambda raw: 0.0,
            "raw_to_swr": lambda raw: 1.0,
            "raw_to_voltage": lambda raw: float(raw),
            "raw_to_current": lambda raw: float(raw),
        }

    def settings_poll_items(self) -> list:
        return []

    def slow_poll_items(self) -> list:
        return []

    def tx_meter_items(self) -> list:
        return []

    def always_meter_items(self) -> list:
        return []

    async def initial_state_sync(self) -> dict:
        return await self._controller.initial_state_sync()


# ── Mechanical delegates for the rest of the abstract surface ─────
# ABCMeta freezes __abstractmethods__ at class creation, so the backend binds
# the remaining RadioBackend abstract methods onto the class at import time,
# each delegating to the controller — the same pattern as the SunSDR2 DX and
# FlexRadio families.  tests/test_rtlsdr_backend.py::ConstructionTests keeps
# this honest if the ABC grows a method the controller does not answer.
def _make_delegate(name: str):
    async def _delegate(self, *args, **kwargs):
        return await getattr(self._controller, name)(*args, **kwargs)

    _delegate.__name__ = name
    _delegate.__qualname__ = f"RTLSDRBackend.{name}"
    return _delegate


for _name in sorted(RTLSDRBackend.__abstractmethods__):
    setattr(RTLSDRBackend, _name, _make_delegate(_name))

RTLSDRBackend.__abstractmethods__ = frozenset()
```

- [x] **步骤 4：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_backend tests.test_rtlsdr_engine -v`
预期：全绿（约 31 项）。

- [x] **步骤 5：Commit**

```bash
git add backends/rtlsdr/backend.py tests/test_rtlsdr_backend.py
git commit -m "feat(rtlsdr): RTLSDRBackend / RTLSDRController（表、能力、RX-only 硬语义）"
```

---

### Task 7: 注册 `rtlsdr` 后端并适配「已知机型」契约测试

**Files:**

- 修改：`backends/__init__.py`（`_BACKENDS`、`model_connection`、`model_verification`、模块 docstring）
- 测试：`tests/test_rtlsdr_registration.py`（新）
- 修改测试：`tests/test_backend_factory.py`（known_models 精确元组）、`tests/test_server_ws_protocol.py`（同一元组）、`tests/test_backend_controller_contract.py`（`CONTROLLERS`）、`tests/test_box_profiles.py`（`UNVERIFIED` 与 derived）

**Interfaces:**

- Produces：`known_models()` 末尾新增 `"rtlsdr"`；`model_connection("rtlsdr") == {"transport": "usb", "host_required": False}`；`model_verification()["rtlsdr"] == {"name": "RTL-SDR (RTL2832U)", "verified": False}`。

- [x] **步骤 1：写失败的注册测试**

创建 `tests/test_rtlsdr_registration.py`：

```python
"""rtlsdr 进注册表：known_models / model_connection / model_verification / create_backend。"""
import unittest

from backends import (
    create_backend, known_models, model_connection, model_verification,
)


class RegistrationTests(unittest.TestCase):
    def test_registered_key(self):
        self.assertIn("rtlsdr", known_models())

    def test_transport_is_usb_and_needs_no_host_or_port(self):
        self.assertEqual(model_connection("rtlsdr"),
                         {"transport": "usb", "host_required": False})

    def test_verification_entry(self):
        entry = model_verification()["rtlsdr"]
        self.assertEqual(entry["name"], "RTL-SDR (RTL2832U)")
        self.assertFalse(entry["verified"])

    def test_create_backend_accepts_serial_style_arguments(self):
        from backends.rtlsdr.backend import RTLSDRBackend
        backend = create_backend("rtlsdr", "/dev/null")
        self.assertIsInstance(backend, RTLSDRBackend)
        self.assertEqual(backend.model, "rtlsdr")


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_registration -v`
预期：`AssertionError: 'rtlsdr' not found in (...)`（或 `ValueError: unknown radio model 'rtlsdr'`）

- [x] **步骤 3：改 `backends/__init__.py`**

(a) `_BACKENDS` 里 `"ts450": ("backends.kenwood.backend", "TS450Backend"),` 之后加：

```python
    # RTL-SDR (design 2026-12-26): a receive-only USB SDR radio (RTL2832U).
    # No serial port, no network host — ``model_connection`` answers
    # transport="usb".  Transmit is permanently gated (the device has none).
    "rtlsdr": ("backends.rtlsdr.backend", "RTLSDRBackend"),
```

(b) `model_connection()` 里 `if key == "flex":` 分支之后加：

```python
    if key == "rtlsdr":
        # USB SDR: no serial port and no host — the "usb" transport tells the
        # server, the setup dialog and first_run not to ask for either.
        return {"transport": "usb", "host_required": False}
```

(c) `model_verification()` 里 `elif module in ("backends.sunsdr.backend", "backends.flex.backend"):` 改成：

```python
        elif module in ("backends.sunsdr.backend", "backends.flex.backend",
                        "backends.rtlsdr.backend"):
```

(d) 模块 docstring 里 `and "sunsdr2dx" (Expert Electronics SunSDR2 DX — native UDP backend, LAN audio + LAN IQ scope).` 之后补一句：

```
"rtlsdr" (RTL-SDR RTL2832U — receive-only USB SDR backend, transport "usb").
```

- [x] **步骤 4：更新既有契约测试里的精确清单**

1) `tests/test_backend_factory.py` 的 `test_known_models_covers_every_backend`：

```python
        self.assertEqual(known_models(),
                         ("ft710", "ic7300", "ic7300mk2", "ic705",
                          "ic7610", "ic7760", "ftdx10", "ftdx101d",
                          "ftdx101mp", "ftx1", "ft891", "ft991a",
                          "g7250", "g90", "sunsdr2dx",
                             "flex", "ts590", "ts450", "rtlsdr",
                         ))
```

1) `tests/test_server_ws_protocol.py` 的 `test_registry_covers_every_supported_model`：

```python
        self.assertEqual(known_models(),
                         ("ft710", "ic7300", "ic7300mk2", "ic705",
                          "ic7610", "ic7760", "ftdx10", "ftdx101d",
                          "ftdx101mp", "ftx1", "ft891", "ft991a",
                          "g7250", "g90", "sunsdr2dx", "flex",
                          "ts590", "ts450", "rtlsdr"))
```

1) `tests/test_backend_controller_contract.py` 的 `CONTROLLERS` 元组加一行：

```python
    ("backends.sunsdr.backend", "SunSDR2DXController"),
    ("backends.rtlsdr.backend", "RTLSDRController"),
)
```

1) `tests/test_box_profiles.py`：

`UNVERIFIED` 集合加 `"rtlsdr"`：

```python
UNVERIFIED = frozenset(
    {"ic705", "ic7610", "ic7760", "ftdx10", "ftdx101d", "ftdx101mp", "ftx1",
     "ft891", "g7250", "g90", "sunsdr2dx", "flex", "ts590", "ts450", "rtlsdr"}
)
```

`test_unverified_set_matches_the_backend_registries` 里 `flex` 那两行之后加：

```python
        from backends.rtlsdr.backend import VERIFIED as rtlsdr_verified
        if not rtlsdr_verified:
            derived.add("rtlsdr")
```

- [x] **步骤 5：运行测试**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_registration tests.test_backend_factory tests.test_box_profiles tests.test_backend_controller_contract tests.test_server_ws_protocol tests.test_sunsdr2dx_config -v`
预期：全绿。（若 `tests.test_server_ws_protocol` 有其它失败，先确认是不是本任务引入的。）

- [x] **步骤 6：Commit**

```bash
git add backends/__init__.py tests/test_rtlsdr_registration.py tests/test_backend_factory.py tests/test_server_ws_protocol.py tests/test_backend_controller_contract.py tests/test_box_profiles.py
git commit -m "feat(rtlsdr): 注册 rtlsdr 后端（usb transport）并适配已知机型契约测试"
```

---

### Task 8: `usb` transport —— server / 连接设置 / first_run

**Files:**

- 修改：`server.py`（`_serial_port_problem`、lifespan 启动日志、"Could not connect" 分支、`/api/setup`、`diag_tool_for`）
- 修改：`static/index.html`（`cs-model` 下拉 one option）
- 修改：`static/modules/connection_settings.js`（usb 隐藏两组字段）
- 修改：`macos/first_run.py`（`_transport` / usb 不探串口）
- 测试：`tests/test_rtlsdr_transport.py`（新）

**Interfaces:**

- `server._serial_port_problem() == ""` 当 `transport != "serial"`；`POST /api/setup {"radio_model": "rtlsdr"}` → 200 且不清空存的串口/音频键；`server.diag_tool_for(caps) == "_diag_rtlsdr.py"`；`first_run.needs_first_run({"MRRC_WEB_PASSWORD": ..., "MRRC_RADIO_MODEL": "rtlsdr", "MRRC_SERIAL_PORT": ""}) is False`。

- [x] **步骤 1：写失败的测试**

创建 `tests/test_rtlsdr_transport.py`：

```python
"""usb transport：server / first_run / 连接设置对话框对 rtlsdr 的处理。"""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import server
from macos import first_run as fr

ROOT = Path(__file__).resolve().parents[1]


class _Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


class SerialProblemTests(unittest.TestCase):
    def test_usb_model_never_complains_about_a_missing_serial_port(self):
        with mock.patch.object(server, "RADIO_MODEL", "rtlsdr"), \
             mock.patch.object(server, "SERIAL_PORT", ""):
            self.assertEqual(server._serial_port_problem(), "")

    def test_serial_model_still_complains(self):
        with mock.patch.object(server, "RADIO_MODEL", "ft710"), \
             mock.patch.object(server, "SERIAL_PORT", ""):
            self.assertIn("MRRC_SERIAL_PORT", server._serial_port_problem())


class SetupSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env_path = Path(self.tmp.name) / "mrrc.env"
        self.env_path.write_text(
            "MRRC_SERIAL_PORT=/dev/ttyUSB0\n"
            "MRRC_AUDIO_RX_DEVICE=USB Audio CODEC\n"
            "MRRC_AUDIO_TX_DEVICE=USB Audio CODEC\n", encoding="utf-8")

    def _save(self, body):
        import env_store
        with mock.patch.object(server, "_verify_auth", return_value=True), \
             mock.patch.object(server, "_schedule_restart"), \
             mock.patch.object(server, "_config_file_path",
                              return_value=self.env_path):
            response = asyncio.run(server.api_setup_save(_Req(body)))
        return response, env_store.load(self.env_path)

    def test_rtlsdr_saves_without_serial_port_or_host(self):
        response, env = self._save({"radio_model": "rtlsdr"})
        self.assertEqual(response.status_code, 200, response.body)
        self.assertEqual(env["MRRC_RADIO_MODEL"], "rtlsdr")
        self.assertEqual(env["MRRC_SERIAL_PORT"], "/dev/ttyUSB0")
        self.assertEqual(env["MRRC_AUDIO_RX_DEVICE"], "USB Audio CODEC")


class DiagToolTests(unittest.TestCase):
    def test_diag_tool_points_at_the_rtlsdr_script(self):
        from backends.rtlsdr.backend import RTLSDRBackend
        caps = RTLSDRBackend().capabilities
        self.assertEqual(server.diag_tool_for(caps), "_diag_rtlsdr.py")


class FirstRunTests(unittest.TestCase):
    def test_usb_model_counts_as_configured_without_a_port(self):
        env = {"MRRC_WEB_PASSWORD": "S3cret!long", "MRRC_RADIO_MODEL": "rtlsdr",
               "MRRC_SERIAL_PORT": ""}
        self.assertFalse(fr.needs_first_run(env))

    def test_first_run_does_not_probe_serial_ports_for_usb_model(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "mrrc_modern.env"
        path.write_text("MRRC_WEB_PASSWORD=S3cret!long\nMRRC_RADIO_MODEL=rtlsdr\n"
                        "MRRC_SERIAL_PORT=/dev/ttyUSB0\n", encoding="utf-8")
        env = {"MRRC_WEB_PASSWORD": "S3cret!long", "MRRC_RADIO_MODEL": "rtlsdr",
               "MRRC_SERIAL_PORT": "/dev/ttyUSB0"}
        with mock.patch.object(fr, "detect_serial_ports",
                               side_effect=AssertionError("must not probe")):
            result = fr.apply_first_run(env, path, open_func=lambda **kw: None)
        self.assertEqual(result["MRRC_RADIO_MODEL"], "rtlsdr")
        self.assertEqual(result["MRRC_SERIAL_PORT"], "/dev/ttyUSB0")


class DialogTests(unittest.TestCase):
    def test_dialog_offers_the_rtlsdr_option(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="rtlsdr">', html)

    def test_connection_settings_treats_usb_as_field_less(self):
        js = (ROOT / "static" / "modules"
              / "connection_settings.js").read_text(encoding="utf-8")
        self.assertIn("'usb'", js)


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_transport -v`
预期：`SerialProblemTests.test_usb_model_never_complains_about_a_missing_serial_port` 失败（当前返回串口提示）等。

- [x] **步骤 3：改 `server.py` 五处**

(a) `_serial_port_problem()`（现在条件 `mode == "network" or port`）：

```python
def _serial_port_problem() -> str:
    """One sentence when a serial backend has no configured port."""
    if (model_connection(RADIO_MODEL)["transport"] != "serial"
            or str(SERIAL_PORT or "").strip()):
        return ""
    return ("MRRC_SERIAL_PORT is empty — no serial port is configured, so the radio "
            f"cannot be controlled. Set it in {_config_file_path()} (pick the port that "
            "appears when the radio is plugged in) and restart.")
```

(b) lifespan 启动日志（`if model_connection(RADIO_MODEL)["transport"] == "network": … else:` 之后加分支）：

```python
    if model_connection(RADIO_MODEL)["transport"] == "network":
        ...
        logger.info("Radio model: %s, network host: %s (local bind: %s)",
                    RADIO_MODEL, _host or "not configured", _local or "auto")
    elif model_connection(RADIO_MODEL)["transport"] == "usb":
        logger.info("Radio model: %s, USB SDR device: %s (no serial port)",
                    RADIO_MODEL, getattr(config, "RTLSDR_DEVICE", "") or "first device")
    else:
        logger.info("Radio model: %s, serial port: %s @ %d baud",
                    RADIO_MODEL, SERIAL_PORT, BAUD_RATE)
```

(c) "Could not connect to radio" 分支（`if _meta["transport"] == "network": … else: logger.warning("Check serial port: %s", SERIAL_PORT)`）：

```python
        _meta = model_connection(RADIO_MODEL)
        if _meta["transport"] == "network":
            if RADIO_MODEL == "flex":
                logger.warning(
                    "Check MRRC_FLEX_HOST (empty = auto-discovery on UDP 4992) "
                    "and that the radio is on the same subnet")
            else:
                logger.warning("Check MRRC_SUNSDR_HOST and exclusive UDP 50001/50002 access")
        elif _meta["transport"] == "usb":
            logger.warning(
                "Check that the RTL-SDR dongle is plugged in, that librtlsdr0 is "
                "installed and that no other process (e.g. OpenWebRX) holds the device")
        else:
            logger.warning("Check serial port: %s", SERIAL_PORT)
```

(d) `/api/setup` 校验分支（`scu_lan = bool(meta.get("scu_lan"))` 附近）：

```python
    scu_lan = bool(meta.get("scu_lan"))
    network = meta["transport"] == "network" and not scu_lan
    usb = meta["transport"] == "usb"
    host_optional = bool(meta.get("host_optional"))
```

然后 `elif scu_lan:` 改为 `elif scu_lan or usb:`（两者都是「对话框没有字段可填 ⇒ 保留既有值」，再把注释扩一句 usb）。保存日志的 `if network: ... else: logger.info("Saving serial connection…")` 里加：

```python
    if network:
        logger.info("Saving network connection: model=%s radio=%s local=%s",
                    radio_model, sunsdr_host, sunsdr_local_host or "auto")
    elif usb:
        logger.info("Saving USB SDR connection: model=%s", radio_model)
    else:
        logger.info("Saving serial connection: model=%s port=%s baud=%s",
                    radio_model, serial_port, updates["MRRC_BAUD_RATE"])
```

(e) `diag_tool_for()`：在 `if model == "flex": return "_diag_flex.py"` 之后加：

```python
    if model == "rtlsdr":
        return "_diag_rtlsdr.py"
```

- [x] **步骤 4：改 `static/index.html` 的机型下拉**

在 `<option value="ts450">` 那一段之后（`</select>` 之前）加：

```html
          <option value="rtlsdr">RTL-SDR（仅接收，USB）</option>
```

- [x] **步骤 5：改 `static/modules/connection_settings.js` 的 `update()`**

把：

```js
    function update(dlg) {
        var network = descriptor(dlg).transport === 'network';
        var flex = isFlex(dlg);
        resyncHost(dlg);
        dlg.querySelector('#cs-serial-fields').hidden = network;
        dlg.querySelector('#cs-audio-fields').hidden = network;
        dlg.querySelector('#cs-network-fields').hidden = !network;
```

改成：

```js
    function update(dlg) {
        var transport = descriptor(dlg).transport;
        var network = transport === 'network';
        // RTL-SDR ("usb" transport): no serial port, no host, no sound card —
        // hide both field groups instead of asking for something it cannot use.
        var usb = transport === 'usb';
        var flex = isFlex(dlg);
        resyncHost(dlg);
        dlg.querySelector('#cs-serial-fields').hidden = network || usb;
        dlg.querySelector('#cs-audio-fields').hidden = network || usb;
        dlg.querySelector('#cs-network-fields').hidden = !network;
```

（`fields(dlg)` 本来就 `if (descriptor(dlg).transport !== 'network') return out;`，usb 自然不发任何字段。）

- [x] **步骤 6：改 `macos/first_run.py`**

把 `_uses_network` 那一段改成：

```python
def _transport(env: dict[str, str]) -> str:
    try:
        from backends import model_connection
        return model_connection(env.get("MRRC_RADIO_MODEL", ""))["transport"]
    except (ImportError, ValueError):
        return "serial"


def _uses_network(env: dict[str, str]) -> bool:
    return _transport(env) == "network"
```

`needs_first_run` 里：

```python
    transport = _transport(env)
    if transport == "network":
        link_ready = bool(env.get("MRRC_SUNSDR_HOST", "").strip())
    elif transport == "usb":
        # RTL-SDR: a USB dongle — no serial port or host to wait for.
        link_ready = True
    else:
        link_ready = (env.get("MRRC_PORT_CONFIRMED") == "1"
                      or (port and port not in DEFAULT_SERIAL_PORTS))
```

`apply_first_run` 里 `if _uses_network(env): port = "" elif port_unset or model_unset:` 改成：

```python
    transport = _transport(env)
    if transport == "network":
        port = ""                      # network backends have no serial probe
    elif transport == "usb":
        pass                           # RTL-SDR has no serial port; keep the stored value
    elif port_unset or model_unset:
```

- [x] **步骤 7：运行测试**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_transport tests.test_server_setup tests.test_first_run tests.test_backend_factory -v`
预期：全绿。

- [x] **步骤 8：Commit**

```bash
git add server.py static/index.html static/modules/connection_settings.js macos/first_run.py tests/test_rtlsdr_transport.py
git commit -m "feat(rtlsdr): usb transport —— server/setup/first_run/连接设置对话框"
```

---

### Task 9: 打包 —— `librtlsdr0`、udev、DVB 黑名单、`libsdr_dsp.so` 移出 `MRRC_SDR` 门

**Files:**

- 修改：`packaging/common/packages.txt`
- 修改：`packaging/common/mrrc-service-layer.sh`
- 修改：`linux/mrrc_update.sh`
- 测试：`tests/test_rtlsdr_packaging.py`（新）；修改 `tests/test_sdr_packaging.py`

**Interfaces:**

- `packages.txt` 含 `librtlsdr0`；服务层在 `MRRC_SDR` 门**之前**编译 `libsdr_dsp.so`，门内只剩 SDRplay 厂商栈；服务层与更新脚本都写 `66-rtlsdr.rules`（0bda:2832/2838 0666）与 `mrrc-rtlsdr.conf`（blacklist dvb_usb_rtl28xxu/rtl2832/rtl2832_sdr）；更新脚本不再要求 `MRRC_SDR!=off` 才重建 `libsdr_dsp.so`，且仍不碰 `66-sdrplay.rules`/`systemctl enable sdrplay`。

- [x] **步骤 1：写失败的打包测试**

创建 `tests/test_rtlsdr_packaging.py`：

```python
"""打包契约：librtlsdr0 / udev / DVB 黑名单 / libsdr_dsp 移出 MRRC_SDR 门。"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGES = os.path.join(ROOT, "packaging", "common", "packages.txt")
LAYER = os.path.join(ROOT, "packaging", "common", "mrrc-service-layer.sh")
UPDATE = os.path.join(ROOT, "linux", "mrrc_update.sh")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class RtlsdrPackagingTests(unittest.TestCase):
    def setUp(self):
        self.packages = _read(PACKAGES)
        self.layer = _read(LAYER)
        self.update = _read(UPDATE)

    def test_librtlsdr0_is_an_image_package(self):
        names = [line.strip() for line in self.packages.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        self.assertIn("librtlsdr0", names)

    def test_service_layer_installs_udev_rule_and_blacklist(self):
        self.assertIn("66-rtlsdr.rules", self.layer)
        self.assertIn('idVendor}=="0bda"', self.layer)
        self.assertIn('idProduct}=="2832"', self.layer)
        self.assertIn("mrrc-rtlsdr.conf", self.layer)
        for mod in ("dvb_usb_rtl28xxu", "rtl2832_sdr"):
            self.assertIn(f"blacklist {mod}", self.layer)

    def test_dsp_library_is_built_outside_the_mrrc_sdr_gate(self):
        gate_at = self.layer.index('if [ "${MRRC_SDR:-on}" = "off" ]')
        before = self.layer[:gate_at]
        self.assertIn("libsdr_dsp.so", before)
        after = self.layer[gate_at:]
        self.assertIn("libsdrplay_api.so.3.15", after)
        self.assertIn("sdrplay.service", after)

    def test_update_script_always_rebuilds_dsp_and_adds_rtlsdr_access(self):
        # libsdr_dsp.so 的重建不再挂 MRRC_SDR 条件：找 sdr_dsp.c 所在的 if 行
        guards = [line for line in self.update.splitlines()
                  if "sdr_dsp.c" in line and line.strip().startswith("if ")]
        self.assertTrue(guards, "the update script has no sdr_dsp.c rebuild block")
        for line in guards:
            self.assertNotIn("MRRC_SDR", line)
        self.assertIn("66-rtlsdr.rules", self.update)
        self.assertIn("mrrc-rtlsdr.conf", self.update)
        for forbidden in ("66-sdrplay.rules", "systemctl enable sdrplay"):
            self.assertNotIn(forbidden, self.update)


if __name__ == "__main__":
    unittest.main()
```

再改 `tests/test_sdr_packaging.py` 的 `test_off_switch_skips_everything` 为：

```python
    def test_off_switch_skips_everything(self):
        self.assertIn('if [ "${MRRC_SDR:-on}" = "off" ]', self.layer)
        off_block = self.layer.split('if [ "${MRRC_SDR:-on}" = "off" ]', 1)[1]
        head = off_block.split("else", 1)[0]
        self.assertIn("not installed", head)
        for needle in ("sdrplay.service", "66-sdrplay.rules", "libsdrplay_api.so"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, head)
        # libsdr_dsp.so 不再是厂商栈的一部分：纯 C、自有，rtlsdr 后端也用它
        # （design 2026-12-26 D8）——它在门之前、无条件构建。
        before_gate = self.layer.split('if [ "${MRRC_SDR:-on}" = "off" ]', 1)[0]
        self.assertIn("libsdr_dsp.so", before_gate)
```

- [x] **步骤 2：运行确认失败**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_packaging -v`
预期：失败（`AssertionError: 'librtlsdr0' not found` 等）。

- [x] **步骤 3：改 `packaging/common/packages.txt`**

末尾追加：

```
# ── RTL-SDR radio backend (design 2026-12-26) ────────────────────────
# librtlsdr0 is the osmocom library the `rtlsdr` backend drives through
# ctypes.  The distro's udev rule leaves the USB node root:plugdev 0660 and
# the service user is not in plugdev; the images install their own 0666 rule
# (66-rtlsdr.rules) in the service layer.  The SDRplay stack of AD-029 is a
# separate thing and stays behind MRRC_SDR.
librtlsdr0
```

- [x] **步骤 4：改 `packaging/common/mrrc-service-layer.sh`**

把 `log "SDR receiver (AD-029): native channelizer + the vendor API"` 起到 `if [ "${MRRC_SDR:-on}" = "off" ]` 之前那一段（含注释）替换为：

```bash
log "SDR channelizer (shared by the /sdr receiver and the rtlsdr radio backend)"
# libsdr_dsp.so is this project's own pure-C library (no vendor licence).  Since
# 2026-12-26 the RTL-SDR radio backend (backends/rtlsdr/) demodulates through it
# too, so it is built unconditionally — outside the MRRC_SDR gate below.
CC=${CC:-cc}
"$CC" -O3 -ffast-math -fPIC -shared -o /usr/local/lib/libsdr_dsp.so \
 "$MRRC_HOME/sdr_dsp.c" -lm
[ -f /usr/local/lib/libsdr_dsp.so ] || {
 echo "mrrc-service-layer: libsdr_dsp.so was not built" >&2; exit 1; }

log "RTL-SDR radio backend: udev node access + DVB driver blacklist"
# The service runs as $MRRC_USER, which is NOT in plugdev — the distro rule
# (60-librtlsdr0.rules) leaves the node root:plugdev 0660.  Follow the
# 66-sdrplay.rules precedent instead of adding a group.
cat >/etc/udev/rules.d/66-rtlsdr.rules <<'RULE'
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2832", MODE:="0666"
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838", MODE:="0666"
RULE
chmod 644 /etc/udev/rules.d/66-rtlsdr.rules

# The kernel DVB driver claims RTL2832U sticks and exposes a /dev/swradio we
# cannot use; librtlsdr detaches it, but the module re-probes.
cat >/etc/modprobe.d/mrrc-rtlsdr.conf <<'MODS'
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2832_sdr
MODS
chmod 644 /etc/modprobe.d/mrrc-rtlsdr.conf

log "SDR receiver (AD-029): the vendor API"
# The closed-source SDRplay stack it stands on.
#
# MRRC_SDR=off removes the whole vendor feature: no vendor library, no daemon,
# no udev rule, no blacklist.  A box that has no SDR must not carry a root daemon
# (sdrplay_apiService) it will never use.  libsdr_dsp.so above is ours and is
# always built.
if [ "${MRRC_SDR:-on}" = "off" ]; then
 echo "  MRRC_SDR=off — SDR receiver not installed"
else
 VENDOR="$MRRC_HOME/vendor/sdrplay"
```

（`else` 分支里原来的 `CC=${CC:-cc}` 与 `libsdr_dsp.so` 编译那几行删掉，直接从 `VENDOR=` 开始。）

- [x] **步骤 5：改 `linux/mrrc_update.sh`**

把：

```bash
# SDR receiver (AD-029): rebuild the two libs this project owns. The vendor
# stack (libsdrplay_api + sdrplay_apiService + udev + blacklist) is installed
# by the image build, not here — an update must not silently add a root daemon
# to a box that shipped without one. Failure is a warning, never a blocker.
if [ -f "$MRRC_HOME/sdr_dsp.c" ] && [ "${MRRC_SDR:-on}" != "off" ]; then
 if ! cc -O3 -ffast-math -fPIC -shared -o /usr/local/lib/libsdr_dsp.so \
   "$MRRC_HOME/sdr_dsp.c" -lm; then
  echo "WARNING: libsdr_dsp.so did not rebuild; the SDR receiver will" >&2
  echo "         report a missing library until it is built." >&2
 fi
 if [ -f /usr/local/lib/libsdrplay_api.so.3 ] && \
    cc -O2 -fPIC -shared -o /usr/local/lib/libsdr_api_shim.so \
   "$MRRC_HOME/sdr_api_shim.c" -I/usr/local/include -lsdrplay_api -lm; then
  ldconfig
 else
  echo "WARNING: libsdr_api_shim.so did not rebuild (vendor API absent?)" >&2
 fi
fi
```

替换为：

```bash
# SDR: rebuild libsdr_dsp.so unconditionally — the rtlsdr radio backend
# demodulates through it and it is our own pure-C library — plus
# libsdr_api_shim.so when the SDRplay vendor API is installed. The vendor
# stack (libsdrplay_api + sdrplay_apiService + its udev rule and blacklist) is
# installed by the image build, not here — an update must not silently add a
# root daemon to a box that shipped without one. Failure is a warning, never a
# blocker.
if [ -f "$MRRC_HOME/sdr_dsp.c" ]; then
 if ! cc -O3 -ffast-math -fPIC -shared -o /usr/local/lib/libsdr_dsp.so \
   "$MRRC_HOME/sdr_dsp.c" -lm; then
  echo "WARNING: libsdr_dsp.so did not rebuild; the SDR receiver and the" >&2
  echo "         rtlsdr radio backend will report a missing library." >&2
 fi
 if [ "${MRRC_SDR:-on}" != "off" ] && [ -f /usr/local/lib/libsdrplay_api.so.3 ]; then
  if cc -O2 -fPIC -shared -o /usr/local/lib/libsdr_api_shim.so \
    "$MRRC_HOME/sdr_api_shim.c" -I/usr/local/include -lsdrplay_api -lm; then
   ldconfig
  else
   echo "WARNING: libsdr_api_shim.so did not rebuild (vendor API absent?)" >&2
  fi
 fi
fi

# RTL-SDR radio backend access: udev rule + DVB-driver blacklist. Idempotent —
# written only when absent, so an operator's own edit survives the upgrade.
if [ -d /etc/udev/rules.d ] && [ ! -f /etc/udev/rules.d/66-rtlsdr.rules ]; then
 cat >/etc/udev/rules.d/66-rtlsdr.rules <<'RULE'
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2832", MODE:="0666"
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838", MODE:="0666"
RULE
 chmod 644 /etc/udev/rules.d/66-rtlsdr.rules
 udevadm control --reload 2>/dev/null || true
 udevadm trigger 2>/dev/null || true
fi
if [ -d /etc/modprobe.d ] && [ ! -f /etc/modprobe.d/mrrc-rtlsdr.conf ]; then
 cat >/etc/modprobe.d/mrrc-rtlsdr.conf <<'MODS'
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2832_sdr
MODS
 chmod 644 /etc/modprobe.d/mrrc-rtlsdr.conf
fi
```

- [x] **步骤 6：运行测试**

运行：`venv/bin/python -m unittest tests.test_rtlsdr_packaging tests.test_sdr_packaging tests.test_packaging_parity -v`
预期：全绿。

- [x] **步骤 7：Commit**

```bash
git add packaging/common/packages.txt packaging/common/mrrc-service-layer.sh linux/mrrc_update.sh tests/test_rtlsdr_packaging.py tests/test_sdr_packaging.py
git commit -m "feat(rtlsdr): 打包 —— librtlsdr0、udev、DVB 黑名单、libsdr_dsp 移出 MRRC_SDR 门"
```

---

### Task 10: `_diag_rtlsdr.py` 只读体检

**Files:**

- 创建：`_diag_rtlsdr.py`
- 测试：`tests/test_diag_rtlsdr.py`

**Interfaces:**

- Produces：`_diag_rtlsdr.probe(device="", probes=(...), fs=2_400_000, samples=72_000) -> dict`（键 `ok/error/devices/tuner/gains/sample_rate/sample_rate_ok/rows`）、`render(report) -> str`、`main(argv=None) -> int`（0 成功 / 2 失败）。

- [x] **步骤 1：写失败的测试**

创建 `tests/test_diag_rtlsdr.py`：

```python
"""_diag_rtlsdr 的报告渲染（不需要硬件）。"""
import unittest

import _diag_rtlsdr as diag


class RenderTests(unittest.TestCase):
    def test_render_lists_the_probe_rows(self):
        report = {
            "ok": True, "error": "", "devices": ["RTL2832U FC0013"],
            "tuner": "FC0013", "gains": [0, 197], "sample_rate": 2400000,
            "sample_rate_ok": True,
            "rows": [
                {"hz": 14_270_000, "ok": True, "rms_dbfs": -32.1, "peak": 900,
                 "direct_sampling": False},
                {"hz": 7_074_000, "ok": True, "rms_dbfs": -60.0, "peak": 40,
                 "direct_sampling": True},
            ],
        }
        text = diag.render(report)
        self.assertIn("FC0013", text)
        self.assertIn("14270000", text)
        self.assertIn("14270000 | ✓ | off | -32.1 | 900", text)
        self.assertIn("7074000 | ✓ | on | -60.0 | 40", text)

    def test_render_surfaces_the_error(self):
        text = diag.render({"ok": False, "error": "no RTL-SDR device found",
                            "devices": [], "tuner": "", "gains": [],
                            "sample_rate": 0, "sample_rate_ok": False, "rows": []})
        self.assertIn("no RTL-SDR device found", text)


class ProbeWithoutHardwareTests(unittest.TestCase):
    def test_probe_reports_library_missing_instead_of_raising(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_LIB": "/nonexistent/librtlsdr.so.0"}):
            report = diag.probe("", (14_270_000,), fs=2_400_000, samples=4800)
        self.assertFalse(report["ok"])
        self.assertIn("librtlsdr", report["error"])


if __name__ == "__main__":
    unittest.main()
```

- [x] **步骤 2：运行确认失败**

运行：`venv/bin/python -m unittest tests.test_diag_rtlsdr -v`
预期：`ModuleNotFoundError: No module named '_diag_rtlsdr'`

- [x] **步骤 3：实现 `_diag_rtlsdr.py`**

```python
#!/usr/bin/env python3
"""RTL-SDR 只读体检（design 2026-12-26 §9）。

在盒子上跑：
    /opt/mrrc_modern/venv/bin/python _diag_rtlsdr.py
    ... --probe 14270000,7074000,106040000,145500000

做的事（只读、不发射——RTL-SDR 也没有发射通路）：
  1. 列出设备（名称）、librtlsdr 是否可加载
  2. 调谐器、增益表、写采样率再读回
  3. 各频点调谐（direct sampling auto）与一段 IQ 的 RMS / 峰值
  4. 输出可粘贴的 Markdown 报告
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time

import numpy as np

from backends.rtlsdr import rtl


def _rms_and_peak(dev, samples: int) -> tuple[float, int]:
    buf = (ctypes.c_short * (samples * 2))()
    got = dev.read_sync(buf, samples * 4)
    if got <= 0:
        return 0.0, 0
    n = min(samples, got // 4) * 2
    arr = np.frombuffer(buf, dtype=np.int16, count=n).astype(np.float64)
    if arr.size == 0:
        return 0.0, 0
    rms = float(np.sqrt(np.mean(arr * arr)) / 32768.0)
    peak = int(np.max(np.abs(arr)))
    return rms, peak


def probe(device: str = "",
          probes=(14_270_000, 7_074_000, 106_040_000, 145_500_000),
          fs: int = 2_400_000, samples: int = 72_000) -> dict:
    report = {"ok": False, "error": "", "devices": [], "tuner": "",
              "gains": [], "sample_rate": 0, "sample_rate_ok": False,
              "rows": []}
    try:
        lib = rtl.RTLDevice.load_library()
    except Exception as exc:                     # noqa: BLE001
        report["error"] = str(exc)
        return report
    try:
        count = int(lib.rtlsdr_get_device_count())
    except Exception as exc:                     # noqa: BLE001
        report["error"] = f"rtlsdr_get_device_count: {exc}"
        return report
    for i in range(count):
        raw = lib.rtlsdr_get_device_name(ctypes.c_uint32(i))
        report["devices"].append(raw.decode(errors="replace") if raw else "?")
    try:
        dev = rtl.RTLDevice.open(device, lib=lib)
    except Exception as exc:                     # noqa: BLE001
        report["error"] = str(exc)
        return report
    try:
        report["tuner"] = dev.tuner_name()
        report["gains"] = list(dev.gains())
        rc = dev.set_sample_rate(fs)
        got = int(dev.get_sample_rate())
        report["sample_rate"] = got
        report["sample_rate_ok"] = bool(rc == 0 and abs(got - fs) <= fs // 1000)
        dev.set_gain_mode(False)
        in_direct = False
        for hz in probes:
            ok, in_direct = rtl.tune_center(dev, int(hz), "auto", in_direct)
            if not ok:
                report["rows"].append({
                    "hz": int(hz), "ok": False, "rms_dbfs": None, "peak": 0,
                    "direct_sampling": bool(in_direct)})
                continue
            dev.reset_buffer()
            time.sleep(0.05)
            rms, peak = _rms_and_peak(dev, samples)
            db = 20.0 * float(np.log10(rms)) if rms > 0 else -120.0
            report["rows"].append({
                "hz": int(hz), "ok": True, "rms_dbfs": round(db, 1),
                "peak": peak, "direct_sampling": bool(in_direct)})
        report["ok"] = True
    except Exception as exc:                     # noqa: BLE001
        report["error"] = str(exc)
    finally:
        try:
            dev.close()
        except Exception:                        # noqa: BLE001
            pass
    return report


def render(report: dict) -> str:
    lines = ["## RTL-SDR 体检", ""]
    if report.get("error"):
        lines.append(f"- **错误**：{report['error']}")
    lines.append(f"- 设备：{', '.join(report.get('devices') or []) or 'none'}")
    lines.append(f"- 调谐器：{report.get('tuner') or '?'}")
    lines.append(f"- 增益表 (0.1 dB)：{report.get('gains') or []}")
    lines.append(f"- 采样率：{report.get('sample_rate')} "
                 f"(ok={report.get('sample_rate_ok')})")
    lines.append("")
    lines.append("| 频率 Hz | 调谐 | direct sampling | RMS dBFS | peak |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in report.get("rows", []):
        lines.append("| {hz} | {ok} | {ds} | {rms} | {peak} |".format(
            hz=row["hz"], ok="✓" if row["ok"] else "✗",
            ds="on" if row["direct_sampling"] else "off",
            rms=row["rms_dbfs"], peak=row["peak"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RTL-SDR read-only field check")
    ap.add_argument("--device", default="")
    ap.add_argument("--probe", default="14270000,7074000,106040000,145500000")
    ap.add_argument("--fs", type=int, default=2_400_000)
    ap.add_argument("--samples", type=int, default=72_000)
    args = ap.parse_args(argv)
    probes = [int(x) for x in args.probe.split(",") if x.strip()]
    report = probe(args.device, probes, args.fs, args.samples)
    print(render(report))
    return 0 if report.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
```

- [x] **步骤 4：运行测试确认通过**

运行：`venv/bin/python -m unittest tests.test_diag_rtlsdr -v`
预期：全绿。

- [x] **步骤 5：Commit**

```bash
git add _diag_rtlsdr.py tests/test_diag_rtlsdr.py
git commit -m "feat(rtlsdr): _diag_rtlsdr.py 只读体检"
```

---

### Task 11: 文档同步（AGENTS / SDD / 操作手册 / 网站 SDD 页 / 测试计数 / CHANGELOG）

**Files:**

- 修改：`AGENTS.md`（`backends/rtlsdr/` 一行）
- 修改：`SDD/08-architecture-decisions.md`（AD-047 详节 + §8.16 汇总行）
- 修改：`SDD/12-operational-model.md`（§12.2 后端表一行、§12.3 env 表 5 行、示例命令行）
- 修改：`SDD/14-version-history.md`（表头新行 V3.52 + Key Architecture Decisions 索引 `AD-047` 行）
- 修改：`SDD/14-version-history.md` 的 §Key Architecture Decisions
- 修改：`SDD/README.md`（Quick Facts：SDD Version V3.52、Baseline Date、TX-gated Models、Backend Selection）
- 创建：`docs/rtlsdr_backend.md`（操作手册）
- 修改：`docs/DOCUMENT_INDEX.md`（加一行 `docs/rtlsdr_backend.md`）
- 修改：`website/sdd/*.html`（`venv/bin/python website/build_sdd.py` 重新生成）
- 修改：`website/sdd.html`、`website/zh/sdd.html`（版本徽章、AD 列表、更新卡）
- 修改：`website/index.html`、`website/zh/index.html`（`<strong>V3.51</strong>` → `<strong>V3.52</strong>`）
- 修改：`tests/README.md`（总数与模块数、新模块条目）
- 修改：`CHANGELOG.md`（顶部 `## [Unreleased] — 2026-12-26 — …`）

- [x] **步骤 1：AGENTS.md**

在 `backends/kenwood/` 那一行（`AGENTS.md` 里以 `| \`backends/kenwood/\` |` 开头的一行）之后插入一行：

```
| `backends/rtlsdr/` | **RTL-SDR 只收电台后端（设计 `docs/superpowers/specs/2026-12-26-rtlsdr-backend-design.md`，AD-047）**：注册键 `rtlsdr`，`model_connection` 返回 `{"transport": "usb"}`（既不要串口也不要 host）。`rtl.py` 是唯一接触 `librtlsdr.so.0` 的 ctypes 层（十来个扁平函数，无 C shim；`RTLDevice` + 纯函数：增益档选择、SPAN 阶梯 `0.96/1.44/1.92/2.4/2.88 MHz`、`tune_center` 的直采时序——**开 direct sampling 在设频之前、关在设频之后**，openwebrx 补丁的同一条教训）；`engine.py` 的 `RTLSDRService` 一个工作线程里读 IQ → 8192 点 FFT（~10 fps）→ 850 bin 快照 + `sdr_dsp` 单通道（offset 0 = VFO 居中）→ 48 kHz PCM 队列 + **pre-AGC 通带功率**（`sdr_dsp` 的 `rms` 在 AGC 之后，不能当 S 表）；配置走命令队列在块边界生效。`scope.py` 的 `keeps_running()→True`（RX 音频与频谱同源）。**RX-only 硬语义**：`tx_gated=True` 无条件（`MRRC_ALLOW_UNVERIFIED_TX` 打不开）、`set_ptt(True)/set_tune(True)` 恒 False、`audio.py` 的 `tx_audio_available=False`。能力面：模式 LSB/USB/CW-U/AM/FM/WFM（AM 6k、FM 12.5k、WFM 200k 固定带宽；SSB `1.8/2.4/3.0/3.6k`、CW `200/500/1000`）、波段 160m…70cm + FM 广播 + 航空 + 1090（后者把 PollScheduler 的合理频率窗撑到 1.766 GHz）、静噪/RF 增益/AF 增益、`unverified_meters=("s_meter",)`。打包：`librtlsdr0` 进 `packages.txt`、`66-rtlsdr.rules` + `mrrc-rtlsdr.conf`（blacklist DVB）、**`libsdr_dsp.so` 移出 `MRRC_SDR` 门**（纯 C 自有库，两个功能共用）；`_diag_rtlsdr.py` 只读体检。已知硬件限制（盒子 `w103d.vlsc.net` 上那块 FC0013）：增益寄存器不响应、tuner ≥13.5 MHz、direct sampling 未引出（160m–15m 只有噪底） |
```

- [x] **步骤 2：SDD/08**

(a) §8.16 汇总表：在 `| AD-046 | P2P direct link: …` 那一行之后加：

```
| AD-047 | RTL-SDR receive-only radio backend (`rtlsdr`): `backends/rtlsdr/` talks to `librtlsdr.so.0` through ctypes (no C shim), one worker thread runs `read_sync` → 8192-point FFT (850-bin snapshot) → the shared `sdr_dsp` channelizer (offset 0) → 48 kHz PCM queue, S-meter/squelch come from pre-AGC passband power, `scope_keeps_running` stays true; RX-only is a hard semantic (`tx_gated` always true, PTT/TUNE refused, `tx_audio_available=False`); `model_connection` answers `transport="usb"` (no serial port, no host); packaging adds `librtlsdr0` + `66-rtlsdr.rules` + DVB blacklist and moves `libsdr_dsp.so` out of the `MRRC_SDR` gate | Implemented offline (2026-12-26); W103D hardware acceptance pending |
```

(b) 文件末尾追加详节：

```
## AD-047: RTL-SDR 只收电台后端（`rtlsdr`，usb transport）

| Attribute | Value |
| --- | --- |
| Type | Backend / SDR |
| Status | Implemented offline（2026-12-26）；W103D 硬件验收见 `docs/rtlsdr_backend.md` |
| Decision | 新增 `backends/rtlsdr/`（`rtl.py` ctypes→`librtlsdr.so.0`、`engine.py` 工作线程 + 复用 `sdr_dsp`、`audio.py` RX-only、`scope.py` `keeps_running()→True`、`backend.py` 表/能力/controller）；`model_connection("rtlsdr") = {"transport": "usb", "host_required": False}`，server/setup/first_run/连接设置把 usb 当「既无串口也无 host」；SPAN = 采样率阶梯 `0.96/1.44/1.92/2.4/2.88 MHz`（同时满足 librtlsdr 合法率与 `sdr_dsp_create` 的整数抽取）；S 表与静噪用 FFT 通带功率（pre-AGC），标 `unverified_meters=("s_meter",)`；`tx_gated=True` 无条件、`set_ptt(True)/set_tune(True)` 恒 False、`tx_audio_available=False`；`VERIFIED=False` |
| Alternatives | ①在 `/sdr`（AD-029 `sdr_pipe.py`）里加 rtlsdr 分支 ⇒ 被否：那套「多听众共享调谐器」的语义与电台单 VFO 不同，且协议是两条线硬接；②写 C shim 照 `sdr_api_shim.c` ⇒ 被否：librtlsdr 是扁平的十来个函数，ctypes 即可，镜像只需多一个 `librtlsdr0` 包；③`rtl_tcp` 子进程 ⇒ 被否：多一个进程 + TCP 回路；④共用 `MRRC_SDR_*` env ⇒ 被否：那是 `/sdr` 的配置，`rtlsdr` 后端有自己的 `MRRC_RTLSDR_*` |
| Consequences | 新 pack `librtlsdr0`（`packages.txt`）、`66-rtlsdr.rules`（0bda:2832/2838 MODE 0666 — `mrrc` 不在 plugdev）、`mrrc-rtlsdr.conf`（blacklist `dvb_usb_rtl28xxu`/`rtl2832`/`rtl2832_sdr`）；`libsdr_dsp.so` 的构建移出 `MRRC_SDR` 门（SDRplay 厂商栈仍被 `MRRC_SDR=off` 挡住）；`tests/test_sdr_packaging.py::test_off_switch_skips_everything` 随之改口径；`model_connection` 多了第三种 transport `"usb"`（`plausible_freq_range` 的 `bands` 表含 1090 段把频率窗撑到 1.766 GHz）；`_diag_rtlsdr.py` 只读体检；`diag_tool_for` 为此机型点名它 |
```

- [x] **步骤 3：SDD/12**

(a) §12.2 后端表：在 `| \`flex\` | …` 那一行之后加：

```
| `rtlsdr` | RTL2832U via `librtlsdr.so.0` (ctypes); demod + 850-bin FFT from the shared `sdr_dsp` in one worker thread; SPAN ladder = sample rate | 48 kHz int16 RX from the engine's PCM queue; TX refused (`tx_audio_available=False`) | `transport="usb"` (no serial port, no host); `VERIFIED=False`, `tx_gated=True` permanently (no transmitter); S-meter unverified |
```

(b) §12.3 env 表：在 `| \`MRRC_FLEX_SPECTRUM_FPS\` | …` 之后加五行：

```
| `MRRC_RTLSDR_SAMPLE_RATE` | `2400000` | Initial sample rate = SPAN; must be one of 960000/1440000/1920000/2400000/2880000 |
| `MRRC_RTLSDR_GAIN_DB` | Empty = auto gain | Manual tuner gain at the nearest valid step from `rtlsdr_get_tuner_gains` |
| `MRRC_RTLSDR_PPM` | `0` | Frequency correction (`rtlsdr_set_freq_correction`) |
| `MRRC_RTLSDR_DIRECT_SAMPLING` | `auto` | `auto` (switch to Q branch when the tuner PLL refuses) / `off` / `i` / `q` |
| `MRRC_RTLSDR_DEVICE` | Empty = first device | Index or serial number (`rtlsdr_get_device_usb_strings`) |
```

(c) 示例命令行（表格里 `| Flex | ... |` 之后）加：

```
| RTL-SDR | `MRRC_RADIO_MODEL=rtlsdr python server.py` (requires `librtlsdr0`; device 0 unless `MRRC_RTLSDR_DEVICE`) |
```

- [x] **步骤 4：SDD/14**

(a) 在表头之后、`| SDD V3.51 |` 行之前加一行：

```
| SDD V3.52 | 2026-12-26 | pi | **新增 RTL-SDR 只收电台后端（`rtlsdr`，AD-047）—— 离线实现，W103D 硬件验收待做，发射永久关（`tx_gated=True` 无条件）。** 新包 `backends/rtlsdr/`：`rtl.py`（ctypes→`librtlsdr.so.0`，无 C shim；增益档、SPAN 阶梯 0.96/1.44/1.92/2.4/2.88 MHz、`tune_center` 直采时序）、`engine.py`（单工作线程：`read_sync` → 8192 点 FFT 850-bin 快照 + `sdr_dsp` 单通道解调 → 48 kHz PCM 队列；pre-AGC 通带功率做 S 表/静噪）、`audio.py`（AudioHandler 同形，`tx_audio_available=False`）、`scope.py`（`keeps_running()→True`）、`backend.py`（`RTLSDRController`+`RTLSDRBackend`，模式 LSB/USB/CW-U/AM/FM/WFM、AM/FM/WFM 固定带宽、波段 160m…70cm+FM 广播+航空+1090、`unverified_meters=("s_meter",)`）。`model_connection("rtlsdr")={"transport":"usb"}` —— server/setup/first_run/连接设置把 usb 当「无串口无 host」。打包：`librtlsdr0`、`66-rtlsdr.rules`、`mrrc-rtlsdr.conf`（blacklist DVB）、`libsdr_dsp.so` 移出 `MRRC_SDR` 门。测试：`test_rtlsdr_rtl` 14、`test_rtlsdr_engine` 17、`test_rtlsdr_audio` 8、`test_rtlsdr_scope` 9、`test_rtlsdr_config` 4、`test_rtlsdr_backend` 15、`test_rtlsdr_registration` 4、`test_rtlsdr_transport` 8、`test_rtlsdr_packaging` 4、`test_diag_rtlsdr` 3；`_diag_rtlsdr.py` 只读体检。设计 spec 2026-12-26-rtlsdr-backend-design.md；计划 2026-12-26-rtlsdr-backend.md。 |
```

(b) §Key Architecture Decisions 索引（`| AD-046 | P2P direct link…` 那一行附近）加：

```
| AD-047 | RTL-SDR receive-only radio backend (`rtlsdr`, usb transport, RX-only hard semantic) |
```

- [x] **步骤 5：SDD/README.md Quick Facts**

- `| SDD Version | V3.51 |` → `| SDD Version | V3.52 |`
- `| Baseline Date | 2026-12-22 |` → `| Baseline Date | 2026-12-26 |`
- `Status` 行开头改成 `V3.52 adds the RTL-SDR receive-only radio backend (AD-047: backends/rtlsdr/, transport "usb", sdr_dsp channelizer, librtlsdr0 + udev + DVB blacklist, libsdr_dsp built outside MRRC_SDR). The rest of this row is the prior record: …`（把原 Staus 文本接在 `The rest of this row is the prior record:` 后面，其余原文一字不动）。
- `TX-gated Models` 行末尾加 `; RTL-SDR (permanent — no transmitter)`。
- `Backend Selection` 行末尾加 `\|rtlsdr`。

- [x] **步骤 6：`docs/rtlsdr_backend.md`（新操作手册）与 `docs/DOCUMENT_INDEX.md`**

创建 `docs/rtlsdr_backend.md`：

```markdown
# RTL-SDR 电台后端（`rtlsdr`）操作手册

> 适用版本：AD-047（2026-12-26）。平台：任何能装 `librtlsdr0` 的 Linux 盒子
> （W103D / 树莓派）；macOS/Windows 桌面包没有 `librtlsdr`，该机型会显示未连接。
> **只收**：这块硬件没有发射通路，PTT/TUNE 永远被拒（`tx_gated` 恒真）。

## 1. 它是什么

插在盒子上的 RTL-SDR（RTL2832U）被当成一台**电台**来用：`MRRC_RADIO_MODEL=rtlsdr`，
主控制页（`/`）与手机端照常用 —— 瀑布、S 表、调谐、模式/带宽、RX 音频。
与 `/sdr`（AD-029 的独立接收页，走 SDRplay）是两条线：那边是「多听众共享调谐器」，
这边是「一个 VFO 的电台」。

## 2. 启用

```bash
# 盒子上
sudo apt install librtlsdr0            # 镜像已自带
sudo nano /opt/mrrc_modern/env/mrrc.env   # 加 MRRC_RADIO_MODEL=rtlsdr
sudo systemctl restart mrrc-modern
```

RTL-SDR 是独占总线的设备：**先停掉会抢它的程序**（例如 OpenWebRX+）：

```bash
sudo systemctl disable --now openwebrx
```

启动日志应出现 `Radio model: rtlsdr, USB SDR device: first device (no serial port)` 与
`RTLSDR opened: <name> (<tuner>), fs=2400000, gain=auto, center=14270000, direct_sampling=off`。

## 3. 有哪些控件

| 控件 | 说明 |
| --- | --- |
| 频率 | = 设备中心频率（VFO 恒居中）。范围 10 kHz–2 GHz，硬件再收窄 |
| 模式 | LSB / USB / CW-U / AM / FM（NFM）/ WFM |
| 带宽 | SSB 1.8/2.4/3.0/3.6 kHz、CW 200/500/1000；AM 6 kHz、FM 12.5 kHz、WFM 200 kHz 固定 |
| SPAN | 0.96 / 1.44 / 1.92 / 2.4 / 2.88 MHz —— 即采样率（5 档都满足 sdr_dsp 的整数抽取） |
| 静噪 | 0–100 → 通带功率阈值（与 S 表同一个测度） |
| RF 增益 | 滑块 → `rtlsdr_get_tuner_gains` 的最近档；env 未设增益时默认自动增益模式 |
| AF 增益 | 引擎 PCM 缩放（默认 100%） |
| S 表 | FFT 通带功率估计（未校准，`unverified_meters=("s_meter",)`） |

## 4. 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `MRRC_RTLSDR_SAMPLE_RATE` | `2400000` | 初始采样率（= 初始 SPAN），只能取 `960000/1440000/1920000/2400000/2880000` |
| `MRRC_RTLSDR_GAIN_DB` | 空 = 自动 | 设数字则手动模式 + 最近合法档 |
| `MRRC_RTLSDR_PPM` | `0` | 频率校正 |
| `MRRC_RTLSDR_DIRECT_SAMPLING` | `auto` | `auto` / `off` / `i` / `q`；`auto` 在 tuner 锁不上时自动切 Q 支路 |
| `MRRC_RTLSDR_DEVICE` | 空 = 第一个 | 序号或序列号 |

## 5. 已知限制（务必先读）

- **FC0013 dongle（盒子 `w103d.vlsc.net` 上那块）的 tuner 只能 ≥13.5 MHz**；
  以下需要 direct sampling，而这块板子的 ADC 输入没引出 ⇒ **160m–15m 只有噪底**。
  换 R820T2/V3 dongle 或加 HF 上变频器才能收低频段。
- 这块 FC0013 的**增益寄存器不响应**（`g 19.7` 与 `-30` 收到逐位相同的电平）——
  RF 增益滑块对这块没有可听变化。
- S 表是估计值（未校准）。
- WFM 单声道；无 RDS；同一时刻只支持一个 RTL-SDR 设备。

## 6. 体检

```bash
/opt/mrrc_modern/venv/bin/python /opt/mrrc_modern/_diag_rtlsdr.py
```

输出 Markdown 报告（设备、调谐器、增益表、采样率读回、各频点调谐与 30 ms RMS/峰值）。
只读，无发射通路。

## 7. 故障对照

| 现象 | 原因 | 处置 |
| --- | --- | --- |
| 启动日志 `no RTL-SDR device found` | 没插 / 掉线 | 插回；`reconnect_loop` 会自动重连（1 s 轮询） |
| `rtlsdr_open(0) failed (…) — device busy or no permission` | 另一个进程占着设备（OpenWebRX+ / rtl_tcp），或 udev 规则没生效 | `systemctl stop openwebrx`；`ls -l /dev/bus/usb/*/*` 该有 `crw-rw-rw-`；规则在 `/etc/udev/rules.d/66-rtlsdr.rules` |
| `librtlsdr not found` | 没装 `librtlsdr0` | `sudo apt install librtlsdr0` |
| 瀑布不动 / 没有音频 | 设备被拔出（读失败 → disconnected） | 看 `journalctl -u mrrc-modern` 的 `RTLSDR read failed`；插回后 watchdog 重连 |
| 13.5 MHz 以下只有噪底 | 硬件限制（见 §5） | 换 dongle |
| 调频到某个频率被拒/弹错 | tuner PLL 锁不上且 direct sampling 也失败 | 保持在 tuner 可覆盖的频率；`_diag_rtlsdr.py` 看各点结果 |

## 8. 回滚到 FT-710

```bash
sudo nano /opt/mrrc_modern/env/mrrc.env   # MRRC_RADIO_MODEL=ft710
sudo systemctl restart mrrc-modern
sudo systemctl enable --now openwebrx     # 如果还要 OpenWebRX+
```

```

在 `docs/DOCUMENT_INDEX.md` 的 `| [docs/sdr_receiver.md](docs/sdr_receiver.md) | …` 那一行之后加：

```

| [docs/rtlsdr_backend.md](docs/rtlsdr_backend.md) | RTL-SDR 只收电台后端（AD-047）：启用/控件/限制/体检/回滚 | 用户/开发者 |

```

- [x] **步骤 7：重新生成 SDD 网页，手工改两处落地页**

```bash
venv/bin/python website/build_sdd.py
```

然后在 `website/sdd.html` 与 `website/zh/sdd.html` 各做同样性质的编辑（英/中文本按原页风格）：

1. `SDD V3.51 · 2026-12-22` → `SDD V3.52 · 2026-12-26`
2. 导航里 `<li><a href="#updates">V3.51</a></li>` → `V3.52`（中文页是 `V3.51 更新` → `V3.52 更新`）
3. `#updates` 表里在 V3.51 行前插一行 `<td>V3.52</td>` + 日期 + `AD-047 RTL-SDR` 标题
4. `<h2 class="section-title">AD-001 ... AD-046</h2>` → `AD-001 ... AD-047`，并在 AD-046 的 `<span class="tech-tag">` 后加 `<span class="tech-tag">AD-047 RTL-SDR Receive-only Backend</span>`（中文页：`AD-047 RTL-SDR 只收电台后端`）
5. 在更新卡区（`<h3>…(V3.51)</h3>` 之前）加一张 V3.52 卡，一两句话 + 要点

再把 `website/index.html` 与 `website/zh/index.html` 里的 `<strong>V3.51</strong>` 改成 `<strong>V3.52</strong>`。

- [x] **步骤 8：CHANGELOG 与 tests/README**

`CHANGELOG.md` 顶部（第一行 `## [镜像线 v1.29.38 · FP123] …` 之前）插：

```markdown
## [Unreleased] — 2026-12-26 — RTL-SDR 只收电台后端（`rtlsdr`，AD-047）

- **新后端** `backends/rtlsdr/`：`MRRC_RADIO_MODEL=rtlsdr` 后，主控制页把插在盒子上的
  RTL-SDR（RTL2832U）当电台用 —— 瀑布（850 bin）、S 表、调谐、模式/带宽、RX 音频。
  **只收**：`tx_gated` 恒真、PTT/TUNE 永远拒绝、`tx_audio_available=False`。
- `rtl.py`（ctypes → `librtlsdr.so.0`，十来个扁平函数，无 C shim）、`engine.py`（一个工作
  线程：`read_sync` → 8192 点 FFT → `sdr_dsp` 单通道解调 → 48 kHz PCM 队列；pre-AGC 通带
  功率做 S 表/静噪）、`audio.py`、`scope.py`（`keeps_running()→True`）、`backend.py`。
  SPAN = 采样率阶梯 0.96/1.44/1.92/2.4/2.88 MHz。模式 LSB/USB/CW-U/AM/FM/WFM。
- `model_connection("rtlsdr") = {"transport": "usb"}`：server / `/api/setup` / first_run /
  连接设置对话框把 usb 当「无串口无 host」；连接设置机型下拉新增 RTL-SDR。
- 打包：`librtlsdr0` 进 `packages.txt`；服务层与 `mrrc_update.sh` 写 `66-rtlsdr.rules`
  （0bda:2832/2838 0666）与 `mrrc-rtlsdr.conf`（blacklist DVB）；`libsdr_dsp.so` 的构建
  移出 `MRRC_SDR` 门（SDRplay 厂商栈仍被 `MRRC_SDR=off` 挡住）。
- `_diag_rtlsdr.py` 只读体检；`docs/rtlsdr_backend.md` 操作手册；SDD AD-047 / V3.52。
- 已知硬件限制（盒子 `w103d.vlsc.net` 的 FC0013）：增益不响应、tuner ≥13.5 MHz、
  direct sampling 未引出（160m–15m 只有噪底）。
```

`tests/README.md`：先跑一遍全量套件拿数字（步骤 9 的命令），把 `4999 tests across 227 test modules`
那一句改成新数字与新模块列表，并在 `## Overview` 里按现有风格加一段
`2026-12-26 RTL-SDR 后端新增 test_rtlsdr_*.py …`，末尾模块表补几行说明。

- [x] **步骤 9：跑文档一致性与全量套件**

```bash
venv/bin/python -m unittest tests.test_sdd_docs_consistency tests.test_release_artifacts tests.test_box_profiles tests.test_backend_factory -v
```

预期：全绿。若 `release_check` 报图表 marker 落后（新 V3.52 行使窗口变化），按
`.agents/skills/dual-platform-release/SKILL.md` 的说明只改 `SDD/diagrams/*.svg` 的
`<!-- diagram-version: V3.5x -->` 标记（"reviewed as of"，不动图），然后重跑
`venv/bin/python website/build_sdd.py`。

然后跑全量：

```bash
venv/bin/python -m unittest discover -s tests 2>&1 | tail -5
```

预期：全绿；记录总数写进 `tests/README.md`（步骤 8 的同一句）。

- [x] **步骤 10：Commit**

```bash
git add AGENTS.md SDD/08-architecture-decisions.md SDD/12-operational-model.md \
        SDD/14-version-history.md SDD/README.md docs/rtlsdr_backend.md \
        docs/DOCUMENT_INDEX.md website/sdd website/sdd.html website/zh/sdd.html \
        website/index.html website/zh/index.html tests/README.md CHANGELOG.md
git commit -m "docs(rtlsdr): AD-047 + SDD/12 环境变量 + 操作手册 + 测试计数 + 网站 SDD 页"
```

---

### Task 12: W103D 硬件部署与验收（ops；无离线测试）

**Files:**

- 修改：`docs/rtlsdr_backend.md`（§9 验收记录：日期 / 机器 / 结果）
- 盒子上：`/opt/mrrc_modern`（代码 + env + systemd），`openwebrx.service`（停用）

**前提**：Task 1–11 全部 commit；本机 SSH 可达 `w103d.vlsc.net`（cheenle，`sudo -n` 可用）。

- [x] **步骤 1：同步代码到盒子**

```bash
cd ~/HAM/hub/mrrc_modern
rsync -a --relative \
  ./backends/rtlsdr ./backends/__init__.py ./server.py ./config.py ./_diag_rtlsdr.py \
  ./static/index.html ./static/modules/connection_settings.js ./macos/first_run.py \
  ./packaging/common/packages.txt ./packaging/common/profiles/rtlsdr.env \
  ./docs/rtlsdr_backend.md --exclude '__pycache__' \
  w103d.vlsc.net:/opt/mrrc_modern/
ssh w103d.vlsc.net 'sudo chown -R mrrc:mrrc /opt/mrrc_modern/backends/rtlsdr /opt/mrrc_modern/backends/__init__.py /opt/mrrc_modern/server.py /opt/mrrc_modern/config.py /opt/mrrc_modern/_diag_rtlsdr.py /opt/mrrc_modern/macos/first_run.py /opt/mrrc_modern/static/index.html /opt/mrrc_modern/static/modules/connection_settings.js /opt/mrrc_modern/packaging/common /opt/mrrc_modern/docs/rtlsdr_backend.md'
```

- [x] **步骤 2：盒子上装包 + udev / 黑名单 / DSP 库**

```bash
ssh w103d.vlsc.net 'set -e
  sudo apt-get install -y librtlsdr0
  sudo tee /etc/udev/rules.d/66-rtlsdr.rules >/dev/null <<"RULE"
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2832", MODE:="0666"
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838", MODE:="0666"
RULE
  sudo tee /etc/modprobe.d/mrrc-rtlsdr.conf >/dev/null <<"MODS"
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2832_sdr
MODS
  sudo udevadm control --reload && sudo udevadm trigger
  ls -l /usr/local/lib/libsdr_dsp.so && ls -l /dev/bus/usb/001/*'
```

预期：`/dev/bus/usb/...` 上 `0bda:2832` 的节点是 `crw-rw-rw-`（udev 新规则生效）。
若节点仍是 `root plugdev 0660`，`sudo udevadm trigger --action=add` 或重插 dongle。

- [x] **步骤 3：停 OpenWebRX+，把盒子切到 `rtlsdr`**

```bash
ssh w103d.vlsc.net 'set -e
  sudo systemctl disable --now openwebrx
  sudo sed -i "s/^MRRC_RADIO_MODEL=.*/MRRC_RADIO_MODEL=rtlsdr/" /opt/mrrc_modern/env/mrrc.env
  grep -n "^MRRC_RADIO_MODEL" /opt/mrrc_modern/env/mrrc.env
  sudo systemctl restart mrrc-modern
  sleep 4
  sudo journalctl -u mrrc-modern --no-pager -n 40 | grep -E "RTLSDR|Radio model|Audio handler|Could not connect"'
```

预期看到（关键几行）：

- `Radio model: rtlsdr, USB SDR device: first device (no serial port)`
- `RTLSDR opened: RTL2832U FC0013 (FC0013), fs=2400000, gain=auto, center=14270000, direct_sampling=off`
- `Audio handler: RTLSRDAudioHandler（后端自带）`
- 没有 `Could not connect to radio`

- [x] **步骤 4：`_diag_rtlsdr.py` 体检并保存报告**

```bash
ssh w103d.vlsc.net 'sudo -u mrrc /opt/mrrc_modern/venv/bin/python /opt/mrrc_modern/_diag_rtlsdr.py'
```

预期（把输出粘贴进 `docs/rtlsdr_backend.md` §9）：

- 设备 `RTL2832U FC0013`，调谐器 `FC0013`，增益表 `[0, …, 197]`
- 采样率 2400000 `ok=True`
- `14270000 | ✓ | off | <负数> | <峰值>`；`7074000 | ✓ | on | ~-80 | 小`（直采噪底）
- `106040000 | ✓ | off | …`（FM 广播有台时 RMS 明显高于噪底）

- [x] **步骤 5：接口验收**

```bash
# 登录拿 cookie（口令在盒子 env 的 MRRC_WEB_PASSWORD）
ssh w103d.vlsc.net 'curl -sk -c /tmp/c.txt -X POST https://127.0.0.1:8888/api/login -H "Content-Type: application/json" -d "{\"password\": \"$(sudo grep ^MRRC_WEB_PASSWORD /opt/mrrc_modern/env/mrrc.env | cut -d= -f2)\"}" -o /dev/null -w "login=%{http_code}\n" ; curl -sk -b /tmp/c.txt https://127.0.0.1:8888/api/health | head -c 600; echo; rm -f /tmp/c.txt'
```

预期：`login=200`；`/api/health` 里 `connected`（或 `serial_connected`）为 true，`model` 为 `rtlsdr`，`tx_gated` 为 true。

浏览器打开 `https://w103d.vlsc.net:8888/`（或局域网 IP / 云入口）：

- 瀑布在动（850 bin，`/WSspectrum` 帧变化）
- 点 106.04 MHz（或从 20m 波段按钮进 14.27 MHz）→ 有底噪/台，音频播放器出声
- 改模式（USB → AM → WFM）、带宽、SPAN（2.4 → 1.44 MHz，瀑布轴变窄）都生效
- 按 PTT：被拒（显示 tx_gated 提示），`/api/health` 无 TX

- [x] **步骤 6：拔插恢复验证（可选但推荐）**

```bash
ssh w103d.vlsc.net 'lsusb | grep 0bda' # 记下 Bus/Dev
```

把 dongle 拔掉（或 `sudo sh -c 'echo 1 > /sys/bus/usb/devices/1-1.4/remove'` 需谨慎）：
预期日志 `RTLSDR read failed — marking disconnected`；插回后 `RTLSDR opened:` 再现、页面恢复。
（如果设备在 USB hub 上，确认路径后再操作；不做这一步不影响验收。）

- [x] **步骤 7：把验收结果写进手册并 commit**

在 `docs/rtlsdr_backend.md` 末尾加：

```markdown
## 9. 硬件验收记录

**2026-12-26，MRRC-BG1SB（w103d.vlsc.net），RTL2832U + FC0013（serial 77771111153705700），MRRC 3.x**

- 连接：启动日志 `RTLSDR opened … (FC0013), fs=2400000 …`；`/api/health` connected、model=rtlsdr、tx_gated=true
- 瀑布：`/WSspectrum` 1701 B 帧在动；106.04 MHz 有 FM 台峰
- 音频：`/WSaudioRX` 106.04 MHz WFM 可听；14.27 MHz USB 有底噪
- 控制：频率/模式/带宽/SPAN（2.4→1.44 MHz）/静噪/RF/AF 增益均生效
- RX-only：PTT/TUNE 被拒，无 TX 音频协商
- `_diag_rtlsdr.py` 报告：见下方粘贴
```

并把步骤 4 的 Markdown 报告贴在其后。

```bash
git add docs/rtlsdr_backend.md
git commit -m "docs(rtlsdr): W103D 硬件验收记录"
```
