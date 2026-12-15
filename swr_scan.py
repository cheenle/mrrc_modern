"""Remote SWR SCAN — sweep the antenna SWR across a range via CAT.

Pure logic (stdlib only, injectable rig / clock / sleep), mirroring the
SWR SCAN window of the SQ9PD FT-710 Mod V3.1: 101 points across the chosen
bandwidth around the active VFO, a short low-power CW carrier (``TX1`` in CW mode)
at each point, SWR read from the RM6 meter (and RM5 to catch "no power"),
then mode → frequency → power → tuner → clarifier restored in that order.

The module knows nothing about WebSockets or the server: ``SwrScan.run()``
drives whatever object is passed as ``rig`` (the FT-710 ``CatController``
in production, a fake in the tests) and calls ``on_update(snapshot)`` when
the state changes.  Safety (who may start a scan, refusing while another
source is transmitting, aborting on operator input) lives in the server.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable, Iterable, Optional

#: 101 points, like the radio-side SWR SCAN window.
POINTS = 101
#: Hard ceiling for one sweep (the mod's 30 s limit, +5 s headroom for the
#: meter-read retries below — a clean field sweep is ~28 s).
MAX_SECONDS = 35.0
#: BW button choices (Hz); "band" scans the whole amateur band.
BW_CHOICES: tuple = (50_000, 100_000, 500_000, 1_000_000)
POWERS: tuple = (5, 10, 20)
#: The FT-710's two power groups split at 41.5 MHz: the scan power has to be
#: set again when a sweep crosses the boundary.
POWER_GROUP_SPLIT_HZ = 41_500_000
FREQ_MIN_HZ = 30_000
FREQ_MAX_HZ = 75_000_000
#: Mode register for a clean CW carrier (FT-710: CW-U = 0x03).
CW_MODE_NUM = 0x03
#: Per-point timings (seconds) — field-tunable; total stays inside 30 s.
#: 101 points x ~0.25 s (sleeps + the CAT write/query pacing) = ~25 s.
SETTLE_S = 0.015
KEY_HOLD_S = 0.08
UNKEY_GAP_S = 0.02
#: Meter reads per point while the carrier stays keyed.  The FT-710 updates
#: its TX meters on a ~100 ms cadence, so a single RM5 read right after TX1
#: sometimes still returns the pre-key value (0): 2026-12-15 field, a 5 W
#: sweep left 10/101 gaps scattered at random (even at SWR 1.02).
READ_ATTEMPTS = 3
READ_RETRY_GAP_S = 0.04
#: RM5 raw below this means no RF power at the measurement point
#: (FT-710 power calibration: raw 0 / 27 = 0.0 W).
MIN_POWER_RAW = 30

ERR_TX = "ERR TX"
ERR_NO_TX = "ERR NO TX"
ERR_NO_PWR = "ERR NO PWR"
ERR_TUNE = "ERR TUNE"
ERR_RANGE = "ERR RANGE"
ERR_TIME = "ERR TIME"


class SweepError(Exception):
    """A sweep-level error carrying the mod's short code."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def validate_params(params: dict) -> dict:
    """Normalise ``{bw, power, tuner, center, vfo}`` or raise ValueError."""
    if not isinstance(params, dict):
        raise ValueError("swrScan params must be an object")
    bw = params.get("bw", 100_000)
    if bw != "band":
        try:
            bw = int(bw)
        except (TypeError, ValueError):
            raise ValueError(f"unknown bandwidth: {params.get('bw')!r}")
        if bw not in BW_CHOICES:
            raise ValueError(f"unknown bandwidth: {bw}")
    try:
        power = int(params.get("power", 5))
    except (TypeError, ValueError):
        raise ValueError(f"unknown power: {params.get('power')!r}")
    if power not in POWERS:
        raise ValueError(f"unknown power: {power}")
    tuner = str(params.get("tuner", "thru")).strip().lower()
    if tuner not in ("thru", "on"):
        raise ValueError(f"unknown tuner mode: {tuner}")
    vfo = str(params.get("vfo", "A")).strip().upper() or "A"
    if vfo not in ("A", "B"):
        raise ValueError(f"unknown VFO: {vfo}")
    try:
        center = int(params.get("center") or 0)
    except (TypeError, ValueError):
        raise ValueError("center must be Hz")
    return {"bw": bw, "power": power, "tuner": tuner, "center": center, "vfo": vfo}


def _band_bounds(center_hz: int, bands: Iterable) -> Optional[tuple]:
    for b in bands or ():
        try:
            if isinstance(b, dict):
                start, end = int(b.get("start") or 0), int(b.get("end") or 0)
            else:
                start, end = int(b[1]), int(b[2])
        except (TypeError, ValueError, IndexError):
            continue
        if start and end and start <= center_hz <= end:
            return start, end
    return None


def plan_sweep(center_hz: int, bw, bands: Iterable = (), points: int = POINTS) -> list:
    """Return the sweep frequencies (Hz), endpoints inclusive.

    ``bw`` is one of :data:`BW_CHOICES` or ``"band"``: a band that does not
    contain ``center_hz`` falls back to 1 MHz, exactly like the mod's "a BAND
    outside the band turns into 1M".  Points are clamped to the plausible
    tuning range (30 kHz – 75 MHz).
    """
    center = int(center_hz)
    if bw == "band":
        bounds = _band_bounds(center, bands)
        if bounds is not None:
            lo, hi = bounds
        else:
            lo, hi = center - 500_000, center + 500_000
    else:
        if not isinstance(bw, int) or bw not in BW_CHOICES:
            raise ValueError(f"unknown bandwidth: {bw!r}")
        lo, hi = center - bw // 2, center + bw // 2
    lo = max(lo, FREQ_MIN_HZ)
    hi = min(hi, FREQ_MAX_HZ)
    if hi <= lo:
        raise ValueError("sweep range is empty inside the tuning window")
    step = (hi - lo) / float(points - 1)
    return [int(round(lo + i * step)) for i in range(points)]


def _parse_int(text) -> Optional[int]:
    if not isinstance(text, str) or len(text) < 3:
        return None
    try:
        return int(text[2:])
    except ValueError:
        return None


class SwrScan:
    """State machine for one sweep; ``snapshot()`` is the WS broadcast shape."""

    def __init__(self, rig, *, bands: Iterable = (), swr_from_raw=None,
                 on_update: Optional[Callable[[dict], Awaitable[None]]] = None,
                 sleep: Optional[Callable[[float], Awaitable[None]]] = None,
                 clock: Optional[Callable[[], float]] = None,
                 busy_check: Optional[Callable[[], bool]] = None,
                 points: int = POINTS, max_seconds: float = MAX_SECONDS,
                 settle_s: float = SETTLE_S, key_hold_s: float = KEY_HOLD_S,
                 unkey_gap_s: float = UNKEY_GAP_S):
        self.rig = rig
        self._bands = list(bands or ())
        self._swr = swr_from_raw or (lambda raw: round(1.0 + raw * 0.03, 2))
        self._on_update = on_update
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or time.monotonic
        self._busy_check = busy_check
        self._points_count = int(points)
        self.max_seconds = float(max_seconds)
        self.settle_s = settle_s
        self.key_hold_s = key_hold_s
        self.unkey_gap_s = unkey_gap_s
        self.status = "idle"
        self.center = 0
        self.bw: Any = None
        self.power_w = 5
        self.tuner = "thru"
        self.points: list = []
        self.progress = 0
        self.min: Optional[dict] = None
        self.message = ""
        self.owner = None
        self._stop_requested = False
        self._stop_code = ""

    # -- public API ----------------------------------------------------
    @property
    def active(self) -> bool:
        return self.status == "scanning"

    def snapshot(self) -> dict:
        return {
            "status": self.status,
            "center": self.center,
            "bw": self.bw,
            "power": self.power_w,
            "tuner": self.tuner,
            "points": [dict(p) for p in self.points],
            "progress": self.progress,
            "total": self._points_count,
            "min": dict(self.min) if self.min else None,
            "message": self.message,
        }

    def request_stop(self, message: str = "") -> None:
        """Ask the running sweep to stop after the current point."""
        if self.status == "scanning":
            self._stop_requested = True
            self._stop_code = message

    async def run(self, params: dict) -> None:
        """Run one sweep to completion; never raises (errors become status)."""
        self._stop_requested = False
        self._stop_code = ""
        norm = validate_params(params)
        self.center = norm["center"]
        self.bw = norm["bw"]
        self.power_w = norm["power"]
        self.tuner = norm["tuner"]
        self.owner = params.get("owner")
        self.points = []
        self.progress = 0
        self.min = None
        self.message = ""
        self.status = "scanning"
        ring = self.rig
        started = self._clock()
        status, message = "done", ""
        try:
            plan = plan_sweep(self.center, self.bw, self._bands,
                              points=self._points_count)
        except ValueError as exc:
            status, message = "error", f"ERR RANGE"
            self.status, self.message = status, message
            await self._notify()
            return
        vfo = norm["vfo"]
        await self._notify()

        # Snapshot everything the sweep is about to change.
        mode_before = None
        freq_before = None
        power_before = None
        tuner_before = None
        clar_a = clar_b = None
        carrier = False
        try:
            mode_before = await ring.get_mode()
            freq_before = await ring.get_frequency(vfo)
            power_before = _parse_int(await ring.query("PC"))
            tuner_before = await ring.query("AC")
            clar_a = await ring.query("CF000")
            clar_b = await ring.query("CF001")
            if self._busy_check is not None and self._busy_check():
                raise SweepError(ERR_TX)
            # TUNER THRU/ON for the sweep (restored in the finally).
            try:
                await ring.set_tuner(1 if self.tuner == "on" else 0)
            except Exception:
                pass
            if await ring.set_mode(CW_MODE_NUM) is False:
                raise SweepError(ERR_RANGE, "mode not accepted")
            group = None
            for hz in plan:
                if self._stop_requested:
                    status, message = "aborted", self._stop_code
                    break
                if self._clock() - started >= self.max_seconds:
                    raise SweepError(ERR_TIME)
                if self._busy_check is not None and self._busy_check():
                    raise SweepError(ERR_TX)
                want_group = hz >= POWER_GROUP_SPLIT_HZ
                if want_group != group:
                    await ring.set_rf_power(self.power_w)
                    group = want_group
                if await ring.set_frequency(hz, vfo) is False:
                    raise SweepError(ERR_RANGE)
                await self._sleep(self.settle_s)
                # TX1 (CAT TX on) in CW mode is the carrier: TX2 — what the
                # TUNE path sends — is Answer-only in the FT-710 CAT manual
                # and does NOT key the radio (2026-12-14 field: a sweep with
                # TX2 produced zero RF on every point, RM5 stayed 0).
                if await ring.set_ptt(True) is False:
                    raise SweepError(ERR_NO_TX)
                carrier = True
                await self._sleep(self.key_hold_s)
                swr_raw = pwr_raw = None
                for attempt in range(READ_ATTEMPTS):
                    pwr_raw = await ring.get_meter("RM5")
                    if pwr_raw is not None and pwr_raw >= MIN_POWER_RAW:
                        swr_raw = await ring.get_meter("RM6")
                        if swr_raw is not None:
                            break
                    if attempt + 1 < READ_ATTEMPTS:
                        await self._sleep(READ_RETRY_GAP_S)
                await ring.set_ptt(False)
                carrier = False
                await self._sleep(self.unkey_gap_s)
                swr = None
                if pwr_raw is None or pwr_raw < MIN_POWER_RAW:
                    message = message or ERR_NO_PWR
                elif swr_raw is not None:
                    swr = self._swr(swr_raw)
                self.points.append({"freq": hz, "swr": swr})
                self.progress = len(self.points)
                if swr is not None and (self.min is None
                                        or swr < self.min["swr"]):
                    self.min = {"freq": hz, "swr": swr}
                await self._notify()
        except SweepError as exc:
            status, message = "error", exc.code
        except Exception as exc:                          # noqa: BLE001
            status, message = "error", f"ERR {exc}"
        finally:
            if carrier:
                try:
                    await ring.set_ptt(False)
                except Exception:                         # noqa: BLE001
                    pass
            try:
                await self._restore(vfo, freq_before, mode_before,
                                    power_before, tuner_before, clar_a, clar_b)
            except Exception:                             # noqa: BLE001
                pass
            self.status = status
            self.message = message
            await self._notify()

    # -- internals -----------------------------------------------------
    async def _notify(self) -> None:
        if self._on_update is None:
            return
        try:
            await self._on_update(self.snapshot())
        except Exception:                                 # noqa: BLE001
            pass

    async def _restore(self, vfo, freq, mode, power, tuner, clar_a, clar_b) -> None:
        ring = self.rig
        # Engine 1: the carrier must really be off before restore (the mod
        # repeats TX0 once a second while the radio still reports TX).
        for _ in range(3):
            try:
                tx = await ring.query("TX")
            except Exception:                             # noqa: BLE001
                tx = None
            if tx is None or not str(tx).strip().endswith(("1", "2")):
                break
            try:
                await ring.set_ptt(False)
            except Exception:                             # noqa: BLE001
                pass
            await self._sleep(1.0)

        async def safe(coro) -> Any:
            try:
                return await coro
            except Exception:                             # noqa: BLE001
                return None

        # Order matters: mode first, then frequency (the ~700 Hz drift lesson).
        if mode is not None:
            await safe(ring.set_mode(mode))
        if freq:
            await safe(ring.set_frequency(int(freq), vfo))
        if power is not None:
            await safe(ring.set_rf_power(int(power)))
        if isinstance(tuner, str) and tuner.startswith("AC") and len(tuner) >= 5:
            await safe(ring.set_tuner(1 if tuner[4] == "1" else 0))
        for clar in (clar_a, clar_b):
            if isinstance(clar, str) and clar.startswith("CF") and len(clar) >= 9:
                await safe(ring.set(clar))
