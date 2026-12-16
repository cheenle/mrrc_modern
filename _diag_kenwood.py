#!/usr/bin/env python3
"""Read-only field self-check for the Kenwood ASCII-CAT models (design 2026-12-16).

Purpose: a field owner of a TS-590S / TS-450SAT runs this against the radio
and pastes the report back.  It closes the `TODO(hw-verify)` gaps the design
could not: the `ID;` answer, which commands actually answer, the TS-590's
menu 63 (DATA audio input must be USB for USB-audio transmit) and the audio
device table.

Nothing is written to the radio: every query is a read (`FA;`, `SM0;`, ...),
and PTT is never keyed.

Usage:
    python3 _diag_kenwood.py --model ts590 --port /dev/ttyUSB0
    python3 _diag_kenwood.py --model ts450 --port /dev/ttyUSB0
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from typing import List, Optional, Tuple

from backends.kenwood.cat_core import KenwoodCatController
from backends.kenwood.kenwood_profiles import PROFILES, get_profile


def probes_for(model: str) -> Tuple[Tuple[str, float], ...]:
    """Read-only queries, per model (no set commands, never TX)."""
    common = (
        ("ID", 0.6), ("FA", 0.6), ("FB", 0.6), ("IF", 0.6),
        ("FL" if model == "ts450" else "SH", 0.6),
        ("MD", 0.6),
    )
    if model == "ts590":
        return common + (
            ("SM0", 0.6), ("PC", 0.6), ("AG", 0.6), ("RG", 0.6),
            ("SQ0", 0.6), ("MG", 0.6), ("GT", 0.6), ("KS", 0.6),
            ("NB", 0.6), ("NL", 0.6), ("NR", 0.6), ("RL", 0.6),
            ("AN", 0.6), ("AC", 0.6), ("PS", 0.6), ("FW", 0.6),
            ("SF0", 0.6),
            ("EX0630000", 0.6), ("EX0640000", 0.6), ("EX0650000", 0.6),
        )
    return common + (
        ("SM", 0.6), ("PC", 0.6), ("AG", 0.6), ("RG", 0.6),
        ("SQ", 0.6), ("MG", 0.6), ("GT", 0.6), ("KS", 0.6),
        ("KP", 0.6), ("PT", 0.6),
    )


def evaluate_identity(observed: Optional[str], expected: str,
                      display_name: str) -> Tuple[bool, str]:
    if observed is None:
        return False, f"no answer to ID; from {display_name}"
    if not expected:
        return True, (f"model ID observed: {observed} (no expectation recorded "
                      f"for {display_name} yet — please report this value)")
    if observed.upper() == expected.upper():
        return True, f"model ID matches the profile ({observed})"
    return False, (f"model ID mismatch: radio answered {observed}, profile "
                   f"expects {expected} — report this and check the selected model")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="_diag_kenwood.py",
        description="Read-only Kenwood TS-590S / TS-450SAT self-check")
    parser.add_argument("--model", required=True, choices=sorted(PROFILES))
    parser.add_argument("--port", required=True)
    parser.add_argument("--baud", type=int, default=None)
    parser.add_argument("--seconds", type=float, default=2.0)
    return parser


def _audio_devices() -> List[str]:
    """Best-effort: list audio devices (PyAudio if present, else arecord)."""
    out: List[str] = []
    try:
        import pyaudio  # type: ignore
        pa = pyaudio.PyAudio()
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            out.append(f"  [{i}] {info.get('name')} "
                       f"in={info.get('maxInputChannels')} "
                       f"out={info.get('maxOutputChannels')} "
                       f"rate={info.get('defaultSampleRate')}")
        pa.terminate()
    except Exception as exc:
        out.append(f"  (pyaudio unavailable: {exc})")
    return out


async def run_probes(model: str, port: str, baud: Optional[int],
                     seconds: float) -> Tuple[KenwoodCatController,
                                               List[Tuple[str, Optional[str]]]]:
    profile = get_profile(model)
    cat = KenwoodCatController(port, baud, profile=profile)
    results: List[Tuple[str, Optional[str]]] = []
    ok = await cat.connect()
    if not ok:
        return cat, results
    try:
        for cmd, timeout in probes_for(model):
            resp = await cat.send_command(cmd, timeout=timeout)
            results.append((cmd, resp))
    finally:
        await cat.disconnect()
    return cat, results


def format_report(model: str, results: List[Tuple[str, Optional[str]]],
                  identity: Tuple[bool, str], audio: List[str]) -> str:
    profile = get_profile(model)
    lines = [
        f"# {profile.display_name} field self-check",
        "",
        f"- ID: {'PASS' if identity[0] else 'FAIL'} — {identity[1]}",
        "",
        "| probe | answer |",
        "| --- | --- |",
    ]
    for cmd, resp in results:
        lines.append(f"| `{cmd}` | {resp if resp else 'NOT_MEASURED'} |")
    lines += ["", "## Audio devices"] + audio
    return "\n".join(lines)


def main() -> int:
    args = build_parser().parse_args()

    async def _run():
        _cat, results = await run_probes(args.model, args.port, args.baud,
                                         args.seconds)
        observed = None
        for cmd, resp in results:
            if cmd == "ID" and resp and len(resp) > 2:
                observed = resp[2:]
        profile = get_profile(args.model)
        identity = evaluate_identity(observed, profile.id_answer,
                                     profile.display_name)
        print(format_report(args.model, results, identity, _audio_devices()))
        return 0

    return asyncio.run(_run())


if __name__ == "__main__":
    sys.exit(main())
