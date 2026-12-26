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

#: rtlsdr_read_async callback: void (*)(unsigned char *buf, uint32_t len, void *ctx)
READ_ASYNC_CB = ctypes.CFUNCTYPE(None, ctypes.POINTER(ctypes.c_ubyte),
                                 ctypes.c_uint32, ctypes.c_void_p)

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
        self._async_cb = None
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
        lib.rtlsdr_read_async.argtypes = [ctypes.c_void_p, READ_ASYNC_CB,
                                          ctypes.c_void_p, ctypes.c_uint32,
                                          ctypes.c_uint32]
        lib.rtlsdr_read_async.restype = ctypes.c_int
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

    def read_async(self, callback, ctx=None, buf_num: int = 0,
                   buf_len: int = 0) -> int:
        """Start librtlsdr's own async reader (libusb thread); blocks until cancel.

        Why async: a Python thread around read_sync loses ~25 % of the stream to
        GIL handoff (measured W103D 2026-12-26: 33.5 reads/s with a 10 ms gap
        between 19.6 ms reads).  With read_async the USB transfers run on
        libusb's C thread and only one short Python callback per buffer runs.
        buf_len is in bytes of the uint8 I/Q stream (2 B per complex sample).
        Returns 0 on cancel, a negative error code otherwise.
        """
        cb = callback if isinstance(callback, READ_ASYNC_CB) else READ_ASYNC_CB(callback)
        self._async_cb = cb                  # keep the thunk alive while reading
        rc = int(self._lib.rtlsdr_read_async(
            self._dev, cb, ctx, ctypes.c_uint32(int(buf_num)),
            ctypes.c_uint32(int(buf_len))))
        return rc

    def cancel_async(self) -> int:
        """Stop a running read_async (call from another thread)."""
        if not (self._dev and self._dev.value):
            return 0
        try:
            return int(self._lib.rtlsdr_cancel_async(self._dev))
        except Exception:                    # noqa: BLE001
            return -1

    def close(self) -> None:
        if self._dev and self._dev.value:
            try:
                self._lib.rtlsdr_close(self._dev)
            except Exception:                # noqa: BLE001
                pass
            self._dev = ctypes.c_void_p()
