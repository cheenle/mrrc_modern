"""SunSDR2 DX — single-asyncio UDP device engine (native backend, Task 3).

One asyncio engine owns the whole device session, replacing the reference
project's split of UDP work across ``sunmrrc/server.py`` globals, a
blocking-socket keep-alive thread and a ``time.sleep()`` TX pacer thread:

- BOTH UDP sockets (control 50001, IQ 50002) are bound before the boot
  sequence is sent — a failed second bind cleans up the half-open first
  socket and ``start()`` returns False with a clear log.  Empty host is
  refused the same way.  ``start()`` is idempotent; ``stop()`` repeatable.
- The captured boot sequence comes from Task 1's
  :func:`backends.sunsdr.protocol.build_boot_sequence`, paced at
  ``boot_spacing_s`` (30 ms in production, 0 in tests).
- A 0.5 s control heartbeat (0x0018) and an 0xFFFE IQ keep-alive run as
  plain asyncio tasks — they never touch the DSP, so a busy demodulator
  can delay them by a scheduling quantum at worst, never stall them
  structurally.  Both share one stream counter with the TX pacer; every
  increment is masked ``& 0xFFFFFFFF`` (PROTOCOL.md §17.2, and the
  counter resets to 0x04B0 at each PTT assert, as the real client does).
- RX: stream datagrams go through Task 1's :func:`parse_rx_packet`; IQ
  blocks are demodulated in-loop by Task 2's :class:`AudioDemodulator`
  (200-sample packets are small-vector work) into a bounded deque of 48 kHz
  int16 audio that stays alive with zero consumers — spectrum clients,
  recorders and FT8 taps are consumers, not lifelines.  The newest
  ``SPECTRUM_FFT_SIZE`` IQ samples are retained for the scope adapter;
  0x1F00 power telemetry is stored + broadcast; 0x1F01 confirms
  ``ptt_confirmed``; anything malformed is counted and dropped.
- TX: :meth:`feed_tx_audio` runs Task 2's :class:`TXModulator` and pushes
  1200-byte payloads into a bounded queue (full → drop oldest, counted).
  A dedicated pacer task writes 0xFFFD packets at
  ``IQ_SAMPLES_PER_PACKET / (sample_rate / 2)`` s — the measured device
  fact from PROTOCOL.md §17.3 is TX = RX / 2, so the pace follows the RX
  rate and the modulator is rebuilt when the rate changes.  An underrun
  emits one zero-IQ packet and is counted; a popped payload is never sent
  twice.  ``stop_tx()`` is immediate by default, or a bounded graceful
  drain of the queued audio.
- Control ordering mirrors ExpertSDR3: legacy ``set_frequency`` → RX_FREQ,
  TX_FREQ, DRIVE (QSY re-sends the current drive), while SEC sends RX/TX
  through the common wrapped runtime path; ``set_ptt(True)`` →
  DRIVE then PTT1; ``set_ptt(False)`` clears the request state and sends
  PTT0 with no blocking read-back, and works even if the DSP path or the
  transport is broken.  ``stop()`` sends the PTT release BEFORE closing
  the transports and does all of that before its first ``await``, so a
  cancelled ``stop()`` cannot skip the release.
- Sample rate: only protocol-defined legacy/MCU 97 rates are accepted; a
  switch is refused while TX is active and otherwise rebuilds the demodulator +
  modulator inside a controlled single-flight re-boot.  Stream-recovery
  re-boots are rate-limited and can never overlap.

No imports from ``server``/``radio_state`` — the optional ``on_event``
callback is the only outward channel.
"""
from __future__ import annotations

import asyncio
import collections
import logging
import os
import socket
import struct
import time
from typing import Callable, Optional, Union

import numpy as np

from .dsp import (
    AUDIO_RATE,
    SPECTRUM_FFT_SIZE,
    AudioDemodulator,
    TXModulator,
    iq_to_spectrum,
)
from .protocol import (
    MAGIC,
    CmdID,
    IQ_PAYLOAD_BYTES,
    IQ_SAMPLES_PER_PACKET,
    IQ_SUBTYPE,
    HW_INIT_RATE_INDEX,
    SAMPLE_RATES,
    STREAM_COUNTER_START,
    STREAM_COUNTER_STEP,
    build_boot_sequence,
    build_drive,
    build_packet,
    build_ptt,
    build_rx_frequency,
    build_tx_frequency,
    drive_byte,
    iq_payload_of,
    parse_rx_packet,
    parse_sec_sensors,
    unpack_iq_24bit,
)
from . import sec, sec_boot
from . import discovery

logger = logging.getLogger(__name__)

#: SEC（MCU 97 受保护通道）用的产品码，同时也是握手帧头里的 magic（u16 LE）。
SEC_PRODUCT = 0xFF32
SEC_PREFERRED_IF_HZ = 24_100.0
# MCU 97 pulls one 200-sample IQ frame every 1/240 s via 0x0041.  The 1.x
# 60-packet prime (250 ms) exceeds what a low-water-mark producer (CQ / FT8,
# <= 4 frames = 80 ms) will ever queue, deadlocking the call at 0 W; 4 packets
# (~17 ms) covers LAN jitter without adding audible voice delay.
SEC_TX_PRIME_PACKETS = 4
SEC_TX_REPRIME_PACKETS = 2
SEC_TX_AUXILIARY_BYTES = 400
SEC_PTT_CONFIRM_TIMEOUT_S = 0.100
# 0x0018 sensors stream at 50 Hz; latest_telemetry is updated every frame,
# but the UI broadcast callback is rate-limited so meters don't flood WS.
TELEMETRY_EVENT_INTERVAL_S = 0.2

DEFAULT_FREQ_HZ = 7_074_000.0
DEFAULT_DRIVE_PCT = 100
BOOT_SPACING_S = 0.06            # inter-packet spacing measured in the capture
# TX stream sub-type (PROTOCOL.md §17.2).  Task 1's protocol module only
# needed the RX sub-types; the TX frame header lives here at the send site.
TX_SUBTYPE = 0xFFFD
TX_FLAGS = 0x0102                # stream data frames (keep-alive uses 0x0001)
KEEPALIVE_FLAGS = 0x0001
DEFAULT_TX_QUEUE_MAX = 600       # ~3 s of audio at 195 pkt/s

# RX mode -> TX modulation.  DIGI-U is USB for transmit (FT8 and every
# other sound-card data mode); CW/AM/FM have no verified keying/modulator
# on this backend yet, so they are BLOCKED rather than silently inheriting
# the previous sideband (see _apply_tx_mode / set_ptt).
_TX_MODE_FOR_RX = {"USB": "USB", "LSB": "LSB", "DIGI": "USB"}


def _rate_key(rate: Union[str, int]) -> str:
    """Normalize a rate key (``"78k"``) or Hz (78125) to a protocol key."""
    if isinstance(rate, str):
        if rate in SAMPLE_RATES:
            return rate
        raise ValueError(
            f"unknown IQ sample rate {rate!r}; one of {sorted(SAMPLE_RATES)}")
    for key, hz in SAMPLE_RATES.items():
        if hz == rate:
            return key
    raise ValueError(
        f"unknown IQ sample rate {rate!r}; one of "
        f"{sorted(SAMPLE_RATES.values())}")


class _EngineDatagramProtocol(asyncio.DatagramProtocol):
    """Thin asyncio.Protocol that funnels datagrams into the engine."""

    def __init__(self, engine: "SunSDREngine", which: str):
        self._engine = engine
        self._which = which

    def datagram_received(self, data: bytes, addr):
        self._engine._on_datagram(self._which, data, addr)

    #: 同一类 UDP 错误最多每 30 秒报一次（掉线时 ICMP/ENETDOWN 每发一个包
    #: 都会回调一次，2026-12-09 一天刷了 1278 行，支持包全是噪音）。
    _ERR_REPEAT_S = 30.0

    def error_received(self, exc):
        eng = self._engine
        now = time.monotonic()
        key = (self._which, type(exc).__name__, str(exc))
        last = getattr(eng, "_udp_err_last", None) or {}
        if now - last.get(key, 0.0) < self._ERR_REPEAT_S:
            eng._udp_err_suppressed = getattr(eng, "_udp_err_suppressed", 0) + 1
            return
        suppressed = getattr(eng, "_udp_err_suppressed", 0)
        eng._udp_err_suppressed = 0
        last[key] = now
        eng._udp_err_last = last
        extra = f" (+{suppressed} 条同类已折叠)" if suppressed else ""
        logger.warning("SunSDR engine: UDP error on %s socket: %s%s",
                       self._which, exc, extra)

    def connection_lost(self, exc):
        if exc is not None:
            logger.warning("SunSDR engine: %s socket closed: %s",
                           self._which, exc)


def _upsample2_24bit(payload: bytes) -> bytes:
    """48 kHz 24-bit I/Q -> 96 kHz 24-bit I/Q（线性插值，样本数 ×2）。

    0x0040 那条流的帧长与速率换算出来正好是 96 kHz × 24-bit（288 kB/s），
    而我们的调制器跑在 48 kHz；不升采样的话电台会按半速播放，听感是一片噪音。
    """
    n = len(payload) // 6
    if n == 0:
        return payload
    src = memoryview(payload)
    out = bytearray((n * 2) * 6)
    for k in range(n * 2):
        a = min(n - 1, k // 2)
        b = min(n - 1, a + 1)
        # 偶数点取原值，奇数点取相邻平均 —— 频响足够做 A/B 验证
        if k % 2 == 0:
            src_off = a * 6
            out[k * 6:k * 6 + 6] = payload[src_off:src_off + 6]
        else:
            for c in range(6):
                out[k * 6 + c] = (src[a * 6 + c] + src[b * 6 + c]) // 2
    return bytes(out)


class SunSDREngine:
    """Single-asyncio UDP engine for one SunSDR2 DX device session."""

    def __init__(self, host: str, local_host: str = "",
                 control_port: int = 50001, iq_port: int = 50002,
                 sample_rate: Union[str, int] = 78125,
                 heartbeat_s: float = 0.5, *,
                 bind_control_port: Optional[int] = None,
                 bind_iq_port: Optional[int] = None,
                 boot_spacing_s: float = BOOT_SPACING_S,
                 tx_queue_max: int = DEFAULT_TX_QUEUE_MAX,
                 tx_interval_s: Optional[float] = None,
                 tx_prime_packets: int = 60,
                 tx_reprime_packets: int = 8,
                 recovery_idle_s: float = 10.0,
                 recovery_cooldown_s: float = 5.0,
                 rx_audio_max: int = 1024,
                 rx_demod_block: int = 3125,
                 sent_log_max: int = 512,
                 ptt_release_retries: int = 2,
                 ptt_release_retry_s: float = 0.25,
                 ptt_confirm_timeout_s: Optional[float] = None,
                 ptt_confirm_retries: int = 1,
                 use_dsp_worker: bool = False,
                 on_event: Optional[Callable[[str, dict], None]] = None):
        self.host = str(host).strip() if host else ""
        # "auto" = 自己找电台：先发厂家的发现广播，再按 MAC 查 ARP。
        # 2026-12-09：同一台 DX 一个下午换了三个地址（.16.200 → .1.52 → .1.53），
        # 每次换地址都表现为「启动失败」。
        # 只有显式的 "auto" 才去发现：留空是要被拒绝的（既有契约与测试）。
        self.auto_host = self.host.lower() == "auto"
        self.auto_mac = os.getenv("MRRC_SUNSDR_MAC", "").strip()
        self.auto_serial = 0
        _serial_raw = os.getenv("MRRC_SUNSDR_SERIAL", "") or ""
        try:
            self.auto_serial = int(_serial_raw, 16)
        except ValueError:
            self.auto_serial = 0
        self.local_host = local_host
        self.control_port = int(control_port)
        self.iq_port = int(iq_port)
        # Bind ports default to the well-known device ports (production:
        # this host talks FROM 50001/50002 like ExpertSDR3); tests pass 0
        # for ephemeral binds and learn the real ports from sockname.
        self.bind_control_port = (self.control_port if bind_control_port is None
                                  else int(bind_control_port))
        self.bind_iq_port = (self.iq_port if bind_iq_port is None
                             else int(bind_iq_port))
        self.heartbeat_s = float(heartbeat_s)
        self.boot_spacing_s = float(boot_spacing_s)
        self.recovery_idle_s = float(recovery_idle_s)
        self.recovery_cooldown_s = float(recovery_cooldown_s)
        self.tx_queue_max = int(tx_queue_max)
        self.tx_prime_packets = max(1, int(tx_prime_packets))
        self.tx_reprime_packets = max(1, int(tx_reprime_packets))
        self._tx_interval_override = (None if tx_interval_s is None
                                      else float(tx_interval_s))
        # Bounded, epoch-guarded retry for a failed PTT release: a lost
        # PTT0 is a safety defect, but the release itself must never block.
        self.ptt_release_retries = max(0, int(ptt_release_retries))
        self.ptt_release_retry_s = float(ptt_release_retry_s)
        # Legacy confirms through 0x1F01; SEC confirms through its 0x0010 ACK.
        # ExpertSDR3's writeRetry uses 100 ms.  Keep the legacy 2 s field value,
        # but do not make a SEC operator wait 2 s for the first audio packet.
        default_ptt_confirm_s = SEC_PTT_CONFIRM_TIMEOUT_S if self._sec_mode() else 2.0
        self.ptt_confirm_timeout_s = max(0.0, float(
            ptt_confirm_timeout_s if ptt_confirm_timeout_s is not None
            else default_ptt_confirm_s))
        self.ptt_confirm_retries = max(0, int(ptt_confirm_retries))
        self.on_event = on_event
        # Optional DSP subprocess (dsp_worker.py): the demodulate + unpack +
        # spectrum chain runs on a second core.  The local demodulator stays
        # as the state mirror (setters apply to both); _handle_iq is only
        # used on the in-process path.
        self._use_dsp_worker = bool(use_dsp_worker)
        self._dsp_worker = None
        self._worker_smeter: Optional[float] = None

        self._rate_key = _rate_key(sample_rate)
        self._freq = DEFAULT_FREQ_HZ
        self._drive_pct = DEFAULT_DRIVE_PCT
        # Boot-phase drive byte: capture-verified 0xDC until the operator
        # sets a drive, then the current byte so re-boots preserve it.
        self._boot_drive_byte = 0xDC

        self.demodulator = AudioDemodulator(sample_rate=self.sample_rate)
        self.tx_modulator = self._new_tx_modulator()
        # None = TX allowed for the current RX mode; otherwise the RX mode
        # whose transmit path is not verified (AM/FM/CW).
        self._tx_blocked_mode: Optional[str] = None
        self._apply_tx_mode()

        # RX output: bounded deque of int16-le 48 kHz blocks, always fed.
        self.rx_audio: "collections.deque[bytes]" = collections.deque(
            maxlen=int(rx_audio_max))
        # The demodulator's streaming resampler has a one-time group delay
        # of a few hundred samples, so a bare 200-sample device packet
        # yields no audio; assemble this many IQ samples per demod call
        # (~40 ms at 78k — Task 2's chunked invariance covers the seams).
        self.rx_demod_block = max(200, int(rx_demod_block))
        self._rx_buf = np.empty(
            self.rx_demod_block + IQ_SAMPLES_PER_PACKET, dtype=np.complex64)
        self._rx_len = 0
        # IQ batch buffer: raw 24-bit payloads accumulate here and decode in
        # ~20 ms batches instead of once per 200-sample packet.  Per-packet
        # numpy call overhead dominated the RX path at 96 kHz+ (480 pkt/s ×
        # ~470 us unpack on the jz02v10's Cortex-A53; one 1920-sample decode
        # costs roughly the same as one 200-sample decode).
        self._iq_raw = bytearray()
        self._iq_batch_bytes = self._batch_bytes()
        self._spec_iq = np.zeros(SPECTRUM_FFT_SIZE, dtype=np.complex64)
        self._spec_head = 0
        self._spec_count = 0
        self.latest_telemetry: Optional[dict] = None

        # State flags.
        self.ptt_requested = False
        self.ptt_confirmed = False
        self.att_preamp = 2                       # 0dB bypass

        # Counters / observability.
        self.sent_packets = 0
        self.sent_bytes = 0
        self.recv_packets = 0
        self.recv_bytes = 0
        self.bad_packets = 0
        self.tx_drops = 0
        self.rx_drops = 0
        self.underruns = 0
        self.dsp_errors = 0
        self.sent_log: "collections.deque[tuple]" = collections.deque(
            maxlen=int(sent_log_max))
        self.sent_log_max = int(sent_log_max)

        # PTT release retry bookkeeping: a generation counter bumped on
        # every PTT operation so a stale retry can never overwrite a newer
        # key-up/key-down decision.
        self._ptt_epoch = 0
        self._ptt_release_task: Optional[asyncio.Task] = None
        self._ptt_confirm_task: Optional[asyncio.Task] = None
        self._ptt_confirm_deadline: Optional[float] = None
        self._ptt_confirm_attempts = 0

        # Resolved remote sockaddrs (host -> numeric at start(); the loop
        # never re-resolves per packet).  Each entry is (family, sockaddr).
        self._ctrl_target: Optional[tuple] = None
        self._iq_target: Optional[tuple] = None

        # Transport / task handles (None until start()).
        self._ctrl_transport: Optional[asyncio.DatagramTransport] = None
        self._iq_transport: Optional[asyncio.DatagramTransport] = None
        # MCU 97 (2.0) requires start_data_t.tx_port != rx_port: it runs a
        # dedicated TX request loop (410 B 0x0041 polls) on that socket only.
        self._tx_transport: Optional[asyncio.DatagramTransport] = None
        try:
            self.bind_tx_port = int(os.getenv("MRRC_SUNSDR_TX_PORT", "50003"))
        except ValueError:
            self.bind_tx_port = 50003
        self._tasks: list = []
        self._started = False
        self._stream_counter = STREAM_COUNTER_START
        self._last_iq_ts = 0.0
        import os as _os
        try:
            self._if_offset = float(_os.getenv("MRRC_SUNSDR_IF_OFFSET", "30500"))
        except ValueError:
            self._if_offset = 30500.0
        try:
            self._iq_gain = float(_os.getenv("MRRC_SUNSDR_IQ_GAIN", "2000"))
        except ValueError:
            self._iq_gain = 2000.0
        # DDS 的 IF 与解调的 IF 必须是同一个数，否则解调搬移不到信号上
        # （实测：DDS 用 65249、解调用默认 30500，差 35 kHz → 只有噪声）。
        if getattr(self, "demodulator", None) is not None:
            self.demodulator.if_offset_hz = self._if_offset
        self._dds_freq = self._freq + self._if_offset
        # 外差窗口：LO（0x0005）与 VFO（0x000F）是两条独立的绝对频率。
        # 厂商 FrequencyControl::setVfo 的判据是 0.4 × 采样率。
        self._lo_freq = float(self._freq)
        # 天线端口（1 = ANT1，2 = ANT2）；SunSDR2 DX 只有两个口。
        self._rx_ant = 1
        self._tx_ant = 1
        self._last_boot_ts = 0.0
        self._last_reboot_ts: Optional[float] = None

        # TX side.
        self._tx_queue: "collections.deque[bytes]" = collections.deque()
        self._tx_stop = asyncio.Event()
        self._tx_drain = False
        self._tx_pacer_task: Optional[asyncio.Task] = None
        self._tx_session_active = False
        self._tx_primed = False
        self._tx_prime_target = self._initial_prime_target()
        self.tx_priming_packets = 0
        self.tx_reprime_count = 0

        self._start_lock = asyncio.Lock()
        self._boot_lock = asyncio.Lock()
        self._wdsp_prepare_lock = asyncio.Lock()

    # ── simple state ─────────────────────────────────────────────

    @property
    def connected(self) -> bool:
        return self._started

    @property
    def sample_rate(self) -> int:
        return SAMPLE_RATES[self._rate_key]

    @property
    def lo_freq(self) -> float:
        """Local-oscillator (DDS) frequency — the centre of the IQ window."""
        return float(self._lo_freq)

    @property
    def freq(self) -> float:
        return self._freq

    @property
    def tx_interval(self) -> float:
        """Seconds per 200-sample TX packet: 200 / (RX rate / 2)."""
        if self._tx_interval_override is not None:
            return self._tx_interval_override
        return (IQ_PAYLOAD_BYTES // 6) / (self.sample_rate / 2.0)

    @property
    def tx_active(self) -> bool:
        task = self._tx_pacer_task
        return task is not None and not task.done()

    @property
    def s_meter(self) -> Optional[float]:
        if self._dsp_worker is not None:
            return self._worker_smeter
        return self.demodulator.get_s_meter()

    @property
    def drive_pct(self) -> float:
        """Current DRIVE setting (percent), mirrored on every set."""
        return self._drive_pct

    @property
    def agc_mode(self) -> int:
        """Current demodulator AGC mode (0=OFF, 1=LONG, 2=SLOW, 3=MED, 4=FAST)."""
        return int(self.demodulator._agc_mode)

    @property
    def latest_iq(self) -> np.ndarray:
        """Newest IQ samples retained for the spectrum adapter."""
        return self._spec_ordered()

    def _spec_ordered(self) -> np.ndarray:
        """Ring contents in chronological order (oldest -> newest)."""
        if self._spec_count < SPECTRUM_FFT_SIZE:
            return self._spec_iq[:self._spec_count]
        if self._spec_head == 0:
            return self._spec_iq
        return np.concatenate(
            [self._spec_iq[self._spec_head:], self._spec_iq[:self._spec_head]])

    def get_spectrum(self, bins: int = 850) -> list:
        # The browser's CENTER mode and click-to-tune treat the returned frame
        # as VFO-centred, so its shift must match the demodulator's configured IF.
        # 外差窗口：图以 **LO** 居中，VFO 的偏移由前端用
        # (vfo - scope_start_freq) 画成红线，不再把整幅图平移。
        return iq_to_spectrum(self._spec_ordered(), self.sample_rate,
                              bins=bins, if_shift_hz=0.0)

    async def get_spectrum_async(self, bins: int = 850) -> list:
        """Spectrum from the DSP worker when active, else computed locally."""
        if self._dsp_worker is not None:
            return await self._dsp_worker.request_spectrum(bins)
        return self.get_spectrum(bins)

    def _new_tx_modulator(self) -> TXModulator:
        # Device fact (PROTOCOL.md §17.3): TX IQ runs at HALF the RX rate.
        return TXModulator(input_rate=AUDIO_RATE,
                           iq_rate=self.sample_rate / 2.0)

    def _next_stream_counter(self) -> int:
        """Shared 0xFFFD/0xFFFE counter; uint32 on the wire (see Task 1)."""
        self._stream_counter = (self._stream_counter
                                + STREAM_COUNTER_STEP) & 0xFFFFFFFF
        return self._stream_counter

    # ── lifecycle ────────────────────────────────────────────────

    async def start(self) -> bool:
        """Bind control + IQ sockets, boot the device, start housekeeping.

        Idempotent: a second call returns True without re-binding or
        re-booting.  Returns False (with a clear log and no leaked
        sockets) when the host is empty or a bind fails.
        """
        async with self._start_lock:
            if self._started:
                return True
            if self.auto_host:
                dev = await asyncio.to_thread(
                    discovery.discover, self.auto_mac,
                    prefer_serial=self.auto_serial)
                if dev is None:
                    logger.error(
                        "SunSDR engine: no device found — set MRRC_SUNSDR_HOST "
                        "to the radio's address, or MRRC_SUNSDR_MAC to its MAC "
                        "so the backend can look it up after a DHCP change")
                    return False
                self.host = dev.ip
                logger.info(
                    "SunSDR engine: discovered device at %s (via %s%s)",
                    dev.ip, dev.source,
                    f", serial {dev.serial_hex}" if dev.serial else "")
            if not self.host:
                logger.error(
                    "SunSDR engine: no device host configured — set the "
                    "radio's address before start()")
                return False
            if self._ctrl_target is None or self._iq_target is None:
                try:
                    self._ctrl_target = await self._resolve(
                        self.control_port)
                    self._iq_target = await self._resolve(self.iq_port)
                except OSError as e:
                    logger.error(
                        "SunSDR engine: cannot resolve device host %r — %s",
                        self.host, e)
                    self._close_transports()
                    return False
            if self._ctrl_transport is None:
                try:
                    self._ctrl_transport = await self._bind_udp(
                        "control", self.bind_control_port,
                        self._ctrl_target[0])
                except OSError as e:
                    logger.error(
                        "SunSDR engine: cannot bind control UDP %s:%s — %s",
                        self.local_host or "*", self.bind_control_port, e)
                    self._close_transports()
                    return False
            if self._iq_transport is None:
                try:
                    self._iq_transport = await self._bind_udp(
                        "iq", self.bind_iq_port, self._iq_target[0])
                except OSError as e:
                    logger.error(
                        "SunSDR engine: cannot bind IQ UDP %s:%s — %s; "
                        "aborting start and releasing the control socket",
                        self.local_host or "*", self.bind_iq_port, e)
                    self._close_transports()
                    return False
            if self._sec_mode() and self._tx_transport is None:
                try:
                    self._tx_transport = await self._bind_udp(
                        "tx", self.bind_tx_port, self._ctrl_target[0])
                except OSError as e:
                    logger.error(
                        "SunSDR engine: cannot bind TX UDP %s:%s — %s",
                        self.local_host or "*", self.bind_tx_port, e)
                    self._close_transports()
                    return False
            try:
                # Serialize the boot against control writes (QSY/drive/PTT
                # take the same lock) so a paced boot can never interleave
                # with a multi-packet control sequence.
                async with self._boot_lock:
                    await self._send_boot()
            except asyncio.CancelledError:
                self._close_transports()
                raise
            except Exception:
                logger.exception("SunSDR engine: boot sequence failed")
                self._close_transports()
                return False
            self._last_iq_ts = time.monotonic()
            self._started = True
            self._tasks = [
                asyncio.create_task(self._heartbeat_loop(),
                                    name="sunsdr-heartbeat"),
                asyncio.create_task(self._keepalive_loop(),
                                    name="sunsdr-keepalive"),
            ]
            self._emit("connected", {})
            if self._use_dsp_worker:
                await self._start_dsp_worker()
            logger.info("SunSDR engine: started (device %s, rate %s)",
                        self.host, self._rate_key)
            return True

    async def _start_dsp_worker(self) -> None:
        """Spawn the DSP subprocess (optional; see dsp_worker.py).

        A failed spawn is not fatal: the engine stays on its in-process
        demodulator (one warning), so the radio keeps working either way.
        """
        from .dsp_worker import DspWorkerClient
        d = self.demodulator
        client = DspWorkerClient(
            on_audio=self._on_worker_audio,
            on_smeter=self._on_worker_smeter,
            log=logger.warning,
        )
        if not await client.start():
            logger.warning(
                "SunSDR engine: DSP worker failed to start — staying in-process")
            return
        client.send_rate(float(self.sample_rate))
        client.send_mode(d.mode)
        client.send_filter(d._bp_low, d._bp_high)
        client.send_agc(d._agc_mode)
        client.send_if_offset(float(d.if_offset_hz))
        client.send_block(self.rx_demod_block)
        self._dsp_worker = client
        logger.info("SunSDR engine: DSP worker started (pid %s)", client.pid)

    def _on_worker_audio(self, pcm: bytes) -> None:
        if len(self.rx_audio) == self.rx_audio.maxlen:
            self.rx_drops += 1
        self.rx_audio.append(pcm)

    def _on_worker_smeter(self, db: Optional[float]) -> None:
        self._worker_smeter = db

    async def stop(self) -> None:
        """Idempotent stop.  Releases PTT before closing the transports.

        Everything safety-relevant happens before the first ``await``:
        transport sendto/cancel/close are synchronous, so even a cancelled
        ``stop()`` cannot skip the PTT release or leave a socket open.
        """
        if (not self._started
                and self._ctrl_transport is None
                and self._iq_transport is None):
            return
        self._started = False
        self._tx_session_active = False
        self._ptt_confirm_deadline = None
        self._ptt_confirm_attempts = 0
        tasks = list(self._tasks)
        self._tasks.clear()
        confirm_task = self._ptt_confirm_task
        self._ptt_confirm_task = None
        if confirm_task is not None:
            tasks.append(confirm_task)
        tx_task = self._tx_pacer_task
        self._tx_pacer_task = None
        if tx_task is not None:
            tasks.append(tx_task)
        retry_task = self._ptt_release_task
        self._ptt_release_task = None
        if retry_task is not None:
            tasks.append(retry_task)
        # A pending release retry means an earlier PTT0 failed; the state
        # flags are already cleared, so without this the release would be
        # skipped and the retry cancelled with the socket — the device's
        # last chance to be un-keyed lives in this final synchronous send.
        release_retry_pending = (retry_task is not None
                                 and not retry_task.done())
        try:
            if (self.ptt_requested or self.ptt_confirmed
                    or release_retry_pending):
                try:
                    if self._sec_mode():
                        self._send_runtime_cmd(0x0010, b"\x00")
                    else:
                        self._send_control(self._ptt_frame(False))
                except Exception as e:
                    logger.warning("SunSDR engine: PTT release failed: %s", e)
            self.ptt_requested = False
            self.ptt_confirmed = False
            # stopIQ = 0x0001 (Cmd<start_data_t>) + 10 zero bytes; in SEC mode
            # Link::execute wraps it in the 0x0002 envelope like every cmd <= 0x3F.
            try:
                if self._sec_mode():
                    self._send_runtime_cmd(0x0001, b"\x00" * 10)
                    # HardwareSunSDR2dx::close() (0x5d488): 0x001D Cmd<u8>=0
                    # closes the operator session so the next client can handshake.
                    self._send_runtime_cmd(0x001D, b"\x00")
                else:
                    self._send_control(sec_boot.inner_frame(0x0001, b"\x00" * 10))
            except Exception as e:
                logger.debug("SunSDR engine: stopIQ send failed: %s", e)
            self._tx_stop.set()
            self._tx_queue.clear()
            for t in tasks:
                t.cancel()
        finally:
            self._close_transports()
            self._emit("disconnected", {})
        # Let the cancelled tasks settle; if WE are cancelled here the
        # transports are already closed and the tasks will die with the loop.
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        worker, self._dsp_worker = self._dsp_worker, None
        if worker is not None:
            try:
                await worker.close()
            except Exception:                          # noqa: BLE001
                pass

    async def _resolve(self, port: int) -> tuple:
        """Resolve the device host ONCE (getaddrinfo) and keep the numeric
        sockaddr — per-packet hostname sendto would re-run DNS inside the
        event loop for every datagram (and could stall a PTT0)."""
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(self.host, port,
                                       type=socket.SOCK_DGRAM)
        if not infos:
            raise OSError(f"no UDP address for {self.host!r}:{port}")
        family, _, _, _, sockaddr = infos[0]
        return family, sockaddr

    async def _bind_udp(self, which: str, port: int, family: int):
        loop = asyncio.get_running_loop()
        # Deliberately NO SO_REUSEADDR: on Linux it would let a second
        # instance double-bind 50001/50002 and silently steal the stream.
        sock = socket.socket(family, socket.SOCK_DGRAM)
        try:
            sock.setblocking(False)
            sock.bind((self.local_host, port))
            transport, _ = await loop.create_datagram_endpoint(
                lambda: _EngineDatagramProtocol(self, which), sock=sock)
        except BaseException:
            sock.close()
            raise
        bound = transport.get_extra_info("sockname")
        logger.info("SunSDR engine: %s UDP bound on %s:%s",
                    which, bound[0], bound[1])
        return transport

    def _close_transports(self):
        for t in (self._ctrl_transport, self._iq_transport, self._tx_transport):
            if t is not None:
                try:
                    t.close()
                except Exception:
                    pass
        self._ctrl_transport = None
        self._iq_transport = None
        self._tx_transport = None

    async def _send_boot(self):
        """The captured boot sequence, paced.  Caller holds _boot_lock for
        re-boots; start() serializes via its own idempotency.

        MCU 97（ExpertSDR3 2.0）起会话要先跑受保护通道握手，再按实测模板重放；
        由 ``MRRC_SUNSDR_SEC=1`` 开启，未开启时走原来的明文序列。
        """
        if self._sec_mode():
            # **不许回落到明文**：MCU 97 只认受保护通道，明文起流只会得到
            # 「29 帧 + boot complete」这种假成功（2026-12-09 现场，电台掉线时
            # 日志里出现过）。失败就让上层按失败处理，交给重连/退避。
            try:
                await self._send_boot_secured()
            except Exception:
                logger.exception(
                    "SunSDR engine: SEC boot failed — MCU 97 不吃明文起流，"
                    "这里不做回落（旧固件请把 MRRC_SUNSDR_SEC 关掉）")
                raise
            return

        seq = build_boot_sequence(self._freq, rate=self._rate_key,
                                  drive=self._boot_drive_byte,
                                  att_preamp=self.att_preamp)
        for pkt in seq:
            self._send_control(pkt)
            if self.boot_spacing_s > 0:
                await asyncio.sleep(self.boot_spacing_s)
        self._last_boot_ts = time.monotonic()
        logger.info("SunSDR engine: boot complete (rate=%s, %d packets)",
                    self._rate_key, len(seq))

    # ── SEC（MCU 97 受保护通道）───────────────────────────────────

    def _sec_mode(self) -> bool:
        """SEC 通道开关；默认关闭，靠 ``MRRC_SUNSDR_SEC=1`` 开启。

        Memoised: the old form ran os.getenv on every datagram (~1900/s at
        384k) — 6 % of a core in the 2027-01-01 worker profile.  The env is
        read once per engine instance (tests patch it before constructing).
        """
        cached = self.__dict__.get("_sec_mode_cached")
        if cached is None:
            import os

            cached = os.getenv("MRRC_SUNSDR_SEC", "").strip().lower() not in (
                "", "0", "false", "no", "off")
            self.__dict__["_sec_mode_cached"] = cached
        return cached

    def _sec_state(self) -> dict:
        """惰性初始化 SEC 状态（握手对象、通道、待取回包）。"""
        st = self.__dict__.get("_sec")
        if st is None:
            st = {"hs": None, "channel": None, "pending": {}}
            self.__dict__["_sec"] = st
        return st

    def _maybe_feed_sec(self, data: bytes) -> None:
        """从控制端口回包里抽 SEC 握手应答（arg = 0 / 1）。"""
        if not self._sec_mode():
            return
        if len(data) < sec.HEADER_SIZE + 4 or data[:2] != b"\x32\xff":
            return
        try:
            sec.split_sec_frame(data)
        except ValueError:
            return
        arg = struct.unpack_from("<I", data, 6)[0]
        st = self._sec_state()
        if arg in (0, 1):
            st["pending"][arg] = data[sec.HEADER_SIZE:]
            return
        if arg != 2 or st["channel"] is None:
            return
        # 设备→App 的密封回包：解密后把内层 cmd 打出来。
        # 之前这里直接丢弃，导致「设备到底说了什么」是盲区。
        try:
            inner = sec.unseal(st["channel"].keys.rx, 1, data[sec.HEADER_SIZE:])
        except Exception as exc:  # noqa: BLE001 - 解不开只是少一条日志
            self._sec_bad_rx = getattr(self, "_sec_bad_rx", 0) + 1
            if self._sec_bad_rx <= 3:
                logger.warning("SEC: 设备帧解不开：%s", exc)
            return
        if len(inner) >= 18 and inner[:2] == b"\x32\xff":
            cmd = struct.unpack_from("<H", inner, 2)[0]
            st.setdefault("by_cmd", {})[cmd] = inner[18:]
            if cmd == 0x0010:
                self._confirm_ptt_ack(struct.unpack_from("<i", inner, 10)[0])
            elif cmd == 0x0018:
                sensors = parse_sec_sensors(inner[18:])
                if sensors is not None:
                    self._handle_telemetry(sensors)
            elif cmd == 0x001E:
                # ee::sdr::PingPong (0xa6104/0xa6318): the radio pings 0x001E(01)
                # at 1 Hz; missing ~2 s of replies drops the session to -2 NACKs
                # and stops the 410 B 0x0041 TX request loop.
                self._send_runtime_cmd(0x001E, inner[18:19] or b"\x01")
            if cmd in (0x0018, 0x001E):
                logger.debug("SEC ← 设备 cmd=0x%04X 载荷=%s",
                             cmd, inner[18:50].hex().upper())
            else:
                logger.info("SEC ← 设备 cmd=0x%04X 载荷=%s",
                            cmd, inner[18:50].hex().upper())

    async def _await_sec_payload(self, arg: int, timeout: float = 6.0) -> bytes:
        """等握手阶段 ``arg`` 的回包；超时抛 asyncio.TimeoutError。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            payload = self._sec_state()["pending"].pop(arg, None)
            if payload is not None:
                return payload
            await asyncio.sleep(0.02)
        raise asyncio.TimeoutError(f"SEC handshake: no reply for arg={arg}")

    async def _await_sec_cmd(self, cmd: int, timeout: float = 2.0) -> bool:
        """等设备回指定命令（实测 0x002E 是严格请求-应答）。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            by = self._sec_state().setdefault("by_cmd", {})
            if by.pop(cmd, None) is not None:
                return True
            await asyncio.sleep(0.01)
        return False

    async def _send_boot_secured(self) -> None:
        """MCU 97 起流：握手 → 按实测模板重放配置帧。"""
        st = self._sec_state()
        st["pending"].clear()

        hs = sec.SecHandshake(SEC_PRODUCT)
        st["hs"] = hs

        self._send_control(hs.begin())
        hs.on_device_begin(await self._await_sec_payload(0))

        self._send_control(hs.challenge())
        channel = hs.on_device_confirm(await self._await_sec_payload(1))
        st["channel"] = channel

        # HardwareSunSDR2dx::open() (0x5d520): right after the SEC handshake,
        # open the operator session with 0x001D Cmd<u8>=1 (device answers
        # 0x000B).  Without it, read-only probes and setters still ACK, but the
        # radio never starts the 0x0018 sensor stream or 410 B 0x0041 TX polls.
        self._send_runtime_cmd(0x001D, b"\x01")
        await self._await_sec_cmd(0x000B, 0.5)

        iq_local = None
        if self._iq_transport is not None:
            iq_local = self._iq_transport.get_extra_info("sockname")[1]
        import os as _os2
        try:
            _arg = int(_os2.getenv("MRRC_SUNSDR_SEC_ARG", "0"))
        except ValueError:
            _arg = 0
        ctrl_local = None
        if self._ctrl_transport is not None:
            ctrl_local = self._ctrl_transport.get_extra_info("sockname")[1]
        tx_local = None
        if self._tx_transport is not None:
            tx_local = self._tx_transport.get_extra_info("sockname")[1]
        logger.info("SunSDR engine: SEC 起流，IQ 端口=%s TX 端口=%s freq=%.0f IF=%.0f",
                    iq_local, tx_local, self._freq, self._if_offset)
        # Vendor boot timing (decrypted vendor_tx.pcap dt=100.14..102.75):
        #   0x0020, 0x001F, 0x0027, 0x0028,
        #   30x 0x0029 @ 10 ms, then a 2.0 s pause, then 3x 0x002E @ 12 ms
        #   (do NOT block on 0x002E ACK — a DX without internal ATU returns -2).
        # Each frame is wrapped lazily at send time so an interleaved 0x001E
        # PingPong reply never causes a TX counter regression (57 before 37).
        _wait_after = {
            0x001F: 0.15, 0x0028: self.boot_spacing_s,
            0x002E: 0.012, 0x0029: 0.01, 0x0012: 0.22,
        }
        _poll_done = False
        _stream_started = False
        _rx5_seen = 0
        _ant7_seen = 0
        _rx5_post = 0
        sent_count = 0
        # 当前 MCU97 / cell 的实测序列是默认；显式 =0 才回退旧模板。
        _boot_cfg = sec_boot.VENDOR_BOOT
        if os.getenv("MRRC_SUNSDR_VENDOR_BOOT", "").strip() == "0":
            _boot_cfg = sec_boot.BOOT_CONFIG
        for cmd, hex_payload in _boot_cfg:
            if cmd == 0x002E and not _poll_done:
                await asyncio.sleep(2.0)
                _poll_done = True
            frame = sec_boot.build_secured_frame(
                channel, cmd, hex_payload,
                iq_port=iq_local, tx_port=tx_local,
                freq_hz=self._freq, if_offset=self._if_offset,
                rate_index=HW_INIT_RATE_INDEX[self._rate_key], arg=_arg,
                drive_byte=drive_byte(self._drive_pct), pa_byte=0,
                rx_index=_rx5_seen, ant_index=_ant7_seen)
            if cmd == 0x0005:
                _rx5_seen += 1
            elif cmd == 0x0007:
                _ant7_seen += 1
            if frame is None:
                continue
            self._send_control(frame)
            sent_count += 1
            if cmd == 0x0001:
                _stream_started = True
                delay = 0.0
            elif _stream_started:
                if cmd == 0x0005 and _rx5_post < 3:
                    _rx5_post += 1
                    delay = 0.10 if _rx5_post == 3 else 0.0
                else:
                    delay = 0.0
            else:
                delay = _wait_after.get(cmd, self.boot_spacing_s)
            if delay > 0:
                await asyncio.sleep(delay)

        self._last_boot_ts = time.monotonic()
        self._ensure_tx_pacer()
        logger.info(
            "SunSDR engine: SEC boot complete (tx=%s…, %d packets)",
            channel.keys.tx.hex()[:16], sent_count)

    # ── housekeeping loops ───────────────────────────────────────

    async def _heartbeat_loop(self):
        while True:
            # 0x0029 只属于 MCU 97 的启动轮询窗口；稳态没有旧式明文心跳。
            if not self._sec_mode():
                self._send_control(
                    build_packet(CmdID.HEARTBEAT, struct.pack("<I", 0)))
            await asyncio.sleep(self.heartbeat_s)

    async def _keepalive_loop(self):
        while True:
            self._send_stream_keepalive()
            await asyncio.sleep(self.heartbeat_s)
            await self._maybe_retry_ptt_on()
            self._maybe_recover_stream()

    def _send_stream_keepalive(self):
        hdr = struct.pack("<HHIH", MAGIC, IQ_SUBTYPE,
                          self._next_stream_counter(), KEEPALIVE_FLAGS)
        self._send_stream(hdr + b"\x00" * IQ_PAYLOAD_BYTES)

    def _maybe_recover_stream(self):
        """IQ stall watchdog → single-flight, rate-limited re-boot."""
        if not self._started or self.ptt_requested or self.tx_active:
            return
        if time.monotonic() - self._last_iq_ts < self.recovery_idle_s:
            return
        asyncio.ensure_future(self.reboot())

    async def reboot(self, force: bool = False) -> bool:
        """Controlled re-boot of the stream.  Refused while one is in
        progress (single-flight) and rate-limited unless ``force``."""
        if not self._started or self.ptt_requested or self.tx_active:
            return False
        if self._boot_lock.locked():
            return False
        now = time.monotonic()
        if (not force and self._last_reboot_ts is not None
                and now - self._last_reboot_ts < self.recovery_cooldown_s):
            return False
        self._last_reboot_ts = now
        async with self._boot_lock:
            await self._send_boot()
        return True

    # ── sending primitives ───────────────────────────────────────

    def _send_control(self, data: bytes) -> bool:
        transport = self._ctrl_transport
        target = self._ctrl_target
        if transport is None or target is None:
            return False
        try:
            transport.sendto(data, target[1])
        except Exception as e:
            logger.debug("SunSDR engine: control send failed: %s", e)
            return False
        self.sent_packets += 1
        self.sent_bytes += len(data)
        self.sent_log.append(("control", data))
        return True

    def _send_stream(self, data: bytes) -> bool:
        transport = self._iq_transport
        # MCU 97 (2.0) listens ONLY on control_port (50001): both Links in
        # StreamSunSDR2dx::open (0x72238) send to radio:50001, while the UDP
        # source port is our bound _iq_transport (advertised in start_data_t).
        # Legacy 1.x firmware listens for streams on iq_port (50002).
        target = (self._ctrl_target if self._sec_mode() else self._iq_target)
        if target is None:
            target = self._iq_target or self._ctrl_target
        if transport is None or target is None:
            return False
        try:
            transport.sendto(data, target[1])
        except Exception as e:
            logger.debug("SunSDR engine: stream send failed: %s", e)
            return False
        self.sent_packets += 1
        self.sent_bytes += len(data)
        self.sent_log.append(("stream", data))
        return True

    def _send_runtime_cmd(self, cmd: int, payload: bytes = b"", *,
                          seq: int = 0, arg: int = 0) -> bool:
        """Send a runtime command the way ``ee::sdr::Link::execute`` (0xa5b74) does.

        Once the SEC channel is up, every command ``<= 0x3F`` (except the
        envelope itself, ``0x0002``) travels inside the ``0x0002`` AEAD
        envelope; only ``> 0x3F`` goes plaintext.  Plaintext ``0x0010`` gets
        ACKed by MCU 97 (TX light on) but never starts the ``0x0041`` TX
        request stream — SEC-wrapped ``0x0010`` does (2026-12-10 capture).
        """
        inner = sec_boot.inner_frame(cmd, payload, seq=seq, arg=arg)
        ch = self._sec_state().get("channel")
        if (self._sec_mode() and ch is not None
                and cmd <= 0x3F and cmd != sec.SEC_CMD):
            return self._send_control(
                sec.build_sec_frame(ch.wrap(inner), arg=2))
        return self._send_control(inner)

    @staticmethod
    def _cw_param_payload(voice: bool = True) -> bytes:
        """20-byte ``cw_param_t`` from the boot template.

        Byte[0] is ``isCwCoreEnable`` (``toDeviceCwParam`` @ 0x714c0):
        boot/Tune uses ``0x01`` (CW core on), while SSB voice PTT must send
        ``0x00`` (decrypted ExpertSDR3 2.0.2 PTT at hs6.pcap dt=26.272) —
        leaving it ``0x01`` keeps the radio in CW-keyer mode and ignores 0x0041.
        """
        for cmd, hx in sec_boot.BOOT_CONFIG:
            if cmd == 0x0031:
                b = bytearray.fromhex(hx)
                if voice:
                    b[0] = 0
                return bytes(b)
        return bytes(20)

    def _initial_prime_target(self) -> int:
        if self._sec_mode():
            return min(self.tx_prime_packets, SEC_TX_PRIME_PACKETS)
        return self.tx_prime_packets

    def _reprime_target(self) -> int:
        if self._sec_mode():
            return min(self.tx_reprime_packets, SEC_TX_REPRIME_PACKETS)
        return self.tx_reprime_packets

    def _confirm_ptt_ack(self, status: int = 0) -> None:
        if status == 0 and self.ptt_requested and not self.ptt_confirmed:
            self.ptt_confirmed = True
            self._ptt_confirm_deadline = None
            self._emit("ptt_confirmed", {"ptt": True})

    def _replay_chunk(self) -> Optional[bytes]:
        rp = os.getenv("MRRC_SUNSDR_TX_REPLAY", "").strip()
        if not rp:
            return None
        buf = getattr(self, "_replay_buf", None)
        if buf is None:
            try:
                with open(rp, "rb") as fh:
                    buf = fh.read()
            except OSError:
                buf = b""
            self._replay_buf = buf
            self._replay_pos = 0
        if not buf:
            return None
        pos = getattr(self, "_replay_pos", 0)
        chunk = buf[pos:pos + 1200]
        if len(chunk) < 1200:
            chunk = (chunk + buf)[:1200]
        self._replay_pos = (pos + 1200) % len(buf)
        return chunk

    @staticmethod
    def _sec_iq_payload(payload: bytes) -> bytes:
        if len(payload) != IQ_PAYLOAD_BYTES:
            raise ValueError(
                f"SEC TX needs {IQ_PAYLOAD_BYTES}-byte 24-bit I/Q, "
                f"got {len(payload)}")
        unpacked = np.frombuffer(payload, dtype=np.uint8).reshape(-1, 6)
        iq16 = unpacked[:, (1, 2, 4, 5)].tobytes()
        return iq16 + bytes(SEC_TX_AUXILIARY_BYTES)

    def _answer_tx_request(self, seq4: bytes) -> None:
        """Reply to a 410-byte pull with int16 I/Q and the 400-byte auxiliary block."""
        body = b"\x00" * 1200
        if self.ptt_requested:
            replay = self._replay_chunk()
            if replay is not None:
                body = replay
            else:
                payload = None
                if not self._tx_primed and len(self._tx_queue) >= self._tx_prime_target:
                    self._tx_primed = True
                if self._tx_primed and self._tx_queue:
                    payload = self._tx_queue.popleft()
                elif self._tx_primed and not self._tx_drain:
                    self.underruns += 1
                    self._tx_primed = False
                    self._tx_prime_target = self._reprime_target()
                    self.tx_reprime_count += 1
                if payload is not None:
                    body = self._sec_iq_payload(payload)
        self._tx_seq = (getattr(self, "_tx_seq", 0) + 1) & 0xFFFF
        hdr = struct.pack("<HHH", MAGIC, 0x0041, 1200) + seq4
        transport = self._tx_transport or self._iq_transport
        target = self._ctrl_target or self._iq_target
        if transport is not None and target is not None:
            try:
                transport.sendto(hdr + body, target[1])
                self.sent_packets += 1
                self.sent_bytes += len(hdr) + len(body)
            except Exception as e:
                logger.debug("SunSDR engine: TX reply send failed: %s", e)
        if self._tx_drain and not self._tx_queue:
            self._tx_stop.set()

    def _emit(self, name: str, payload: dict):
        cb = self.on_event
        if cb is None:
            return
        try:
            cb(name, payload)
        except Exception as e:
            logger.warning("SunSDR engine: on_event(%r) failed: %s", name, e)

    # ── RX path ──────────────────────────────────────────────────

    def _on_datagram(self, which: str, data: bytes, addr):
        self.recv_packets += 1
        self.recv_bytes += len(data)
        if which == "control":
            # Control-port replies：SEC 握手回包交给状态机；MCU 97 下设备还可能
            # 把 IQ/遥测推回控制端口，所以剩下的也试一次解析。
            self._maybe_feed_sec(data)
            # 2.0 的收发确认是**对 0x0006 的 18 字节 ACK**（真机抓包：
            #   我们发 32ff 0600 0400 … 01000000 → 设备回 32ff 0600 0000 …），
            # 不是 1.x 的 0x1F01 流帧。只看 ACK 才不会误报「device did not
            # confirm TX」并重复按键。
            # 设备对 0x0010（Trx）的回复：18 字节，**状态码在 +10**（int32）。
            # 0 = 接受；-4（0xFFFFFFFC）= 拒绝（0x0006 就是被这样拒的，
            # 2026-12-09 22:02 抓包里 `…fcffffff…`）。
            if (len(data) >= 18 and data[:2] == b"\x32\xff"
                    and data[2] == 0x10 and data[3] == 0x00):
                self._confirm_ptt_ack(struct.unpack_from("<i", data, 10)[0])
            try:
                parsed = parse_rx_packet(data)
            except Exception:
                parsed = None
            if parsed is not None:
                try:
                    if parsed["kind"] == "iq":
                        self._handle_iq(parsed["samples"])
                    else:
                        self._handle_telemetry(parsed)
                except Exception:
                    logger.exception("SunSDR engine: control-port RX error")
            return
        if (self._sec_mode() and len(data) == 410
                and data[:6] == b"\x32\xff\x41\x00\x90\x01"):
            self._tx_polls = getattr(self, "_tx_polls", 0) + 1
            if self._tx_polls == 1:
                logger.info("SunSDR engine: first 410 B 0x0041 TX request on %s",
                            which)
            try:
                self._answer_tx_request(data[6:10])
            except Exception:
                logger.exception("SunSDR engine: TX request reply error")
            return
        try:
            if self._feed_raw_iq(data):
                return
        except Exception:
            logger.exception("SunSDR engine: RX processing error")
        try:
            parsed = parse_rx_packet(data)
        except Exception:
            parsed = None
        if parsed is None:
            self.bad_packets += 1
            # MCU 97 的流头可能与 1.x 不同；先把前 12 字节打出来（限 3 次），
            # 这样「解析不了」就不再是黑箱。
            n = getattr(self, "_iq_hdr_dumps", 0)
            if n < 3:
                self._iq_hdr_dumps = n + 1
                logger.warning("SunSDR engine: IQ 包解析失败，长度=%d 头=%s",
                               len(data), data[:12].hex().upper())
            return
        try:
            if parsed["kind"] == "iq":
                self._handle_iq(parsed["samples"])
            else:
                self._handle_telemetry(parsed)
        except Exception:
            # The receive path must never die on a processing error.
            logger.exception("SunSDR engine: RX processing error")

    def _batch_bytes(self) -> int:
        """Payload bytes per IQ decode batch: exactly one demod block.

        Keeping the batch equal to ``rx_demod_block`` decodes once per
        demodulated block (no extra look-ahead latency) and keeps every
        demod block at the exact design size: letting the block grow to
        ~2x (3200+ samples) pushes the channel filter's overlap-save FFT
        from 4096 to 8192, which *doubles* its cost — the jz02v10 profile
        showed the FIR FFT at 18 % of a core right after batching was added
        with a 20 ms batch.
        """
        return self.rx_demod_block * 6

    def _feed_raw_iq(self, data: bytes) -> bool:
        """Fast IQ path: append the packet's 24-bit payload, decode in batches.

        Returns True when the packet was an IQ stream packet and has been
        consumed (appended, maybe decoded); False for anything else so the
        generic :func:`parse_rx_packet` path handles telemetry and errors.
        """
        payload = iq_payload_of(data)
        if payload is None:
            return False
        self._iq_raw += payload
        if len(self._iq_raw) >= self._iq_batch_bytes:
            raw = bytes(self._iq_raw)
            self._iq_raw.clear()
            worker = self._dsp_worker
            if worker is not None:
                self._last_iq_ts = time.monotonic()
                if not worker.send_iq(raw):
                    self.rx_drops += 1
            else:
                self._handle_iq(unpack_iq_24bit(raw))
        return True

    def _handle_iq(self, samples: np.ndarray):
        self._last_iq_ts = time.monotonic()
        n = int(samples.size)
        if n:
            # Spectrum: keep the newest SPECTRUM_FFT_SIZE samples in a ring
            # buffer (no per-packet concatenate / realloc).
            if n >= SPECTRUM_FFT_SIZE:
                self._spec_iq[:] = samples[-SPECTRUM_FFT_SIZE:]
                self._spec_head = 0
                self._spec_count = SPECTRUM_FFT_SIZE
            else:
                if self._spec_head + n <= SPECTRUM_FFT_SIZE:
                    self._spec_iq[self._spec_head:self._spec_head + n] = samples
                else:
                    first = SPECTRUM_FFT_SIZE - self._spec_head
                    self._spec_iq[self._spec_head:] = samples[:first]
                    self._spec_iq[:n - first] = samples[first:]
                self._spec_head = (self._spec_head + n) % SPECTRUM_FFT_SIZE
                self._spec_count = min(SPECTRUM_FFT_SIZE, self._spec_count + n)
            # RX block accumulation into a preallocated buffer.
            if self._rx_len + n > self._rx_buf.size:
                new_cap = max(self._rx_buf.size * 2, self._rx_len + n)
                grown = np.empty(new_cap, dtype=np.complex64)
                grown[:self._rx_len] = self._rx_buf[:self._rx_len]
                self._rx_buf = grown
            self._rx_buf[self._rx_len:self._rx_len + n] = samples
            self._rx_len += n
        # Consume EVERY complete demod block; the remainder stays < one
        # block.  Taking a single block per call let the remainder grow by
        # (batch − block) samples every call: _iq_batch_bytes is a lower
        # bound, so batches arrive as 16 packets = 19200 B = 3200 samples
        # against the 3125-sample block — 75 samples leaked per batch, the
        # audio ran at 0.977x real time and the client's jitter buffer slid
        # further behind every second (measured 5.5 s late after ~4 min,
        # jz02v10 2027-01-01).  Every block stays exactly rx_demod_block
        # samples, so the channel filter's FFT size is unaffected.
        while self._rx_len >= self.rx_demod_block:
            n_take = self.rx_demod_block
            block = self._rx_buf[:n_take].copy()
            remain = self._rx_len - n_take
            if remain:
                self._rx_buf[:remain] = self._rx_buf[n_take:n_take + remain]
            self._rx_len = remain
            self._demod_block(block)

    def _demod_block(self, block):
        """Demodulate one rx_demod_block-sized IQ block into rx_audio."""
        # 设备输出的 IQ 只有满量程 1e-5 量级（ExpertSDR3 实测同量级 —— 接收
        # 链路本身没问题），靠 DSP 放大。这里按**峰值自适应**归一到 1/4 满量程，
        # 让解调器的电平器工作在它设计的区间；换天线/波段不用重标常量。
        peak = float(np.abs(block).max()) if block.size else 0.0
        _raw = getattr(self, "_raw_dbg", 0)
        if _raw < 3:
            self._raw_dbg = _raw + 1
            logger.warning(
                "SunSDR engine: IQ 原始幅度 #%d peak=%.0f rms=%.1f "
                "|real|=%.4f |imag|=%.4f corr=%.3f",
                _raw + 1, peak,
                float(np.sqrt(np.mean(np.abs(block) ** 2))) if block.size else 0.0,
                float(np.abs(block.real).mean()) if block.size else 0.0,
                float(np.abs(block.imag).mean()) if block.size else 0.0,
                float(np.corrcoef(block.real, block.imag)[0, 1]) if block.size > 8 else 0.0)
        if peak > 1e-12:
            block *= 0.25 / peak
        try:
            pcm = self.demodulator.demodulate(block)
        except Exception as e:
            self.dsp_errors += 1
            if self.dsp_errors == 1 or self.dsp_errors % 100 == 0:
                logger.warning(
                    "SunSDR engine: demodulate failed (%d times): %s",
                    self.dsp_errors, e)
            return
        n_amp = getattr(self, "_iq_amp_dbg", 0)
        if n_amp < 3:
            self._iq_amp_dbg = n_amp + 1
            try:
                import numpy as _np
                amp = float(_np.abs(block).max()) if block.size else 0.0
                rms = float(_np.sqrt(_np.mean(_np.abs(block) ** 2))) if block.size else 0.0
                logger.warning(
                    "SunSDR engine: IQ 幅度 #%d peak=%.6f rms=%.6f "
                    "|real|=%.6f |imag|=%.6f corr=%.3f",
                    n_amp + 1, amp, rms,
                    float(_np.abs(block.real).mean()) if block.size else 0.0,
                    float(_np.abs(block.imag).mean()) if block.size else 0.0,
                    (float(_np.corrcoef(block.real, block.imag)[0, 1])
                     if block.size > 8 else 0.0))
            except Exception:
                pass
        n_dbg = getattr(self, "_demod_dbg", 0)
        if n_dbg < 5:
            self._demod_dbg = n_dbg + 1
            logger.warning(
                "SunSDR engine: demod 诊断 #%d 输入=%d 样本(%s) 输出=%s 字节",
                n_dbg + 1, int(block.size), self._rate_key,
                len(pcm) if pcm is not None else "None")
        if pcm:
            if len(self.rx_audio) == self.rx_audio.maxlen:
                self.rx_drops += 1      # deque evicts the oldest block
            self.rx_audio.append(pcm)

    def _handle_telemetry(self, parsed: dict):
        if "ptt" in parsed:
            confirmed = bool(parsed["ptt"])
            if confirmed and not self.ptt_requested:
                # Stale late-arriving TX frame after a release — never let
                # it re-light the confirmed flag.
                return
            if confirmed != self.ptt_confirmed:
                self.ptt_confirmed = confirmed
                if confirmed:
                    # Device is keyed: the PTT-ON watchdog has done its job.
                    self._ptt_confirm_deadline = None
                self._emit("ptt_confirmed", {"ptt": confirmed})
        else:
            self.latest_telemetry = parsed
            now = time.monotonic()
            if (now - getattr(self, "_last_telemetry_emit_ts", 0.0)
                    >= TELEMETRY_EVENT_INTERVAL_S):
                self._last_telemetry_emit_ts = now
                self._emit("telemetry", parsed)

    # ── control surface ──────────────────────────────────────────

    async def set_frequency(self, freq_hz: Union[int, float]) -> bool:
        """Tune RX and TX through the active 2.0 SEC channel, or use legacy CAT."""
        freq = float(freq_hz)
        async with self._boot_lock:
            if self._sec_mode():
                if self._sec_state().get("channel") is None:
                    logger.warning(
                        "SunSDR engine: SEC frequency change refused — channel is not established")
                    return False
                body = struct.pack(
                    "<Q", int(round(freq * 10.0)) & 0xFFFFFFFFFFFFFFFF)
                rx_ok = self._send_runtime_cmd(0x0005, body)
                tx_ok = self._send_runtime_cmd(0x000F, body)
                if not (rx_ok and tx_ok):
                    logger.warning(
                        "SunSDR engine: SEC frequency send failed (RX=%s TX=%s)",
                        rx_ok, tx_ok)
                    return False
                self._freq = freq
                self._lo_freq = float(freq)
                self._if_offset = 0.0
                self._dds_freq = freq
                self.demodulator.if_offset_hz = 0.0
                if self._dsp_worker is not None:
                    self._dsp_worker.send_if_offset(0.0)
                self._emit("frequency", {"freq_hz": freq})
                self._emit("lo_frequency", {"freq_hz": float(freq)})
                return True
            ok = self._send_control(build_rx_frequency(freq))
            ok = self._send_control(self._tx_freq_frame(freq)) and ok
            ok = self._send_control(self._drive_frame(self._drive_pct)) and ok
        self._freq = freq
        return ok

    # ── TX（2.0 内层帧；运行时统一封装）────────────────────────────
    #
    # 2026-12-09 反编译定论：2.0 的收发切换是 `HardwareSunSDR2dx::setTrx(trx, tx)`
    # → `writeRetry<Cmd<u8>>(this+0xa68, tx, 100)`，成员 id 存 `0xaa0` = **0x0010**，
    # 载荷 1 字节（1=TX）。驱动 = **0x0011**（成员 `0x850`，id @ `0x888`），
    # PA 使能 = **0x0017**（成员 `0x8a8`，id @ `0x8e0`），发射频率 = **0x000F**
    # （成员 `0x428`，id @ `0x460`）。旧的 `build_ptt`/`build_drive` 是 1.x 布局，
    # MCU 97 不认（`0x0006` 被设备以状态 -4 拒绝）。
    def _ptt_frame(self, tx: bool) -> bytes:
        # 1.x 使用旧的 14 字节头 + trailing 布局；MCU 97 的 0x0006 已被拒绝。
        if self._sec_mode():
            # 厂商 2.0 的 `setTrx` 使用 Cmd<u8> @0xa68（id @0xaa0 = 0x0010）。
            # 这里只构造 18 字节内层帧，实际 SEC 封装由 _send_runtime_cmd 负责。
            return sec_boot.inner_frame(0x0010, b"\x01" if tx else b"\x00")
        return build_ptt(tx)

    def _pa_frame(self, on: bool = True) -> bytes:
        """PA 使能 = **0x0017**（`setPa` 的 `Cmd<u8>` 在 `0x8a8`，id 存 `0x8e0`）。"""
        return sec_boot.inner_frame(0x0017, b"\x01" if on else b"\x00")

    def _drive_frame(self, percent: Union[int, float]) -> bytes:
        # 发射功率 = **0x0011**（`setDrive` 的 `Cmd<u8>` 在 `0x850`，id 存 `0x888`）。
        # 我们一直把功率字节发到 0x0017 —— 那是 **PA 使能**，所以「驱动」永远没写进去，
        # 按键有灯、PA 有电、输出 0 W（2026-12-09 现场，反编译定案）。
        if self._sec_mode():
            return sec_boot.inner_frame(0x0011, bytes([drive_byte(percent)]))
        return build_drive(percent)

    def _tx_freq_frame(self, hz: Union[int, float]) -> bytes:
        # **0x000F 是发射频率**（`setTxFrequency` 的 `Cmd<u64>` 在 `0x428`，
        # id 存 `0x460` = 0x0FFF32）；0x0009 是 1.x 的号，2.0 不用。
        # 我们一直把它当「VFO」发，于是 TX 频率从来没设过 → 有载波无功率。
        if self._sec_mode():
            return sec_boot.inner_frame(
                0x000F, struct.pack("<Q", int(round(float(hz) * 10.0))))
        return build_tx_frequency(hz)

    # ── 天线 / 监听（统一运行时入口；命令号来自 HardwareSunSDR2dx）──
    #
    # 天线：`HardwareSunSDR2dx::setAntenna(rx, tx)` → `Cmd<ant_data_t>` @ 0x0007
    #   取值位：bit0 = RX 用 ANT2，bit8 = TX 用 ANT2（AntennaID 1=ANT1, 2=ANT2）
    # 监听开关：`setMonEnable(bool)` 手拼 0x0012（载荷 1 字节）
    # 监听音量：`setMonVolume(u8)` → `Cmd<u8>` @ 0x0013
    async def set_antenna(self, rx: int = 1, tx: int = 1) -> bool:
        """Select the RX/TX antenna (1 = ANT1, 2 = ANT2)."""
        rx_id = 2 if int(rx) == 2 else 1
        tx_id = 2 if int(tx) == 2 else 1
        value = (1 if rx_id == 2 else 0) | (0x100 if tx_id == 2 else 0)
        ok = self._send_runtime_cmd(0x0007, struct.pack("<H", value))
        if ok:
            self._rx_ant, self._tx_ant = rx_id, tx_id
            self._emit("antenna", {"rx": rx_id, "tx": tx_id})
        return ok

    @property
    def antenna_state(self) -> dict:
        return {"rx": self._rx_ant, "tx": self._tx_ant}

    async def set_monitor(self, on: bool) -> bool:
        return self._send_runtime_cmd(0x0012, b"\x01" if on else b"\x00")

    async def set_monitor_gain(self, value: int) -> bool:
        level = max(0, min(255, int(value)))
        return self._send_runtime_cmd(0x0013, struct.pack("<B", level))

    async def set_drive(self, percent: Union[int, float]) -> bool:
        self._drive_pct = max(0.0, min(100.0, float(percent)))
        self._boot_drive_byte = drive_byte(self._drive_pct)
        async with self._boot_lock:
            if self._sec_mode():
                return self._send_runtime_cmd(
                    0x0011, bytes([drive_byte(self._drive_pct)]))
            return self._send_control(self._drive_frame(self._drive_pct))

    async def set_ptt(self, tx: bool) -> bool:
        self._ptt_epoch += 1                     # supersede any stale retry
        self._cancel_release_retry()
        self._cancel_ptt_confirm_retry()
        if tx:
            if self._tx_blocked_mode:
                logger.warning(
                    "SunSDR engine: TX in %s is not verified — refusing "
                    "to key (USB/LSB/DIGI only)", self._tx_blocked_mode)
                return False
            # Drive guard first: the device may have reset 0x0017 on the
            # last QSY (mirrors ExpertSDR3; without it the far end hears
            # very low power).  DRIVE+PTT1 are one atomic sequence w.r.t.
            # boot/recovery via _boot_lock.
            async with self._boot_lock:
                if self._sec_mode():
                    # ── 以厂商 cell 的 PTT 顺序为基线（2026-12-12 解密 sess3）：
                    #   10:52:51.245  0x0011 = 00      驱动归零
                    #   10:52:51.250  0x0017 = 00      （厂商全程都是 0，且能正常发射）
                    #   10:52:51.263  0x0012 = 01      监听开
                    #   10:52:51.263  0x0013 = 43
                    #   10:52:51.810  0x0011 = FF      厂商样本的驱动满值
                    #   10:52:51.822  0x0031 = 20 B    发射链参数
                    #   10:53:12.233  0x0011 = FF      按键前再抬一次驱动
                    #   10:53:12.262  0x0010 = 01      PTT 按下
                    # 实际驱动按操作员当前 RF Power 映射，不照抄样本的 FF。
                    # 内层头有 18 字节；sess4 的标量命令体就是 1 字节，
                    # 0x0031 命令体是 20 字节。不要把序号/CRC 的 10 个零填进命令体。
                    # RF 闸门仅保留给显式诊断；0x0032 是 CW 键控，不能用于 SSB 验收。
                    for _tok in [t for t in os.getenv("MRRC_SUNSDR_RF_GATE", "").replace(" ", "").split(",") if t]:
                        _c, _, _v = _tok.partition("=")
                        try:
                            self._send_runtime_cmd(
                                int(_c, 16), bytes([int(_v, 16) if _v else 1]))
                        except ValueError:
                            continue

                    def _p(v):
                        return bytes([v])
                    # 旧诊断曾用 0x0032=1 制造 CW 载波；该状态会跨会话残留。
                    # SSB 每次按键都先显式解除键控，否则静音也有约 80 W 输出。
                    self._send_runtime_cmd(0x0032, _p(0))
                    self._send_runtime_cmd(0x0017, _p(0))
                    self._send_runtime_cmd(0x0012, _p(1))
                    self._send_runtime_cmd(0x0013, _p(0x43))
                    self._send_runtime_cmd(
                        0x0011, _p(drive_byte(self._drive_pct)))
                    self._send_runtime_cmd(
                        0x0031, self._cw_param_payload(voice=True))
                    self._send_runtime_cmd(
                        0x0011, _p(drive_byte(self._drive_pct)))
                    ok = self._send_runtime_cmd(0x0010, _p(1))
                else:
                    self._send_control(self._drive_frame(self._drive_pct))
                    ok = self._send_control(self._ptt_frame(True))
            if not ok:
                logger.warning(
                    "SunSDR engine: PTT ON was not sent — device may not "
                    "be keyed")
                return False
            self.ptt_requested = True
            self.ptt_confirmed = False
            self._ptt_confirm_deadline = (
                time.monotonic() + self.ptt_confirm_timeout_s)
            self._ptt_confirm_attempts = 0
            if self._sec_mode() and self.ptt_confirm_retries > 0:
                self._ptt_confirm_task = asyncio.create_task(
                    self._ptt_confirm_retry_loop(self._ptt_epoch),
                    name="sunsdr-ptt-confirm")
            # The real client's stream counter restarts at 0x04B0 per PTT
            # press (PROTOCOL.md §17.2).
            self._stream_counter = STREAM_COUNTER_START
            return True
        # Release: clear request state immediately, send PTT0 with no
        # blocking read-back and deliberately WITHOUT _boot_lock — a
        # release must never wait behind a boot.  A failed send is retried
        # in the background (bounded, epoch-guarded) because a lost PTT0
        # leaves the device keyed.
        self.ptt_requested = False
        self.ptt_confirmed = False
        self._ptt_confirm_deadline = None
        self._ptt_confirm_attempts = 0
        if self._sec_mode():
            sent = self._send_runtime_cmd(0x0010, b"\x00")
        else:
            sent = self._send_control(self._ptt_frame(False))
        if not sent:
            self._schedule_release_retry(self._ptt_epoch)
            return False
        return True

    def _cancel_ptt_confirm_retry(self):
        task = self._ptt_confirm_task
        self._ptt_confirm_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _ptt_confirm_retry_loop(self, epoch: int):
        """SEC retry has its own timer; the 500 ms stream keepalive is unrelated."""
        while (epoch == self._ptt_epoch and self.ptt_requested
               and not self.ptt_confirmed
               and self._ptt_confirm_attempts < self.ptt_confirm_retries):
            deadline = self._ptt_confirm_deadline
            if deadline is None:
                return
            await asyncio.sleep(max(0.0, deadline - time.monotonic()))
            if (epoch != self._ptt_epoch or not self.ptt_requested
                    or self.ptt_confirmed):
                return
            await self._maybe_retry_ptt_on()

    def _cancel_release_retry(self):
        task = self._ptt_release_task
        self._ptt_release_task = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_release_retry(self, epoch: int):
        if self.ptt_release_retries <= 0:
            logger.warning(
                "SunSDR engine: PTT release failed and retries are "
                "disabled — device may still be keyed")
            return
        self._ptt_release_task = asyncio.create_task(
            self._release_retry_loop(epoch), name="sunsdr-ptt-release")

    async def _release_retry_loop(self, epoch: int):
        """Bounded background retry for a failed PTT0.  Runs only while we
        are connected, the transport exists and the operator still wants
        RX; a newer PTT operation (epoch change / re-key) supersedes it."""
        tries = 0
        while tries < self.ptt_release_retries:
            try:
                await asyncio.sleep(self.ptt_release_retry_s)
            except asyncio.CancelledError:
                raise
            if epoch != self._ptt_epoch or self.ptt_requested:
                return                          # superseded by a newer PTT op
            if not self._started or self._ctrl_transport is None:
                return                          # engine stopped/closed
            if (self._send_runtime_cmd(0x0010, b"\x00") if self._sec_mode()
                    else self._send_control(self._ptt_frame(False))):
                logger.info(
                    "SunSDR engine: PTT release delivered on retry %d",
                    tries + 1)
                return
            tries += 1
        logger.warning(
            "SunSDR engine: PTT release failed after %d retries — device "
            "may still be keyed", tries)

    async def _maybe_retry_ptt_on(self):
        """Resend PTT1 once when the device has not confirmed TX in time.

        Reference field fix (2026-07-04): a silently lost UDP PTT1 left the
        UI showing TX with a cold PA and no retry.  This never blocks or
        delays a release — it only runs while ``ptt_requested`` is true and
        stops as soon as the legacy 0x1F01 or SEC 0x0010 confirmation arrives.
        """
        if (not self._started or not self.ptt_requested
                or self.ptt_confirmed):
            return
        if self._ptt_confirm_attempts >= self.ptt_confirm_retries:
            return
        deadline = self._ptt_confirm_deadline
        if deadline is None or time.monotonic() < deadline:
            return
        self._ptt_confirm_attempts += 1
        self._ptt_confirm_deadline = (
            time.monotonic() + self.ptt_confirm_timeout_s)
        epoch = self._ptt_epoch
        logger.warning(
            "SunSDR engine: device did not confirm TX within %.1fs — "
            "re-sending PTT ON (attempt %d/%d)",
            self.ptt_confirm_timeout_s, self._ptt_confirm_attempts,
            self.ptt_confirm_retries)
        if not await self._resend_ptt_on(epoch):
            logger.warning("SunSDR engine: PTT ON retry was not sent")

    async def _resend_ptt_on(self, epoch: int) -> bool:
        """Drive + PTT1 retry, serialized against boot and superseded by
        any newer PTT operation (release / re-key)."""
        async with self._boot_lock:
            if epoch != self._ptt_epoch or not self.ptt_requested:
                return False
            if self._sec_mode():
                self._send_runtime_cmd(
                    0x0011, bytes([drive_byte(self._drive_pct)]))
                return self._send_runtime_cmd(0x0010, b"\x01")
            self._send_control(self._drive_frame(self._drive_pct))
            return self._send_control(self._ptt_frame(True))

    async def set_mode(self, mode: str):
        """Mode is DSP-owned (AD-003 style): the demodulator always follows
        it; the TX modulator follows only the modes with a verified TX path
        (USB/LSB/DIGI).  AM/FM/CW set _tx_blocked_mode instead of silently
        leaving the previous sideband keyed (the reference TXModulator only
        implements USB/LSB for this backend)."""
        self.demodulator.set_mode(mode)
        if self._dsp_worker is not None:
            self._dsp_worker.send_mode(self.demodulator.mode)
        self._apply_tx_mode()

    def _apply_tx_mode(self) -> bool:
        """Align TX modulation with the current RX mode.

        Called on mode changes AND after set_sample_rate() rebuilds the
        modulator (the fresh object defaults to USB, which used to flip a
        LSB operator's next over to USB after any span change).
        """
        rx_mode = self.demodulator.mode
        tx_mode = _TX_MODE_FOR_RX.get(rx_mode)
        if tx_mode is None:
            self._tx_blocked_mode = rx_mode
            return False
        try:
            self.tx_modulator.set_mode(tx_mode)
        except ValueError:
            self._tx_blocked_mode = rx_mode
            return False
        self._tx_blocked_mode = None
        return True

    async def set_filter(self, low_hz: float, high_hz: float):
        self.demodulator.reconfigure_filter(low_hz, high_hz)
        if self._dsp_worker is not None:
            self._dsp_worker.send_filter(self.demodulator._bp_low,
                                         self.demodulator._bp_high)

    async def set_agc_mode(self, mode):
        self.demodulator.set_agc_mode(mode)
        if self._dsp_worker is not None:
            self._dsp_worker.send_agc(self.demodulator._agc_mode)

    # ── RX noise processing (WDSP + software NB) ────────────────

    def wdsp_available(self) -> bool:
        if self._dsp_worker is not None:
            # WDSP is an in-process optional library; the worker path leaves it off.
            return False
        return self.demodulator.wdsp_available()

    async def _prepare_wdsp_audio(self) -> bool:
        demod = self.demodulator
        if demod._wdsp_iq is not None or demod._wdsp_audio is not None:
            return True
        if not self.wdsp_available():
            return False
        async with self._wdsp_prepare_lock:
            if demod._wdsp_audio is not None:
                return True
            demod._wdsp_audio = await asyncio.to_thread(demod._new_wdsp_audio)
        return True

    async def set_noise_reduction(self, on: bool) -> bool:
        return (await self._prepare_wdsp_audio()
                and self.demodulator.set_noise_reduction(on))

    async def set_noise_blanker(self, on: bool) -> bool:
        ok = self.demodulator.set_noise_blanker(on)
        if ok and self._dsp_worker is not None:
            self._dsp_worker.send_nb(bool(on))
        return ok

    async def set_auto_notch(self, on: bool) -> bool:
        return (await self._prepare_wdsp_audio()
                and self.demodulator.set_auto_notch(on))

    async def set_nr_level(self, level: int) -> bool:
        return (await self._prepare_wdsp_audio()
                and self.demodulator.set_nr_level(level))

    async def get_nr_level(self) -> Optional[int]:
        return self.demodulator.get_nr_level()

    async def set_nb_level(self, level: int) -> bool:
        ok = self.demodulator.set_nb_level(level)
        if ok and self._dsp_worker is not None:
            self._dsp_worker.send_nb_level(self.demodulator._nb_level)
        return ok

    async def get_nb_level(self) -> Optional[int]:
        return self.demodulator.get_nb_level()

    async def set_att_preamp(self, level: int) -> bool:
        """Hardware ATT/preamp: SET_PARAM_5 trailing 0=-20dB, 1=-10dB,
        2=0dB bypass, 3=+10dB preamp (ExpertSDR3-verified mapping)."""
        lvl = max(0, min(3, int(level)))
        self.att_preamp = lvl
        return self._send_control(
            build_packet(CmdID.SET_PARAM_5, struct.pack("<I", 0),
                         trailing=lvl))

    async def set_sample_rate(self, rate: Union[str, int]) -> bool:
        """Switch IQ rate (needs a full re-boot: HW_INIT precedes freq and
        stream-start).  Only protocol-defined legacy/MCU 97 rates are accepted;
        refused while TX is active; serialized so two switches never overlap."""
        key = _rate_key(rate)                     # ValueError on anything else
        if self.ptt_requested or (self.tx_active and not self._sec_mode()):
            logger.warning(
                "SunSDR engine: sample-rate switch to %s refused: TX active",
                key)
            return False
        async with self._boot_lock:
            if self.ptt_requested or (self.tx_active and not self._sec_mode()):
                return False
            self._rate_key = key
            hz = self.sample_rate
            self.demodulator.set_sample_rate(hz)
            if self._dsp_worker is not None:
                self._dsp_worker.send_rate(float(hz))
            # Old-rate IQ must not leak into the first frames of the new
            # span: the reference server resets its FFT accumulation buffer
            # on a rate switch for exactly this reason (2026-07-03 field
            # fix: ~4 frames of the previous span smeared into the new one).
            self._spec_iq[:] = 0
            self._spec_head = 0
            self._spec_count = 0
            self._rx_len = 0
            self._iq_raw.clear()
            self._iq_batch_bytes = self._batch_bytes()
            # TX runs at RX/2 — rebuild the whole chain for the new rate,
            # then re-apply the RX mode's TX sideband.  The fresh modulator
            # defaults to USB; without this a span change silently flipped
            # LSB operators to USB on their next over.
            self.tx_modulator = self._new_tx_modulator()
            self._apply_tx_mode()
            await self._send_boot()
        logger.info("SunSDR engine: sample rate now %s (%d Hz)", key, hz)
        return True

    # ── TX path ──────────────────────────────────────────────────

    async def start_tx(self):
        """Begin a TX audio session with a clean queue and modulator."""
        if self._tx_blocked_mode:
            logger.warning(
                "SunSDR engine: TX pacer not started — %s has no verified "
                "transmit path", self._tx_blocked_mode)
            return False
        # SEC's heartbeat pacer starts at boot, before the first PTT.  Session
        # state, not task lifetime, makes repeat start_tx() calls idempotent.
        if self._tx_session_active and self.tx_active:
            return True
        self.tx_modulator.reset()
        self._tx_queue.clear()
        self._tx_drain = False
        self._tx_primed = False
        self._tx_prime_target = self._initial_prime_target()
        self._tx_session_active = True
        if self._tx_stop.is_set():
            # stop() 之后重启会话才会走到这里
            self._tx_stop.clear()
        self._ensure_tx_pacer()
        return True

    def _ensure_tx_pacer(self) -> None:
        """常驻 TX 节拍器：0x0040 流没有「开始/结束」，整场会话都在跑。"""
        if self._tx_pacer_task is not None and not self._tx_pacer_task.done():
            return
        self._tx_stop.clear()
        self._tx_pacer_task = asyncio.create_task(
            self._tx_pacer_loop(), name="sunsdr-tx-pacer")

        def _pacer_done(t):
            if t.cancelled():
                return
            exc = t.exception()
            if exc is not None:
                logger.error("SunSDR engine: TX pacer died: %r", exc,
                             exc_info=exc)

        self._tx_pacer_task.add_done_callback(_pacer_done)

    def feed_tx_audio(self, pcm) -> int:
        """48 kHz int16 mic audio → modulated payloads into the bounded
        queue.  Returns how many payloads were queued; when the queue is
        full the OLDEST payload is dropped (counted in ``tx_drops``) —
        stale audio may be late but must never be resurrected."""
        # A mode selected mid-over may block the NEXT key-up, but the pacer
        # already running keeps the sideband it was keyed with; do not cut
        # its audio off.  (Before key-up there is no pacer, so this path is
        # only reached by a stale/other producer.)
        if self._tx_blocked_mode and not self.ptt_requested:
            return 0
        try:
            payloads = self.tx_modulator.feed_audio(pcm)
        except Exception as e:
            logger.warning("SunSDR engine: TX modulate failed: %s", e)
            return 0
        queued = 0
        for payload in payloads:
            if len(self._tx_queue) >= self.tx_queue_max:
                self._tx_queue.popleft()
                self.tx_drops += 1
            self._tx_queue.append(payload)
            queued += 1
        return queued

    async def stop_tx(self, graceful: bool = False, drain_s: float = 0.5):
        """End the TX session; stop immediately or drain within ``drain_s``."""
        self._tx_session_active = False
        task = self._tx_pacer_task
        self._tx_pacer_task = None
        if task is None or task.done():
            self._tx_queue.clear()
            return
        if graceful:
            self._tx_drain = True
            self._tx_primed = True       # drain a short final queue immediately
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=drain_s)
            except asyncio.TimeoutError:
                logger.warning(
                    "SunSDR engine: graceful TX drain hit %.2fs bound",
                    drain_s)
                self._tx_stop.set()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            except asyncio.CancelledError:
                # Our caller cancelled stop_tx mid-drain.  shield() kept
                # the cancellation away from the pacer, so without this
                # cleanup it would keep sending TX IQ while the engine
                # already reports tx_active=False — an orphan.  Flag-stop
                # and reap it before letting the cancellation propagate.
                self._tx_stop.set()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise
        else:
            self._tx_stop.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._tx_queue.clear()

    def _send_tx_packet(self, payload: Optional[bytes]):
        if self._sec_mode():
            # 2.0 wire capture: 0x0040 (1210 B zeros) is a 240 Hz heartbeat;
            # 0x0041 (1210 B, int16 I/Q + auxiliary block) is strictly
            # request-response and is emitted when the radio polls us.
            self._tx_seq = (getattr(self, "_tx_seq", 0) + 1) & 0xFFFF
            hdr = struct.pack("<HHHHH", MAGIC, 0x0040, IQ_PAYLOAD_BYTES,
                              self._tx_seq, 0x0000)
            self._send_stream(hdr + b"\x00" * IQ_PAYLOAD_BYTES)
            return
        if payload is None:
            payload = b"\x00" * IQ_PAYLOAD_BYTES       # underrun silence
        hdr = struct.pack("<HHIH", MAGIC, TX_SUBTYPE,
                          self._next_stream_counter(), TX_FLAGS)
        self._send_stream(hdr + payload)

    async def _tx_pacer_loop(self):
        """Fixed-rate pacer: one 200-sample packet per ``tx_interval``
        (200/(RX rate/2) — the device DAC rate, PROTOCOL.md §17.3).
        In SEC mode it emits only the 0x0040 heartbeat; ``_tx_queue`` is
        drained by the radio's 410-byte ``0x0041`` requests."""
        loop = asyncio.get_running_loop()
        next_t = loop.time()
        while True:
            if self._tx_stop.is_set():
                break
            if self._sec_mode():
                self._send_tx_packet(None)
            elif not self._tx_primed and len(self._tx_queue) >= self._tx_prime_target:
                self._tx_primed = True
            elif self._tx_primed and self._tx_queue:
                self._send_tx_packet(self._tx_queue.popleft())
            elif self._tx_drain:
                break                       # graceful: queue exhausted
            else:
                if self._tx_primed:
                    # A real gap after playback started: count it once, then
                    # re-prime instead of sending isolated old/new splices.
                    self.underruns += 1
                    self._tx_primed = False
                    self._tx_prime_target = self.tx_reprime_packets
                    self.tx_reprime_count += 1
                else:
                    self.tx_priming_packets += 1
                self._send_tx_packet(None)
            next_t += self.tx_interval
            delay = next_t - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                if delay < -self.tx_interval:
                    # fell badly behind — re-anchor, don't burst-catch-up
                    next_t = loop.time() + self.tx_interval
