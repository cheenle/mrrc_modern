"""
ATR-1000 Antenna Tuner WebSocket Client (asyncio-native)
=========================================================
Talks to the ATR-1000 over its binary WebSocket protocol.  Every byte offset
lives in :mod:`atr_frames` — a pure, unit-tested transcription of the vendor
protocol browser — so this module only owns the connection, the write policy
and the tune session.

  Frame: [0xFF, CMD, LEN, DATA...]
    SYNC        cmd=1    [FF 01 00]   — full state dump (7 reply frames)
    PING        cmd=254  [FF FE 00]   — heartbeat; device answers 0xFD
    METER       cmd=2                 — power / SWR (device pushes it in TX)
    TUNE_BYPASS cmd=3                 — is the tuner in line (NOT progress)
    TUNE_MODE   cmd=4                 — 0=reset 1=memory 2=full 3=fine
    RELAY       cmd=5                 — network type + L/C, and the set form

Device behaviour that shaped the write policy:
  - The protocol reports **no** "tuning in progress" field.  A tune is a
    session opened on the TUNE_MODE write and closed on relay motion +
    settle (or a deadline) — never on a flag that does not exist.  Reading
    ``0x03`` as \"tuning\" is what forced the old TUNE_STABLE_CLEAR /
    TUNE_CONFIRM_CLEAR / \"TX end clears\" stack onto a value that means
    \"the tuner is in circuit\".
  - ``SYNC`` answers with ~9 frames (~150 B, including two unmeasured
    METER placeholders); ``PING`` answers with 3 B.  Keepalive is therefore
    PING, and SYNC is for connect / reconnect / a slow resync.
  - The device pushes METER while a carrier is present: send nothing then.
  - The device drops the connection on its own ~hourly cadence at a fixed
    phase (~HH:26 on the field unit, sometimes after a 4 s network blip).
    We let it drop and reconnect in 2 s instead of pre-emptively closing:
    a 55-minute refresh always landed 5 minutes *before* the drop and
    turned one reconnect per hour into two.
  - Relay writes are the only mechanically wearing command, so the
    frequency linkage is trailing-edge debounced (a VFO spin costs one
    write, not one per detent) and suppressed while transmitting, tuning,
    or bypassed.

All device I/O happens in the background worker task; notify_freq() /
notify_tx() are synchronous and safe to call from any async context.
"""
import asyncio
import logging
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Callable, Optional

import websockets

from atr_frames import (  # noqa: F401  (builders re-exported for callers)
    FLAG,
    METER_ADC_UNMEASURED,
    SCMD_MEM_INFO,
    SCMD_ROM_RECORDER,
    SCMD_MEM_STATUS,
    SCMD_METER,
    SCMD_PING,
    SCMD_PING_REPLY,
    SCMD_RADIO_STATUS,
    SCMD_RELAY,
    SCMD_SYNC,
    SCMD_SYS_INFO,
    SCMD_TUNE_BYPASS,
    SCMD_TUNE_MODE,
    TUNE_MODE_FULL,
    build_frame,
    build_reboot_frame,
    build_set_relay_frame,
    build_sync_frame,
    build_tune_bypass_frame,
    build_tune_frame,
    build_ping_frame,
    decode_mem_status,
    decode_meter,
    decode_radio_status,
    decode_relay,
    decode_rom_recorder,
    decode_sys_info,
    decode_tune_bypass,
    decode_tune_mode,
    parse_frame,
)

if TYPE_CHECKING:
    from atr1000_tuner import TunerStorage

try:
    from atr1000_tuner import get_storage
except ImportError:  # sibling module may not be importable yet
    get_storage = None

logger = logging.getLogger("mrrc.atr1000")

# ── Protocol constants (definitions live in atr_frames) ───────────
SCMD_FLAG = FLAG
SCMD_METER_STATUS = SCMD_METER
SCMD_TUNE_STATUS = SCMD_TUNE_BYPASS
SCMD_RELAY_STATUS = SCMD_RELAY
SCMD_MEMORY_STATUS = SCMD_MEM_STATUS
SCMD_MEMORY_INFO = SCMD_MEM_INFO

# ── Stable-window learning parameters ─────────────────────────────
LEARN_WINDOW_SIZE = 4        # consecutive stable samples required
LEARN_SWR_STABILITY = 0.08   # max in-window SWR spread
LEARN_MIN_POWER = 3          # minimum power (W) — QRP friendly; idle reads ~1-2 W
LEARN_IGNORE_WINDOW = 1.0    # ignore time after TX start / relay change (s)
LEARN_SWR_MIN = 1.0          # learnable SWR lower bound
LEARN_SWR_MAX = 1.8          # learnable SWR upper bound
LEARN_DEDUP_COOLDOWN = 5.0   # unchanged-SWR relearn cooldown (s)
LEARN_FREQ_STEP = 1000       # window resets on freq change beyond this (Hz)

# ── High-SWR auto-retune parameters (sibling mrrc V5.8.0/V5.8.5) ───
SWR_RETUNE_THRESHOLD = 2.0        # strictly greater → too high
SWR_RETUNE_MIN_POWER = 5          # W measured power proving "really transmitting"
SWR_RETUNE_DEBOUNCE = 1.5         # s continuously above the threshold
SWR_RETUNE_COOLDOWN = 30.0        # s between two auto tunes
SWR_RETUNE_MAX_FAILS = 3          # consecutive no-improvement tunes per frequency
SWR_RETUNE_COMPARE_SETTLE = 0.8   # s after tuning clears before comparing SWR
SWR_RETUNE_IMPROVED = 0.02        # minimum improvement required to write back

# ── Connection / polling parameters ───────────────────────────────
RECONNECT_DELAY_MIN = 2.0    # first retry delay after a drop (s) — vendor UI 2 s
RECONNECT_DELAY_MAX = 30.0   # backoff ceiling (s)
SYNC_INTERVAL_S = 600.0      # slow resync in case the front panel moved
PING_INTERVAL_S = 30.0       # keepalive cadence (3 B ↔ 3 B) — dev.html 30 s
PING_TIMEOUT_S = 8.0         # no PING_REPLY this long = one miss
PING_MAX_MISSES = 2          # two misses → drop the socket (half-open)
FREQ_DEBOUNCE_S = 0.4        # trailing edge of the VFO → one relay write
EMIT_MIN_INTERVAL_S = 0.2    # at most 5 state pushes/s toward the browser
TX_AUTO_EXIT_SILENCE = 60.0  # TX: auto-exit TX state after this silence (s)

# ── Load guard: no caller may flood the device ────────────────────
OUTBOUND_RATE = 4.0          # sustained outbound frames/s (token bucket)
OUTBOUND_BURST = 6.0         # bucket capacity (one SYNC + a few writes)
RELAY_MIN_GAP_S = 0.5        # min gap between any two RELAY writes (s)

# ── Link health & automatic recovery (no extra device traffic) ────
# Everything below is derived from frames we already exchange: PING RTT,
# connection errors and keepalive misses.  The device is a small ESP32:
# when it gets wedged/slow the cure is its own reboot command (0x13), after
# which the cleared relays are restored from the learned store.
HEALTH_WINDOW_S = 600.0      # faults are counted in this sliding window
HEALTH_RTT_MS = 1000.0       # 5-sample PING RTT median that counts as slow
HEALTH_FAULTS = 3            # drops + misses in the window → degraded
HEALTH_PERSIST_S = 120.0     # degraded this long → reboot the device
REBOOT_COOLDOWN_S = 300.0    # minimum gap between two reboots (s)
REBOOT_MAX_PER_HOUR = 3      # safety cap: never reboot-loop the device
REBOOT_GRACE_S = 60.0        # after a reboot: don't judge the link
HEALTH_RTT_SAMPLES = 5       # samples in the rolling median

# ── Relay throttle / tune session ────────────────────────────────
RELAY_MIN_INTERVAL = 5.0     # min interval for identical relay params (s)
TUNE_SETTLE_S = 1.5          # relay quiet this long after motion → done
TUNE_NO_MOVE_S = 3.0         # no relay motion at all → nothing to change
TUNE_HARD_TIMEOUT = 45.0     # absolute tuning timeout (s)
# Legacy aliases: the old heuristics existed to clear a misread 0x03 flag.
# Relay-motion settling is now the primary completion signal; these keep
# their historical names so external imports do not break.
TUNE_STABLE_CLEAR = TUNE_SETTLE_S
TUNE_CONFIRM_CLEAR = TUNE_SETTLE_S


# ── Pure frame helpers ────────────────────────────────────────────
# The builders are re-exported from atr_frames (byte layout lives there).
# build_sync_frame / build_set_relay_frame / build_tune_frame keep their
# historical names and signatures so existing callers and tests are
# untouched by the move.


class LearningBuffer:
    """Stable-window learning buffer (ported from reference V5.6.0).

    Does not learn from every METER packet; waits for N consecutive samples
    with identical relay params and stable SWR before committing. Prevents:
      - TX-start transient SWR=1.00 false-good values
      - mismatched SWR at the instant of relay switching
      - single-point SWR jitter binding wrong params
    """

    def __init__(self, window_size: int = LEARN_WINDOW_SIZE,
                 swr_stability: float = LEARN_SWR_STABILITY,
                 min_power: float = LEARN_MIN_POWER,
                 swr_min: float = LEARN_SWR_MIN,
                 swr_max: float = LEARN_SWR_MAX):
        self.window_size = window_size
        self.swr_stability = swr_stability
        self.min_power = min_power
        self.swr_min = swr_min
        self.swr_max = swr_max
        self.samples: list = []          # [(power, swr), ...]
        self.current_relay: Optional[tuple] = None  # (sw, ind, cap)
        self.current_freq: int = 0

    def set_relay(self, sw: int, ind: int, cap: int) -> None:
        """Relay params changed — clear the window and re-accumulate."""
        new_relay = (sw, ind, cap)
        if new_relay != self.current_relay:
            self.current_relay = new_relay
            self.samples = []

    def set_freq(self, freq: int) -> None:
        """Significant freq change (>1kHz difference) clears the window."""
        if abs(freq - self.current_freq) > LEARN_FREQ_STEP:
            self.current_freq = freq
            self.samples = []

    def add_sample(self, power: float, swr: float, sw: int, ind: int, cap: int):
        """Add one sample. Returns (should_learn, median_swr)."""
        # Relay params must match the current window
        if (sw, ind, cap) != self.current_relay:
            return False, None

        # Power threshold
        if power < self.min_power:
            return False, None

        # SWR range
        if swr < self.swr_min or swr > self.swr_max:
            return False, None

        # Append to window
        self.samples.append((power, swr))
        while len(self.samples) > self.window_size:
            self.samples.pop(0)

        # Window not full yet
        if len(self.samples) < self.window_size:
            return False, None

        # SWR stability check
        swrs = [s[1] for s in self.samples]
        if max(swrs) - min(swrs) > self.swr_stability:
            return False, None

        # Median SWR — the window always has `window_size` samples here, so
        # this is a plain middle-index read, not a call.
        sorted_swrs = sorted(swrs)
        n = len(sorted_swrs)
        if n % 2 == 0:
            median_swr = (sorted_swrs[n // 2 - 1] + sorted_swrs[n // 2]) / 2.0
        else:
            median_swr = sorted_swrs[n // 2] * 1.0

        return True, median_swr

    def reset(self) -> None:
        """TX start/stop resets the sample window (keeps relay/freq state)."""
        self.samples = []


class ATR1000Client:
    """Asyncio WebSocket client for the ATR-1000 antenna tuner.

    Manages one background worker task: connect → receive loop → on drop,
    retry with capped backoff. All exceptions are contained (log + retry).
    Device I/O happens only in the worker task (and the async public write
    methods, which run on the same event loop).
    """

    def __init__(self, host: str, port: int, storage: Optional["TunerStorage"] = None):
        self.host = host
        self.port = port
        self._storage = storage

        # Optional sync callable invoked with read_state() on state changes;
        # the caller (server) schedules broadcasts from it.
        self.on_change: Optional[Callable[[dict], None]] = None
        # Optional sync callable invoked with an auto-tune event dict
        # {"phase": "auto_start"|"auto_success"|"auto_no_improve"|
        #  "auto_timeout"|"auto_aborted"|"auto_giveup", "freq", "swr_before",
        #  "swr_after", "attempt", "message"}; the server broadcasts it to
        # /WSatr1000 clients as atrTuneResult (auto=true). Never raises out.
        self.on_tune_event: Optional[Callable[[dict], None]] = None
        # Server-settable browser count.  Kept for API compatibility: the
        # keepalive no longer changes shape with it (PING is cheap enough to
        # run at one cadence), but callers still maintain the field.
        self.client_count: int = 0

        # Cached state (mirrors read_state())
        self._connected = False
        self._power = 0.0
        self._power_raw = 0         # wire value, kept as unit evidence
        self._swr = 1.0
        self._rvs = None            # reverse power (W), 12/14-byte METER only
        self._max_fwd = 0
        self._sw = 0            # network type: 0=LC, 1=CL
        self._ind = 0           # inductor index
        self._cap = 0           # capacitor index
        self._ind_uh = 0.0      # inductance (µH)
        self._cap_pf = 0        # capacitance (pF)
        self._freq = 0          # current frequency (Hz) — used for learning
        self._in_line: Optional[bool] = None   # 0x03: tuner in circuit?
        self._tune_mode: Optional[int] = None  # 0x04: selected procedure
        self._tune_trigger: Optional[int] = None  # 0x04: 0=manual 1=SWR
        self._tuning = False    # a tune SESSION is open (not a device field)
        self._tx = False
        self._last_update = 0.0  # time.time() of last meter/relay frame

        # Device identity (SYS_INFO / RADIO_STATUS: free with every SYNC)
        self._version = ""
        self._model = ""
        self._hw_version: Optional[int] = None
        self._radio_name = ""
        self._memory_id: Optional[int] = None

        # Link health / keepalive
        self._ping_sent_at = 0.0
        self._ping_misses = 0
        self._last_ping_at = 0.0
        self._last_sync_at = 0.0
        self._reject_count = 0
        self._reject_warned_at = 0.0
        self._reconnect_delay = RECONNECT_DELAY_MIN

        # Internal timestamps (monotonic)
        self._tx_started_at = 0.0
        self._relay_changed_at = 0.0
        self._last_data_time = 0.0
        self._connection_time = 0.0
        self._last_emit_at = 0.0

        # Relay throttle state
        self._last_relay_params: Optional[tuple] = None
        self._last_relay_sent = 0.0

        # Link health bookkeeping (see HEALTH_* constants)
        self._ping_rtts: list = []       # recent successful PING RTTs (ms)
        self._miss_times: list = []      # monotonic timestamps of PING misses
        self._drop_times: list = []      # monotonic timestamps of dropped links
        self._degraded_since = 0.0
        self._reboots = 0
        self._reboot_times: list = []
        self._last_reboot_at = 0.0
        self._last_reboot_reason = ""
        self._reboot_grace_until = 0.0
        # (freq, sw, ind, cap) in effect before our reboot, for the restore
        self._pre_reboot_relays: Optional[tuple] = None
        self._boot_count: Optional[int] = None
        self._pending_boot_check = False

        # Outbound pacing token bucket
        self._send_tokens = OUTBOUND_BURST
        self._send_tokens_at = 0.0

        # Learn dedup: (freq_khz, sw, ind, cap) → {"swr", "time"}
        self._last_learned: dict = {}

        # High-SWR auto-retune guard (design 2026-09-23-atr1000-swr-autotune)
        self._swr_high_since = 0.0        # monotonic start of the run (0 = none)
        self._swr_high_freq = 0           # frequency the run belongs to (Hz)
        self._last_retune_at = 0.0        # last auto tune (cooldown)
        self._retune_fail_count: dict = {}  # freq_khz → consecutive no-improvement
        self._pending_tune_mode = None    # worker-side request, consumed by _poll_loop
        self._auto_tune = None            # pending post-tune comparison snapshot
        self._auto_tune_compare_at = 0.0  # monotonic deadline (0 = none)

        self._learning = LearningBuffer()

        # Worker state
        self._ws = None
        self._task: Optional[asyncio.Task] = None
        self._stopping = False
        self._wake = asyncio.Event()
        self._pending_freq: Optional[int] = None
        self._freq_changed_at = 0.0   # trailing-edge deadline for 频率联动
        self._tune_session: Optional[dict] = None
        # Resync/recovery after a new connection: the first RELAY frame of a
        # connection is the SYNC reply; if it reports cleared relays the
        # device reset and the learned parameters must be re-applied.
        self._await_sync_relay = False
        self._restore_pending = False

    # ── Pure parsing helpers (unit-testable, no socket) ───────────

    @staticmethod
    def _parse_frame(data: bytes) -> tuple:
        """Split a raw frame into (cmd, payload). Raises ValueError if invalid.

        Validity is the documented one (flag + length field + the reply
        length whitelist in atr_frames), so a truncated or shifted frame can
        no longer be decoded into a plausible-looking reading.
        """
        parsed = parse_frame(data)
        if parsed is None:
            raise ValueError(f"invalid ATR-1000 frame: {data!r}")
        return parsed

    @staticmethod
    def _decode_meter(payload: bytes) -> Optional[tuple]:
        """Decode METER payload → (swr, power_watts). None if invalid.

        Thin adapter over atr_frames.decode_meter for callers that only
        want the pair; the client itself uses the full dict (power_raw,
        rvs, max_fwd, fwd_adc).
        """
        decoded = decode_meter(payload)
        if decoded is None:
            return None
        return decoded["swr"], decoded["power"]

    @staticmethod
    def _decode_relay(payload: bytes) -> Optional[dict]:
        """Decode RELAY payload → {sw, ind, cap, ind_uh, cap_pf}, or None."""
        return decode_relay(payload)

    @staticmethod
    def _decode_tune(payload: bytes) -> Optional[bool]:
        """Decode TUNE_BYPASS payload → in_line (True = relays in circuit).

        This is a steady state, not progress: a tune in flight is tracked by
        the session below, never by this bit.
        """
        return decode_tune_bypass(payload)

    # ── Public API ────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the background connect/receive worker task."""
        if self._task is not None:
            return
        self._stopping = False
        self._task = asyncio.create_task(self._run(), name="atr1000-client")

    async def stop(self) -> None:
        """Stop the worker task and close the device connection."""
        self._stopping = True
        self._wake.set()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if self._ws is not None:
            with suppress(Exception):
                await self._ws.close()
            self._ws = None
        self._connected = False

    def notify_freq(self, freq_hz: int) -> None:
        """SYNC, non-blocking: record the VFO and schedule 频率联动.

        The write itself is trailing-edge debounced by the worker: a VFO spin
        pushes ``_freq_changed_at`` forward on every step, so the relay array
        moves once at the end instead of once per detent (mechanical wear is
        the one real load this feature puts on the device).
        """
        self._freq = freq_hz
        self._learning.set_freq(freq_hz)
        self._pending_freq = freq_hz
        self._freq_changed_at = time.monotonic()
        self._wake.set()

    def notify_tx(self, on: bool) -> None:
        """SYNC, non-blocking: set TX state, reset the learning window.

        A tune session is left alone here: the device keeps tuning while the
        operator unkeys, and relay motion is what closes the session.
        """
        on = bool(on)
        if on == self._tx:
            return
        self._tx = on
        self._learning.reset()
        self._tx_started_at = time.monotonic() if on else 0.0
        if not on and self._restore_pending:
            # Relays were cleared by a device reset while we were keyed;
            # the array must not move under a carrier, so this is the
            # earliest safe moment to restore the learned match.
            self._restore_pending = False
            self._arm_restore_relays()
        self._wake.set()
        self._emit_change(force=True)

    async def set_relay(self, sw: int, ind: int, cap: int) -> bool:
        """Throttled relay write: immediate when params change, else minimum
        RELAY_MIN_INTERVAL between identical sends. Returns True if sent."""
        params = (sw, ind, cap)
        now = time.monotonic()
        params_changed = params != self._last_relay_params
        if not params_changed and now - self._last_relay_sent < RELAY_MIN_INTERVAL:
            logger.debug(
                "relay command throttled: SW=%d IND=%d CAP=%d (%.2fs)",
                sw, ind, cap, now - self._last_relay_sent,
            )
            return False
        # Even changed params respect a small gap: a burst of QSYs must not
        # turn into a relay-command storm on the ESP32.
        if params_changed and self._last_relay_sent > 0:
            gap = RELAY_MIN_GAP_S - (now - self._last_relay_sent)
            if gap > 0:
                await asyncio.sleep(gap)
                now = time.monotonic()
        await self._send(build_set_relay_frame(sw, ind, cap))
        self._last_relay_params = params
        self._last_relay_sent = now
        # User-initiated relay change resets the learning ignore window.
        self._relay_changed_at = now
        self._learning.set_relay(sw, ind, cap)
        logger.info("relay command sent: SW=%s, L=%d, C=%d",
                    "CL" if sw else "LC", ind, cap)
        return True

    async def start_tune(self, mode: int = TUNE_MODE_FULL) -> None:
        """Open a tune session and send the TUNE_MODE write.

        mode: 0=reset, 1=memory, 2=full, 3=fine.  The protocol has no
        progress field, so the session closes when the relay array stops
        moving (``TUNE_SETTLE_S`` after the last change), when nothing moved
        at all (``TUNE_NO_MOVE_S``), or at ``TUNE_HARD_TIMEOUT``.
        """
        await self._send(build_tune_frame(mode))
        self._tune_session = {
            "mode": mode,
            "started": time.monotonic(),
            "last_move": 0.0,
            "moves": 0,
            "origin": (self._sw, self._ind, self._cap),
        }
        self._tuning = True
        self._emit_change(force=True)
        logger.info("tune command sent: mode=%d", mode)

    def read_state(self) -> dict:
        """Snapshot of the cached tuner state.

        Keys are append-only: the browser renders this dict directly and the
        older fields are part of that contract.  ``tuning`` now means "a tune
        session is open" (it used to be a misread of the in-line bit);
        ``in_line`` is the real 0x03 state.
        """
        return {
            "connected": self._connected,
            "power": self._power,
            "power_raw": self._power_raw,
            "swr": self._swr,
            "rvs": self._rvs,
            "max_fwd": self._max_fwd,
            "sw": self._sw,
            "ind": self._ind,
            "cap": self._cap,
            "ind_uh": self._ind_uh,
            "cap_pf": self._cap_pf,
            "in_line": self._in_line,
            "tune_mode": self._tune_mode,
            "tune_trigger": self._tune_trigger,
            "tuning": self._tuning,
            "tx": self._tx,
            "freq": self._freq,
            "memory_id": self._memory_id,
            "version": self._version,
            "model": self._model,
            "hw_version": self._hw_version,
            "radio_name": self._radio_name,
            "rejects": self._reject_count,
            "last_update": self._last_update,
            "health": self._health_snapshot(time.monotonic()),
        }

    # ── Background worker ─────────────────────────────────────────

    async def _run(self) -> None:
        """Connect → receive loop; on drop, retry with capped backoff.

        The backoff is exponential with jitter so a tuner that is being
        power-cycled does not get a connect attempt every five seconds
        forever; any successful session resets it.
        """
        url = f"ws://{self.host}:{self.port}/"
        while not self._stopping:
            try:
                async with websockets.connect(url, ping_interval=None) as ws:
                    self._ws = ws
                    self._connected = True
                    self._connection_time = time.monotonic()
                    self._last_data_time = time.monotonic()
                    self._ping_sent_at = 0.0
                    self._ping_misses = 0
                    self._last_ping_at = 0.0
                    self._last_sync_at = 0.0
                    self._reject_count = 0
                    self._reconnect_delay = RECONNECT_DELAY_MIN
                    self._await_sync_relay = True
                    self._restore_pending = False
                    self._degraded_since = 0.0
                    logger.info("ATR-1000 connected: %s", url)
                    self._emit_change(force=True)
                    poll_task = asyncio.create_task(self._poll_loop())
                    try:
                        async for message in ws:
                            if isinstance(message, bytes):
                                self._last_data_time = time.monotonic()
                                self._handle_frame(message)
                    finally:
                        poll_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await poll_task
            except Exception as e:
                logger.warning("ATR-1000 connection error: %s", e)
                if self._connected and not self._stopping:
                    self._drop_times.append(time.monotonic())
            finally:
                self._ws = None
                if self._connected:
                    self._connected = False
                    # Device state is unknown after a drop: close the tune
                    # session, forget the link facts, keep what it measured.
                    self._finish_tune("tuner disconnected", notify=False)
                    self._in_line = None
                    self._tune_mode = None
                    self._tune_trigger = None
                    self._abort_auto_tune("tuner disconnected")
                    self._emit_change(force=True)
            if not self._stopping:
                delay = self._reconnect_delay
                self._reconnect_delay = min(delay * 2, RECONNECT_DELAY_MAX)
                logger.info("ATR-1000 reconnecting in %.0fs...", delay)
                await asyncio.sleep(delay)

    async def _poll_loop(self) -> None:
        """Per-connection scheduler: keepalive, writes, deadlines.

        Device traffic is kept to what it is for:

        * ``SYNC`` once on connect (and on the slow resync) — it answers with
          the full state dump, so it is never used as a heartbeat.
        * ``PING`` while idle — 3 bytes out, 3 bytes back.  Two unanswered
          pings mean the link is half-open (the ESP32 never closes the TCP
          connection), so the socket is dropped and rebuilt.  The library's
          own protocol ping is disabled: the vendor's browser client sends
          none, so ours is the only keepalive the device has to answer.
        * Nothing at all while a carrier is present: the device pushes METER
          on its own.  Silence longer than ``TX_AUTO_EXIT_SILENCE`` means our
          TX bookkeeping is stale, not the device.
        * The 频率联动 relay write is trailing-edge debounced: the deadline is
          recomputed every tick, so a VFO spin costs one write.
        """
        await self._send_sync()
        self._last_sync_at = time.monotonic()
        if self._pending_boot_check:
            # Read the device's open-count once: it proves our reboot landed.
            with suppress(Exception):
                await self._send(build_frame(SCMD_ROM_RECORDER))

        while True:
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=self._tick_delay())
            self._wake.clear()
            if self._stopping:
                return
            now = time.monotonic()

            # 频率联动: apply only once the VFO has been still for a moment.
            if (self._pending_freq is not None
                    and now - self._freq_changed_at >= FREQ_DEBOUNCE_S):
                await self._apply_pending_freq()

            # Auto-retune: queued full-tune frame + deferred SWR comparison
            await self._flush_auto_tune(now)

            # Tune session completion (relay motion + settle, or a deadline)
            self._check_tune_session(now)

            if self._tx:
                silence = now - self._last_data_time
                if silence > TX_AUTO_EXIT_SILENCE:
                    logger.warning("TX silence %.0fs, auto-exit TX state", silence)
                    self.notify_tx(False)
            else:
                await self._keepalive(now)
                if now - self._last_sync_at >= SYNC_INTERVAL_S:
                    await self._send_sync()
                    self._last_sync_at = now
                    self._log_health(now)
                if await self._health_tick(now):
                    return

    def _tick_delay(self) -> float:
        """Sleep until the next deadline instead of a fixed 1 s poll."""
        now = time.monotonic()
        delay = 1.0
        if self._pending_freq is not None:
            wait = FREQ_DEBOUNCE_S - (now - self._freq_changed_at)
            delay = min(delay, max(0.02, wait))
        if self._tuning:
            delay = min(delay, 0.25)
        return max(0.02, delay)

    async def _keepalive(self, now: float) -> None:
        """PING while idle; drop a half-open link instead of waiting for TCP."""
        if self._ping_sent_at:
            if now - self._ping_sent_at < PING_TIMEOUT_S:
                return
            self._ping_sent_at = 0.0
            self._ping_misses += 1
            self._miss_times.append(now)
            if self._ping_misses >= PING_MAX_MISSES:
                logger.warning(
                    "ATR-1000 keepalive lost (%d unanswered PINGs), "
                    "reconnecting", self._ping_misses)
                await self._reboot_or_reconnect(
                    "unresponsive: %d unanswered PINGs" % self._ping_misses)
                return
            logger.info("ATR-1000 keepalive miss %d/%d",
                        self._ping_misses, PING_MAX_MISSES)
            # Retry at once instead of waiting another full interval: a
            # stalled device is then dropped after two PING timeouts, not
            # after interval + timeout + timeout.
            self._last_ping_at = 0.0
        if now - self._last_ping_at >= PING_INTERVAL_S:
            try:
                await self._send(build_ping_frame())
            except Exception as e:
                logger.debug("PING send failed: %s", e)
                return
            self._last_ping_at = now
            self._ping_sent_at = now

    # ── Link health & automatic reboot ───────────────────────────

    @staticmethod
    def _prune_times(times: list, now: float, window: float) -> None:
        cutoff = now - window
        while times and times[0] < cutoff:
            times.pop(0)

    def _note_ping_reply(self, now: float) -> None:
        """A PING reply arrived: record its RTT and clear the miss streak."""
        if self._ping_sent_at:
            self._ping_rtts.append((now - self._ping_sent_at) * 1000.0)
            if len(self._ping_rtts) > 20:
                del self._ping_rtts[:-20]
        self._ping_sent_at = 0.0
        self._ping_misses = 0

    def _health_snapshot(self, now: float) -> dict:
        """Current link health — derived from frames we already exchange."""
        self._prune_times(self._miss_times, now, HEALTH_WINDOW_S)
        self._prune_times(self._drop_times, now, HEALTH_WINDOW_S)
        rtts = self._ping_rtts[-HEALTH_RTT_SAMPLES:]
        median = None
        if rtts:
            ordered = sorted(rtts)
            n = len(ordered)
            median = (ordered[n // 2] if n % 2
                      else (ordered[n // 2 - 1] + ordered[n // 2]) / 2.0)
        return {
            "rtt_last_ms": round(rtts[-1], 1) if rtts else None,
            "rtt_median_ms": round(median, 1) if median is not None else None,
            "ping_misses": len(self._miss_times),
            "drops": len(self._drop_times),
            "degraded": self._degraded_since > 0.0,
            "reboots": self._reboots,
            "last_reboot_reason": self._last_reboot_reason,
            "boot_count": self._boot_count,
        }

    def _health_fault(self, now: float) -> Optional[str]:
        """Return why the link is unhealthy, or None when it is fine."""
        snap = self._health_snapshot(now)
        if snap["ping_misses"] + snap["drops"] >= HEALTH_FAULTS:
            return ("faults in %ds: %d drop(s) + %d ping miss(es)"
                    % (HEALTH_WINDOW_S, snap["drops"], snap["ping_misses"]))
        med = snap["rtt_median_ms"]
        if med is not None and med >= HEALTH_RTT_MS:
            return "sluggish: PING RTT median %.0f ms" % med
        return None

    def _log_health(self, now: float) -> None:
        """One line per SYNC interval (10 min) so the trend is in the log."""
        snap = self._health_snapshot(now)
        logger.info(
            "ATR-1000 link: rtt median %s ms (last %s), 10m faults drops=%d "
            "misses=%d, reboots=%d",
            snap["rtt_median_ms"], snap["rtt_last_ms"],
            snap["drops"], snap["ping_misses"], snap["reboots"])

    def _can_reboot(self, now: float) -> bool:
        """Safety gate for the device reboot command."""
        if self._tx or self._tuning:
            return False
        if now < self._reboot_grace_until:
            return False
        if (self._last_reboot_at
                and now - self._last_reboot_at < REBOOT_COOLDOWN_S):
            return False
        self._prune_times(self._reboot_times, now, 3600.0)
        return len(self._reboot_times) < REBOOT_MAX_PER_HOUR

    async def _send_reboot(self, reason: str) -> None:
        """Send the device's own reboot command and arm the recovery state."""
        now = time.monotonic()
        relays = (self._sw, self._ind, self._cap)
        if relays != (0, 0, 0) and self._freq > 0:
            self._pre_reboot_relays = (self._freq,) + relays
        else:
            self._pre_reboot_relays = None
        self._reboots += 1
        self._reboot_times.append(now)
        self._last_reboot_at = now
        self._last_reboot_reason = reason
        self._reboot_grace_until = now + REBOOT_GRACE_S
        self._degraded_since = 0.0
        self._tune_session = None
        self._tuning = False
        self._pending_boot_check = True
        # Start the next connection with a clean fault window.
        self._miss_times.clear()
        self._drop_times.clear()
        self._ping_rtts.clear()
        self._ping_misses = 0
        logger.warning("ATR-1000 reboot: %s", reason)
        try:
            await self._send(build_reboot_frame())
        except Exception as e:
            logger.debug("reboot frame send failed: %s", e)

    async def _reboot_or_reconnect(self, reason: str) -> None:
        """Drop a dead socket, rebooting the device first when allowed."""
        ws = self._ws
        if ws is None:
            return
        if self._can_reboot(time.monotonic()):
            await self._send_reboot(reason)
        with suppress(Exception):
            await ws.close()

    async def _health_tick(self, now: float) -> bool:
        """Evaluate link health; return True when a reboot ended the link.

        Called once per poll tick while connected and not transmitting.
        Healthy → degraded must persist HEALTH_PERSIST_S before a reboot,
        and an event that clears (faster PINGs) resets the timer.
        """
        if now < self._reboot_grace_until:
            self._degraded_since = 0.0
            return False
        # During TX no keepalive runs; do not judge the link then either.
        if self._tx:
            return False
        reason = self._health_fault(now)
        if reason is None:
            if self._degraded_since:
                logger.info("ATR-1000 health recovered")
            self._degraded_since = 0.0
            return False
        if self._degraded_since == 0.0:
            self._degraded_since = now
            logger.warning("ATR-1000 health degraded: %s", reason)
        if now - self._degraded_since < HEALTH_PERSIST_S:
            return False
        if not self._can_reboot(now):
            return False
        await self._send_reboot(reason)
        ws = self._ws
        if ws is not None:
            with suppress(Exception):
                await ws.close()
        return True

    def _arm_restore_relays(self) -> None:
        """Queue a re-apply of the learned relays for the current frequency.

        Called when the device reports cleared relays (0/0/0) right after a
        connection: that is what a device reset leaves behind, and because
        the VFO did not move nothing else would ever rewrite them.
        """
        if self._freq <= 0:
            return
        if self._tx or self._tuning:
            self._restore_pending = True
            return
        self._pending_freq = self._freq
        self._freq_changed_at = time.monotonic()
        self._wake.set()

    async def _apply_pending_freq(self) -> None:
        """Worker-side 频率联动: apply the learned relays for this frequency.

        Skipped while transmitting (the array must not move under a carrier),
        while a tune session is open (the device owns the relays), and while
        the tuner is bypassed (relays are out of circuit — writing them is
        pure wear).  ``_pending_freq`` is cleared either way: a later
        ``notify_freq`` re-arms it.
        """
        freq, self._pending_freq = self._pending_freq, None
        if not freq or freq <= 0:
            return
        pre = self._pre_reboot_relays
        if pre is not None and pre[0] != freq:
            # Snapshot is for a frequency we have left — never consume it
            # for another one (and never re-arm it on a later reconnect).
            self._pre_reboot_relays = None
            pre = None
        if self._tx or self._tuning or (
                self._in_line is not None and not self._in_line):
            return
        storage = self._get_storage()
        params = None
        if storage is not None:
            try:
                params = storage.get_tune_params(freq)
            except Exception as e:
                logger.error("tune-params lookup failed for %d Hz: %s", freq, e)
        if not params:
            # No learned record: after our own reboot, restore the relays
            # that were in effect for this frequency before the reset.
            if pre is not None:
                params = pre[1:]
            else:
                return
        sw, ind, cap = params
        if (sw, ind, cap) == (self._sw, self._ind, self._cap):
            self._pre_reboot_relays = None
            return
        try:
            if await self.set_relay(sw, ind, cap):
                logger.info("auto-tune: %.1fkHz -> %s, L=%d, C=%d",
                            freq / 1000, "CL" if sw else "LC", ind, cap)
                self._pre_reboot_relays = None
        except Exception as e:
            logger.error("auto-tune set_relay failed for %d Hz: %s", freq, e)

    # ── Frame handling (runs in the worker task) ──────────────────

    def _handle_frame(self, data: bytes) -> None:
        """Dispatch one raw frame; all exceptions contained.

        A frame that fails validation is counted, not decoded: a truncated
        METER frame is indistinguishable from a reading once you start
        trusting its high half.
        """
        try:
            cmd, payload = self._parse_frame(data)
        except ValueError:
            self._note_reject(data)
            return
        try:
            if cmd == SCMD_METER_STATUS:
                self._handle_meter(payload)
            elif cmd == SCMD_RELAY_STATUS:
                self._handle_relay(payload)
            elif cmd == SCMD_TUNE_STATUS:
                self._handle_tune_bypass(payload)
            elif cmd == SCMD_TUNE_MODE:
                self._handle_tune_mode(payload)
            elif cmd == SCMD_MEMORY_STATUS:
                decoded = decode_mem_status(payload)
                if decoded is not None:
                    self._memory_id = decoded["id"]
            elif cmd == SCMD_RADIO_STATUS:
                decoded = decode_radio_status(payload)
                if decoded is not None:
                    self._radio_name = decoded["name"]
            elif cmd == SCMD_SYS_INFO:
                self._handle_sys_info(payload)
            elif cmd == SCMD_PING_REPLY:
                self._note_ping_reply(time.monotonic())
            elif cmd == SCMD_ROM_RECORDER:
                decoded = decode_rom_recorder(payload)
                if decoded is not None:
                    self._handle_boot_count(decoded["power_on_times"])
        except Exception:
            logger.exception("error handling ATR-1000 frame cmd=%d", cmd)

    def _note_reject(self, data: bytes) -> None:
        """Count a malformed frame and warn at most once per 30 s."""
        self._reject_count += 1
        now = time.monotonic()
        if now - self._reject_warned_at < 30.0:
            return
        self._reject_warned_at = now
        logger.warning(
            "ATR-1000 dropped malformed frame (%d total): %s",
            self._reject_count, data[:16].hex(" "))

    def _handle_boot_count(self, count: int) -> None:
        """ROM_RECORDER's power-on count — proof that a reboot landed."""
        previous, self._boot_count = self._boot_count, count
        if self._pending_boot_check:
            self._pending_boot_check = False
            if previous is not None and count > previous:
                logger.info(
                    "ATR-1000 reboot confirmed (power-on count %d → %d)",
                    previous, count)
            elif previous is not None:
                logger.warning(
                    "ATR-1000 reboot requested but power-on count stayed %d",
                    count)

    def _handle_sys_info(self, payload: bytes) -> None:
        decoded = decode_sys_info(payload)
        if decoded is None:
            return
        if self._version != decoded["version"]:
            logger.info("ATR-1000 firmware %s%s%s",
                        decoded["version"] or "?",
                        f" model {decoded['model']}" if decoded["model"] else "",
                        "")
        self._version = decoded["version"]
        self._model = decoded["model"] or self._model
        self._hw_version = decoded["hardware"]

    def _handle_meter(self, payload: bytes) -> None:
        decoded = decode_meter(payload)
        if decoded is None:
            return
        if decoded["fwd_adc"] == METER_ADC_UNMEASURED:
            # SYNC-burst placeholder (adc all ones + fwd = 2221.6 W): not a
            # measurement.  Feeding it through would learn the current relays
            # as SWR 1.00 at every SYNC, with no transmission at all.
            return
        swr = decoded["swr"]
        power = decoded["power"]
        self._swr = swr
        self._power = power
        self._power_raw = decoded["power_raw"]
        self._max_fwd = decoded["max_fwd"]
        self._rvs = decoded["rvs"] if decoded["rvs"] is not None else self._rvs
        self._last_update = time.time()
        now = time.monotonic()

        # Meter-driven repaint only — a tune session closing is its own
        # event, so the completion check lives in the worker tick.
        self._emit_change()

        # High-SWR auto-retune guard (decides only; the worker sends the frame)
        self._check_swr_retune(swr, power)

        # Stable-window learning on the METER stream while transmitting.
        # Measured power — not the server-side TX signal — decides this, so a
        # transmission from the radio panel or external software learns too
        # (sibling mrrc V5.8.5 fix). _tx drives PING suppression only.
        if self._tuning or power < LEARN_MIN_POWER or self._freq <= 0:
            return
        in_ignore_window = (
            (self._tx_started_at > 0 and now - self._tx_started_at < LEARN_IGNORE_WINDOW)
            or (self._relay_changed_at > 0 and now - self._relay_changed_at < LEARN_IGNORE_WINDOW)
        )
        if in_ignore_window:
            return
        self._learning.set_freq(self._freq)
        should_learn, median_swr = self._learning.add_sample(
            power, swr, self._sw, self._ind, self._cap)
        if should_learn and median_swr is not None:
            self._maybe_learn(median_swr)

    def _handle_relay(self, payload: bytes) -> None:
        decoded = decode_relay(payload)
        if decoded is None:
            return
        now = time.monotonic()
        old_relay = (self._sw, self._ind, self._cap)
        self._sw = decoded["sw"]
        self._ind = decoded["ind"]
        self._cap = decoded["cap"]
        new_relay = (self._sw, self._ind, self._cap)

        if new_relay != old_relay:
            # Repeat confirmations must not reset this: only real motion does.
            self._relay_changed_at = now
            session = self._tune_session
            if session is not None:
                session["moves"] += 1
                session["last_move"] = now

        if self._await_sync_relay:
            self._await_sync_relay = False
            cleared = new_relay == (0, 0, 0)
            pre = self._pre_reboot_relays
            same_freq = pre is not None and pre[0] == self._freq
            if self._freq > 0 and (cleared or same_freq):
                # The first RELAY after a connect is the SYNC reply.  All
                # zero means the device reset and dropped the match; a
                # firmware that restores some *other* relay state on boot
                # (v2.26.alpha7) is just as wrong for this frequency.  Put
                # the learned parameters back without waiting for a QSY.
                logger.info(
                    "ATR-1000 relays %s after connect — restoring learned "
                    "parameters for %.1f kHz",
                    "cleared" if cleared else "reset by reboot",
                    self._freq / 1000)
                self._last_relay_params = None  # no throttle on the restore
                self._arm_restore_relays()
            elif pre is not None:
                # The reboot snapshot belongs to another frequency; the
                # normal frequency-linkage path owns the current one.
                self._pre_reboot_relays = None

        self._ind_uh = decoded["ind_uh"]
        self._cap_pf = decoded["cap_pf"]
        self._last_update = time.time()
        self._learning.set_relay(self._sw, self._ind, self._cap)
        self._emit_change()

    def _handle_tune_bypass(self, payload: bytes) -> None:
        """0x03 = whether the tuner is in circuit.  Not progress."""
        in_line = decode_tune_bypass(payload)
        if in_line is None:
            return
        if in_line != self._in_line:
            logger.info("ATR-1000 tuner %s",
                        "in line" if in_line else "bypassed (through)")
        self._in_line = in_line
        self._emit_change()

    def _handle_tune_mode(self, payload: bytes) -> None:
        decoded = decode_tune_mode(payload)
        if decoded is None:
            return
        self._tune_mode = decoded["mode"]
        self._tune_trigger = decoded["trigger"]
        self._emit_change()

    # ── Tune session ──────────────────────────────────────────────

    def _check_tune_session(self, now: float) -> None:
        """Close a tune session on relay quiet, no motion, or the deadline.

        The device never reports progress, and it is the relay array that
        actually does the work: if it stopped moving, the tune is over.
        """
        session = self._tune_session
        if session is None:
            return
        elapsed = now - session["started"]
        if elapsed > TUNE_HARD_TIMEOUT:
            self._finish_tune("45s hard timeout")
        elif session["moves"]:
            if now - session["last_move"] >= TUNE_SETTLE_S:
                self._finish_tune("relay settled")
        elif elapsed >= TUNE_NO_MOVE_S:
            self._finish_tune("no relay motion")

    def _finish_tune(self, reason: str, notify: bool = True) -> None:
        """Close the session and arm the deferred SWR comparison (auto tune)."""
        if self._tune_session is None and not self._tuning:
            return
        self._tune_session = None
        self._tuning = False
        self._schedule_auto_tune_compare(reason)
        logger.info("tune session closed (%s)", reason)
        if notify:
            self._emit_change(force=True)

    # ── Learning dedup ────────────────────────────────────────────

    def _maybe_learn(self, median_swr: float) -> None:
        """Tiered dedup then storage.learn(): worse SWR → skip, unchanged
        (±0.01) → LEARN_DEDUP_COOLDOWN, improved → immediate."""
        storage = self._get_storage()
        if storage is None:
            return
        key = (self._freq // 1000, self._sw, self._ind, self._cap)
        prev = self._last_learned.get(key)
        now = time.monotonic()

        do_learn = True
        if prev:
            swr_delta = median_swr - prev["swr"]  # negative = improved
            if swr_delta > 0.01:
                do_learn = False                # worse — old params better
            elif swr_delta >= -0.01 and now - prev["time"] < LEARN_DEDUP_COOLDOWN:
                do_learn = False                # unchanged — cooldown

        if not do_learn:
            return
        try:
            if storage.learn(freq=self._freq, sw=self._sw, ind=self._ind,
                             cap=self._cap, swr=median_swr):
                self._last_learned[key] = {"swr": median_swr, "time": now}
                logger.info("learned: %.1fkHz SWR=%.2f, %s, L=%d, C=%d",
                            self._freq / 1000, median_swr,
                            "CL" if self._sw else "LC", self._ind, self._cap)
        except Exception as e:
            logger.error("failed to learn tuner params: %s", e)

    # ── High-SWR auto-retune guard ────────────────────────────────

    def _check_swr_retune(self, swr: float, power: float) -> None:
        """Queue one full tune when the operator transmits into a high SWR.

        Runs on the METER stream and only decides — the frame itself is sent
        by the worker (`_flush_auto_tune`), so all device I/O stays in one
        place. The operator's own transmission is the precondition: below
        SWR_RETUNE_MIN_POWER measured power nothing happens, which is why
        this guard can never key the radio. Ported from the sibling project
        (mrrc V5.8.0 `check_swr_retune`), with instance state instead of
        module globals so no locking is needed.
        """
        now = time.monotonic()
        if self._tuning or power < SWR_RETUNE_MIN_POWER or self._freq <= 0:
            self._swr_high_since = 0.0
            return
        if swr <= SWR_RETUNE_THRESHOLD:
            # Matched again — this frequency is eligible for a retune later.
            self._swr_high_since = 0.0
            self._retune_fail_count.pop(self._freq // 1000, None)
            return
        if (self._swr_high_freq == 0
                or abs(self._freq - self._swr_high_freq) > LEARN_FREQ_STEP):
            self._swr_high_since = 0.0        # QSY (or first sight) — new run
        self._swr_high_freq = self._freq
        if (self._relay_changed_at > 0
                and now - self._relay_changed_at < LEARN_IGNORE_WINDOW):
            self._swr_high_since = 0.0        # relays just moved, not settled
            return

        key = self._freq // 1000
        if self._retune_fail_count.get(key, 0) >= SWR_RETUNE_MAX_FAILS:
            if self._swr_high_since == 0.0:
                # Announce once per run, then stay quiet until the frequency
                # changes or the SWR recovers.
                self._swr_high_since = now
                logger.info(
                    "SWR %.2f still high, auto tune given up after %d tries "
                    "(%.1f kHz)", swr, SWR_RETUNE_MAX_FAILS, self._freq / 1000)
                self._emit_tune_event({
                    "phase": "auto_giveup", "freq": self._freq,
                    "swr_before": round(swr, 2), "swr_after": None,
                    "attempt": self._retune_fail_count[key], "message": "",
                })
            return

        if self._swr_high_since == 0.0:
            self._swr_high_since = now
        if (now - self._swr_high_since < SWR_RETUNE_DEBOUNCE
                or now - self._last_retune_at < SWR_RETUNE_COOLDOWN):
            return

        # Fire: queue ONE full-tune frame for the worker.
        self._retune_fail_count[key] = self._retune_fail_count.get(key, 0) + 1
        self._last_retune_at = now
        self._swr_high_since = 0.0
        self._auto_tune = {
            "freq": self._freq,
            "swr_before": swr,
            "relays": (self._sw, self._ind, self._cap),
            "count": self._retune_fail_count[key],
            "reason": "",
        }
        self._pending_tune_mode = 2
        self._wake.set()
        logger.info("SWR %.2f > %.1f at %.1f kHz, auto full tune (try %d)",
                    swr, SWR_RETUNE_THRESHOLD, self._freq / 1000,
                    self._auto_tune["count"])
        self._emit_tune_event({
            "phase": "auto_start", "freq": self._freq,
            "swr_before": round(swr, 2), "swr_after": None,
            "attempt": self._auto_tune["count"], "message": "",
        })

    def _emit_tune_event(self, event: dict) -> None:
        """Dispatch an auto-tune phase to the server callback (contained)."""
        cb = self.on_tune_event
        if cb is None:
            return
        try:
            cb(event)
        except Exception:
            logger.exception("on_tune_event callback failed")

    async def _flush_auto_tune(self, now: float) -> None:
        """Worker-side auto-tune step: send a queued full tune, then run the
        deferred post-tune comparison once its settle time has passed."""
        mode, self._pending_tune_mode = self._pending_tune_mode, None
        if mode is not None:
            try:
                await self.start_tune(mode)
            except Exception as e:
                logger.warning("auto tune send failed: %s", e)
                self._abort_auto_tune("send failed")
        if (self._auto_tune is not None and self._auto_tune_compare_at > 0
                and now >= self._auto_tune_compare_at):
            self._finish_auto_tune()

    def _schedule_auto_tune_compare(self, reason: str) -> None:
        """The first tuning-clear after an auto tune arms the deferred compare
        (later clears keep the original reason)."""
        if self._auto_tune is None or self._auto_tune_compare_at > 0:
            return
        self._auto_tune["reason"] = reason
        self._auto_tune_compare_at = (
            time.monotonic() + SWR_RETUNE_COMPARE_SETTLE)

    def _finish_auto_tune(self) -> None:
        """Compare SWR after an auto tune and write the relays back to the
        learned store when the match improved and landed inside the learn
        gate. The relays are never rolled back (design decision 3)."""
        snap, self._auto_tune = self._auto_tune, None
        self._auto_tune_compare_at = 0.0
        if snap is None:
            return
        final = self._swr
        improved = snap["swr_before"] - final
        if snap.get("reason") == "45s hard timeout":
            phase, message = "auto_timeout", "tune timeout (45s)"
        elif improved >= SWR_RETUNE_IMPROVED and 0 < final <= LEARN_SWR_MAX:
            phase, message = "auto_success", ""
            storage = self._get_storage()
            if storage is not None:
                try:
                    storage.learn(freq=snap["freq"], sw=self._sw,
                                  ind=self._ind, cap=self._cap,
                                  swr=final, force_update=True)
                except Exception as e:
                    logger.warning("auto-tune learn failed: %s", e)
        else:
            phase, message = "auto_no_improve", ""
        logger.info(
            "ATR-1000 auto tune %s: SWR %.2f → %.2f at %.1f kHz (try %d)",
            phase, snap["swr_before"], final, snap["freq"] / 1000, snap["count"])
        self._emit_tune_event({
            "phase": phase, "freq": snap["freq"], "message": message,
            "swr_before": round(snap["swr_before"], 2),
            "swr_after": round(final, 2), "attempt": snap["count"],
        })

    def _abort_auto_tune(self, reason: str) -> None:
        """Discard a pending auto-tune comparison (device gone / send failed)
        and close the UI's in-progress state with a terminal event."""
        snap, self._auto_tune = self._auto_tune, None
        self._auto_tune_compare_at = 0.0
        if snap is None:
            return
        logger.info("ATR-1000 auto tune aborted (%s) at %.1f kHz",
                    reason, snap["freq"] / 1000)
        self._emit_tune_event({
            "phase": "auto_aborted", "freq": snap["freq"], "message": reason,
            "swr_before": round(snap["swr_before"], 2), "swr_after": None,
            "attempt": snap["count"],
        })

    # ── Internals ─────────────────────────────────────────────────

    def _get_storage(self):
        """Explicit storage, else the sibling module's global storage."""
        if self._storage is not None:
            return self._storage
        if get_storage is None:
            return None
        try:
            return get_storage()
        except Exception as e:
            logger.error("get_storage() failed: %s", e)
            return None

    async def _send(self, data: bytes) -> None:
        """Write one binary frame (paced). Raises ConnectionError if gone.

        A token bucket (OUTBOUND_RATE frames/s sustained, OUTBOUND_BURST
        burst) makes it structurally impossible for any caller — a QSY
        storm, a tune loop, a bug — to flood the small ESP32.  Normal
        traffic is far below the bucket (PING 1/30 s, SYNC 1/600 s, relay
        writes ≥ 0.5 s apart), so it never waits.
        """
        ws = self._ws
        if ws is None:
            raise ConnectionError("ATR-1000 not connected")
        now = time.monotonic()
        elapsed = max(0.0, now - self._send_tokens_at)
        self._send_tokens = min(
            OUTBOUND_BURST, self._send_tokens + elapsed * OUTBOUND_RATE)
        self._send_tokens_at = now
        if self._send_tokens < 1.0:
            wait = (1.0 - self._send_tokens) / OUTBOUND_RATE
            await asyncio.sleep(wait)
            self._send_tokens = 0.0
            self._send_tokens_at = time.monotonic()
        else:
            self._send_tokens -= 1.0
        ws = self._ws
        if ws is None:
            raise ConnectionError("ATR-1000 not connected")
        await ws.send(data)

    async def _send_sync(self) -> None:
        try:
            await self._send(build_sync_frame())
        except Exception as e:
            logger.debug("SYNC send failed: %s", e)

    def _emit_change(self, force: bool = False) -> None:
        """Push the state snapshot to the server callback.

        Meter frames arrive at 10–30 Hz during a transmission and every one of
        them used to become a browser broadcast; coalescing at the source
        (<= 5/s) removes that load without changing what the page shows.
        Events (connect, tune open/close, bypass) pass ``force=True`` so they
        are never swallowed by the rate limit.
        """
        cb = self.on_change
        if cb is None:
            return
        now = time.monotonic()
        if not force and now - self._last_emit_at < EMIT_MIN_INTERVAL_S:
            return
        self._last_emit_at = now
        try:
            cb(self.read_state())
        except Exception:
            logger.exception("on_change callback failed")
