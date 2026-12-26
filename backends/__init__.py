"""
Pluggable radio backends
========================
Use ``create_backend(model, ...)`` to instantiate the CAT backend for a
radio model and ``known_models()`` to validate a model key.  Registered:
"ft710" (Yaesu FT-710), the Icom CI-V family "ic7300" (IC-7300),
"ic7300mk2", "ic705", "ic7610" and "ic7760", the Yaesu ASCII-CAT
family "ftdx10", "ftdx101d", "ftdx101mp", "ftx1", "ft891" and "ft991a",
and the Xiegu CI-V family "g7250" (G7250 — same CI-V core as the Icom
family, own profile + LAN IQ scope) and "g90" (G90 — serial only, 19200,
attenuator switch + 0x26 data mode), and "sunsdr2dx" (Expert Electronics
SunSDR2 DX — native UDP backend, LAN audio + LAN IQ scope),
and "rtlsdr" (RTL-SDR RTL2832U — receive-only USB SDR backend, transport "usb").
"""
from __future__ import annotations

from backends.base import RadioBackend, RadioCapabilities, ScopeProducer

__all__ = ["RadioBackend", "RadioCapabilities", "ScopeProducer",
           "create_backend", "known_models", "model_connection",
           "model_verification"]

# model key -> (module path, class name); imported lazily so that
# backend-specific dependencies are only loaded when selected.
_BACKENDS = {
    "ft710": ("backends.ft710.backend", "FT710Backend"),
    "ic7300": ("backends.ic7300.backend", "IC7300Backend"),
    "ic7300mk2": ("backends.ic7300.backend", "IC7300MK2Backend"),
    "ic705": ("backends.ic7300.backend", "IC705Backend"),
    "ic7610": ("backends.ic7300.backend", "IC7610Backend"),
    "ic7760": ("backends.ic7300.backend", "IC7760Backend"),
    # Yaesu ASCII-CAT family (spec 2026-09-12; FT-891 added 2026-10-05,
    # FT-991A added 2026-10-31): same core, six profiles.  Unverified models:
    # TX gated behind MRRC_ALLOW_UNVERIFIED_TX.
    "ftdx10": ("backends.yaesu.backend", "FTDX10Backend"),
    "ftdx101d": ("backends.yaesu.backend", "FTDX101DBackend"),
    "ftdx101mp": ("backends.yaesu.backend", "FTDX101MPBackend"),
    "ftx1": ("backends.yaesu.backend", "FTX1Backend"),
    "ft891": ("backends.yaesu.backend", "FT891Backend"),
    "ft991a": ("backends.yaesu.backend", "FT991ABackend"),
    # Xiegu CI-V family (spec 2026-11-07): Icom CI-V framing, Xiegu address
    # discovery, LAN IQ scope instead of CI-V 0x27.  Unverified: TX gated
    # behind MRRC_ALLOW_UNVERIFIED_TX.
    "g7250": ("backends.xiegu.backend", "G7250Backend"),
    # Xiegu G90 (design 2026-12-12): the same CI-V core, serial only — 19200,
    # attenuator as a switch (11 01/00), mode sets through 0x26 because USB-D/
    # LSB-D is a data *flag* and the ACC input is only used in a data mode, no
    # 0x27 (S-meter waterfall).  Unverified: TX gated behind
    # MRRC_ALLOW_UNVERIFIED_TX.
    "g90": ("backends.xiegu.backend", "G90Backend"),
    # Expert Electronics SunSDR2 DX (spec 2026-11-08): native UDP backend —
    # control 50001 + IQ 50002 in one engine, LAN audio/scope adapters.
    # No serial port and no USB sound card.  Unverified: TX gated behind
    # MRRC_ALLOW_UNVERIFIED_TX.
    "sunsdr2dx": ("backends.sunsdr.backend", "SunSDR2DXBackend"),
    # FlexRadio SmartSDR family (design 2026-11-15): one key for 6300/6400/
    # 6500/6600/6700 and the current 8400/8600 — the radio describes itself,
    # so there is no per-model table to drift.  Unverified: TX gated behind
    # MRRC_ALLOW_UNVERIFIED_TX.
    "flex": ("backends.flex.backend", "FlexBackend"),
    # Kenwood ASCII-CAT family (design 2026-12-16): TS-590S (USB virtual COM +
    # built-in USB sound card, 115200 8N1) and TS-450SAT (6-pin TTL CAT via
    # IF-232C-class converter, 4800 8N2 + RTS/CTS, external sound card).
    # Unverified: TX gated behind MRRC_ALLOW_UNVERIFIED_TX.
    "ts590": ("backends.kenwood.backend", "TS590Backend"),
    "ts450": ("backends.kenwood.backend", "TS450Backend"),
    # RTL-SDR (design 2026-12-26): a receive-only USB SDR radio (RTL2832U).
    # No serial port, no network host — ``model_connection`` answers
    # transport="usb".  Transmit is permanently gated (the device has none).
    "rtlsdr": ("backends.rtlsdr.backend", "RTLSDRBackend"),
}


def known_models() -> tuple:
    """Registered model keys — the server's validation source of truth.

    Derived from the registry so a new backend cannot be silently
    forgotten in a hardcoded tuple (the connection dialog and /api/setup
    validate against this).
    """
    return tuple(_BACKENDS)


#: Models whose CAT/scope/audio can come from a customer's SCU-LAN10 instead of
#: a serial port (AD-035).  Re-wiring happens at backend construction, so this
#: answers *how the box is configured right now*, not what the model merely
#: supports — a Yaesu hybrid with the switch off is still a serial radio.
SCU_LAN_MODELS = ("ft710", "ftdx10", "ftdx101d", "ftdx101mp")


def model_connection(model: str) -> dict:
    """JSON-safe setup metadata; unknown keys fail like create_backend().

    The three Yaesu hybrids answer ``network`` once ``MRRC_SCU_LAN=1``, which is
    what keeps the onboarding page from asking for a serial port on a box that
    has none (the LAN unit owns the radio's USB port).

    ``host_attr`` / ``local_bind_attr`` name the ``config`` attributes holding
    the address for *this* model.  They exist because the start-up line printed
    ``SUNSDR_HOST`` for every network transport, so a FlexRadio box logged
    "network host: not configured" while ``MRRC_FLEX_HOST`` was set — the first
    line a triage reads, wrong, on a box that was crash-looping at the time
    (field 2026-11-16).
    """
    key = (model or "").strip().lower()
    if key not in _BACKENDS:
        raise ValueError(f"unknown radio model {model!r}")
    if key == "sunsdr2dx":
        return {"transport": "network", "host_required": True,
                "host_attr": "SUNSDR_HOST",
                "local_bind_attr": "SUNSDR_LOCAL_HOST"}
    if key == "flex":
        # LAN-only like the SunSDR, but an empty host is a valid answer: the
        # radio is discovered from its UDP 4992 broadcast (design §8.2).
        return {"transport": "network", "host_required": True,
                "host_optional": True, "host_attr": "FLEX_HOST"}
    if key == "rtlsdr":
        # USB SDR: no serial port and no host — the "usb" transport tells the
        # server, the setup dialog and first_run not to ask for either.
        return {"transport": "usb", "host_required": False}
    if key in SCU_LAN_MODELS:
        import config
        if bool(getattr(config, "SCU_LAN", False)):
            return {"transport": "network", "host_required": True,
                    "scu_lan": True, "host_attr": "SCU_LAN_HOST"}
    return {"transport": "serial", "host_required": False}


def model_verification() -> dict:
    """``{model_key: {"name": ..., "verified": bool}}`` for every registered model.

    Read from the per-family profile tables rather than instantiating a backend:
    a backend needs a serial port and its connect path touches hardware, while a
    settings page only needs to name the models whose transmit is gated.  The
    FT-710 is the one model with no profile module — it *is* the field-proven
    path (AD-018), so it is reported verified by construction.
    """
    from backends.ic7300.civ_profiles import get_profile as civ_profile
    from backends.yaesu.yaesu_profiles import get_profile as yaesu_profile
    from backends.xiegu.xiegu_profiles import get_profile as xiegu_profile
    from backends.kenwood.kenwood_profiles import get_profile as kenwood_profile

    out = {}
    for key, (module, _cls) in _BACKENDS.items():
        if module == "backends.yaesu.backend":
            profile = yaesu_profile(key)
        elif module == "backends.ic7300.backend":
            profile = civ_profile(key)
        elif module == "backends.xiegu.backend":
            profile = xiegu_profile(key)
        elif module == "backends.kenwood.backend":
            profile = kenwood_profile(key)
        elif module in ("backends.sunsdr.backend", "backends.flex.backend",
                        "backends.rtlsdr.backend"):
            # No profile module on the native backends — the module itself
            # carries the display name and the verification flag.
            import importlib
            native = importlib.import_module(module)
            out[key] = {"name": native.DISPLAY_NAME,
                        "verified": bool(getattr(native, "VERIFIED", False))}
            continue
        else:
            out[key] = {"name": "Yaesu FT-710", "verified": True}
            continue
        out[key] = {"name": profile.display_name,
                    "verified": bool(getattr(profile, "verified", False))}
    return out


def create_backend(model: str, *args, **kwargs) -> RadioBackend:
    """Create the RadioBackend for the given model key.

    Positional/keyword arguments are forwarded to the backend
    constructor (FT-710: ``port: str, baudrate: int = 38400``).
    Raises ValueError for unknown models.
    """
    import importlib

    key = (model or "").strip().lower()
    entry = _BACKENDS.get(key)
    if entry is None:
        known = ", ".join(sorted(_BACKENDS)) or "none"
        raise ValueError(f"unknown radio model {model!r} (registered: {known})")
    module = importlib.import_module(entry[0])
    cls = getattr(module, entry[1])
    return cls(*args, **kwargs)
