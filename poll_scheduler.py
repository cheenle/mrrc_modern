"""
Poll Scheduler
==============
Background asyncio tasks that poll the radio at different rates.
Tiered polling: high-frequency for freq/mode/S-meter, medium for
TX status/meters, low for settings, very low for telemetry.

Also handles serial connection monitoring and auto-reconnect.

Radio-specifics live in the active backend: the settings/slow/meter
poll tables come from ``backend.settings_poll_items()`` /
``slow_poll_items()`` / ``tx_meter_items()`` / ``always_meter_items()``
(see backends/base.py); this module only owns the polling mechanics
(intervals, skip/stale-read guards, PTT preemption, watchdog).
"""
import asyncio
import logging
import time  # Added missing import
from typing import Optional, Callable, Awaitable

from backends.ft710.cat_controller import CatController
from radio_state import RadioState
from config import (
    POLL_IF_INTERVAL, POLL_VFO_INTERVAL, POLL_TX_STATUS_INTERVAL, POLL_TX_METERS_INTERVAL,
    POLL_SETTINGS_INTERVAL, POLL_SLOW_INTERVAL, POLL_TIMEOUT,
    plausible_freq_range,
)

logger = logging.getLogger("mrrc.poll")

# ── Low-speed serial pacing ──────────────────────────────────────────
# The intervals above are tuned for a 38400-baud CAT link.  A slower one cannot
# carry them: an FT-991A at 4800 (its factory rate) ran the 100 ms tier at 3.0
# loops/s — every query racing the next, PTT queued behind polls, and the first
# TX-meter read of a burst lost on every key-up (2026-11-01, BG7MWR's W103D).
#
# **How much to stretch is measured, and it is not `38400 / baud`.**  A Yaesu
# query costs a small fixed overhead (read-poll granularity + the radio's own
# turnaround) plus its bytes on the wire.  Measured on that radio at 4800:
#
#     ID;   3+7  bytes  23.3 ms      MD0;  4+5  bytes  20.9 ms
#     SM0;  4+7  bytes  25.5 ms      FA;   3+12 bytes  34.8 ms
#     sustained back-to-back        21.6 ms  ->  46 queries/s
#
# The fixed part is ~2.5 ms (23.3 measured against 20.8 ms of wire time), so the
# cost is `0.0025 + bytes*10/baud`: 5.6 ms at 38400 for a 12-byte query, 27.5 ms
# at 4800 — 4.9x, not 8x.  An earlier `38400/baud` model overstated the penalty
# and cost the operator 2.3x of UI refresh for nothing (its 100 ms tier ran at
# 1.29 loops/s against the ~2.5 this one affords).
#
# The tiers would ask ~30 queries/s at their nominal intervals, so the operating
# point below is a duty budget: occupy at most half the link.  That still leaves
# whole queries of slack for a tuning drag, a memory recall or a PTT — and those
# preempt polls anyway, so the interactive path never waits behind more than one
# in-flight query (~30 ms at 4800).
POLL_PACE_REFERENCE_BAUD = 38400
#: Fixed per-query overhead (read-poll granularity + radio turnaround), seconds.
POLL_QUERY_OVERHEAD_S = 0.0025
#: Typical request+answer bytes of one tier query (mean of FA/MD0/SM0 above).
POLL_QUERY_BYTES = 12.0
#: What the nominal tier table asks the link for, queries per second.
POLL_REFERENCE_LOAD_QPS = 30.0
#: Fraction of the link the poller may occupy.
POLL_DUTY_TARGET = 0.45
#: Hard ceiling: a very slow link must not push the settings tier past minutes.
POLL_PACE_MAX = 4.0
#: Queries the TX-meter tier sends per cycle (Power/SWR/ALC/COMP + S).
TX_METER_QUERIES = 5
#: The TX-meter tier may not occupy more than this share of the link: while
#: transmitting, audio outranks meter refresh (see _poll_tx_meters).
TX_METER_DUTY = 0.5


def _query_cost(baud: int) -> float:
    """Seconds one average tier query takes on ``baud`` (measured model)."""
    return POLL_QUERY_OVERHEAD_S + POLL_QUERY_BYTES * 10.0 / baud


class PollScheduler:
    """Manages background polling tasks for the radio."""

    def __init__(
        self,
        cat: CatController,
        state: RadioState,
        on_state_changed: Optional[Callable[[], Awaitable[None]]] = None,
        on_reconnected: Optional[Callable[[], Awaitable[None]]] = None,
        backend=None,
    ):
        self.cat = cat
        self.state = state
        # The active RadioBackend — source of the settings/slow/meter
        # poll tables and the parsed initial_state_sync.  Optional so
        # legacy tests can drive the scheduler with a bare fake CAT.
        self._backend = backend
        # Plausibility window for a frequency read back from the radio: the
        # backend's own band table widened past the HF-only default (see
        # config.plausible_freq_range).  A literal 75 MHz ceiling threw away
        # every 2 m/70 cm reading on an FT-991A/IC-705 (2026-11-01 field).
        self._freq_min, self._freq_max = plausible_freq_range(
            getattr(backend, "bands", ()) if backend is not None else ())
        self._freq_distrusted: int = 0
        self._on_state_changed = on_state_changed  # async callback for broadcasts
        # Called once after a successful watchdog reconnect + state re-sync.
        # server.py wires this to backend.init_scope(): a USB re-enumeration
        # resets the radio's scope output (FT-710: EX040101), so without
        # re-init the spectrum freezes after any serial hiccup.
        self._on_reconnected = on_reconnected
        self._tasks: list[asyncio.Task] = []
        self._running = False
        self._user_command_lock = asyncio.Lock()
        # Skip certain polls after a user set command to avoid echo
        self._skip_until: dict[str, float] = {}
        # Timestamp of the last user-initiated command; pollers pause briefly
        # so the user's next command doesn't queue behind a poll cycle.
        self._last_user_command: float = 0.0
        # How long (seconds) to pause background polling after a user command.
        self._user_command_pause: float = 0.3
        # ── Idle rate scaling ──────────────────────────────────────
        # When 0 control clients are connected, poll intervals are
        # multiplied by IDLE_MULTIPLIER to reduce CPU/Serial load.
        # Set via set_active() from server.py on client connect/disconnect.
        self._idle_multiplier: int = 1
        self.IDLE_MULTIPLIER: int = 4  # IF poll: 100ms→400ms, settings: 2s→8s, etc.
        # ── TX meter logging state ─────────────────────────────────
        # Track whether we've logged the first TX meter read (instance-level)
        self._tx_meter_first_logged: bool = False
        # Last low-speed pacing factor announced (see POLL_PACE_REFERENCE_BAUD)
        self._pace_logged: float = 1.0
        # Exclusive pause: a long CAT-driven operation (remote SWR SCAN)
        # owns the serial line and the radio's frequency/mode; background
        # polls would both steal the lock and write stale values into the
        # state.  Held until the operation ends.
        self._exclusive: bool = False

    def _pace_factor(self) -> float:
        """How much to stretch every poll interval for the current link speed.

        1.0 at 38400 baud and above, and also at 19200 (whose nominal load still
        fits the budget); ~1.4x at 9600, ~1.8x at 4800 with the model above.
        Read from the controller on every call because ``CAT RATE`` adoption
        changes the baud *after* the scheduler starts (the Yaesu controller
        walks its rate ladder on connect).  A controller without a ``baudrate``
        — the injection point every scheduler test uses — is treated as a fast
        link, so no existing test changes behaviour.
        """
        baud = self._baud()
        if baud is None:
            return 1.0
        if baud <= 0 or baud >= POLL_PACE_REFERENCE_BAUD:
            return 1.0
        # The largest per-query cost that still fits the duty budget.
        budget = POLL_DUTY_TARGET / POLL_REFERENCE_LOAD_QPS
        return min(POLL_PACE_MAX, max(1.0, _query_cost(baud) / budget))

    def _skip_while_transmitting(self) -> bool:
        """True while the radio is keyed — the settings and slow tiers stand down.

        They are the *bursty* tiers: the settings tier sends its whole item list
        back-to-back (10 queries on a Yaesu), each one a `to_thread` round trip
        that competes with the TX audio writer for the default executor.  At
        4800 that burst is ~300 ms of thread work, and it is the one thing that
        changed when the pacing landed and transmissions started losing 4-20
        audio frames each (2026-11-01, BG7MWR: `queue_drops` 0 at pace x6, 5-20
        at x1.83 — and lowering the TX-meter tier alone, FP28, did not help).
        Nobody turns the preamp knob mid-transmission, so the right answer is to
        stand down rather than to slow the meters further.
        """
        return bool(getattr(self.state, "is_transmitting", False))

    def _tx_meter_floor(self) -> float:
        """Shortest safe cycle for the TX-meter tier at the current baud.

        Five queries per cycle at 4800 cost ~137 ms; running that every 183 ms
        would spend three quarters of the link on meters *while a transmission
        is being written* — and that is exactly what dropped 4-5 audio frames
        (~100 ms, an audible gap) out of every transmission longer than ~4 s
        after the pacing landed (2026-11-01, BG7MWR).  A fast link is unaffected:
        at 38400 the floor works out to 56 ms, below the 100 ms the tier already
        uses.
        """
        baud = self._baud()
        if baud is None:
            return 0.1
        return max(0.1, TX_METER_QUERIES * _query_cost(baud) / TX_METER_DUTY)

    def _baud(self) -> Optional[int]:
        """The CAT link speed, or None when the injected controller has none."""
        raw = getattr(self.cat, "baudrate", None)
        if raw is None:
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    def _interval(self, base: float) -> float:
        """A tier's sleep: base × idle multiplier × link pacing."""
        pace = self._pace_factor()
        if pace != self._pace_logged:
            self._pace_logged = pace
            baud = getattr(self.cat, "baudrate", 0)
            if pace > 1.0:
                logger.warning(
                    "CAT link at %s baud (~%.1f ms per query) — poll intervals "
                    "×%g so the port stays under %d%% busy. Raising the "
                    "radio's CAT RATE (Yaesu menu 031; the FT-991A accepts "
                    "38400) is the only way to get the faster UI back.",
                    baud, _query_cost(int(baud)) * 1000, pace,
                    int(POLL_DUTY_TARGET * 100))
            else:
                logger.info("CAT link at %s baud — nominal poll intervals",
                            baud)
        return base * self._idle_multiplier * pace

    def _freq_usable(self, freq: int) -> bool:
        """Is this a frequency *this* radio can legitimately be on?

        Replaces the literal ``30000 <= freq <= 75000000`` that used to be
        inlined in both poll tiers.  That window is the FT-710's, and on a
        2 m/70 cm model (FT-991A, FTX-1, IC-705) it discarded every VHF/UHF
        reading, so the UI's frequency never followed the radio above 75 MHz
        (2026-11-01 field, BG7MWR: ``FA144500000`` accepted, poll answer
        dropped).  The window is now the model's own band table widened past
        the HF default — see ``config.plausible_freq_range``.

        A value outside it is not a radio state, it is line noise or a
        half-read frame, so it is dropped (and counted once, in the log, so
        a genuinely wrong window is diagnosable instead of silent).
        """
        if self._freq_min <= freq <= self._freq_max:
            return True
        self._freq_distrusted += 1
        if self._freq_distrusted in (1, 10) or self._freq_distrusted % 1000 == 0:
            logger.warning(
                "Discarding an implausible frequency reading %d Hz "
                "(plausible window for this model: %d-%d Hz, %d so far)",
                freq, self._freq_min, self._freq_max, self._freq_distrusted)
        return False

    async def start(self):
        """Launch all background polling tasks."""
        self._running = True
        self._tasks = [
            asyncio.create_task(self._poll_if(), name="poll_if"),
            asyncio.create_task(self._poll_vfo(), name="poll_vfo"),
            asyncio.create_task(self._poll_tx_status(), name="poll_tx"),
            asyncio.create_task(self._poll_tx_meters(), name="poll_tx_meters"),
            asyncio.create_task(self._poll_settings(), name="poll_settings"),
            asyncio.create_task(self._poll_slow(), name="poll_slow"),
            asyncio.create_task(self._connection_watchdog(), name="conn_watch"),
        ]
        logger.info("Poll scheduler started (%d tasks)", len(self._tasks))

    async def stop(self):
        """Cancel all polling tasks."""
        self._running = False
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        logger.info("Poll scheduler stopped")

    def note_user_command(self):
        """Record that a user-initiated command was just sent.

        Called by server.py after every UI-triggered set command.
        Causes poll loops to briefly pause so the user's next command
        isn't stuck behind a queued poll cycle on the serial lock.
        """
        self._last_user_command = time.time()

    def set_active(self, has_clients: bool):
        """Scale poll intervals based on whether control clients exist.

        When no clients are connected, multiply all poll intervals by
        IDLE_MULTIPLIER (4x) to drastically reduce CPU / serial bus load.
        Called from server.py on each client connect/disconnect.
        """
        new = 1 if has_clients else self.IDLE_MULTIPLIER
        if new != self._idle_multiplier:
            old = self._idle_multiplier
            self._idle_multiplier = new
            logger.info(
                "Poll rate scaling: %s (multiplier %d→%d)",
                "active" if has_clients else "idle", old, new,
            )

    async def _polling_paused(self) -> bool:
        """Return True if background polling should yield for a user command.

        When the user is actively tuning or adjusting settings, each
        poll cycle sends 3+ serial commands (FA/MD0/SM0).  If a user
        command arrives during that cycle, it waits behind all of them.
        By pausing briefly after each user command, the next user command
        can grab the serial lock immediately.
        """
        if self._exclusive:
            return True
        return time.time() < self._last_user_command + self._user_command_pause

    def begin_exclusive(self) -> None:
        """Pause ALL polling until :meth:`end_exclusive` (SWR SCAN owns the rig)."""
        self._exclusive = True

    def end_exclusive(self) -> None:
        self._exclusive = False

    def _polls_cancelled(self) -> bool:
        """True while the controller has a priority command (PTT/tune) queued.

        The flag is the controller's own ``_cancel_polls`` (an ``asyncio.Event``)
        and only the serial controllers have one — it is how they abandon an
        in-flight read so a key-up does not wait behind it.  It used to be read
        unconditionally at twelve call sites, so a controller without it raised
        inside every poll task: measured on a FlexRadio box (2026-11-16) as
        **626 tracebacks in five minutes**, one per 0.5 s TX-meter cycle, which
        is exactly the noise that makes a support bundle unreadable.  A network
        controller has no serial lock to yield, so "absent" means "not
        cancelled".
        """
        event = getattr(self.cat, "_cancel_polls", None)
        return bool(event.is_set()) if event is not None else False

    def skip_next_poll(self, field: str, duration: float = 2.0):
        """Skip polling for a given field for `duration` seconds.

        Called after a user-initiated set command to avoid echoing
        the value back before the radio actually processes it.
        """
        self._skip_until[field] = time.time() + duration

    async def _should_skip(self, field: str) -> bool:
        until = self._skip_until.get(field, 0)
        return time.time() < until

    # ── Tier 1: High-frequency (freq + mode + S-meter via IF) ────

    async def _poll_if(self):
        """Poll freq+mode+S-meter at high frequency.

        Uses dedicated FA/MD0/SM0 commands instead of IF; because
        the FT-710's IF response format is binary/BCD and harder to
        parse reliably across firmware versions.
        """
        failures = 0
        _loop_count = 0
        _last_logged_freq = None
        while self._running:
            try:
                if await self._polling_paused():
                    await asyncio.sleep(0.05)
                    continue
                if self._polls_cancelled():
                    await asyncio.sleep(0.01)
                    continue
                if self.cat.connected:
                    changes = {}
                    # When FA was read.  A user set that lands after this
                    # instant makes the value stale even if both guards at the
                    # read sites passed — see the check before state.update().
                    freq_read_at = 0.0
                    if not await self._should_skip("if"):
                        # 3 queries only (FA/MD0/SM0) to keep this cycle
                        # short (~120 ms) so PTT/sets aren't blocked on the
                        # serial lock.  VS (active VFO) and FB (VFO-B freq)
                        # change rarely and are polled at 0.5 s in _poll_vfo.
                        # Inter-query pause checks let a user command preempt
                        # after the in-flight query (~40 ms).
                        if not await self._polling_paused() and not self._polls_cancelled():
                            freq = await self.cat.get_frequency("A", timeout=POLL_TIMEOUT)
                            if freq is not None and self._freq_usable(freq):
                                # Guard: if a user frequency-setting command was
                                # issued while we were awaiting the serial response,
                                # discard the stale reading.  Two checks:
                                #   _should_skip("if")  – set by skip_next_poll (1 s)
                                #   _polling_paused()   – set by note_user_command (0.3 s)
                                # Together they cover the gap between the command
                                # starting and skip_next_poll being called.
                                if not await self._should_skip("if") and not await self._polling_paused():
                                    changes["vfo_a_freq"] = freq
                                    freq_read_at = time.time()
                                    # Only log significant frequency changes (>1kHz) or periodically
                                    if (_last_logged_freq is None
                                            or (freq != _last_logged_freq
                                                and abs(freq - _last_logged_freq) > 1000)
                                            or _loop_count % 500 == 0):
                                        _delta = ""
                                        if _last_logged_freq is not None:
                                            _delta = f" ({freq - _last_logged_freq:+d} Hz)"
                                        logger.info(
                                            "IF poll: vfo_a=%d Hz%s (loop=%d)",
                                            freq, _delta, _loop_count)
                                        _last_logged_freq = freq
                        if not await self._polling_paused() and not self._polls_cancelled():
                            mode = await self.cat.get_mode(timeout=POLL_TIMEOUT)
                            if mode is not None:
                                changes["mode"] = mode
                        if not await self._polling_paused() and not self._polls_cancelled():
                            sm = await self.cat.get_s_meter(timeout=POLL_TIMEOUT)
                            if sm is not None:
                                changes["s_meter"] = sm
                    if changes:
                        # A frequency reading is only trustworthy if no user
                        # set has been armed since it was taken.  The two
                        # guards above run *at read time*, so they cannot see
                        # a set that arrives while MD0 and SM0 are still
                        # queued behind the operator's writes on the serial
                        # lock: measured 2026-11-26 10:31:38 on the field box
                        # (FT-710, terminal on public IPv6) — FA read 7050000,
                        # the operator's set completed 7051000 at .588, the
                        # MD0/SM0 reads then waited behind the queued sets and
                        # state.update() ran at .920, inside the setter's own
                        # 1 s skip window, broadcasting the old value back over
                        # the new one (the screen flicked back and forward).
                        #
                        # Comparing against the read time rather than the
                        # remaining window is what makes this exact: it also
                        # fires when the window has already expired, and it
                        # never fires for a read taken after the set.
                        if freq_read_at and self._skip_until.get("if", 0.0) > freq_read_at:
                            changes.pop("vfo_a_freq", None)
                        if not self.state.serial_connected:
                            # Poll recovered after a failure streak — flip the
                            # flag back.  Previously only the watchdog's full
                            # reconnect did this, so a transient timeout streak
                            # stuck the UI at "radio disconnected" forever.
                            changes["serial_connected"] = True
                            logger.info(
                                "IF poll recovered — serial_connected=True "
                                "(failures=%d)", failures)
                        changed = self.state.update(**changes)
                        if changed and self._on_state_changed:
                            await self._on_state_changed()
                        failures = 0
                    else:
                        failures += 1
                else:
                    failures += 1
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("IF poll error: %s", e)
                failures += 1

            # NOTE (2026-08-15): a previous patch flipped serial_connected
            # to False on failures>=5 here.  That was wrong: an IF poll
            # failure is a transient serial-contention timeout (tuning /
            # channel switches queue commands), NOT a radio disconnect — it
            # made the UI flash "电台未连接" in a 2-6 s loop.  Disconnect is
            # decided solely by the watchdog (cat.connected) below; IF poll
            # success still flips the flag back True (recovery path above).
            _loop_count += 1
            await asyncio.sleep(self._interval(POLL_IF_INTERVAL))

    # ── Tier 1b: Active VFO + VFO-B freq (medium cadence) ──────────

    async def _poll_vfo(self):
        """Poll VS (active VFO) and FB (VFO-B freq) at medium cadence.

        These change rarely (only on user VFO switch / VFO-B tuning) so
        they don't need the 0.1 s fast-poll cadence — keeping them out
        of _poll_if shortens the fast cycle and keeps PTT/sets snappy.
        """
        while self._running:
            try:
                if await self._polling_paused():
                    await asyncio.sleep(0.05)
                    continue
                if self._polls_cancelled():
                    await asyncio.sleep(0.01)
                    continue
                if self.cat.connected and not await self._should_skip("vfo"):
                    changes = {}
                    active = await self.cat.get_active_vfo(timeout=POLL_TIMEOUT)
                    if active is not None:
                        # Guard: if skip_next_poll("vfo", …) was called
                        # while we were awaiting, discard the stale reading.
                        # Also check _polling_paused() to cover the gap
                        # between the command starting and skip_next_poll.
                        if not await self._should_skip("vfo") and not await self._polling_paused():
                            changes["active_vfo"] = active
                    if not await self._polling_paused() and not self._polls_cancelled():
                        freq_b = await self.cat.get_frequency("B", timeout=POLL_TIMEOUT)
                        if freq_b is not None and self._freq_usable(freq_b):
                            if not await self._should_skip("vfo") and not await self._polling_paused():
                                changes["vfo_b_freq"] = freq_b
                    if changes:
                        changed = self.state.update(**changes)
                        if changed and self._on_state_changed:
                            await self._on_state_changed()
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("VFO poll error: %s", e)
            await asyncio.sleep(self._interval(POLL_VFO_INTERVAL))

    # ── Tier 2B: TX status ────────────────────────────────────────

    async def _poll_tx_status(self):
        """Poll TX; at medium frequency to detect radio-originated PTT changes."""
        failures = 0
        while self._running:
            try:
                if await self._polling_paused():
                    await asyncio.sleep(0.05)
                    continue
                if self._polls_cancelled():
                    await asyncio.sleep(0.01)
                    continue
                if self.cat.connected and not await self._should_skip("tx_status"):
                    ptt = await self.cat.get_ptt(timeout=POLL_TIMEOUT)
                    if ptt is not None:
                        was_tx = self.state.tx_status > 0
                        changed = self.state.update(tx_status=ptt)
                        # Reset TX-only meters to zero when transitioning to RX,
                        # otherwise they keep the last TX reading forever
                        # (the TX-meters poller only runs during transmit).
                        if ptt == 0 and was_tx:
                            changed |= self.state.update(
                                power_meter=0, alc_meter=0,
                                swr_meter=0, comp_meter=0,
                                id_meter=0)
                        if changed and self._on_state_changed:
                            await self._on_state_changed()
                        failures = 0
                    else:
                        failures += 1
                else:
                    failures += 1
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("TX poll error: %s", e)
                failures += 1
            await asyncio.sleep(self._interval(POLL_TX_STATUS_INTERVAL))

    # ── Tier 2A: TX meters (COMP, ALC, Power, SWR) — TX only ─────

    def _meter_lists(self) -> tuple[list, list]:
        """(tx_only_items, always_items): [(label, field, async getter)].

        Items come from the active backend; the capabilities gate drops
        Vd/Id entries when the radio has no drain meters.  Without a
        backend (legacy tests) the FT-710 RM3-RM8 table is used.
        """
        if self._backend is not None:
            tx_items = list(self._backend.tx_meter_items())
            always_items = list(self._backend.always_meter_items())
            caps = getattr(self._backend, "capabilities", None)
            if caps is not None and not caps.has_vd_id_meters:
                tx_items = [i for i in tx_items
                            if i[1] not in ("vd_meter", "id_meter")]
                always_items = [i for i in always_items
                                if i[1] not in ("vd_meter", "id_meter")]
            return tx_items, always_items
        cat = self.cat
        return (
            [("COMP", "comp_meter", lambda t: cat.get_meter("RM3", timeout=t)),
             ("ALC", "alc_meter", lambda t: cat.get_meter("RM4", timeout=t)),
             ("PWR", "power_meter", lambda t: cat.get_meter("RM5", timeout=t)),
             ("SWR", "swr_meter", lambda t: cat.get_meter("RM6", timeout=t)),
             ("ID", "id_meter", lambda t: cat.get_meter("RM7", timeout=t))],
            [("VD", "vd_meter", lambda t: cat.get_meter("RM8", timeout=t))],
        )

    async def _poll_tx_meters(self):
        """Poll the backend's TX meter items during transmit, and the
        always-on items on every cycle so those meters update at 0.5 s
        instead of the 5 s slow tier."""
        failures = 0
        tx_items, always_items = self._meter_lists()
        while self._running:
            try:
                if await self._polling_paused():
                    await asyncio.sleep(0.05)
                    continue
                # Yield immediately if a priority command (PTT/tune) is
                # pending — don't start new meter queries that would block it.
                if self._polls_cancelled():
                    await asyncio.sleep(0.01)
                    continue
                if self.cat.connected:
                    results = {}
                    missed = []
                    # TX-only meters (e.g. FT-710 RM3-RM7: COMP, ALC, Power,
                    # SWR, drain current — the latter only responds in TX).
                    if self.state.is_transmitting:
                        for label, field, getter in tx_items:
                            if await self._polling_paused() or self._polls_cancelled():
                                break
                            if not await self._should_skip(field):
                                v = await getter(POLL_TIMEOUT)
                                if v is not None:
                                    results[field] = v
                                else:
                                    missed.append(label)
                    # Always-on meters (e.g. FT-710 RM8 drain voltage,
                    # which responds during RX).
                    for label, field, getter in always_items:
                        if await self._polling_paused() or self._polls_cancelled():
                            break
                        if not await self._should_skip(field):
                            v = await getter(POLL_TIMEOUT)
                            if v is not None:
                                results[field] = v
                            else:
                                missed.append(label)

                    if results:
                        changed = self.state.update(**results)
                        if changed and self._on_state_changed:
                            await self._on_state_changed()
                        failures = 0
                        if (not self._tx_meter_first_logged
                                and self.state.is_transmitting):
                            logger.info(
                                "TX meters active: RF_PWR=%dW | %s",
                                self.state.rf_power,
                                " ".join(f"{label}={results[field]}"
                                         for label, field, _ in tx_items
                                         if field in results),
                            )
                            self._tx_meter_first_logged = True
                    else:
                        # Only warn if we expected results (TX mode) or if
                        # the always-on meter is consistently failing.
                        # During RX, TX-only meters may legitimately return None.
                        if self.state.is_transmitting:
                            failures += 1
                            logger.warning(
                                "TX meter poll: all queries returned None "
                                "(missed=%s, is_transmitting=%s, connected=%s)",
                                missed, self.state.is_transmitting, self.cat.connected,
                            )
                        else:
                            # RX: nothing to report — not an error
                            failures = 0
                else:
                    # Not transmitting — reset everything.
                    self._tx_meter_first_logged = False
                    failures = 0
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning("TX meter poll error: %s", e, exc_info=True)
                failures += 1

            if failures >= 3:
                logger.warning(
                    "TX meter poll: %d consecutive empty cycles "
                    "(is_transmitting=%s, connected=%s)",
                    failures, self.state.is_transmitting, self.cat.connected,
                )
            # Fast 0.1s refresh during TX, normal 0.5s during RX — but never
            # faster than TX_METER_MIN_INTERVAL_S while transmitting.
            #
            # Field, 2026-11-01 (BG7MWR W103D + FT-991A): this tier is five
            # queries per cycle, and at 4800 that is ~27 queries/s / ~810 ms of
            # serial-thread time per second — which starved the TX audio writer
            # (`to_thread` shares one executor) and dropped 4-5 frames (~100 ms,
            # an audible gap) out of every transmission longer than ~4 s.  Before
            # the pacing existed the same tier ran at 600 ms and nothing was
            # dropped; making the *audio* wait is the wrong trade at any baud.
            interval = 0.1 if self.state.is_transmitting else POLL_TX_METERS_INTERVAL
            await asyncio.sleep(max(self._interval(interval),
                                    self._tx_meter_floor()))

    # ── Tier 3: Settings (filter, gains, preamp, att, NR, NB, AN, tuner) ──

    async def _poll_settings(self):
        """Poll slowly-changing radio settings (backend-provided items).

        Each item is (field, async getter(timeout) -> value|None); the
        radio-specific query + parsing lives in the backend.
        """
        items = self._backend.settings_poll_items() if self._backend else []

        while self._running:
            try:
                if await self._polling_paused():
                    await asyncio.sleep(0.05)
                    continue
                if self._polls_cancelled():
                    await asyncio.sleep(0.01)
                    continue
                if self._skip_while_transmitting():
                    await asyncio.sleep(0.1)
                    continue
                if self.cat.connected:
                    changes = {}
                    for field, getter in items:
                        # Yield between queries if a user command (PTT, tune,
                        # etc.) is pending — otherwise this 14-query cycle
                        # holds the serial lock for ~500 ms and stalls PTT.
                        if await self._polling_paused():
                            break
                        if await self._should_skip(field):
                            continue
                        value = await getter(POLL_TIMEOUT)
                        if value is None:
                            continue
                        # Re-check AFTER the await: a user set command
                        # may have arrived while this query was in
                        # flight.  The response then carries the
                        # pre-command (stale) value — applying it would
                        # snap the UI back to the old setting.  Same
                        # guard pattern as _poll_if / _poll_vfo.
                        if await self._should_skip(field) \
                                or await self._polling_paused():
                            continue
                        changes[field] = value
                    if changes:
                        changed = self.state.update(**changes)
                        if changed and self._on_state_changed:
                            await self._on_state_changed()
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("Settings poll error: %s", e)
            await asyncio.sleep(self._interval(POLL_SETTINGS_INTERVAL))

    # ── Tier 4: Slow telemetry (compressor, contour, AMC, RI) ────────
    # NOTE: id_meter/vd_meter live in Tier 2A (_poll_tx_meters) for
    # 10× faster refresh.

    async def _poll_slow(self):
        """Slow poll for misc telemetry (backend-provided items).

        Each item is (skip_key, async getter(timeout) -> dict); the
        getter returns RadioState field changes ({} on failure) — one
        query may yield several fields (e.g. the FT-710 RI response).
        """
        items = self._backend.slow_poll_items() if self._backend else []

        while self._running:
            try:
                if await self._polling_paused():
                    await asyncio.sleep(0.05)
                    continue
                if self._polls_cancelled():
                    await asyncio.sleep(0.01)
                    continue
                if self._skip_while_transmitting():
                    await asyncio.sleep(0.1)
                    continue
                if self.cat.connected:
                    changes = {}
                    for skip_key, getter in items:
                        if not await self._should_skip(skip_key):
                            result = await getter(POLL_TIMEOUT)
                            if result:
                                changes.update(result)
                    if changes:
                        changed = self.state.update(**changes)
                        if changed and self._on_state_changed:
                            await self._on_state_changed()
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("Slow poll error: %s", e)
            await asyncio.sleep(self._interval(POLL_SLOW_INTERVAL))

    # ── Connection Watchdog ────────────────────────────────────────

    async def _connection_watchdog(self):
        """Monitor serial connection and attempt reconnection on failure."""
        while self._running:
            try:
                if not self.cat.connected:
                    self.state.update(serial_connected=False)
                    if self._on_state_changed:
                        await self._on_state_changed()
                    logger.warning("Serial disconnected, attempting reconnect...")
                    reconnected = await self.cat.reconnect_loop()
                    if reconnected:
                        # Deliberately NO full initial_state_sync here.  It is
                        # a 24-query sweep (FT-710) that holds the serial lock
                        # for tens of seconds when the radio answers slowly —
                        # measured 2026-09-12: 17:10:23 -> 17:11:25, ~62 s
                        # during which user commands queued behind it and
                        # every field was re-dirtied (flooding the log with
                        # the serial_connected diagnostic).
                        #
                        # Every one of those fields is already refreshed by a
                        # poll tier: IF 0.1 s (freq/mode/S-meter), VFO and TX
                        # status 0.5 s, settings 2 s, slow telemetry 5 s.  So
                        # the reconnect only has to restore the connection
                        # flag; the polls repopulate the state within seconds,
                        # and untouched fields keep their last known values
                        # instead of being clobbered with defaults.
                        logger.info(
                            "Reconnected — state refreshes via the poll tiers "
                            "(no full sync sweep)")
                        self.state.update(serial_connected=True)
                        if self._on_state_changed:
                            await self._on_state_changed()
                        # Re-run scope init (EX040101/EX040200) — the radio's
                        # scope output does not survive a USB re-enumeration,
                        # and scope_pipe cannot recover without it.
                        if self._on_reconnected:
                            try:
                                await self._on_reconnected()
                            except Exception as e:
                                logger.warning("Post-reconnect hook failed: %s", e)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.error("Watchdog error: %s", e)
            await asyncio.sleep(1.0)
