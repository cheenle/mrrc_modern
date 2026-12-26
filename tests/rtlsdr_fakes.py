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
        self.read_sizes = []
        self._cancel = False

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

    def read_async(self, cb, ctx=None, buf_num=0, buf_len=0):
        """librtlsdr 的异步读：阻塞调用，直到 cancel_async；每块回调 cb。"""
        nbytes = int(buf_len) or 65536
        buf = (ctypes.c_ubyte * nbytes)()
        self._cancel = False
        while not self._cancel:
            got = self.read_sync(buf, nbytes)
            if got < 0:
                return -1
            cb(buf, got, ctx)
        return 0

    def cancel_async(self):
        self._cancel = True
        return 0

    def close(self):
        self.closed = True

    def read_sync(self, buf, nbytes):
        time.sleep(self.block_delay_s)
        self.reads += 1
        self.read_sizes.append(int(nbytes))
        if self.fail_after is not None and self.reads > self.fail_after:
            return -1
        # Real librtlsdr returns **unsigned 8-bit** I/Q pairs: 2 bytes per
        # complex sample, centred at 127.5 (the old int16 4-byte fake hid the
        # "read block_samples*4 as int16" bug that made RX audio half-rate,
        # 2026-12-26).
        n = int(nbytes) // 2
        t = (np.arange(n, dtype=np.float64) + self._phase) / self.fs
        self._phase += n
        z = 0.25 * np.exp(2j * np.pi * 1000.0 * t)
        # 一块小小的确定性噪声底：真实 RTL-SDR 总有噪声，而引擎的瀑布显示按
        # 每帧 p20 噪声底自适应；没有噪声时 p20 会贴到 FFT 泄漏底（-120 dB），
        # 合成纯音的旁瓣就会被整片拉亮（2026-12-26 回归里见过）。
        rng = np.random.default_rng(self.reads)
        z = z + rng.normal(0.0, 0.012, n) + 1j * rng.normal(0.0, 0.012, n)
        iq = np.empty(n * 2, dtype=np.uint8)
        iq[0::2] = np.clip(np.rint(127.5 + 127.5 * np.real(z)), 0, 255)
        iq[1::2] = np.clip(np.rint(127.5 + 127.5 * np.imag(z)), 0, 255)
        ctypes.memmove(buf, iq.tobytes(), int(nbytes))
        return int(nbytes)


def wait_for(pred, timeout: float = 3.0, step: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(step)
    return False
