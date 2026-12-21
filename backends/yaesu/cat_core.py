"""Shared Yaesu ASCII-CAT transport (spec 2026-09-12 §4.2).

The transport half of this file is a deliberate port of the field-proven
`backends/ft710/cat_controller.py` logic (framing, prefix filtering, priority
preemption, ENXIO classification, reconnect); everything model-specific is
read from the `YaesuModelProfile` passed to the constructor.  The FT-710
keeps its own copy: this core must not change the radio that is in daily use
until the phase-3 migration has been A/B tested against hardware.

The command layer that sits on top of this transport lives in the same
module (task 3 of the implementation plan).
"""
from __future__ import annotations

import asyncio
import errno
import logging
import time
from typing import Optional, Protocol

import serial

from backends.yaesu.yaesu_profiles import YaesuModelProfile
from serial_lines import release_modem_lines

logger = logging.getLogger(__name__)

# The FT-710 CAT processor needs ~20 ms between commands (matches Hamlib);
# the newer FTX-1 firmware is no slower, and the FT-710 value is the one
# proven against real hardware.
COMMAND_SETTLE_SECONDS = 0.02
DEFAULT_TIMEOUT = 1.0

#: The rates a Yaesu CAT-rate menu holds.  The FT-891's menu 05-06 lists exactly
#: these four (4800/9600/19200/38400 bps) and **defaults to 4800** per the manual.
#: Only tried when the configured rate produces no answer at all — a wrong rate is
#: *silence*, not garbage, which is what makes "ID; got nothing" a usable signal.
CAT_RATE_LADDER: tuple = (4800, 9600, 19200, 38400)

#: How long a `VM` answer is trusted before the memory-mode probe runs again.
#: A tuning drag issues a set every few tens of milliseconds and the radio can
#: only enter a memory channel from its front panel, so one probe per second is
#: enough — a query per set would spend the whole serial budget (and stall the
#: lock) on a state that hardly ever changes.
MEMORY_MODE_CHECK_INTERVAL = 1.0

#: Budget for the memory-mode probe.  It runs *inside* a frequency set, so it
#: must not be able to hold the serial lock for the default one second.
MEMORY_MODE_TIMEOUT = 0.4


class SerialLike(Protocol):
    """What this controller needs from a port — the real thing or a lookalike.

    `backends/yaesu/scu_lan/transport.py` implements exactly this over the
    SCU-LAN10's UDP CAT tunnel, which is why the controller can run unchanged
    on a radio with no serial port at all.
    """

    #: Read-only properties (not attributes) so both ``serial.Serial`` and a
    #: lookalike satisfy the protocol: a mutable attribute would be invariant.
    @property
    def is_open(self) -> bool: ...

    @property
    def in_waiting(self) -> int: ...

    def open(self) -> None: ...

    def close(self) -> None: ...

    def read(self, size: int = 1) -> bytes: ...

    def write(self, data, /) -> Optional[int]: ...

    def flush(self) -> None: ...

    def reset_input_buffer(self) -> None: ...


class YaesuCatController:
    """Serial CAT transport for the Yaesu ASCII protocol (`CMD;`)."""
    def __init__(self, port: str, baudrate: Optional[int] = None,
                 profile: Optional[YaesuModelProfile] = None,
                 transport: Optional[SerialLike] = None):
        """``transport`` injects a serial **lookalike** (the SCU-LAN10 CAT tunnel).

        When it is given, `connect` adopts it instead of opening a port and the
        radio's CAT-rate discovery is skipped — there is no baud rate on a UDP
        link, and the radio's own CAT RATE menu belongs to the LAN unit, not to
        us (design record §10.2).  Every other model passes ``None`` and keeps
        the field-proven serial path unchanged.
        """
        if profile is None:
            raise ValueError("YaesuCatController requires a model profile")
        self._profile = profile
        self.port = port
        self.baudrate = baudrate or profile.default_baud
        self._ser: Optional[SerialLike] = None
        self._transport = transport
        self._lock = asyncio.Lock()
        self._connected = False
        self._timeout = DEFAULT_TIMEOUT
        #: Which receiver the P1-bearing commands address: 0 MAIN, 1 SUB.
        #: The FTDX101 answers MAIN on the left audio channel and SUB on the
        #: right (2026-11-16: narrowing MAIN moved only L), so once the operator
        #: picks a receiver to listen to, the filter / S-meter / mode must move
        #: with it — otherwise the button acts on the receiver they cannot hear.
        self._p1 = 0
        # Set by priority commands (PTT/TUNE) to make in-flight poll reads
        # release the serial lock immediately.
        self._cancel_polls = asyncio.Event()
        # (power class, max watts) once detected; None until first use.
        self._detected_power: Optional[tuple] = None
        # FTX-1 only: the memory-mode probe cache (monotonic timestamp of the
        # last `VM` check) and the set-then-read-back bookkeeping that proves an
        # FA/FB write actually landed.  Both stay empty for every other profile,
        # which never reads them.
        self._memory_mode_checked_at = 0.0
        self._last_radio_freq: dict = {}
        self._pending_freq: dict = {}
        # FTX-1 folds the NR / NB switches into the value commands (`RL` 00,
        # `NL` 000).  The toggle therefore has to restore a level, and the only
        # one we can know is the one we last set (default: mid-scale).
        self._nr_level = 5
        self._nb_level = 5
        # Answer shapes already reported for `NL0;`/`RL0;` (one log line per
        # distinct width, so a field report pins the real format — see
        # get_nb_level).
        self._dsp_level_shapes: set = set()

    # ── Error classification (ported; see the FT-710 field notes) ────

    @staticmethod
    def _is_device_gone(exc: Exception) -> bool:
        """True when the USB serial bridge itself vanished.

        macOS reports this as errno 6 (ENXIO, "Device not configured") and the
        node then fails to open with ENOENT.  It is a physical-layer event
        (re-enumeration, marginal cable/hub/power), not a protocol error, so
        it is worth one actionable warning per outage.
        """
        errno_value = getattr(exc, "errno", None)
        if errno_value in (errno.ENXIO, errno.ENODEV, errno.ENOENT):
            return True
        text = str(exc).lower()
        return ("device not configured" in text
                or "no such file or directory" in text)

    @staticmethod
    def _is_device_fatal(exc: Exception) -> bool:
        """True only for device-level failures; False for transient I/O.

        A serial write/read error must not immediately mark the radio
        disconnected: under command contention (tuning, channel switches) a
        write can hit SerialTimeoutException or a short OSError burst while
        the device is perfectly fine — marking disconnected then flips
        radio.serial_connected=False and the UI flashes "radio not
        connected".  Only real device loss (unplug, port gone) should latch
        it.  (field finding 2026-08-15)
        """
        if isinstance(exc, serial.SerialTimeoutException):
            return False                      # transient, retry instead
        if isinstance(exc, serial.SerialException):
            return True                       # port not open / device-level
        if isinstance(exc, OSError):
            # errno 6 = ENXIO "Device not configured", 19 = ENODEV: real loss
            return exc.errno in (6, 19)
        return True

    # ── Low-level I/O ───────────────────────────────────────────────

    async def _write(self, data: bytes):
        """Write bytes to the serial port (threaded), then settle."""
        _serial = self._ser                 # narrow once: the closure below
        if _serial is None or not _serial.is_open:  # cannot re-check the attribute
            raise serial.SerialException("Port not open")

        def _w():
            _serial.reset_input_buffer()    # Clear stale input
            _serial.write(data)
            _serial.flush()

        await asyncio.to_thread(_w)
        await asyncio.sleep(COMMAND_SETTLE_SECONDS)

    async def _read_until(self, terminator: bytes = b";",
                          expected_prefix: str = "",
                          timeout: Optional[float] = None) -> Optional[bytes]:
        """Read until a message matching ``expected_prefix`` is complete.

        Messages that do not start with the prefix are Auto-Information (AI)
        frames — or stale answers to an aborted poll — and are discarded so
        they cannot be mistaken for the answer; parsing continues in whatever
        bytes remain buffered.  A stale frame of the *same* command is not
        distinguishable and is therefore accepted, which is why callers pass
        their own command as the prefix.
        """
        _serial = self._ser                 # narrow once for the closure
        if _serial is None or not _serial.is_open:
            raise serial.SerialException("Port not open")

        def _r():
            buf = bytearray()
            deadline = time.monotonic() + (timeout if timeout is not None
                                           else self._timeout)
            while time.monotonic() < deadline:
                # A priority command is waiting for the lock: bail out early.
                if self._cancel_polls.is_set():
                    return None
                waiting = _serial.in_waiting
                if waiting > 0:
                    buf.extend(_serial.read(waiting))
                    if terminator in buf:
                        idx = buf.find(terminator)
                        msg = bytes(buf[:idx + len(terminator)])
                        if expected_prefix:
                            text = msg.decode("ascii",
                                              errors="replace").rstrip(";")
                            if not text.startswith(expected_prefix):
                                logger.debug(
                                    "Skipping unexpected response %r "
                                    "(expected prefix %r)",
                                    text[:40], expected_prefix)
                                buf = bytearray(buf[idx + len(terminator):])
                                continue
                        return msg
                time.sleep(0.01)
            return bytes(buf) if buf else None

        return await asyncio.to_thread(_r)

    # ── Command interface ───────────────────────────────────────────

    async def send_command(self, cmd: str,
                           timeout: Optional[float] = None) -> Optional[str]:
        """Send ``cmd;`` and return the answer without its terminator.

        All serial I/O is serialised through ``self._lock``.  The command
        itself is used as the expected answer prefix, which is what makes AI
        frames harmless.  ``timeout`` lets pollers bound the lock occupancy
        so a non-responding query cannot block PTT.
        """
        # If a priority command (PTT/TUNE) has signalled polls to cancel,
        # don't even try to acquire the lock.
        if self._cancel_polls.is_set():
            return None

        await self._lock.acquire()
        try:
            # Double-check after acquiring the lock: a priority command may
            # have set the flag while this call was queued.
            if self._cancel_polls.is_set():
                return None
            if not self._connected or self._ser is None:
                return None

            try:
                await self._write((cmd + ";").encode("ascii"))
            except Exception as exc:
                logger.error("Serial write error for '%s': %s", cmd, exc)
                if self._is_device_fatal(exc):
                    self._connected = False
                return None

            try:
                raw = await self._read_until(b";", expected_prefix=cmd,
                                            timeout=timeout)
            except Exception as exc:
                logger.error("Serial read error for '%s': %s", cmd, exc)
                if self._is_device_fatal(exc):
                    self._connected = False
                return None

            if raw is None:
                logger.debug("Command timeout (no data): %s", cmd)
                return None
            text = raw.decode("ascii", errors="replace").rstrip(";")
            return text or None
        finally:
            self._lock.release()

    async def send_set_command(self, cmd: str) -> bool:
        """Write-only set command (fire and forget).

        Set commands on these radios often produce no answer (or a late one);
        waiting would hold the serial lock for the whole timeout on every UI
        action and make tuning stutter.  The lock is held for the write only
        (~1-2 ms).

        The one exception is a profile with ``reports_rejected_sets`` (FTX-1):
        the answer is never *waited* for, it is only *collected* when it already
        arrived during the settle window that follows every write — see
        ``_report_rejection``.
        """
        async with self._lock:
            if not self._connected or self._ser is None:
                return False
            try:
                await self._write((cmd + ";").encode("ascii"))
                if self._profile.reports_rejected_sets:
                    self._report_rejection(cmd)
                return True
            except Exception as exc:
                logger.error("Serial write error for '%s': %s", cmd, exc)
                if self._is_device_fatal(exc):
                    self._connected = False
                return False

    def _report_rejection(self, cmd: str) -> None:
        """Surface a `?;` answer to a write-only set (profile-gated).

        `?;` is the Yaesu "invalid command or parameter" frame, and for a set
        it is the *only* evidence of failure: the state is updated
        optimistically, the radio keeps its old value, and the next poll
        silently reverts the UI.  A wrong-width command (`RL0` + three digits on
        an FTX-1, which wants two) fails exactly this way.

        Costs nothing in the normal case: `_write()` has already slept
        ``COMMAND_SETTLE_SECONDS``, so an answer has either arrived by now or
        the radio is silent.  Anything that is not `?;` is discarded, which is
        what the next query's prefix filter would have done with it anyway.
        """
        ser = self._ser
        if ser is None:
            return
        try:
            waiting = ser.in_waiting
            if not waiting:
                return
            raw = ser.read(waiting)
        except Exception as exc:             # a dead port is handled elsewhere
            logger.debug("Could not inspect the answer to '%s': %s", cmd, exc)
            return
        text = raw.decode("ascii", errors="replace").strip()
        if text.startswith("?"):
            logger.warning(
                "%s: the radio rejected '%s' (answered %r) — this firmware "
                "does not accept that command form or parameter",
                self._profile.display_name, cmd, text[:20])

    async def send_priority_set_command(self, cmd: str) -> bool:
        """Latency-critical set command (PTT/TUNE) that preempts poll reads.

        Sets ``_cancel_polls`` so in-flight ``_read_until`` threads and
        queued poll waiters abort, then takes the lock with minimal delay.
        Write-only for speed, like ``send_set_command``.
        """
        self._cancel_polls.set()
        try:
            # Let an in-flight _read_until thread observe the flag.
            await asyncio.sleep(0.005)
            async with self._lock:
                # Clear it now that we hold the lock; polls resume after
                # we release it.
                self._cancel_polls.clear()
                if not self._connected or self._ser is None:
                    return False
                try:
                    await self._write((cmd + ";").encode("ascii"))
                    return True
                except Exception as exc:
                    logger.error("Serial write error for '%s': %s", cmd, exc)
                    if self._is_device_fatal(exc):
                        self._connected = False
                    return False
        finally:
            self._cancel_polls.clear()

    async def query(self, cmd: str,
                    timeout: Optional[float] = None) -> Optional[str]:
        """Query form (prefix + ';'), e.g. ``query("FA")`` -> ``"FA014074000"``."""
        return await self.send_command(cmd, timeout=timeout)

    async def set(self, cmd: str) -> bool:
        """Set form (prefix + value), e.g. ``set("FA014074000")``."""
        return await self.send_set_command(cmd)

    # ── Connection management ───────────────────────────────────────

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def model(self) -> str:
        return self._profile.model_key

    async def connect(self) -> bool:
        """Open the serial port, adopting the radio's actual CAT rate if needed.

        The retry/error-classification rhythm is copied from the FT-710
        controller rather than reinvented because it is the version that
        survives USB re-enumeration on real hardware.

        2026-10-21 field (FT-891, bundle `20261021-123324-81ab`): the radio's CAT
        RATE menu sat at its factory 4800 while the config said 38400 and the link
        stayed silent (`No ID response`).  A rate mismatch is the one configuration
        error the operator cannot see from the UI — cable, port and radio all look
        fine — so the controller now finds it itself.
        """
        if self._connected and self._ser is not None and self._ser.is_open:
            return True
        if self._transport is not None:
            return self._connect_tunnel()
        if not await self._open_port(self.baudrate):
            return False
        await self._adopt_cat_rate()
        return True

    def _connect_tunnel(self) -> bool:
        """Adopt the injected serial lookalike (SCU-LAN10 CAT over UDP).

        Nothing here can fail the way a serial open does: the session state is
        the session client's, and its loss is reported as a transient serial
        timeout so the poll loop retries rather than declaring the radio gone
        (`_is_device_fatal`, see `scu_lan/transport.py`).
        """
        transport = self._transport
        assert transport is not None
        transport.open()
        self._ser = transport
        self._connected = True
        describe = getattr(transport, "describe", None)
        logger.info("%s: CAT over %s", self._profile.display_name,
                    describe() if callable(describe) else "the network tunnel")
        return True

    async def _open_port(self, baudrate: int) -> bool:
        """Open the port at ``baudrate`` (one try, same error classification)."""
        try:
            def _open():
                ser = serial.Serial(
                    self.port, baudrate,
                    bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE, timeout=0.1)
                # pyserial asserts DTR/RTS at open — clear both so a CAT
                # port never carries a keyed line by itself.
                release_modem_lines(ser)
                return ser

            self._ser = await asyncio.to_thread(_open)
            self._connected = True
            logger.info("%s: CAT port %s open at %d baud",
                        self._profile.display_name, self.port, baudrate)
            return True
        except Exception as exc:
            self._connected = False
            self._ser = None
            if self._is_device_gone(exc):
                logger.warning("%s: CAT port %s is gone (%s) — check the USB "
                               "cable/hub or the port name",
                               self._profile.display_name, self.port, exc)
            else:
                logger.error("%s: cannot open CAT port %s: %s",
                             self._profile.display_name, self.port, exc)
            return False

    async def _radio_answers(self, timeout: float = 0.4) -> bool:
        """True when the radio answers `ID;` — the cheapest liveness check."""
        try:
            return bool(await self.send_command("ID", timeout=timeout))
        except Exception:                        # noqa: BLE001 - silence is the answer
            return False

    async def _adopt_cat_rate(self) -> None:
        """Try the menu's other rates when the configured one is silent.

        Deliberately does **not** persist: the env file belongs to the operator, and
        a dialog that silently rewrites itself is worse than a warning.  The adopted
        rate stays for the session (and for reconnects, because ``self.baudrate``
        is updated).
        """
        if await self._radio_answers():
            return
        configured = self.baudrate
        tried = [configured] + [r for r in CAT_RATE_LADDER if r != configured]
        for candidate in tried[1:]:
            await self.disconnect()
            if not await self._open_port(candidate):
                continue
            if await self._radio_answers():
                self.baudrate = candidate
                if candidate == self._profile.default_baud:
                    # The radio is at its own factory rate and the operator's
                    # env says something else: this is a configuration drift to
                    # fix once, not a fault — 4800 is what the FT-991A ships
                    # with, so a WARNING on every boot trains the reader to
                    # ignore the one line that matters.
                    #
                    # The instruction has to name something that exists: this
                    # used to say "set the connection dialog to N", but that
                    # dialog has **no baud field** (server.api_setup_save reads
                    # no `baud` from the body) — the operator was sent looking
                    # for a control that is not there.  The two real levers are
                    # the radio's own menu and the env file.
                    logger.info(
                        "%s: CAT port answers at %d baud (this radio's factory "
                        "rate); the configured rate was %d, adopting %d for this "
                        "session. Set this radio's menu 031 CAT RATE to 38400 "
                        "(and MRRC_BAUD_RATE=38400 in the env file) for a faster "
                        "link; to skip the probe at every start instead, set "
                        "MRRC_BAUD_RATE to %d.",
                        self._profile.display_name, candidate, configured,
                        candidate, candidate)
                    return
                logger.warning(
                    "%s: no answer at %d baud, but the radio answers at %d — "
                    "using %d for this session. Set this radio's CAT RATE menu "
                    "(Yaesu menu 031; factory default %d) and the connection "
                    "dialog to %d to make it stick.",
                    self._profile.display_name, configured, candidate,
                    candidate, self._profile.default_baud, candidate)
                return
        # 四个档位都不应：端口按配置速率开着，把判断交给上层重连（电台可能没开机）。
        await self.disconnect()
        logger.error(
            "%s: no answer to 'ID;' at any of %s — check the radio's CAT RATE "
            "menu (Yaesu menu 031, factory default %d), the CAT cable and the "
            "port name.",
            self._profile.display_name,
            "/".join(str(r) for r in tried), self._profile.default_baud)
        await self._open_port(configured)

    async def disconnect(self) -> None:
        self._connected = False
        if self._ser is not None:
            try:
                await asyncio.to_thread(self._ser.close)
            except Exception:
                pass
            self._ser = None

    async def reconnect_loop(self) -> bool:
        """Reconnect with the FT-710 rhythm (1 s, doubling to a 10 s cap).

        Returns True once the port is open again.  Callers (the server
        watchdog) re-run scope init / state sync afterwards; this method only
        restores the transport.
        """
        delay = 1.0
        while True:
            if await self.connect():
                logger.info("%s: CAT link restored on %s",
                            self._profile.display_name, self.port)
                return True
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10.0)
            logger.debug("%s: CAT reconnect retry in %.0fs",
                         self._profile.display_name, delay)

    # ── Identity ────────────────────────────────────────────────────

    async def get_model_id(self, timeout: Optional[float] = None) -> Optional[str]:
        """Read the model ID (`ID;`), e.g. "0840" on every FTX-1 configuration.

        Read-only: the caller logs the observed value and only warns when the
        profile records an expectation (spec §6.2).  Never a hard failure.
        """
        resp = await self.query("ID", timeout=timeout)
        if resp and len(resp) > 2:
            return resp[2:]
        return None

    # ── Frequency / VFO ─────────────────────────────────────────────

    async def set_frequency(self, freq_hz: int, vfo: str = "A") -> bool:
        prefix = "FA" if vfo.upper() == "A" else "FB"
        # FTX-1: a set issued on a memory channel is a transient overlay, and
        # `FA` is not the only command that suffers (the field report was a
        # frequency that would not move).  No-op for every other profile.
        await self._leave_memory_mode_if_needed()
        ok = await self.set(f"{prefix}{freq_hz:09d}")
        if ok and self._profile.verifies_frequency_readback:
            # The set itself is write-only, so remember what was asked for and
            # let the next FA/FB read judge whether the radio took it.
            key = vfo.upper()
            self._pending_freq[key] = (int(freq_hz),
                                       self._last_radio_freq.get(key))
        return ok

    async def get_frequency(self, vfo: str = "A",
                            timeout: Optional[float] = None) -> Optional[int]:
        prefix = "FA" if vfo.upper() == "A" else "FB"
        resp = await self.query(prefix, timeout=timeout)
        if resp and len(resp) >= len(prefix) + 1:
            try:
                value = int(resp[len(prefix):])
            except ValueError:
                return None
            self._note_radio_frequency(vfo.upper(), value)
            return value
        return None

    def _note_radio_frequency(self, vfo: str, value: int) -> None:
        """Judge the last FA/FB set against the radio's own answer.

        FTX-1 only (the FT-710's write path is hardware-verified and must stay
        untouched).  The 100 ms poll reads the frequency anyway, so this costs
        no traffic; what it buys is the one piece of evidence the field report
        lacked: *the radio never moved*, logged instead of silently reverted.

        Two cases stay quiet on purpose: a reading that matches the request
        (it landed), and one that differs from both the request and the value
        read before the set — that means a newer set or the operator's dial won
        the race, which is not a failure.
        """
        # Kept for every profile: the FTX-1 `PA` set needs the band, and the
        # frequency is the only place that knows it.
        self._last_radio_freq[vfo] = value
        if not self._profile.verifies_frequency_readback:
            return
        pending = self._pending_freq.pop(vfo, None)
        if pending is None:
            return
        requested, before = pending
        if value == requested:
            logger.debug("%s: %s read back %d Hz — the set landed",
                         self._profile.display_name, vfo, value)
            return
        if before is None or value != before:
            return
        logger.warning(
            "%s: %s set to %d Hz did not take — the radio still answers %d Hz. "
            "Either the command was rejected (a memory channel is selected, or "
            "this firmware does not accept the form) or the write never "
            "reached the radio; the state will follow the radio on the next "
            "poll.",
            self._profile.display_name, "FA" if vfo == "A" else "FB",
            requested, value)

    def set_receiver(self, which: str) -> None:
        """Follow the receiver the operator listens to (MAIN = 0, SUB = 1).

        Only the P1-bearing commands move (MD / SH / SM / AG); everything the
        radio has one of (frequency, PTT, meters) is untouched.  A model without
        a second receiver ignores this.
        """
        if not self._profile.dual_rx:
            self._p1 = 0
            return
        self._p1 = 1 if str(which).strip().lower() == "sub" else 0

    @property
    def receiver(self) -> str:
        return "sub" if self._p1 else "main"

    async def get_active_vfo(self, timeout: Optional[float] = None) -> Optional[str]:
        """`VS;` -> "VS0" (VFO-A active) or "VS1" (VFO-B active)."""
        resp = await self.query("VS", timeout=timeout)
        if resp and len(resp) >= 3:
            return "B" if resp.endswith("1") else "A"
        return None

    async def set_vfo(self, vfo: str) -> bool:
        return await self.set("VS0" if vfo.upper() == "A" else "VS1")

    # ── Mode ────────────────────────────────────────────────────────

    async def _leave_memory_mode_if_needed(self) -> None:
        """FTX-1 only: exit memory mode before a set.

        Mirrors Hamlib `ftx1/ftx1.c:881-899`, which sends `VM000;` for the same
        reason (the firmware accepts a memory-mode MAIN `MD` but treats it as a
        transient tune overlay).  Two details are not obvious:

        * The read form carries P1 (`VM0;`) and the answer is `VM` + P1 +
          P2P2, so the mode lives in ``resp[3:5]`` — ``"11"`` is a memory
          channel.  Testing ``resp[2]`` picks up P1 itself (main/sub), which is
          why this step used to fire only when the *sub* receiver was selected
          and never for the reported "the radio ignores my frequency" case.
        * The probe is cached for ``MEMORY_MODE_CHECK_INTERVAL``: a tuning drag
          issues a set every few tens of milliseconds, and a memory channel can
          only be entered from the radio's front panel.
        """
        if not self._profile.leaves_memory_before_sets:
            return
        now = time.monotonic()
        if now - self._memory_mode_checked_at < MEMORY_MODE_CHECK_INTERVAL:
            return
        self._memory_mode_checked_at = now
        resp = await self.query("VM0", timeout=MEMORY_MODE_TIMEOUT)
        if not resp or len(resp) < 5 or resp[3:5] != "11":
            return
        logger.info("%s: memory channel selected — sending VM000 before "
                    "the set (a memory-mode set does not persist)",
                    self._profile.display_name)
        await self.set("VM000")

    async def set_mode(self, mode_num: int) -> bool:
        """Set the operating mode from its numeric register.

        ``mode_num`` is the profile register — the same int `RadioState.mode`
        and the UI carry.  The CAT character comes from `profile.mode_codes`
        rather than from `f"{mode_num:X}"`, because the FTX-1 uses H and I
        for its C4FM variants and those are not hex digits: formatting the
        register would send `MD011` instead of `MD0I`.
        """
        code = self._profile.mode_codes.get(int(mode_num))
        if code is None:
            logger.warning("%s: mode register 0x%X is not in the profile — "
                           "no MD sent", self._profile.display_name, mode_num)
            return False
        await self._leave_memory_mode_if_needed()
        return await self.set(f"MD{self._p1}{code}")

    async def get_mode(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query(f"MD{self._p1}", timeout=timeout)
        if resp and len(resp) >= 4:
            char = resp[3].upper()
            for num, code in self._profile.mode_codes.items():
                if code == char:
                    return num
            logger.debug("%s: mode character %r is not in the profile",
                         self._profile.display_name, char)
        return None

    # ── Filter width (slot index, not Hz) ───────────────────────────

    def _filter_command(self, index: int) -> str:
        """`SH` for the receiver currently addressed (MAIN `SH0`, SUB `SH1`)."""
        prefix = self._profile.filter_width_prefix
        if self._p1 and self._profile.filter_width_prefix_sub:
            prefix = self._profile.filter_width_prefix_sub
        return f"{prefix}{index:02d}"

    async def set_filter_width(self, index: int) -> bool:
        """`<profile prefix>NN;` — SH + P1 (main/sub) + P2 (bandwidth on).

        The family prefix is ``SH00``; the FT-891 needs ``SH01`` (Hamlib
        ``newcat.c:9658-9663``).  The read-back below is prefix-agnostic: it
        takes the trailing two digits of the answer.

        **A dual-receive model gets the width on both receivers.**  The FTDX101
        keeps MAIN and SUB independent (`SH P1` = 0/1) while the SCU-LAN10 sends
        their audio as stereo and the server sums it into one mono stream — so a
        button that only touched MAIN changed nothing the operator could hear,
        which is exactly the 2026-11-16 report "滤波器没起到作用": MAIN sat on
        14.270 AM (S6, step 13) and SUB on 7.068 LSB (S9+1, step 17).  Profiles
        without a second receiver leave `filter_width_prefix_sub` empty and keep
        the single write.
        """
        return await self.set(self._filter_command(index))

    async def get_filter_width(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query(f"SH{self._p1}", timeout=timeout)
        if resp and len(resp) >= 4:
            try:
                return int(resp[-2:])
            except ValueError:
                return None
        return None

    # ── Spectrum controls (this family has no scope data stream) ────
    #
    # Yaesu's ASCII CAT has no scope waveform at all on any model this repo
    # drives: the UI's waterfall is the S-meter synthesiser (scope_type
    # "none").  The client's span/speed/mode selectors still send
    # ``scope_span``/``scope_speed``/``scope_mode`` — and until 2026-11-01 those
    # three calls reached a controller that never defined them, so the server
    # raised ``AttributeError: 'YaesuCatController' object has no attribute
    # 'set_scope_span'`` and the state kept its default.  The visible result
    # (field, BG7MWR, bundle 20261031-171247-5ec1): the span selector bounced
    # back to 100 kHz — "频谱显示只能在100宽度".
    #
    # There is no command to send, but the value is not meaningless: the
    # fallback's frequency axis is derived from ``radio_state.scope_span`` in
    # the browser, so accepting it is what makes the chosen span label true.
    # Returning True (a state-only accept) is honest about that; pretending to
    # talk to the radio would not be.
    async def set_scope_span(self, span: int) -> bool:
        """Accept the span for the synthetic spectrum — no CAT command exists."""
        logger.debug("%s: scope span %s is a UI-only setting (no scope stream)",
                     self._profile.display_name, span)
        return True

    async def set_scope_speed(self, speed: int) -> bool:
        """Accept the sweep speed — no CAT command exists on this family."""
        logger.debug("%s: scope speed %s is a UI-only setting (no scope stream)",
                     self._profile.display_name, speed)
        return True

    async def set_scope_mode(self, mode: int) -> bool:
        """Accept the scope mode — no CAT command exists on this family."""
        logger.debug("%s: scope mode %s is a UI-only setting (no scope stream)",
                     self._profile.display_name, mode)
        return True

    # ── Transmit (latency-critical: priority path) ──────────────────

    async def set_ptt(self, tx: bool) -> bool:
        return await self.send_priority_set_command("TX1" if tx else "TX0")

    async def set_tune(self, tune: bool) -> bool:
        if self._profile.tune_via == "atu":
            # AC-only tune: the trigger digit is per-model (AC003 family,
            # AC002 FT-991A) and carried by tuner_tune_cmd; stop is AC000.
            return await self.send_priority_set_command(
                self._profile.tuner_tune_cmd if tune else "AC000")
        return await self.send_priority_set_command("TX2" if tune else "TX0")

    async def get_ptt(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("TX", timeout=timeout)
        if resp and len(resp) >= 3:
            try:
                return int(resp[2:])
            except ValueError:
                return None
        return None

    # ── Meters ──────────────────────────────────────────────────────

    async def get_s_meter(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query(f"SM{self._p1}", timeout=timeout)
        if resp and len(resp) >= 4:
            try:
                return int(resp[3:])
            except ValueError:
                return None
        return None

    async def get_meter(self, meter: str, timeout: Optional[float] = None) -> Optional[int]:
        """Read a raw meter value (`RM3`..`RM8`, `RM0` for the S-meter).

        The answer is "RM" + meter-id + 6 digits; the meaningful 0..255 raw
        value is the FIRST three of those six, as the FT-710 implementation
        documents (the rest is zero padding).
        """
        resp = await self.query(meter, timeout=timeout)
        if resp and len(resp) >= 6:
            try:
                return int(resp[3:6])
            except ValueError:
                return None
        return None

    # ── Gains / DSP / RF controls ───────────────────────────────────

    async def _get_int(self, cmd: str, offset: int,
                       timeout: Optional[float] = None) -> Optional[int]:
        """Read a numeric answer field starting at ``offset``.

        Shared by the polled readers: the poll tiers and
        `RadioState.from_sync_result` require PARSED values, so a raw answer
        string must never be returned from here.
        """
        resp = await self.query(cmd, timeout=timeout)
        if resp and len(resp) > offset:
            try:
                return int(resp[offset:])
            except ValueError:
                return None
        return None

    async def get_af_gain(self, timeout: Optional[float] = None) -> Optional[int]:
        return await self._get_int(f"AG{self._p1}", 3, timeout)

    async def get_rf_gain(self, timeout: Optional[float] = None) -> Optional[int]:
        return await self._get_int("RG0", 3, timeout)

    async def get_rf_power(self, timeout: Optional[float] = None) -> Optional[int]:
        """`PC;` → the RF power setting in watts.

        The answer is three digits (``PC100;``) on every fixed-configuration
        model, but the FTX-1 answers four with the **power class** in P1
        (``PC2012;`` = 100 W class, 12 W).  Reading the whole tail as the
        number turned that into 2012 W, which is what reached
        ``RadioState.rf_power`` and the log (field, 2026-10-28 bundle
        ``20261031-171247-5ec1``: ``RF_PWR=2012W``).  ``effective_power_max()``
        already reads the same digit, so this is the same fact, not a second
        guess: a four-digit tail whose first digit is 1 or 2 is P1 + value.
        """
        resp = await self.query("PC", timeout=timeout)
        if not resp or len(resp) < 3:
            return None
        tail = resp[2:]
        if len(tail) >= 4 and tail[0] in "12":
            tail = tail[1:]
        try:
            return int(tail)
        except ValueError:
            return None

    async def get_preamp(self, timeout: Optional[float] = None) -> Optional[int]:
        """`PA0;` → the preamp step *index* (0/1/2), what `RadioState` stores.

        The dB meaning of each index is the profile's ``preamp_labels``.
        """
        return await self._get_int("PA0", 3, timeout)

    async def get_attenuator(self, timeout: Optional[float] = None) -> Optional[int]:
        """`RA0;` → the attenuator step *index*, mapped to dB by ``att_steps``."""
        return await self._get_int("RA0", 3, timeout)

    async def set_af_gain(self, value: int) -> bool:
        return await self.set(f"AG{self._p1}{value:03d}")

    async def set_rf_gain(self, value: int) -> bool:
        return await self.set(f"RG0{value:03d}")

    async def set_squelch(self, value: int) -> bool:
        return await self.set(f"SQ0{value:03d}")

    async def get_squelch(self, timeout: Optional[float] = None) -> Optional[int]:
        """`SQ0;` → the squelch level 0-100 (0 = fully open).

        Read-back, not just a write: without it the slider was a local echo —
        turning the radio's SQL knob never reached the UI, and a set the radio
        refused looked like it worked (2026-11-01 field, BG7MWR: "sql 没能
        同步").  Same defect class as the FT-710's NB/NR levels (2026-10-28).
        """
        return await self._get_int("SQ0", 3, timeout)

    async def set_mic_gain(self, value: int) -> bool:
        if not self._profile.channel_digit_sets:
            # FTX-1: `MG` + 3 digits, no P1.  The family's `MG0nnn` assumption
            # ("Family form is MG P1 P2P2P2 with P1=0") is not in this manual.
            return await self.set(f"MG{value:03d}")
        # Family form is "MG P1 P2 P2 P2" with P1=0 — the same shape
        # AG/RG/SQ use. (The verified FT-710 path sends "MG{value:03d}"
        # without the selector; that discrepancy is flagged for the
        # field diagnostic and not changed here.)
        return await self.set(f"MG0{value:03d}")

    async def set_preamp(self, value: int) -> bool:
        if self._profile.preamp_set_carries_band:
            # FTX-1: P1 is the band (0 HF/50, 1 VHF, 2 UHF), so pinning it to 0
            # silently did nothing on 144/430.
            return await self.set(f"PA{self._band_class()}{value}")
        return await self.set(f"PA0{value}")

    def _band_class(self) -> int:
        """`PA`'s band selector: 0 HF/50, 1 VHF, 2 UHF.

        Taken from the last frequency the radio reported.  Unknown means HF
        (which is what the family form sent unconditionally before).
        """
        freq = self._last_radio_freq.get("A")
        if freq is None:
            return 0
        if freq < 118_000_000:
            return 0
        if freq < 300_000_000:
            return 1
        return 2

    async def set_attenuator(self, value: int) -> bool:
        if self._profile.attenuator_is_on_off:
            # FTX-1: P2 is 0/1.  The step index went out of range from the
            # second press on (RA02..RA08).
            return await self.set(f"RA0{1 if int(value) else 0}")
        return await self.set(f"RA0{value}")

    async def set_noise_blanker(self, on: bool) -> bool:
        if self._profile.noise_blanker_via_level:
            # FTX-1 has no `NB`: NL 000 = off, 001–010 = level.
            level = self._nb_level if on else 0
            return await self.set(f"NL0{max(0, min(level, 10)):03d}")
        return await self.set(f"NB0{'1' if on else '0'}")

    async def set_nb_level(self, level: int) -> bool:
        self._nb_level = max(0, min(int(level), 10))
        return await self.set(f"NL0{level:03d}")

    async def get_nb_level(self, timeout: Optional[float] = None) -> Optional[int]:
        """`NL0;` → the noise-blanker level, 0-10 (0 = off).

        These two readers were missing while the shared command path in
        ``server.py`` already called them: every ``nb_level``/``nr_level`` set
        from the UI raised ``AttributeError: 'YaesuCatController' object has no
        attribute 'get_nb_level'`` (field, BG7MWR W103D + FT-991A, 2026-11-01)
        — the write went out, the read-back threw, and the client got a command
        error instead of a level.  The FT-710 has had the same pair since
        2026-10-28; the family never got them.
        """
        return await self._get_dsp_level("NL0", timeout=timeout)

    async def set_noise_reduction(self, on: bool) -> bool:
        if self._profile.noise_reduction_via_level:
            # FTX-1 has no `NR`: RL 00 = off, 01–10 = level (two digits).
            level = self._nr_level if on else 0
            return await self.set(f"RL0{max(0, min(level, 10)):02d}")
        return await self.set(f"NR0{'1' if on else '0'}")

    async def set_nr_level(self, level: int) -> bool:
        """`RL` is P1 + **two** digits on the whole family — not three.

        Field, 2026-11-01 (BG7MWR W103D + FT-991A, v1.28.28).  Setting NR level
        from the UI produced the read-back's own warning:

            NR level set to 7 but the radio reports 1 — the radio did not take
            the command (check the RL command width)

        and the radio's `RL0;` answer is `RL001;` — P1 (`0`, Fixed) + a two-digit
        level.  The three-digit form this branch used (`RL0007;`) is simply not
        a command the radio answers, so **NR level had never been settable on
        any model in this family** (the FTX-1 branch below was already two
        digits, which is why only it worked).  Hamlib agrees:
        `newcat.c:4569` writes `RL0%02d`.

        `NL` is the opposite shape — `NL0;` answers `NL0003;` (P1 + three
        digits), so `set_nb_level`'s `NL0%03d` is right and is left alone.
        Both facts were measured on the same radio in the same minute.
        """
        if self._profile.noise_reduction_via_level:
            ceiling = 10
        else:
            ceiling = 99
        self._nr_level = max(0, min(int(level), ceiling))
        return await self.set(f"RL0{self._nr_level:02d}")

    async def get_nr_level(self, timeout: Optional[float] = None) -> Optional[int]:
        """`RL0;` → the DSP noise-reduction level (0 = off).

        See ``get_nb_level``: the missing reader is what made the NR slider a
        one-way street.  Both readers parse by *trailing digits* rather than a
        fixed offset because the answer width is not uniform across the family
        (the FTX-1 writes a two-digit level, the FT-991A path three, and a
        radio that echoes P1 adds one more) — every form ends in the padded
        level, so the last three digits are the level in all of them.  The raw
        answer is logged once per distinct shape so a field report can pin the
        real width instead of guessing.
        """
        return await self._get_dsp_level("RL0", timeout=timeout)

    async def _get_dsp_level(self, cmd: str,
                             timeout: Optional[float] = None) -> Optional[int]:
        """Shared reader for the `NL`/`RL` level answers (see get_nb_level)."""
        resp = await self.query(cmd, timeout=timeout)
        if not resp:
            return None
        digits = "".join(ch for ch in resp[len(cmd):] if ch.isdigit())
        if not digits:
            logger.debug("%s: unparseable level answer %r",
                         self._profile.display_name, resp)
            return None
        if resp not in self._dsp_level_shapes:
            self._dsp_level_shapes.add(resp)
            logger.info("%s: %s answer shape %r → level %s",
                        self._profile.display_name, cmd, resp, digits[-3:])
        try:
            return int(digits[-3:])
        except ValueError:  # pragma: no cover - digits are digits
            return None

    async def set_auto_notch(self, on: bool) -> bool:
        return await self.set(f"BC0{'1' if on else '0'}")

    async def set_compressor(self, on: bool) -> bool:
        return await self.set(f"PR0{'1' if on else '0'}")

    async def set_compressor_level(self, level: int) -> bool:
        if not self._profile.channel_digit_sets:
            return await self.set(f"PL{level:03d}")
        return await self.set(f"PL0{level:03d}")

    async def set_agc(self, value: int) -> bool:
        return await self.set(f"GT0{value}")

    async def get_agc(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("GT0", timeout=timeout)
        return int(resp[3]) if resp and len(resp) >= 4 and resp[3].isdigit() else None

    async def set_vox(self, on: bool) -> bool:
        return await self.set(f"VX0{'1' if on else '0'}")

    async def set_break_in(self, on: bool) -> bool:
        return await self.set(f"BI0{'1' if on else '0'}")

    async def set_key_speed(self, speed: int) -> bool:
        return await self.set(f"KS{speed:03d}")

    async def set_cw_pitch(self, pitch: int) -> bool:
        return await self.set(f"KP{pitch:03d}")

    async def set_rit(self, on: bool) -> bool:
        return await self.set(f"RT0{'1' if on else '0'}")

    async def set_rit_freq(self, value: int) -> bool:
        sign = "+" if value >= 0 else "-"
        return await self.set(f"RU{sign}{abs(value):04d}")

    async def set_xit(self, on: bool) -> bool:
        return await self.set(f"XT0{'1' if on else '0'}")

    async def set_split(self, on: bool) -> bool:
        return await self.set(f"ST0{'1' if on else '0'}")

    async def set_power(self, on: bool) -> bool:
        return await self.set(f"PS{'1' if on else '0'}")

    async def set_antenna(self, ant: int) -> bool:
        return await self.set(f"AN{ant}")

    async def get_antenna(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("AN", timeout=timeout)
        return int(resp[2]) if resp and len(resp) >= 3 and resp[2].isdigit() else None

    async def set_tuner(self, value: int) -> bool:
        """0 = tuner off, 1 = tuner on, 2 = tune cycle (`AC` = antenna tuner).

        The antenna-tuner command is ``AC`` + P1P2P3 with P1=0, P2=0 for the
        standard tuner (P2=1 is invalid per the CAT spec) and
        P3=0(OFF)/1(ON)/tune.  The OFF/ON digits are the same across the
        family (AC000/AC001, matching the FT-710's field-proven path); the
        tune trigger's P3 is per-model — AC003 on the FT-710/FTDX10/FTDX101/
        FTX-1, AC002 on the FT-991A (CAT manual p.5) — and is carried by the
        profile's ``tuner_tune_cmd``, so no model-name branch is needed.
        """
        if value == 0:
            return await self.set("AC000")
        if value == 1:
            return await self.set("AC001")
        if value == 2:
            return await self.set(self._profile.tuner_tune_cmd)
        return await self.set("AC000")

    async def set_amc_level(self, level: int) -> bool:
        if not self._profile.channel_digit_sets:
            return await self.set(f"AO{level:03d}")
        return await self.set(f"AO0{level:03d}")

    async def get_amc_level(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("AO0", timeout=timeout)
        if resp and len(resp) >= 4:
            try:
                return int(resp[3:])
            except ValueError:
                return None
        return None

    async def set_monitor(self, on: bool) -> bool:
        return await self.set(f"ML0{'1' if on else '0'}")

    async def set_monitor_gain(self, value: int) -> bool:
        return await self.set(f"ML0{value:03d}")

    # ── Power (family PC format; FTX-1 self-detects its configuration) ──

    async def detect_power_config(self, timeout: Optional[float] = None) -> tuple:
        """Read `PC;` and classify the FTX-1 head/amplifier configuration.

        `ftx1/ftx1_readme.txt`: Field head (battery 0.5-6 W, 12 V 0.5-10 W)
        answers in the `PC1xxx` shape, the SPA-1/Optima 100 W configuration in
        `PC2xxx`.  Models with a fixed configuration skip the probe and report
        their profile value.  TODO(hw-verify): the exact answer strings have
        not been observed on hardware yet (spec §10).
        """
        if self._profile.power_format != "auto":
            # Fixed configuration: no probe, but record it so
            # effective_power_max()/set_rf_power() have a value.
            self._detected_power = (self._profile.power_format,
                                    self._profile.power_max_w)
            return self._detected_power
        resp = await self.query("PC", timeout=timeout)
        if resp and len(resp) >= 3:
            try:
                raw = int(resp[2:])
            except ValueError:
                raw = None
            if raw is not None:
                # A four-digit answer (PC1xxx / PC2xxx) carries the class.
                if len(resp) >= 4 and resp[2] in "12" and len(resp[2:]) >= 4:
                    cfg = "PC" + resp[2]
                    self._detected_power = (cfg, 100 if cfg == "PC2" else 10)
                else:
                    self._detected_power = ("PC1", 10)
                logger.info("%s: power configuration %s (max %d W)",
                            self._profile.display_name, *self._detected_power)
                return self._detected_power
        self._detected_power = (self._profile.power_format if
                                self._profile.power_format != "auto" else "PC1",
                                self._profile.power_max_w)
        logger.info("%s: power configuration unknown, using the profile "
                    "maximum %d W", self._profile.display_name,
                    self._detected_power[1])
        return self._detected_power

    async def effective_power_max(self) -> int:
        """Maximum settable watts, from the detected (or profile) config."""
        if self._detected_power is None:
            await self.detect_power_config()
        if self._detected_power is None:        # detect always sets it
            return self._profile.power_max_w
        return self._detected_power[1]

    async def set_rf_power(self, watts: int) -> bool:
        limit = await self.effective_power_max()
        value = max(0, min(int(watts), limit))
        if value != int(watts):
            logger.debug("%s: RF power %d W clamped to the %s maximum %d W",
                         self._profile.display_name, watts,
                         (self._detected_power[0]
                          if self._detected_power else "profile"),
                         limit)
        if self._profile.power_set_carries_class:
            # FTX-1: P1 is the *power class* (1 = body, 2 = SPA-1), not part of
            # the number.  The read answer already told us which, so this is
            # not a guess: `PC` + 3 digits with P1=0 is simply refused.
            cfg = self._detected_power[0] if self._detected_power else "PC1"
            return await self.set(f"{cfg}{value:03d}")
        return await self.set(f"PC{value:03d}")

    # ── Bulk state ──────────────────────────────────────────────────

    async def initial_state_sync(self) -> dict:
        """Parsed RadioState fields for the first state push.

        Contract (`RadioState.from_sync_result`): plain
        ``{RadioState field: parsed value}`` pairs.  Raw CAT answers are not
        accepted here, and the names must be the dataclass fields —
        `vfo_a_freq`, not `frequency`.
        """
        state: dict = {}
        for field, getter in (
            ("vfo_a_freq", lambda: self.get_frequency("A")),
            ("vfo_b_freq", lambda: self.get_frequency("B")),
            ("active_vfo", lambda: self.get_active_vfo()),
            ("mode", lambda: self.get_mode()),
            ("filter_width", lambda: self.get_filter_width()),
            ("tx_status", lambda: self.get_ptt()),
            ("s_meter", lambda: self.get_s_meter()),
            ("af_gain", lambda: self.get_af_gain()),
            ("rf_gain", lambda: self.get_rf_gain()),
            ("rf_power", lambda: self.get_rf_power()),
            ("preamp", lambda: self.get_preamp()),
            ("attenuator", lambda: self.get_attenuator()),
            ("agc", lambda: self.get_agc()),
            ("squelch", lambda: self.get_squelch()),
        ):
            value = await getter()
            if value is not None:
                state[field] = value
        return state
