"""
Icom IC-7300 CI-V Controller
============================
Async CI-V protocol handler for the IC-7300 (and IC-7300MK2), the
Icom counterpart of ``backends/ft710/cat_controller.py``.

Unlike the Yaesu CAT port (one ASCII request → one ASCII response), the
IC-7300's single CI-V serial stream carries THREE kinds of traffic at
once:

1. responses to our commands (addressed to the controller, 0xE0),
2. transceive broadcasts (to==0x00: cmd 0x00 freq / cmd 0x01 mode),
3. the 0x27 0x00 scope-waveform segment stream,
4. plus bus echoes of our own transmissions.

Architecture: one daemon thread performs blocking ``ser.read()`` and
hands chunks to the asyncio loop via ``loop.call_soon_threadsafe``;
``_on_bytes`` feeds the incremental ``CivFrameParser`` and demuxes each
frame to the echo drop, the scope queue, the broadcast callback, or a
pending request future (keyed by command + sub-command byte).  All
writes are serialized through one asyncio.Lock; queries hold the lock
until their response arrives (timeout → one retry → CivTimeoutError),
set commands are fire-and-forget like the FT-710's ``send_set_command``.

CI-V sub-command bytes verified against wfview ``rigs/IC-7300.rig``
(github mirror eliggett/wfview) and hamlib ``rigs/icom/ic7300.c`` —
see the per-command comments.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from collections import deque
from typing import TYPE_CHECKING, Callable, Optional

import serial

if TYPE_CHECKING:                       # avoid a runtime import cycle:
    from backends.ic7300.civ_profiles import CivModelProfile

from backends.base import available_serial_ports_summary, empty_serial_port_hint
from serial_lines import release_modem_lines
from backends.ic7300.civ_codec import (
    CivFrame, CivFrameParser, build_frame,
    encode_freq_bcd, decode_freq_bcd,
    encode_level_bcd, decode_level_bcd,
    encode_bcd_byte, decode_bcd_byte,
    is_echo, parse_scope_segment, MODE_DATA_FLAG,
    CONTROLLER_ADDR, SCOPE_CMD, SCOPE_SUB_DATA,
)
from backends.ic7300.config_ic7300 import (
    CIV_ADDR, CIV_BAUD_RATE, SCOPE_SPAN_HZ,
    METER_SUB_S, METER_SUB_PO, METER_SUB_SWR, METER_SUB_ALC,
    METER_SUB_COMP,
)
from config import RECONNECT_BASE_DELAY, RECONNECT_MAX_DELAY

logger = logging.getLogger("ic7300.civ")

# ── CI-V command / sub-command bytes (all verified — see class docstring) ──
CMD_FREQ_BCAST = 0x00       # transceive broadcast: operating frequency
CMD_MODE_BCAST = 0x01       # transceive broadcast: operating mode (+FIL)
CMD_READ_FREQ = 0x03
CMD_READ_MODE = 0x04        # response data: mode byte + FIL byte (1-3)
# 0x00 = "send frequency data" (set).  0x05 is the **read** counterpart and
# 0x06 selects a whole VFO mode, so writing `05 <5 BCD>` (what this file did
# until 2026-11-14) is a read with five stray bytes: the radio answers nothing
# and the frequency never moves — measured on the G7250's LAN tunnel, where
# `00 00 00 05 07 00` took the radio from 21.008474 to 7.050000 in one shot
# while `FA <freq>` and `06 <freq> <mode>` were both ignored.
CMD_SET_FREQ = 0x00
# 0x01 = "send mode data" (set): `<mode> <filter>`.
CMD_SET_MODE = 0x01
CMD_SELECT_VFO_MODE = 0x06  # set freq+mode+filter in one frame (unused)
CMD_VFO = 0x07              # 00=A 01=B A0=equalize B0=swap
CMD_SPLIT = 0x0F            # data 00/01
CMD_ATT = 0x11              # data = attenuation dB (00 off / 20 on)
CMD_LEVEL = 0x14            # levels; first data byte = level selector
CMD_METER = 0x15            # meters; first data byte = meter selector
CMD_SWITCH = 0x16           # on/off switches; first data byte = selector
CMD_POWER = 0x18            # data 01=on / 00=off
CMD_SET_MODE_ITEM = 0x1A    # set-mode area; sub 0x05 = parameter items
CMD_TX = 0x1C               # sub 0x00 PTT (00/01), sub 0x01 tuner (00/01/02)
CMD_UNSEL_FREQ = 0x25       # sub 0x00 selected / 0x01 unselected freq
CMD_SCOPE = 0x27            # scope commands (see SCOPE_SUB_* below)

# 0x14 level selectors (wfview IC-7300.rig Commands\20-35)
LVL_AF = 0x01
LVL_RF_GAIN = 0x02
LVL_SQL = 0x03
LVL_NR = 0x06               # NR level — NOT 0x14 (spec guess corrected)
LVL_RF_POWER = 0x0A
LVL_MIC = 0x0B
LVL_COMP = 0x0E             # compressor level
LVL_NB = 0x12

# 0x16 switch selectors (wfview IC-7300.rig Commands\47-61)
SW_PREAMP = 0x02            # data 0=OFF 1=AMP1 2=AMP2
SW_AGC = 0x12               # data 0=OFF 1=FAST 2=MID 3=SLOW (hamlib agc_levels)
SW_NB = 0x22
SW_NR = 0x40
SW_COMP = 0x44

# 0x1C sub-commands
SUB_TX_PTT = 0x00
SUB_TX_TUNER = 0x01         # data 00=off 01=on 02=start tuning

# 0x26 = "mode + data + filter" on one VFO.  The first data byte is the VFO
# number, so the wire form is `26 <vfo> <mode> <data> <filter>`: Hamlib's
# icom_set_mode_x26 and the community's `FE FE 70 E0 26 00 01 01 FD` (USB-D on
# a G90) agree on the field order.  Only radios whose profile sets
# ``mode_set_with_data`` use it; it exists because on some of them (the G90)
# a *data mode* is a flag rather than a separate mode register, and only a data
# mode routes the ACC input to the transmitter.  It is a distinct byte from
# CMD_SELECT_VFO_MODE (0x06) and from CMD_SET_MODE (0x01) — all three set a
# mode, which is exactly why confusing them looks like "the radio ignores me".
CMD_VFO_MODE_DATA = 0x26
MODE_WITH_DATA_VFO = 0x00
#: Mode registers that are SSB — the only ones a data flag applies to.
SSB_MODE_REGS = (0x00, 0x01)

# 0x27 scope sub-commands (wfview IC-7300.rig Commands\167-181; Icom
# CI-V reference pp. 9-10).  NOTE: 0x10 is the scope DISPLAY on/off,
# 0x11 is the scope DATA OUTPUT on/off (Phase 2b spec had them merged).
SCOPE_SUB_DISPLAY = 0x10
SCOPE_SUB_DATA_OUT = 0x11
# 0x15 carries **all three** geometry fields in one frame: mode + centre +
# half-span.  0x12 ("scope span") and 0x14 ("read one segment") are inert on the
# G7250 — `27 12 <idx>` is only echoed and the pushed waveform's geometry never
# changes — while `27 15 00 <centre 5B> <half-span 5B>` moves it immediately
# (measured 2026-11-14: half-span field 48 000 → the written value).  That is
# also why the old partial write (`27 15 <half-span>`, no mode/centre) left the
# UI showing a span the radio had never taken.
SCOPE_SUB_GEOMETRY = 0x15
SCOPE_SUB_SPEED = 0x1A      # data 0=fast 1=mid 2=slow

# Set-mode item for "CI-V Transceive" ON at connect:
#   IC-7300:  1A 05 00 71 01 — item 0071 per hamlib ic7300.c
#             (RIG_FUNC_TRANSCEIVE extcmd {0x00, 0x71}) and wfview
#             IC-7300.rig Commands\95.
#   IC-7300MK2: 1A 05 00 89 01 — item 0089 per the IC-7300MK2 CI-V
#             Reference ("CI-V Transceive setting").  On the MK2,
#             item 0071 is "AF Output Level", NOT transceive.
# The backend selects this by radio model, independently of CI-V address.
SETMODE_CIV_TRANSCEIVE_ON = bytes((CMD_SET_MODE_ITEM, 0x05, 0x00, 0x71, 0x01))
SETMODE_CIV_TRANSCEIVE_MK2 = bytes((CMD_SET_MODE_ITEM, 0x05, 0x00, 0x89, 0x01))

# Icom IC-7300 Full Manual §19, footnote 3: power-on requires this
# approximate total number of consecutive FE bytes before the address.
POWER_ON_FE_COUNTS = {
    115200: 150,
    57600: 75,
    38400: 50,
    19200: 25,
    9600: 13,
    4800: 7,
}


def build_power_on_frame(baudrate: int, civ_addr: int) -> bytes:
    """Build documented 18 01 with the baud-dependent FE preamble."""
    standard = build_frame(CMD_POWER, b"\x01", to=civ_addr)
    count = POWER_ON_FE_COUNTS.get(baudrate)
    if count is None:
        logger.warning(
            "No documented CI-V power-on preamble for %d baud", baudrate
        )
        return standard
    return bytes((0xFE,)) * (count - 2) + standard


# Commands whose response is identified by cmd + first data byte.
_SUBKEYED_CMDS = frozenset((
    CMD_LEVEL, CMD_METER, CMD_SWITCH, CMD_SET_MODE_ITEM, CMD_TX,
    CMD_UNSEL_FREQ, CMD_SCOPE,
))

_DEFAULT_QUERY_TIMEOUT = 0.3    # per-attempt response timeout (seconds)
SCOPE_QUEUE_MAX_SEGMENTS = 44  # four complete 11-segment USB waveforms
_READ_CHUNK = 256               # reader-thread ser.read() size


class CivTimeoutError(Exception):
    """No response to a CI-V query after the initial attempt + one retry."""


class CivNakError(Exception):
    """The radio answered a set command with NG (0xFA)."""


def _pending_key(command: int, data: bytes) -> tuple:
    """Pending-request key: (cmd, sub) for sub-keyed families, else (cmd,)."""
    if command in _SUBKEYED_CMDS and data:
        return (command, data[0])
    return (command,)


class CivController:
    """Asynchronous CI-V protocol handler for the Icom IC-7300.

    Same public semantics as the FT-710 ``CatController`` (three command
    priority tiers, ``connected`` flag, exponential-backoff reconnect),
    but with a single shared reader demuxing responses / transceive
    broadcasts / scope segments.
    """

    def __init__(
        self,
        port: str,
        baudrate: int = CIV_BAUD_RATE,
        civ_addr: int = CIV_ADDR,
        query_timeout: float = _DEFAULT_QUERY_TIMEOUT,
        transceive_cmd: bytes = SETMODE_CIV_TRANSCEIVE_ON,
        profile: "Optional[CivModelProfile]" = None,
        att_steps: tuple = (0, 20),
        transport=None,
    ):
        self.port = port
        #: Optional serial-like transport (``read(n)`` / ``write(b)`` /
        #: ``close()`` / ``reset_input_buffer()``).  The G7250's CAT runs over
        #: its LAN CI-V tunnel instead of a COM port, and the reader/writer code
        #: below is identical either way — a transport is anything that blocks
        #: in ``read`` and returns bytes.  ``None`` keeps the pyserial path.
        self._transport = transport
        self.baudrate = baudrate
        self.civ_addr = civ_addr
        self.query_timeout = query_timeout
        # Set-mode item differs by radio model, not by its configurable
        # CI-V address. The backend passes the model's documented item.
        self._transceive_cmd = transceive_cmd
        self._ser: Optional[serial.Serial] = None
        self._lock = asyncio.Lock()
        self._connected = False
        # Failures since the last successful connect: the port list is printed on the
        # first one only, so a flapping bridge cannot flood the log.
        self._connect_failures = 0
        # Model profile (backends.ic7300.civ_profiles) supersedes the
        # hardcoded IC-7300 defaults; explicit keyword arguments always
        # win, so existing callers keep their behaviour unchanged.
        self._model = profile.display_name if profile is not None else "IC-7300"
        #: Model facts for the wire forms that differ per radio (attenuator
        #: on/off, 0x26 mode+data).  ``None`` keeps every pre-profile call
        #: site byte-for-byte identical to the IC-7300 behaviour.
        self._profile = profile
        #: Has this radio answered 0x26?  None = not probed yet (assume yes,
        #: so a caller that never connected still emits the profile's form).
        self._mode_with_data_ok: Optional[bool] = None
        self._att_steps = tuple(att_steps) if att_steps else (0, 20)
        queue_segments = (profile.scope_queue_segments if profile is not None
                          else SCOPE_QUEUE_MAX_SEGMENTS)
        # Priority preemption flag — same semantics as CatController:
        # set by send_priority_set_command (PTT/tune) so queued/in-flight
        # poll queries yield the serial lock as soon as possible.
        self._cancel_polls: asyncio.Event = asyncio.Event()

        # ── Reader / demux state ────────────────────────────────────
        self._parser = CivFrameParser()
        self._last_sent: bytes = b""
        self._pending: dict[tuple, deque[asyncio.Future]] = {}
        self._pending_acks: deque[asyncio.Future] = deque()
        # Parsed 0x27 0x00 scope segments. Keep only a few complete USB
        # waveforms so a paused consumer resumes with fresh radio data.
        #: True while a producer is draining ``scope_queue``. ``CivScopeProducer``
        #: sets it in ``start()``/``stop()``; the drop warning is gated on it so
        #: an idle box with no waterfall open stays quiet.
        self.scope_consumer_active: bool = False
        self.scope_queue: asyncio.Queue = asyncio.Queue(
            maxsize=queue_segments
        )
        self.scope_queue_drops = 0
        self._broadcast_cb: Optional[Callable[[str, object], None]] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        # Scope geometry as this controller last wrote it (`27 15` needs all
        # three fields; see SCOPE_SUB_GEOMETRY).  The centre is the VFO the
        # waterfall is drawn around, so it comes from the last frequency we
        # read or wrote.
        self._scope_mode = 0
        self._scope_half_span = SCOPE_SPAN_HZ.get(5, 100_000)
        self._last_freq_hz = 0
        self._reader_thread: Optional[threading.Thread] = None
        self._reader_running = False
        # Last FIL selection (1-3) seen in a mode response; mode-sets
        # re-send it so changing mode keeps the selected IF filter.
        self._fil = 1
        # Last operating mode seen or written (CI-V mode register, plus the
        # DATA flag on radios that carry one).  ``set_filter_width`` has to
        # name the current mode when it re-writes mode+filter; caching it
        # removes a query from the FT8 mode-switch path (a timeout there
        # surfaced as "set_filter_width(3000 Hz) refused" / 500
        # mode_switch_failed on IC-705) and keeps the write working while
        # the CI-V bus is busy streaming scope data.
        self._last_mode: Optional[int] = None

    # ── Connection Management ──────────────────────────────────────

    @staticmethod
    def _is_device_fatal(exc: Exception) -> bool:
        """True only for device-level failures; False for transient I/O.

        Mirrors CatController._is_device_fatal: only real device loss
        (unplug, port gone) may latch connected=False — transient write
        contention must not flap the UI's "radio disconnected" state.
        """
        if isinstance(exc, serial.SerialTimeoutException):
            return False
        if isinstance(exc, serial.SerialException):
            return True
        if isinstance(exc, OSError):
            # errno 6 = ENXIO "Device not configured", 19 = ENODEV
            return exc.errno in (6, 19)
        return True

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def model(self) -> str:
        return self._model

    async def connect(self) -> bool:
        """Open the serial port, start the reader, enable CI-V transceive."""
        try:
            if self._transport is not None:
                logger.info("Opening CI-V over the network transport (CI-V 0x%02X)",
                            self.civ_addr)
                opener = getattr(self._transport, "open_async", None)
                if opener is not None:
                    await opener()
                else:
                    await asyncio.to_thread(self._transport.open)
                self._ser = self._transport
            else:
                logger.info("Opening CI-V port %s at %d baud", self.port, self.baudrate)
            def _open():
                s = serial.Serial(
                    port=self.port,
                    baudrate=self.baudrate,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=0.1,        # reader-thread read quantum
                    write_timeout=1.0,
                    xonxoff=False,
                    rtscts=False,
                )
                # pyserial asserts DTR/RTS at open; an Icom whose menu
                # USB SEND=RTS (or USB Keying=DTR/RTS) keys the transmitter
                # off the line alone, before a single CI-V byte is written.
                release_modem_lines(s)
                return s

            if self._transport is None:
                self._ser = await asyncio.to_thread(_open)
            ser = self._ser
            if ser is None:                    # defensive: both branches set it
                raise serial.SerialException("serial port did not open")
            await asyncio.to_thread(ser.reset_input_buffer)
            self._parser = CivFrameParser()
            self._loop = asyncio.get_running_loop()
            self._connected = True
            self._start_reader()

            # Enable CI-V transceive so front-panel knob/mode changes are
            # broadcast (cmd 0x00/0x01) without polling.  Empty = the model has
            # no documented set-mode item (Xiegu G7250): sending a guessed
            # 0x1A 05 payload could set an unrelated radio parameter, so the
            # backend polls instead and this step is skipped entirely.
            if self._transceive_cmd:
                await self.send_set_command(self._transceive_cmd)
            self._connect_failures = 0
            # The G90's data-mode wire form has to be decided once per session,
            # not guessed per keystroke: set commands are fire-and-forget here,
            # so a refused 0x26 never surfaces as a return value.  A firmware
            # without it loses USB-D/LSB-D, and that is the difference between
            # the ACC input being used and a carrier with no audio.
            if self._profile is not None and self._profile.mode_set_with_data:
                await self._probe_mode_with_data()
            logger.info("Connected to IC-7300 (CI-V 0x%02X) on %s",
                        self.civ_addr, self.port)
            return True
        except Exception as e:
            # The FT-710 controller already printed the candidate ports here; this one
            # printed nothing, so the 2026-10-26 field bundle (20261026-194408-16d0)
            # could not answer the only question that mattered — whether the IC-7300's
            # own /dev/ttyACM0 existed on that box. Print it once per outage (an
            # unstable bridge flaps 30+ times a day) and name an empty port outright.
            self._connect_failures += 1
            if self._connect_failures == 1:
                logger.error("Failed to connect to %s: %s", self.port, e)
                hint = empty_serial_port_hint(self.port)
                if hint:
                    logger.error("%s", hint)
                logger.error("Available serial ports: %s",
                             available_serial_ports_summary())
            else:
                logger.debug("Failed to connect to %s: %s", self.port, e)
            await self._cleanup()
            return False

    async def disconnect(self) -> None:
        """Stop the reader and close the serial port."""
        logger.info("Disconnecting from %s", self.port)
        self._connected = False
        await self._cleanup()

    async def _cleanup(self):
        self._reader_running = False
        if self._reader_thread is not None:
            await asyncio.to_thread(self._reader_thread.join, 1.0)
            self._reader_thread = None
        if self._ser is not None:
            try:
                await asyncio.to_thread(self._ser.close)
            except Exception:
                pass
            self._ser = None
        self._fail_all_pending(CivTimeoutError("connection closed"))

    async def reconnect_loop(self) -> bool:
        """Attempt reconnection with exponential backoff."""
        delay = RECONNECT_BASE_DELAY
        while True:
            logger.info("Attempting reconnect to %s (delay=%.1fs)...", self.port, delay)
            if await self.connect():
                logger.info("Reconnected to %s", self.port)
                return True
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_DELAY)

    # ── Reader thread & frame demux ────────────────────────────────

    def _start_reader(self) -> None:
        self._reader_running = True
        self._reader_thread = threading.Thread(
            target=self._reader_main, name="civ-reader", daemon=True)
        self._reader_thread.start()

    def _reader_main(self) -> None:
        """Blocking serial reader; hands chunks to the asyncio loop."""
        while self._reader_running:
            ser = self._ser
            if ser is None:
                return
            try:
                chunk = ser.read(_READ_CHUNK)
            except Exception as e:
                if not self._reader_running:
                    return
                logger.error("CI-V serial read error: %s", e)
                if self._is_device_fatal(e) and self._loop is not None:
                    self._loop.call_soon_threadsafe(self._on_device_lost)
                return
            if chunk and self._loop is not None:
                try:
                    self._loop.call_soon_threadsafe(self._on_bytes, chunk)
                except RuntimeError:
                    return  # loop closed (shutdown)

    def _on_device_lost(self) -> None:
        """Handle a fatal device error (runs on the asyncio loop)."""
        self._connected = False
        self._fail_all_pending(CivTimeoutError("device lost"))

    def _fail_all_pending(self, exc: Exception) -> None:
        for dq in self._pending.values():
            while dq:
                fut = dq.popleft()
                if not fut.done():
                    fut.set_exception(exc)
        self._pending.clear()
        while self._pending_acks:
            fut = self._pending_acks.popleft()
            if not fut.done():
                fut.set_exception(exc)

    def _on_bytes(self, data: bytes) -> None:
        """Feed the parser and demux complete frames (asyncio loop)."""
        for frame in self._parser.feed(data):
            self._demux(frame)

    def _demux(self, frame: CivFrame) -> None:
        """Route one parsed CI-V frame to its consumer."""
        # 1. Our own traffic echoed on the bus (from == controller).
        if frame.from_addr == CONTROLLER_ADDR:
            if not is_echo(frame, self._last_sent):
                logger.debug("dropping own non-echo frame: %s", bytes(frame).hex())
            return
        # 2. Scope waveform segment stream.
        if frame.command == SCOPE_CMD and frame.data[:1] == bytes((SCOPE_SUB_DATA,)):
            seg = parse_scope_segment(frame)
            if seg is not None:
                self._enqueue_scope_segment(seg)
            return
        # 3. Transceive broadcasts (to==0x00) and freq/mode broadcasts.
        if frame.to == 0x00 or frame.command in (CMD_FREQ_BCAST, CMD_MODE_BCAST):
            self._handle_broadcast(frame)
            return
        # 4. OK / NG acknowledgements resolve set-with-ack futures.
        if frame.command == 0xFB or frame.command == 0xFA:  # OK / NG
            if self._pending_acks:
                fut = self._pending_acks.popleft()
                if not fut.done():
                    if frame.command == 0xFB:
                        fut.set_result(True)
                    else:
                        fut.set_exception(CivNakError("radio rejected command (NG)"))
            else:
                logger.debug("unmatched %s", "OK" if frame.command == 0xFB else "NG")
            return
        # 5. Command responses: match against pending requests (FIFO).
        key = _pending_key(frame.command, frame.data)
        dq = self._pending.get(key)
        if dq:
            fut = dq.popleft()
            if not dq:
                del self._pending[key]
            if not fut.done():
                fut.set_result(frame)
            return
        logger.debug("unmatched CI-V frame dropped: %s", bytes(frame).hex())

    def _enqueue_scope_segment(self, segment: object) -> None:
        """Enqueue a scope segment, dropping the oldest when at capacity."""
        if self.scope_queue.full():
            try:
                self.scope_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            else:
                self.scope_queue_drops += 1
                # Only a queue nobody drains is *not news*: with no waterfall
                # open the radio keeps sending whole sweeps (the G7250's LAN
                # tunnel: ~8.5 frames/s, 497 B each) and the producer is stopped,
                # so the queue is full by design. On an idle box that warned
                # 6,700 times a day (2026-11-13, 1.28.58 field, drops=6000 after
                # 20 minutes) and buried everything else in the log. The counter
                # still climbs; only the line is gated.
                if self.scope_consumer_active and (
                        self.scope_queue_drops == 1
                        or self.scope_queue_drops % 100 == 0):
                    logger.warning(
                        "CI-V scope queue full; dropped oldest segment "
                        "(drops=%d, max=%d)",
                        self.scope_queue_drops,
                        self.scope_queue.maxsize,
                    )
        self.scope_queue.put_nowait(segment)

    def _handle_broadcast(self, frame: CivFrame) -> None:
        """Parse a transceive broadcast and notify the state layer."""
        if self._broadcast_cb is None:
            return
        try:
            if frame.command == CMD_FREQ_BCAST and frame.data:
                self._broadcast_cb("vfo_a_freq", decode_freq_bcd(frame.data))
            elif frame.command == CMD_MODE_BCAST and len(frame.data) >= 1:
                # Two reply shapes exist in the family: [mode, filter] (IC-7300
                # & friends) and [mode, data, filter] (newer radios, see
                # wfview's parse of payload sizes 2 and 3).  Reading data[1]
                # as the filter on a 3-byte frame would take the data flag
                # for a FIL number; the filter is always the LAST byte.
                mode = frame.data[0]
                self._last_mode = mode
                if len(frame.data) >= 2:
                    fil = frame.data[-1]
                    if 1 <= fil <= 3:
                        self._fil = fil
                        self._broadcast_cb("filter_width", fil)
                self._broadcast_cb("mode", mode)
        except ValueError as e:
            logger.debug("broadcast parse error: %s", e)

    def set_broadcast_callback(self, cb: Optional[Callable[[str, object], None]]) -> None:
        """Register cb(field, value) for transceive (0x00/0x01) frames."""
        self._broadcast_cb = cb

    # ── Low-level I/O ──────────────────────────────────────────────

    async def _write(self, data: bytes) -> None:
        """Write a raw frame (threaded) and remember it for echo drop."""
        if self._ser is None or not self._ser.is_open:
            raise serial.SerialException("Port not open")
        ser = self._ser          # narrowed: the closure below needs a
                                 # non-Optional binding

        def _w():
            ser.write(data)
            ser.flush()

        await asyncio.to_thread(_w)
        self._last_sent = data
        # No Yaesu-style inter-command delay needed on CI-V.

    def _register_pending(self, key: tuple) -> asyncio.Future:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending.setdefault(key, deque()).append(fut)
        return fut

    def _unregister_pending(self, key: tuple, fut: asyncio.Future) -> None:
        dq = self._pending.get(key)
        if dq is None:
            return
        try:
            dq.remove(fut)
        except ValueError:
            pass
        if not dq:
            self._pending.pop(key, None)

    async def transact(
        self,
        command: int,
        data: bytes = b"",
        timeout: Optional[float] = None,
    ) -> CivFrame:
        """Send a query and wait for the matching response frame.

        Holds the serial lock until the response arrives.  On timeout
        the query is retried once, then CivTimeoutError is raised.
        Caller must hold self._lock (or be send_command).
        """
        key = _pending_key(command, data)
        raw = build_frame(command, data, to=self.civ_addr)
        attempt_timeout = timeout if timeout is not None else self.query_timeout
        for attempt in (0, 1):      # initial try + one retry
            fut = self._register_pending(key)
            try:
                await self._write(raw)
                return await asyncio.wait_for(fut, attempt_timeout)
            except asyncio.TimeoutError:
                if attempt == 0:
                    logger.debug("CI-V query %02X timeout — retrying once", command)
                    continue
                raise CivTimeoutError(
                    f"no response to CI-V cmd 0x{command:02X} "
                    f"(2 attempts x {attempt_timeout}s)")
            finally:
                self._unregister_pending(key, fut)
        raise CivTimeoutError(f"no response to CI-V cmd 0x{command:02X}")

    async def set_with_ack(
        self,
        command: int,
        data: bytes = b"",
        timeout: Optional[float] = None,
    ) -> bool:
        """Send a set command and wait for the OK (0xFB) acknowledgement.

        Raises CivNakError on NG (0xFA), CivTimeoutError after one retry.
        Caller must hold self._lock.
        """
        loop = asyncio.get_running_loop()
        raw = build_frame(command, data, to=self.civ_addr)
        attempt_timeout = timeout if timeout is not None else self.query_timeout
        for attempt in (0, 1):
            fut: asyncio.Future = loop.create_future()
            self._pending_acks.append(fut)
            try:
                await self._write(raw)
                return await asyncio.wait_for(fut, attempt_timeout)
            except asyncio.TimeoutError:
                if attempt == 0:
                    continue
                raise CivTimeoutError(
                    f"no OK/NG for CI-V cmd 0x{command:02X}")
            finally:
                try:
                    self._pending_acks.remove(fut)
                except ValueError:
                    pass
        raise CivTimeoutError(f"no OK/NG for CI-V cmd 0x{command:02X}")

    # ── Command Interface (three priority tiers, CatController parity) ──

    async def send_command(self, cmd, timeout: Optional[float] = None):
        """Send a CI-V query and return the response frame (or None).

        ``cmd`` is either an int command byte (no data) or a bytes
        payload whose first byte is the command byte (rest = data).
        Returns None on timeout/error instead of raising — poll-loop
        parity with the FT-710's send_command.
        """
        if self._cancel_polls.is_set():
            return None
        command, data = self._split_cmd(cmd)
        await self._lock.acquire()
        try:
            if self._cancel_polls.is_set():
                return None
            if not self._connected or self._ser is None:
                return None
            try:
                return await self.transact(command, data, timeout)
            except CivTimeoutError as e:
                logger.debug("send_command %02X: %s", command, e)
                return None
            except Exception as e:
                logger.error("CI-V exchange error for cmd %02X: %s", command, e)
                if self._is_device_fatal(e):
                    self._connected = False
                return None
        finally:
            self._lock.release()

    async def send_set_command(self, cmd) -> bool:
        """Fire-and-forget set command (write-only, lock held briefly).

        ``cmd`` is an int command byte, or a bytes payload whose first
        byte is the command byte (rest = data).
        """
        command, data = self._split_cmd(cmd)
        async with self._lock:
            if not self._connected or self._ser is None:
                return False
            try:
                await self._write(build_frame(command, data, to=self.civ_addr))
                return True
            except Exception as e:
                logger.error("CI-V write error for cmd %02X: %s", command, e)
                if self._is_device_fatal(e):
                    self._connected = False
                return False

    async def send_priority_set_command(self, cmd) -> bool:
        """High-priority set command that preempts poll queries.

        Same contract as CatController.send_priority_set_command: sets
        _cancel_polls so queued/in-flight polls yield the serial lock,
        then writes without waiting for a response.  Used for PTT/tune.
        """
        command, data = self._split_cmd(cmd)
        self._cancel_polls.set()
        try:
            # Brief yield so an in-flight poll can see the cancel flag.
            await asyncio.sleep(0.005)
            async with self._lock:
                self._cancel_polls.clear()
                if not self._connected or self._ser is None:
                    return False
                try:
                    await self._write(build_frame(command, data, to=self.civ_addr))
                    return True
                except Exception as e:
                    logger.error("CI-V priority write error cmd %02X: %s", command, e)
                    if self._is_device_fatal(e):
                        self._connected = False
                    return False
        finally:
            self._cancel_polls.clear()

    @staticmethod
    def _split_cmd(cmd) -> tuple[int, bytes]:
        """Normalize a command argument into (command byte, data)."""
        if isinstance(cmd, int):
            return cmd, b""
        if isinstance(cmd, (bytes, bytearray)):
            if not cmd:
                raise ValueError("empty CI-V command")
            return cmd[0], bytes(cmd[1:])
        # str: hex payload, e.g. "1C0001" -> cmd 0x1C data 00 01
        raw = bytes.fromhex(cmd)
        return raw[0], raw[1:]

    async def query(self, cmd, timeout: Optional[float] = None):
        """Alias for send_command (ABC parity with CatController.query)."""
        return await self.send_command(cmd, timeout=timeout)

    async def set(self, cmd) -> bool:
        """Alias for send_set_command (ABC parity with CatController.set)."""
        return await self.send_set_command(cmd)

    # ── Query/set helpers ──────────────────────────────────────────

    async def _query_data(self, command: int, sub: Optional[int] = None,
                          timeout: Optional[float] = None) -> Optional[bytes]:
        """Query cmd[/sub] and return the response data bytes (or None)."""
        data = bytes((sub,)) if sub is not None else b""
        frame = await self.send_command(bytes((command,)) + data, timeout=timeout)
        if frame is None:
            return None
        return frame.data

    async def _level_query(self, command: int, sub: int,
                           timeout: Optional[float] = None) -> Optional[int]:
        """Query a sub-keyed command and decode its trailing BCD level."""
        data = await self._query_data(command, sub, timeout=timeout)
        if data is None or len(data) < 2:
            return None
        try:
            return decode_level_bcd(data[1:])
        except ValueError:
            return None

    async def _switch_query(self, sub: int, timeout: Optional[float] = None) -> Optional[int]:
        """Query a 0x16 on/off (or small-enum) switch."""
        data = await self._query_data(CMD_SWITCH, sub, timeout=timeout)
        if data is None or len(data) < 2:
            return None
        return data[1]

    async def _level_set(self, sub: int, value: int) -> bool:
        return await self.send_set_command(
            bytes((CMD_LEVEL, sub)) + encode_level_bcd(value))

    async def _switch_set(self, sub: int, value: int) -> bool:
        return await self.send_set_command(bytes((CMD_SWITCH, sub, value)))

    @staticmethod
    def _pct_to_raw(value: int) -> int:
        """Map a 0-100 UI percent to the CI-V 0-255 level range."""
        return max(0, min(255, round(value * 255 / 100)))

    @staticmethod
    def _raw_to_pct(raw: int) -> int:
        """Map a CI-V 0-255 level back to the 0-100 UI percent range."""
        return max(0, min(100, round(raw * 100 / 255)))

    # ── High-Level Command Helpers ─────────────────────────────────

    async def set_frequency(self, freq_hz: int, vfo: str = "A") -> bool:
        if vfo.upper() != "A":
            # No direct VFO-B set (capabilities.vfo_b_direct=False);
            # swap-read-swap is unsafe while the user may be operating.
            return False
        # Select VFO A first.  A bare `00 <freq>` is **silently dropped while
        # the radio is showing a memory channel** — measured 2026-11-14 on the
        # G7250: the same write that moves the VFO from the app is ignored after
        # a memory recall, and the next poll reads the old value back, so the UI
        # "调了又跳回去".  `07 00` is idempotent and made the write take 4/4.
        await self.send_set_command(bytes((CMD_VFO, 0x00)))
        ok = await self.send_set_command(
            bytes((CMD_SET_FREQ,)) + encode_freq_bcd(freq_hz))
        if ok:
            self._last_freq_hz = freq_hz
        return ok

    async def get_active_vfo(self, timeout: Optional[float] = None) -> Optional[str]:
        """CI-V has no selected-VFO query; transceive doesn't report it."""
        return None

    async def get_frequency(self, vfo: str = "A", timeout: Optional[float] = None) -> Optional[int]:
        if vfo.upper() == "A":
            data = await self._query_data(CMD_READ_FREQ, timeout=timeout)
        else:
            # Unselected (VFO-B) frequency: cmd 0x25 sub 0x01.  Supported
            # on the IC-7300 (hamlib ic7300.c: .x25x26_always = 1).
            data = await self._query_data(CMD_UNSEL_FREQ, 0x01, timeout=timeout)
            if data is not None and len(data) >= 6 and data[0] == 0x01:
                data = data[1:]
        if data is None or not data:
            return None
        try:
            freq = decode_freq_bcd(data[:5])
            if vfo.upper() == "A" and freq:
                self._last_freq_hz = freq
            return freq
        except ValueError:
            return None

    async def set_mode(self, mode_num: int) -> bool:
        # Mode-set carries the FIL byte too; re-send the current filter
        # selection so a mode change doesn't silently reset it.
        return await self._set_mode_and_filter(mode_num, self._fil)

    async def _set_mode_and_filter(self, mode_num: int, fil: int) -> bool:
        """Write mode+filter in whichever form this model's profile declares.

        ``01 <mode> <fil>`` (Icom "send mode data") is the default and stays
        byte-for-byte unchanged.  ``26 <vfo> <mode> <data> <fil>`` is needed
        where SSB data mode is a *flag* (G90: USB-D/LSB-D): sending the plain
        form there leaves the data mode, and on that radio un-mutes the hand
        mic while the ACC input carrying our audio is no longer selected.
        """
        p = self._profile
        register = mode_num & 0xFF
        wants_data = bool(mode_num & MODE_DATA_FLAG)
        if (p is not None and p.mode_set_with_data
                and (self._mode_with_data_ok is None
                     or self._mode_with_data_ok)):
            # An explicit 0x100|reg asks for the data flag; ``ssb_data_mode``
            # is the older "every SSB set carries it" switch, kept for profiles
            # that do not enumerate the data variants as their own modes.
            data_flag = 0x01 if (wants_data or (
                p.ssb_data_mode and register in SSB_MODE_REGS)) else 0x00
            ok = await self.send_set_command(
                bytes((CMD_VFO_MODE_DATA, MODE_WITH_DATA_VFO,
                       register, data_flag, fil)))
        else:
            cmd = (p.fallback_mode_set_cmd if p is not None else CMD_SET_MODE)
            ok = await self.send_set_command(
                bytes((cmd, register, fil)))
        if ok:
            self._last_mode = mode_num
        return ok

    async def _probe_mode_with_data(self) -> Optional[bool]:
        """Ask the radio once whether it understands 0x26; cache the answer.

        A radio that refuses keeps working through 0x01 — it just cannot be put
        into a data mode from here, which on a G90 means the ACC line input may
        stay unselected while transmitting.  That is said out loud once instead
        of being discovered as "carrier, no audio".
        """
        if not self._connected or self._ser is None:
            return None
        if self._mode_with_data_ok is not None:
            return self._mode_with_data_ok
        ok = False
        await self._lock.acquire()
        try:
            try:
                await self.transact(CMD_VFO_MODE_DATA,
                                    bytes((MODE_WITH_DATA_VFO,)), 0.6)
                ok = True
            except Exception:                                  # noqa: BLE001
                ok = False
        finally:
            self._lock.release()
        self._mode_with_data_ok = ok
        if not ok:
            logger.warning(
                "%s does not answer CI-V 0x26 (mode + data) — this firmware "
                "predates it. Falling back to 0x01: mode changes work, but a "
                "data mode (USB-D/LSB-D) cannot be selected from here, and the "
                "radio only routes its ACC input while in a data mode.",
                self._model)
        return ok

    @staticmethod
    def _parse_mode_with_data(data: Optional[bytes]) -> Optional[tuple]:
        """Decode a ``26 <vfo>`` reply into ``(mode, data_flag, filter)``.

        Two shapes are in the wild and both are accepted: the manual's
        "3 chars" (mode, data, filter) and the Icom/Hamlib form that echoes
        the VFO byte first (26 00 mode data filter — `icom_get_mode_x26`
        reads `modebuf[2]`/`modebuf[4]`).  Length decides, so the ambiguity
        of a leading 0x00 mode byte cannot bite.
        """
        if data is None:
            return None
        if len(data) >= 4 and data[0] == MODE_WITH_DATA_VFO:
            return data[1], data[2], data[3]
        if len(data) == 3:
            return data[0], data[1], data[2]
        return None

    async def get_mode(self, timeout: Optional[float] = None) -> Optional[int]:
        p = self._profile
        if (p is not None and p.mode_set_with_data
                and (self._mode_with_data_ok is None
                     or self._mode_with_data_ok)):
            # The data flag is only visible through 0x26 — `04` answers the
            # same register for USB and USB-D (G90 manual Table 3 note).
            raw = await self._query_data(CMD_VFO_MODE_DATA, MODE_WITH_DATA_VFO,
                                         timeout=timeout)
            parsed = self._parse_mode_with_data(raw)
            if parsed is not None:
                mode, data_flag, fil = parsed
                if 1 <= fil <= 3:
                    self._fil = fil
                value = (mode | MODE_DATA_FLAG) if data_flag else mode
                self._last_mode = value
                return value
        data = await self._query_data(CMD_READ_MODE, timeout=timeout)
        if data is None or not data:
            return None
        # 1-byte replies carry mode only; 2-byte [mode, filter] is the
        # IC-7300 family; 3-byte [mode, data, filter] appears on newer
        # radios.  The filter (when present) is the last byte.
        if len(data) >= 2:
            fil = data[-1]
            if 1 <= fil <= 3:
                self._fil = fil
        self._last_mode = data[0]
        return data[0]

    async def set_ptt(self, tx: bool) -> bool:
        return await self.send_priority_set_command(
            bytes((CMD_TX, SUB_TX_PTT, 0x01 if tx else 0x00)))

    async def set_tune(self, tune: bool) -> bool:
        # IC-7300 internal-ATU tune: 1C 01 02 starts tuning (the radio
        # transmits a carrier and tunes itself), 1C 01 00 switches the
        # tuner off.  Per the Icom CI-V reference, cmd 1C sub 01.
        # TODO(hw-verify): confirm the rig keys its own carrier on 02.
        if (not tune and self._profile is not None
                and self._profile.tuner_write_toggles):
            # "Turn tuner off" is a toggle on these radios: sending it while
            # the tuner is already off turns it ON.  Read the state and only
            # write when it would actually go off.
            state = await self._get_tuner()
            if state == 0:
                return True
        return await self.send_priority_set_command(
            bytes((CMD_TX, SUB_TX_TUNER, 0x02 if tune else 0x00)))

    async def get_ptt(self, timeout: Optional[float] = None) -> Optional[int]:
        data = await self._query_data(CMD_TX, SUB_TX_PTT, timeout=timeout)
        if data is None or len(data) < 2:
            return None
        return 1 if data[1] else 0

    async def get_s_meter(self, timeout: Optional[float] = None) -> Optional[int]:
        return await self._level_query(CMD_METER, METER_SUB_S, timeout=timeout)

    async def get_info(self) -> Optional[dict]:
        """Combined snapshot: freq + mode + S-meter (three queries)."""
        freq = await self.get_frequency()
        mode = await self.get_mode()
        smeter = await self.get_s_meter()
        result = {}
        if freq is not None:
            result["freq"] = freq
        if mode is not None:
            result["mode"] = mode
        if smeter is not None:
            result["s_meter"] = smeter
        return result if result else None

    async def get_meter(self, meter: str, timeout: Optional[float] = None) -> Optional[int]:
        """Read a raw 0-255 meter value by name (po/swr/alc/comp/s/vd/id)."""
        sub = {
            "s": METER_SUB_S, "po": METER_SUB_PO, "pwr": METER_SUB_PO,
            "swr": METER_SUB_SWR, "alc": METER_SUB_ALC, "comp": METER_SUB_COMP,
            # vd/id intentionally unmapped: capabilities.has_vd_id_meters
            # is False for this backend, so the scheduler never asks and
            # a direct call returns None (unsupported).
        }.get(str(meter).lower())
        if sub is None:
            return None
        return await self._level_query(CMD_METER, sub, timeout=timeout)

    async def set_filter_width(self, index: int) -> bool:
        """Select IF filter FIL1-FIL3 (index 1-3) keeping the mode.

        Uses the cached operating mode when one is known (set_mode, a mode
        poll, a transceive broadcast) so a filter change is a single write
        and cannot fail on a mode-read timeout; only a controller that has
        never seen the mode pays one query.
        """
        if index not in (1, 2, 3):
            return False
        mode = self._last_mode
        if mode is None:
            mode = await self.get_mode(timeout=1.0)
            if mode is None:
                return False
        self._fil = index
        return await self._set_mode_and_filter(mode, index)

    async def get_filter_width(self) -> Optional[int]:
        """Current FIL selection (1-3), from the mode query's FIL byte."""
        data = await self._query_data(CMD_READ_MODE)
        if data is None or len(data) < 2:
            return None
        fil = data[-1]
        if not 1 <= fil <= 3:
            return None
        self._fil = fil
        self._last_mode = data[0]
        return fil

    async def set_af_gain(self, value: int) -> bool:
        return await self._level_set(LVL_AF, max(0, min(255, value)))

    async def set_rf_gain(self, value: int) -> bool:
        return await self._level_set(LVL_RF_GAIN, max(0, min(255, value)))

    async def set_rf_power(self, value: int) -> bool:
        # UI scale is 0-100 percent (FT-710 parity); CI-V wants 0-255.
        return await self._level_set(LVL_RF_POWER, self._pct_to_raw(value))

    async def set_preamp(self, value: int) -> bool:
        if value not in (0, 1, 2):
            return False
        return await self._switch_set(SW_PREAMP, value)

    async def set_attenuator(self, value: int) -> bool:
        """Set the attenuator by UI index (position in the profile steps).

        Wire data is the attenuation in dB: 0/20 on the IC-7300/IC-705,
        0..45 in 3 dB steps on the IC-7610/IC-7760.  The index semantics
        (not the dB value) match the FT-710 so server validation and the
        UI cycle button stay radio-neutral.
        """
        if not 0 <= value < len(self._att_steps):
            return False
        # G90-style radios take the attenuator as an on/off switch.  Sending
        # the dB value there is not a rejected command — it is a different
        # meaning for the same byte, which is worse.
        if self._profile is not None and self._profile.att_is_on_off:
            return await self.send_set_command(
                bytes((CMD_ATT, 0x01 if value else 0x00)))
        # The wire byte is packed BCD (20 dB -> 0x20, 15 dB -> 0x15).
        return await self.send_set_command(
            bytes((CMD_ATT, encode_bcd_byte(self._att_steps[value]))))

    async def set_noise_blanker(self, on: bool) -> bool:
        return await self._switch_set(SW_NB, 0x01 if on else 0x00)

    async def set_noise_reduction(self, on: bool) -> bool:
        return await self._switch_set(SW_NR, 0x01 if on else 0x00)

    async def set_auto_notch(self, on: bool) -> bool:
        # The IC-7300 HAS an auto-notch (ANF, 0x16 0x41) but this backend
        # reports has_auto_notch=False (UI hides the toggle), so the
        # setter is deliberately inert — same pattern as FT-710 set_dnr.
        logger.debug("set_auto_notch ignored on IC-7300 backend")
        return False

    async def set_compressor(self, on: bool) -> bool:
        return await self._switch_set(SW_COMP, 0x01 if on else 0x00)

    async def set_tuner(self, value: int) -> bool:
        # 0=off, 1=on, 2=start tuning (1C 01 data 00/01/02).
        if value not in (0, 1, 2):
            return False
        if (value in (0, 1) and self._profile is not None
                and self._profile.tuner_write_toggles):
            # Toggle semantics (G90 manual cmd 0x1C): a write is only safe
            # when it changes the state; writing "off" to an off tuner turns
            # it on.
            state = await self._get_tuner()
            if state == value:
                return True
        return await self.send_set_command(bytes((CMD_TX, SUB_TX_TUNER, value)))

    async def set_vfo(self, vfo: str) -> bool:
        if vfo.upper() not in ("A", "B"):
            return False
        return await self.send_set_command(
            bytes((CMD_VFO, 0x00 if vfo.upper() == "A" else 0x01)))

    async def set_split(self, on: bool) -> bool:
        return await self.send_set_command(
            bytes((CMD_SPLIT, 0x01 if on else 0x00)))

    async def set_power(self, on: bool) -> bool:
        if not on:
            return await self.send_set_command(bytes((CMD_POWER, 0x00)))
        async with self._lock:
            if not self._connected or self._ser is None:
                return False
            try:
                await self._write(build_power_on_frame(
                    self.baudrate, self.civ_addr
                ))
                return True
            except Exception as e:
                logger.error("CI-V write error for power on: %s", e)
                if self._is_device_fatal(e):
                    self._connected = False
                return False

    async def set_squelch(self, value: int) -> bool:
        # UI scale 0-100 (FT-710 parity) -> CI-V 0-255.
        return await self._level_set(LVL_SQL, self._pct_to_raw(value))

    async def set_mic_gain(self, value: int) -> bool:
        return await self._level_set(LVL_MIC, self._pct_to_raw(value))

    async def set_band_stack(self, bsr: int) -> bool:
        return False  # Icom selects bands by frequency; no BSR command

    async def set_antenna(self, ant: int) -> bool:
        return False  # IC-7300 has a single antenna port

    async def get_antenna(self) -> Optional[int]:
        return None

    async def set_agc(self, value: int) -> bool:
        # 0=OFF 1=FAST 2=MID 3=SLOW (hamlib ic7300.c agc_levels; OFF is
        # really the AGC time-constant menu but 00 is accepted).
        # TODO(hw-verify): confirm data 00 behaviour on the rig.
        if value not in (0, 1, 2, 3):
            return False
        return await self._switch_set(SW_AGC, value)

    async def get_agc(self) -> Optional[int]:
        return await self._switch_query(SW_AGC)

    async def set_dnr(self, value: int) -> bool:
        return False  # DNR level is set via set_nr_level on this radio

    async def get_dnr(self) -> Optional[int]:
        return None

    async def set_contour(self, value: int) -> bool:
        return False  # no Contour control on the IC-7300

    async def get_contour(self) -> Optional[int]:
        return None

    async def set_drive(self, value: int) -> bool:
        """Drive level maps to RF Power (same as the FT-710 backend)."""
        return await self.set_rf_power(value)

    # ── Meter & Radio Info Commands ─────────────────────────────────

    async def set_meter_display(self, meter: int) -> bool:
        return False  # front-panel meter selection is menu-only on Icom

    async def get_meter_display(self, timeout: Optional[float] = None) -> Optional[int]:
        return None

    async def set_amc_level(self, level: int) -> bool:
        return False  # no AMC on the IC-7300

    async def get_amc_level(self, timeout: Optional[float] = None) -> Optional[int]:
        return None

    async def get_radio_info(self, timeout: Optional[float] = None) -> Optional[dict]:
        return None  # no Yaesu RI; equivalent on the IC-7300

    # ── Scope/Spectrum Commands ────────────────────────────────────

    async def set_scope_on(self, on: bool) -> bool:
        """Scope display on/off (27 10; wfview Commands\168)."""
        return await self.send_set_command(
            bytes((CMD_SCOPE, SCOPE_SUB_DISPLAY, 0x01 if on else 0x00)))

    async def request_scope_waveform(self, timeout: float = 0.8) -> bool:
        """Ask for a waveform (``27 00``) — the kick that starts the stream.

        With scope data output on, most Icoms push segments by themselves; the
        G7250's LAN tunnel only starts after an explicit ``27 00`` (measured
        2026-11-12: the field probe got a 518-byte frame back immediately).
        The reply is a segment, which the assembler consumes like any other, so
        this costs one frame and nothing else.
        """
        data = await self._query_data(CMD_SCOPE, 0x00, timeout=timeout)
        return bool(data)

    async def get_scope_on(self) -> Optional[int]:
        data = await self._query_data(CMD_SCOPE, SCOPE_SUB_DISPLAY)
        if data is None or len(data) < 2:
            return None
        return 1 if data[1] else 0

    async def set_scope_data_output(self, on: bool) -> bool:
        """Scope CI-V data output on/off (27 11; wfview Commands\169).

        This is the switch that actually starts the 0x27 0x00 waveform
        segment stream — set_scope_on only toggles the radio's display.
        """
        return await self.send_set_command(
            bytes((CMD_SCOPE, SCOPE_SUB_DATA_OUT, 0x01 if on else 0x00)))

    async def set_scope_span(self, span: int) -> bool:
        """Set center-mode span by UI index (0-7, see SCOPE_SPAN_HZ).

        On the wire the geometry is ``27 15 <mode> <centre 5B> <half-span 5B>``
        — the half-span is a BCD frequency, and the mode and centre must travel
        with it (a partial frame is mis-parsed and changes nothing).
        """
        half_span = SCOPE_SPAN_HZ.get(span)
        if half_span is None:
            return False
        self._scope_half_span = half_span
        return await self._send_scope_geometry()

    async def _send_scope_geometry(self) -> bool:
        centre = self._last_freq_hz
        if not centre:
            return False
        return await self.send_set_command(
            bytes((CMD_SCOPE, SCOPE_SUB_GEOMETRY, self._scope_mode))
            + encode_freq_bcd(centre)
            + encode_freq_bcd(self._scope_half_span))

    async def set_scope_speed(self, speed: int) -> bool:
        """Scope sweep speed 0-2 (27 1A; wfview Commands\176)."""
        if speed not in (0, 1, 2):
            return False
        return await self.send_set_command(
            bytes((CMD_SCOPE, SCOPE_SUB_SPEED, speed)))

    async def set_scope_mode(self, mode: int) -> bool:
        """Scope mode 0=center 1=fixed 2=scroll-c 3=scroll-f (27 15)."""
        if mode not in (0, 1, 2, 3):
            return False
        self._scope_mode = mode
        return await self._send_scope_geometry()

    # ── Misc Settings ──────────────────────────────────────────────

    async def set_nb_level(self, level: int) -> bool:
        """NB level: UI scale 0-10 (FT-710 parity) -> CI-V 0-255."""
        value = max(0, min(255, round(level * 255 / 10)))
        return await self._level_set(LVL_NB, value)

    async def get_nb_level(self, timeout: Optional[float] = None) -> Optional[int]:
        """Read the NB level (14 12) back on the UI 0-10 scale.

        The setter is fire-and-forget, so the server's post-write read-back
        is the only thing that can tell a rejected value from an accepted
        one.  Without this reader every NB level change on an Icom died as
        ``'CivController' object has no attribute 'get_nb_level'`` — the
        write had landed, the UI got an error toast.
        """
        raw = await self._level_query(CMD_LEVEL, LVL_NB, timeout=timeout)
        if raw is None:
            return None
        return max(0, min(10, round(raw * 10 / 255)))

    async def set_nr_level(self, level: int) -> bool:
        """NR level: UI scale 1-15 (FT-710 parity) -> CI-V 0-255."""
        value = max(0, min(255, round(level * 255 / 15)))
        return await self._level_set(LVL_NR, value)

    async def get_nr_level(self, timeout: Optional[float] = None) -> Optional[int]:
        """Read the NR level (14 06) back on the UI 1-15 scale."""
        raw = await self._level_query(CMD_LEVEL, LVL_NR, timeout=timeout)
        if raw is None:
            return None
        return max(1, min(15, round(raw * 15 / 255)))

    async def set_compressor_level(self, level: int) -> bool:
        """Compressor level: UI scale 1-100 (FT-710 parity) -> 0-255."""
        return await self._level_set(LVL_COMP, self._pct_to_raw(level))

    async def set_monitor(self, on: bool) -> bool:
        return False  # TODO(phase-later): 0x16 0x45 if the UI needs it

    async def set_monitor_gain(self, value: int) -> bool:
        return False  # TODO(phase-later): 0x14 0x15

    async def set_vox(self, on: bool) -> bool:
        return False  # TODO(phase-later): 0x16 0x46

    async def set_break_in(self, on: bool) -> bool:
        return False  # TODO(phase-later): 0x16 0x47

    async def set_key_speed(self, speed: int) -> bool:
        return False  # TODO(phase-later): 0x14 0x0C (6-48 wpm)

    async def set_cw_pitch(self, pitch: int) -> bool:
        return False  # TODO(phase-later): 0x14 0x09 (300-900 Hz)

    async def set_rit(self, on: bool) -> bool:
        return False  # TODO(phase-later): 0x21 0x01

    async def set_rit_freq(self, freq: int) -> bool:
        return False  # TODO(phase-later): 0x21 0x00

    async def set_xit(self, on: bool) -> bool:
        return False  # TODO(phase-later): 0x21 0x02

    # ── Bulk State Query ──────────────────────────────────────────

    async def initial_state_sync(self) -> dict:
        """Full state read after connect; returns PARSED field→value.

        Field names match RadioState.  Individual query failures are
        logged and skipped (the radio may NAK queries while off).
        Values are in RadioState units (percents where the FT-710 uses
        percents, raw 0-255 where it uses raw).
        """
        state: dict = {}

        async def _try(field: str, getter, map_fn=lambda v: v):
            try:
                value = await getter()
            except Exception as e:
                logger.debug("initial sync %s failed: %s", field, e)
                return
            if value is not None:
                state[field] = map_fn(value)

        await _try("vfo_a_freq", self.get_frequency)
        await _try("mode", self.get_mode)
        if "mode" in state:
            # get_mode already refreshed self._fil from the FIL byte.
            state["filter_width"] = self._fil
        await _try("tx_status", self.get_ptt)
        await _try("s_meter", self.get_s_meter)
        await _try("af_gain", lambda: self._level_query(CMD_LEVEL, LVL_AF))
        await _try("rf_gain", lambda: self._level_query(CMD_LEVEL, LVL_RF_GAIN))
        await _try("squelch", lambda: self._level_query(CMD_LEVEL, LVL_SQL),
                   self._raw_to_pct)
        await _try("rf_power", lambda: self._level_query(CMD_LEVEL, LVL_RF_POWER),
                   self._raw_to_pct)
        await _try("mic_gain", lambda: self._level_query(CMD_LEVEL, LVL_MIC),
                   self._raw_to_pct)
        await _try("preamp", lambda: self._switch_query(SW_PREAMP))
        await _try("attenuator", self._get_attenuator)
        await _try("noise_blanker", lambda: self._switch_query(SW_NB), bool)
        await _try("noise_reduction", lambda: self._switch_query(SW_NR), bool)
        await _try("compressor", lambda: self._switch_query(SW_COMP), bool)
        await _try("agc", self.get_agc)
        await _try("tuner_status", self._get_tuner)
        await _try("split", self._get_split, bool)
        await _try("scope_on", self.get_scope_on, lambda v: v == 1)
        state["power_on"] = bool(state)  # any answer at all ⇒ radio is on
        return state

    async def _get_attenuator(self) -> Optional[int]:
        """ATT query -> UI index (position in the profile's att_steps).

        A dB value that is not one of the profile's steps maps to index 0
        (off) rather than a bogus index — the radio never reports a step
        it did not accept, so this only guards against a stale profile.
        """
        data = await self._query_data(CMD_ATT)
        if data is None or not data:
            return None
        if self._profile is not None and self._profile.att_is_on_off:
            # Switch form: any non-zero byte means "on", i.e. step index 1.
            return 1 if data[0] else 0
        try:
            return self._att_steps.index(decode_bcd_byte(data[0]))
        except ValueError:
            return 0

    async def get_model_id(self, timeout: Optional[float] = None) -> Optional[bytes]:
        """Read the transceiver ID (19 00) — the fixed model identity.

        Distinct from the user-configurable CI-V address.  Returns the
        raw ID bytes, or None when the radio does not answer (older
        radios and LAN-unlinked ports do not implement 19 00).
        """
        data = await self._query_data(0x19, 0x00, timeout=timeout)
        return data if data else None

    async def _get_tuner(self) -> Optional[int]:
        """Tuner query -> RadioState.tuner_status (0=off 1=on 2=tuning)."""
        data = await self._query_data(CMD_TX, SUB_TX_TUNER)
        if data is None or len(data) < 2:
            return None
        return data[1] if data[1] in (0, 1, 2) else None

    async def _get_split(self) -> Optional[int]:
        data = await self._query_data(CMD_SPLIT)
        if data is None or not data:
            return None
        return 1 if data[0] else 0
