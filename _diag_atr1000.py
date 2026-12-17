#!/usr/bin/env python3
"""
ATR-1000 protocol self-check (design 2026-12-13)
===============================================
One run against a real tuner settles the three facts that cannot be settled
offline, all of which the integration previously *assumed*:

1. **METER power unit.**  The vendor document defines ``fwd = u16 / 10``
   (tenths of a watt); the client this repo ported from used the raw value
   as watts.  A ten-times error silently moves every power gate
   (``LEARN_MIN_POWER``, ``SWR_RETUNE_MIN_POWER``).  One carrier reads the
   answer off the wire.
2. **RELAY field offsets.**  The document puts L at frame bytes 6..7 and C
   at 8..9; the old decoder read 7..8 and 9..10, one byte late.  A relay
   frame is printed with both interpretations side by side.
3. **The reply-length whitelist.**  Frames that fail ``atr_frames``
   validation are counted and printed with their bytes, so a wrong table is
   visible instead of silently discarding live data.

It also reports firmware/model identity and the PING round-trip, because
``PING_TIMEOUT_S`` is sized from the latter.

Safety: **this script never keys the radio.**  The power check watches the
operator's own transmission — start it, then press PTT for a second or two.
Nothing is written to the device except the SYNC/PING polls the server
sends anyway.

Usage:
    python3 _diag_atr1000.py                      # uses MRRC_ATR1000_*
    python3 _diag_atr1000.py --host 192.168.1.6 --port 60001
    python3 _diag_atr1000.py --watch 60           # 1 minute of METER stats
"""
from __future__ import annotations

import argparse
import asyncio
import os
import struct
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import websockets

from atr_frames import (
    METER_ADC_UNMEASURED,
    REPLY_LENGTHS,
    SCMD_ANT_INFO,
    SCMD_ANT_STATUS,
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
    TUNE_MODE_NAMES,
    build_ping_frame,
    build_sync_frame,
    decode_mem_status,
    decode_meter,
    decode_radio_status,
    decode_relay,
    decode_sys_info,
    decode_tune_bypass,
    decode_tune_mode,
    parse_frame,
)

CMD_NAMES = {
    SCMD_METER: "METER",
    SCMD_TUNE_BYPASS: "TUNE_BYPASS",
    SCMD_TUNE_MODE: "TUNE_MODE",
    SCMD_RELAY: "RELAY",
    SCMD_MEM_STATUS: "MEM_STATUS",
    SCMD_SYS_INFO: "SYS_INFO",
    SCMD_RADIO_STATUS: "RADIO_STATUS",
    SCMD_PING_REPLY: "PING_REPLY",
    SCMD_ANT_STATUS: "ANT_STATUS",
    SCMD_ANT_INFO: "ANT_INFO",
}

# A 30 W carrier already separates the two candidate power units (300 vs 30).
POWER_SCALE_THRESHOLD = 300
POWER_ABSENT_MAX = 20
REPO_ROOT = Path(__file__).resolve().parent

#: The SYNC burst carries TWO METER frames that have not been measured yet:
#: all eleven ADC bits set (0x7FF) together with an absurd forward value
#: (measured 22216 = 2221.6 W on firmware v2.26.alpha6).  Counting them as a
#: peak made the verdict quote a number no transmitter can produce, so such
#: frames are excluded from the statistics and reported separately.  The
#: client drops them too (`atr1000_client._handle_meter`).
ADC_UNMEASURED = METER_ADC_UNMEASURED


class Capture:
    """Collects frames for the report; no device writes of its own."""

    def __init__(self) -> None:
        self.by_cmd: Counter = Counter()
        self.rejects: List[bytes] = []
        self.meter_power_raw: List[int] = []
        self.meter_swr: List[float] = []
        self.placeholders = 0
        self.sys_info: Optional[dict] = None
        self.relay: Optional[dict] = None
        self.relay_bytes: Optional[bytes] = None
        self.in_line: Optional[bool] = None
        self.tune_mode: Optional[dict] = None
        self.mem_status: Optional[dict] = None
        self.radio: Optional[dict] = None
        self.ping_rtt: List[float] = []
        self._ping_sent_at = 0.0

    # ── receive path ─────────────────────────────────────────────
    def feed(self, data: bytes) -> None:
        parsed = parse_frame(data)
        if parsed is None:
            self.rejects.append(data)
            return
        cmd, payload = parsed
        self.by_cmd[cmd] += 1

        if cmd == SCMD_METER:
            decoded = decode_meter(payload)
            if decoded is not None and decoded["fwd_adc"] != ADC_UNMEASURED:
                self.meter_power_raw.append(decoded["power_raw"])
                self.meter_swr.append(decoded["swr"])
            elif decoded is not None:
                # SYNC-burst placeholder: not a reading, see ADC_UNMEASURED.
                self.placeholders += 1
        elif cmd == SCMD_RELAY:
            self.relay = decode_relay(payload)
            self.relay_bytes = data
        elif cmd == SCMD_TUNE_BYPASS:
            self.in_line = decode_tune_bypass(payload)
        elif cmd == SCMD_TUNE_MODE:
            self.tune_mode = decode_tune_mode(payload)
        elif cmd == SCMD_MEM_STATUS:
            self.mem_status = decode_mem_status(payload)
        elif cmd == SCMD_SYS_INFO:
            self.sys_info = decode_sys_info(payload)
        elif cmd == SCMD_RADIO_STATUS:
            self.radio = decode_radio_status(payload)
        elif cmd == SCMD_PING_REPLY and self._ping_sent_at:
            self.ping_rtt.append((time.monotonic() - self._ping_sent_at) * 1000)
            self._ping_sent_at = 0.0

    def note_ping(self) -> None:
        self._ping_sent_at = time.monotonic()

    # ── verdicts ─────────────────────────────────────────────────
    def power_verdict(self) -> str:
        if not self.meter_power_raw:
            return "no METER frames (was anything transmitting?)"
        peak = max(self.meter_power_raw)
        if peak >= POWER_SCALE_THRESHOLD:
            return (f"`fwd = u16 / 10` confirmed — peak raw {peak} "
                    f"= {peak / 10:.1f} W")
        if peak >= POWER_ABSENT_MAX:
            return (f"raw value looks like **plain watts** — peak raw {peak} "
                    f"(would read {peak / 10:.1f} W under the documented /10); "
                    "do NOT ship /10 without re-checking")
        return (f"inconclusive — peak raw {peak} is too small; key at least "
                "~30 W and re-run")


def fmt_relay_offsets(raw: bytes) -> str:
    """Show what the documented offsets and the old (off-by-one) ones read."""
    if raw is None or len(raw) < 10:
        return "—"
    doc_l = struct.unpack("<H", raw[6:8])[0] / 100.0
    doc_c = struct.unpack("<H", raw[8:10])[0]
    old_l = struct.unpack("<H", raw[7:9])[0] / 100.0
    old_c = struct.unpack("<H", raw[9:11])[0] if len(raw) >= 11 else None
    return (f"document: L={doc_l:.2f} µH, C={doc_c} pF · "
            f"old code: L={old_l:.2f} µH, C={old_c}")


def format_report(cap: Capture, args, duration: float) -> str:
    lines: List[str] = []
    add = lines.append
    add("# ATR-1000 protocol self-check")
    add("")
    add(f"- Target: `{args.host}:{args.port}`")
    add(f"- Captured: {duration:.1f} s, {sum(cap.by_cmd.values())} valid frames, "
        f"{len(cap.rejects)} rejected")
    add("")

    add("## Device identity")
    if cap.sys_info:
        info = cap.sys_info
        add(f"- Firmware: `{info['version'] or '(empty)'}`")
        add(f"- Model: `{info['model'] or '(not reported)'}`")
        add(f"- sys_main/sys_sub/hardware/config: "
            f"{info['sys_main']}/{info['sys_sub']}/"
            f"{info['hardware']}/{info['config']}")
    else:
        add("- No SYS_INFO frame (device older than the 23-byte reply?)")
    if cap.radio:
        add(f"- Radio reported by tuner: `{cap.radio['name']}` "
            f"(brand {cap.radio['brand']}, jack {cap.radio['jack']}, "
            f"power level {cap.radio['power_level']})")
    add("")

    add("## State")
    if cap.in_line is not None:
        add(f"- In line: **{cap.in_line}** "
            f"({'调谐入路' if cap.in_line else '直通 bypassed'})")
    else:
        add("- In line: not reported in this capture")
    if cap.tune_mode:
        add(f"- Tune mode: {cap.tune_mode['mode']} "
            f"({cap.tune_mode['mode_name']}), trigger "
            f"{cap.tune_mode['trigger']}")
    if cap.mem_status:
        add(f"- Memory channel: id {cap.mem_status['id']}, "
            f"{cap.mem_status['freq_khz']} kHz, max {cap.mem_status['max_count']}")
    if cap.relay and cap.relay_bytes is not None:
        add(f"- Relay: sw={cap.relay['sw']} ind={cap.relay['ind']} "
            f"cap={cap.relay['cap']} → L={cap.relay['ind_uh']:.2f} µH, "
            f"C={cap.relay['cap_pf']} pF")
        add(f"- Relay raw frame: `{cap.relay_bytes.hex(' ')}`")
        add(f"- Offset cross-check — {fmt_relay_offsets(cap.relay_bytes)}")
    add("")

    add("## Power unit")
    if cap.meter_power_raw:
        add(f"- METER frames: {len(cap.meter_power_raw)}"
            + (f" (+{cap.placeholders} unmeasured SYNC-burst placeholder(s)"
               " excluded)" if cap.placeholders else ""))
        add(f"- raw fwd range: {min(cap.meter_power_raw)} .. "
            f"{max(cap.meter_power_raw)}")
        add(f"- SWR range: {min(cap.meter_swr):.2f} .. {max(cap.meter_swr):.2f}")
    elif cap.placeholders:
        add(f"- Only {cap.placeholders} unmeasured placeholder frame(s) seen"
            " — nothing transmitted during the window")
    add(f"- Verdict: {cap.power_verdict()}")
    add("")

    add("## Link")
    if cap.ping_rtt:
        rtt = sorted(cap.ping_rtt)
        median = rtt[len(rtt) // 2]
        add(f"- PING round-trip: median {median:.1f} ms "
            f"(min {rtt[0]:.1f}, max {rtt[-1]:.1f}, n={len(rtt)})")
        add(f"- `PING_TIMEOUT_S` should stay well above {rtt[-1] / 1000:.1f} s")
    else:
        add("- No PING reply observed")
    add("")

    add("## Replies seen")
    add("")
    add("| cmd | name | frames | documented lengths |")
    add("| --- | --- | --- | --- |")
    for cmd, count in sorted(cap.by_cmd.items()):
        name = CMD_NAMES.get(cmd, "?")
        lengths = REPLY_LENGTHS.get(cmd)
        length_text = ", ".join(str(n) for n in sorted(lengths)) if lengths else "—"
        add(f"| 0x{cmd:02X} | {name} | {count} | {length_text} |")
    if cap.rejects:
        add("")
        add("### Rejected frames")
        add("")
        add("A rejected frame is a broken stream, not data. If these appear, the "
            "length table in `atr_frames.REPLY_LENGTHS` disagrees with this "
            "firmware — paste them into a report before changing anything.")
        add("")
        for raw in cap.rejects[:10]:
            add(f"- `{raw.hex(' ')}` ({len(raw)} B)")
        if len(cap.rejects) > 10:
            add(f"- … {len(cap.rejects) - 10} more")
    add("")
    add(f"Generated {datetime.now().isoformat(timespec='seconds')}")
    return "\n".join(lines)


def _env_int(name: str, default: int) -> int:
    """Read an int from the environment, tolerating garbage."""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        print(f"ignoring {name}={raw!r} (not an integer)", file=sys.stderr)
        return default


def env_file_value(path: Path, key: str) -> Optional[str]:
    """Last non-empty value for ``key`` in a KEY=VALUE file (systemd semantics)."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    value = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, raw = line.partition("=")
        if name.strip() == key:
            value = raw.strip().strip('"').strip("'") or None
    return value


def default_host() -> str:
    """Environment → repo ``.env`` → loopback.

    A source checkout keeps the tuner's address in ``.env`` (the server reads
    it through its own loader); falling straight to 127.0.0.1 made the tool
    report "connection failed" on a machine where the tuner is perfectly
    reachable, which is the worst way for a field tool to start.
    """
    for key in ("MRRC_ATR1000_HOST", "FT710_ATR1000_HOST"):
        value = os.environ.get(key) or env_file_value(REPO_ROOT / ".env", key)
        if value:
            return value
    return "127.0.0.1"


def default_port() -> int:
    """Same resolution for the port, defaulting to the device's own 60001."""
    for key in ("MRRC_ATR1000_PORT", "FT710_ATR1000_PORT"):
        raw = os.environ.get(key) or env_file_value(REPO_ROOT / ".env", key)
        if raw:
            return _env_int(key, 60001) if raw.isdigit() else 60001
    return 60001


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ATR-1000 protocol self-check (read-only)")
    parser.add_argument("--host", default=default_host())
    parser.add_argument("--port", type=int, default=default_port())
    parser.add_argument("--watch", type=float, default=5.0,
                        help="seconds to keep capturing after SYNC (default 5; "
                             "key up during this window for the power check)")
    parser.add_argument("--no-report-file", action="store_true",
                        help="print only, do not write atr1000-selfcheck.md")
    return parser


async def run(args) -> int:
    url = f"ws://{args.host}:{args.port}/"
    cap = Capture()
    started = time.monotonic()
    print(f"connecting to {url} ...", file=sys.stderr)
    try:
        async with websockets.connect(url) as ws:
            await ws.send(build_sync_frame())
            deadline = time.monotonic() + args.watch
            next_ping = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if time.monotonic() >= next_ping:
                    cap.note_ping()
                    await ws.send(build_ping_frame())
                    next_ping = time.monotonic() + 2.0
                # A 0.5 s window: a quiet device (or a quiet operator) must
                # not end the capture before a carrier is keyed.
                pending = asyncio.create_task(ws.recv())
                done, _ = await asyncio.wait({pending}, timeout=0.5)
                if not done:
                    pending.cancel()
                    continue
                message = pending.result()
                if isinstance(message, bytes):
                    cap.feed(message)
    except Exception as e:
        print(f"connection failed: {e}", file=sys.stderr)
        return 2

    report = format_report(cap, args, time.monotonic() - started)
    print(report)
    if not args.no_report_file:
        try:
            with open("atr1000-selfcheck.md", "w", encoding="utf-8") as f:
                f.write(report + "\n")
        except OSError as e:
            print(f"could not write atr1000-selfcheck.md: {e}", file=sys.stderr)
        else:
            print("\nwritten to atr1000-selfcheck.md", file=sys.stderr)
    return 0


def main() -> int:
    args = build_parser().parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
