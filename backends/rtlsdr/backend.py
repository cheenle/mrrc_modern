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
