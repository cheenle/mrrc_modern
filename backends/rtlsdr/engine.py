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
#: 瀑布显示的自适应动态范围：噪声底（每帧第 20 百分位 dBFS/bin，慢速跟随）
#: 上 1 dB 起映射到 0，再向上 SPECTRUM_SPAN_DB 铺满 0..255。RTL-SDR 的绝对
#: dBFS 随增益/天线/波段漂移很大（同一根 dongle 安静频段 p10..p99 只差 ~7 dB），
#: 固定 dB 窗要么全亮要么全黑（2026-12-26 现场「没有频谱和瀑布」）。
SPECTRUM_SPAN_DB = 30.0
NOISE_FLOOR_ATTACK = 1.0        # 噪声底变低：立即跟随
NOISE_FLOOR_RELEASE = 0.05      # 变高：慢速跟随（~2 s 时间常数 @10 fps）
S_METER_MIN_DBM, S_METER_MAX_DBM = -140.0, -20.0
S_METER_DBFS_OFFSET = -20.0        # dBFS → dBm 的估计偏移（未校准）
PCM_QUEUE_MAX = 12                 # ~240 ms；丢旧保新
IQ_QUEUE_MAX = 32                  # reader→DSP 的 IQ 块队列（丢旧保新）
# Async read_async transfers: 64 KB = 32768 uint8 I/Q pairs (13.65 ms @ 2.4 MSPS);
# 4 URBs in flight bound the buffer latency at ~55 ms @ 2.4 MSPS.
IQ_XFER_BUFS = 4
IQ_XFER_BYTES = 65536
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
        # 设备读线程（只做阻塞的 read_sync）→ DSP 工作线程；读与解调必须分开：
        # 同线程里 read(20 ms) + demod(6 ms) 会把 IQ 流偷走 ~25%（W103D 实测
        # 15 ms 音频 / 20 ms tick，2026-12-26）。
        self._iq: "queue.Queue[bytes]" = queue.Queue(maxsize=IQ_QUEUE_MAX)
        self._reader: Optional[threading.Thread] = None
        self._reader_running = False
        self._reader_error = ""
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
        self._noise_db = None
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
        self._reader_error = ""
        self._drain_iq()
        self._reader_running = True
        self._reader = threading.Thread(target=self._reader_loop, name="rtlsdr-reader",
                                        daemon=True)
        self._reader.start()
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

    def _stop_reader(self, timeout: float = 2.0) -> None:
        """Stop the reader thread (cancel a blocking read_async first)."""
        self._reader_running = False
        r = self._reader
        if r is None or not r.is_alive():
            return
        dev = self._dev
        if dev is not None and hasattr(dev, "cancel_async"):
            try:
                dev.cancel_async()
            except Exception:                    # noqa: BLE001
                pass
        r.join(timeout=timeout)

    def stop(self) -> None:
        self._running = False
        self._stop_reader()
        self._reader = None
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=3.0)
            if t.is_alive():
                logger.warning("RTLSDR worker did not stop within 3 s")
                return
        self._thread = None
        self._connected = False
        self._publish_snapshot()

    # ── 线程：设备读线程 + DSP 工作线程 ─────────────────────────
    @staticmethod
    def _block_bytes(fs: int) -> int:
        """一个 20 ms 读块的字节数。

        librtlsdr 输出 **无符号 8 bit** I/Q 对：每个复样本 2 字节（不是 4）。
        read_sync 还要求字节数是 512 的倍数（W103D 实测非倍数当场返回 -1），
        所以向上取整：2.4 MSPS 的 20 ms = 96000 B → 96256 B（20.05 ms）。
        """
        samples = max(1, int(fs * BLOCK_MS / 1000))
        nbytes = samples * 2
        if nbytes % 512:
            nbytes += 512 - (nbytes % 512)
        return nbytes

    def _drain_iq(self) -> None:
        try:
            while True:
                self._iq.get_nowait()
        except queue.Empty:
            pass

    def _enqueue_iq(self, data: bytes) -> None:
        while self._reader_running:
            try:
                self._iq.put_nowait(data)
                return
            except queue.Full:
                # consumer fell behind: drop the oldest block, keep fresh
                try:
                    self._iq.get_nowait()
                except queue.Empty:
                    pass

    def _reader_loop(self) -> None:
        """设备读取 → 有界 IQ 队列（绝不在这里跑 DSP）。

        真设备走 librtlsdr 的 ``rtlsdr_read_async``：USB 传输在 libusb 的 C 线程
        里跑，每块只回调一次 Python（~14 ms 一块）。2026-12-26 实测：用 Python
        线程包 ``read_sync`` 会被 GIL 抢走 ~25%（两次读之间固定多出 ~10 ms），
        音频只有 15 ms / 20 ms tick；即使修好 uint8 格式，浏览器仍听到断续/无声。
        假设备（没有 read_async）退回同步读循环，测试仍可跑。
        """
        dev = self._dev
        if hasattr(dev, "read_async") and hasattr(dev, "cancel_async"):
            try:
                def _cb(buf, length, _ctx):
                    if not (self._running and self._reader_running):
                        return
                    self._enqueue_iq(ctypes.string_at(buf, int(length)))

                rc = dev.read_async(_cb, None, IQ_XFER_BUFS, IQ_XFER_BYTES)
                if rc != 0 and self._running and not self._reader_error:
                    self._reader_error = "device read failed (unplugged?)"
                    logger.warning("RTLSDR read_async ended with %s — marking disconnected", rc)
            except Exception as exc:             # noqa: BLE001
                self._reader_error = f"reader failed: {exc}"
                logger.exception("RTLSDR reader failed")
            finally:
                self._reader_running = False
            return
        # fallback (fakes / devices without async): blocking read_sync loop
        bufs: dict[int, object] = {}
        try:
            while self._running and self._reader_running:
                nbytes = self._block_bytes(int(self._fs))
                raw = bufs.get(nbytes)
                if raw is None:
                    raw = (ctypes.c_ubyte * nbytes)()
                    bufs[nbytes] = raw
                got = dev.read_sync(raw, nbytes)
                if got < 0:
                    self._reader_error = "device read failed (unplugged?)"
                    logger.warning("RTLSDR read failed — marking disconnected")
                    break
                if got == 0:
                    continue
                self._enqueue_iq(bytes(raw[:got]))
        except Exception as exc:                 # noqa: BLE001
            self._reader_error = f"reader failed: {exc}"
            logger.exception("RTLSDR reader failed")
        finally:
            self._reader_running = False

    def _worker(self) -> None:
        dev = self._dev
        try:
            next_spec = 0.0
            while self._running:
                self._drain_commands()
                if not self._running:
                    break
                try:
                    data = self._iq.get(timeout=0.05)
                except queue.Empty:
                    if not self._reader_running:
                        if self._reader_error:
                            self._last_error = self._reader_error
                        break
                    continue
                nsamp = len(data) // 2
                if nsamp <= 0:
                    continue
                u8 = np.frombuffer(data, dtype=np.uint8, count=nsamp * 2)
                # centre 128 -> 0, full scale 127 -> 32512 (fits int16);
                # the shared Channelizer expects int16 interleaved I/Q /32768.
                iq = (u8.astype(np.int16) - 128) * 256
                now = time.monotonic()
                if now >= next_spec:
                    next_spec = now + SPECTRUM_EVERY_S
                    self._update_spectrum(iq)
                self._demod(iq)
        except Exception as exc:                 # noqa: BLE001
            self._last_error = f"worker failed: {exc}"
            logger.exception("RTLSDR worker failed")
        finally:
            if self._reader is not threading.current_thread():
                self._stop_reader(timeout=1.5)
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
        self._drain_iq()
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
        self._drain_iq()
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
        # int16 满幅 = 32768 → 必须先归一化到 ±1，否则 power 比 dBFS 高 ~90 dB，
        # 每个 bin 都越过 DB_CEIL 被钳成 255（2026-12-26 现场：瀑布一色、FFT 线
        # 贴顶边，看起来「没有频谱和瀑布」；S 表也恒 255）。
        z = iq[:FFT_N * 2].astype(np.float32) / 32768.0
        z = z[0::2] + 1j * z[1::2]
        z *= self._window
        spec = np.fft.fftshift(np.fft.fft(z))
        power = (spec.real ** 2 + spec.imag ** 2) / float(FFT_N * FFT_N)
        # 850 bin：按等宽边界分组求**平均功率**再转 dB——直接平均 dB 会把
        # 组内只有一两个 bin 的窄信号拉暗（组宽 ~9.6 个 bin）。
        edges = np.linspace(0, FFT_N, SPEC_BINS + 1).astype(int)
        counts = np.diff(edges)
        group_power = np.add.reduceat(power, edges[:-1]) / counts
        bins_db = 10.0 * np.log10(group_power + 1e-12)
        # 自适应显示窗：噪声底（第 20 百分位）慢速跟随；上面 SPECTRUM_SPAN_DB
        # 铺满 0..255（与界面默认 floor=5 / ceil=220 的滑块刻度对得上）。
        p20 = float(np.percentile(bins_db, 20))
        if self._noise_db is None or p20 < self._noise_db:
            self._noise_db = p20
        else:
            self._noise_db += (p20 - self._noise_db) * NOISE_FLOOR_RELEASE
        floor = self._noise_db + 1.0
        ceil = floor + SPECTRUM_SPAN_DB
        norm = np.clip((bins_db - floor) / (ceil - floor), 0.0, 1.0)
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
