"""
ATR-1000 wire protocol — pure codec, no I/O.
=============================================

The authoritative description is the vendor's protocol browser
(``dev.html``: ``SCMD`` table + per-command ``reqShape``/``respShape`` byte
tables + its own ``Atr1000._parse()``).  Everything here is a transcription
of that document into testable functions, so the socket layer
(``atr1000_client.py``) holds no byte offsets at all.

Frame layout::

    +------+------+------+-------------------+
    | FLAG | CMD  | LEN  | PAYLOAD (LEN)     |
    | 0xFF | 1 B  | 1 B  | 0..255 B          |
    +------+------+------+-------------------+

Multi-byte integers are **little-endian**, except the 5-byte calibration
sample slots (voltage u16 / power u24, big-endian) which this module does
not decode yet.

Why a separate module
---------------------
Three field defects motivated it, all invisible while the decoder accepted
any byte string that started with 0xFF:

* ``METER`` power is ``u16 / 10`` (tenths of a watt) per the document; the
  old decoder used the raw value as watts, which silently moved every power
  gate (``LEARN_MIN_POWER``, ``SWR_RETUNE_MIN_POWER``) by a factor of ten.
* ``RELAY`` ``L``/``C`` live at frame offsets 6 and 8 — the old decoder read
  7 and 9, one byte late, so ``ind_uh``/``cap_pf`` were noise.
* ``0x03`` is ``TUNE_BYPASS`` (*is the tuner in line*), not "tuning in
  progress"; the document has **no** command that reports tuner progress.

Reply lengths are therefore whitelisted (``REPLY_LENGTHS``) exactly as the
vendor's own ``validReply()`` does: a half frame or a shifted frame is
dropped instead of being decoded into a plausible-looking lie.  A
structurally valid frame for a command with no documented length is still
accepted (the document does ``?? true`` there).

Stdlib only, zero application imports — unit-testable on its own, like
``audio_profile.py`` (AD-038) and ``spectrum_profile.py`` (AD-025).
"""

from __future__ import annotations

import struct
from typing import Dict, FrozenSet, Optional, Tuple

# ── Frame constants ───────────────────────────────────────────────
FLAG = 0xFF

# ── Command IDs (vendor SCMD table, verbatim) ─────────────────────
SCMD_HELLO = 0
SCMD_SYNC = 1
SCMD_METER = 2                  # historical name: SCMD_METER_STATUS
SCMD_TUNE_BYPASS = 3            # historical name: SCMD_TUNE_STATUS
SCMD_TUNE_MODE = 4
SCMD_RELAY = 5                  # historical name: SCMD_RELAY_STATUS
SCMD_MEM_STATUS = 6             # historical name: SCMD_MEMORY_STATUS
SCMD_MEM_INFO = 7               # historical name: SCMD_MEMORY_INFO
SCMD_MEM_SELECT = 8
SCMD_MEM_ACTION = 9
SCMD_MEM_FREQ = 10
SCMD_WIFI = 11
SCMD_WIFI_RESET = 12
SCMD_SYS_INFO = 13
SCMD_INET_STATUS = 14
SCMD_INET_REGISTER = 15
SCMD_INET_NEED_REG = 16
SCMD_INET_TOKEN = 17
SCMD_OTA = 18
SCMD_REBOOT = 19
SCMD_CUSTOM = 20
SCMD_RADIO_FREQ = 21
SCMD_RADIO_METER = 22
SCMD_RADIO_STATUS = 23
SCMD_RADIO_LIST = 24
SCMD_RADIO_INFO = 25
SCMD_RADIO_SELECT = 26
SCMD_RADIO_ADC_SELECT = 27
SCMD_RADIO_ADC_OFFSET_CFG = 28
SCMD_CALIBRATE_ADC_REPORT = 29
SCMD_CALIBRATE_SELECT = 30
SCMD_CALIBRATE_CFG = 31
SCMD_CALIBRATE_LOGISTIC_SELECT = 32
SCMD_CALIBRATE_LOGISTIC_CFG = 33
SCMD_ANT_STATUS = 34
SCMD_ANT_LIST = 35
SCMD_MEM_COUNT = 36
SCMD_MEM_LIST = 37
SCMD_ANT_INFO = 38
SCMD_ANT_SELECT = 39
SCMD_REMOTE_HOTSPOT_CFG = 40
SCMD_REMOTE_ROUTE_CFG = 41
SCMD_REMOTE_INTERNET_CFG = 42
SCMD_REMOTE_JACK_CFG = 43
SCMD_REMOTE_USB_CFG = 44
SCMD_REMOTE_STATUS_REPORT = 45
SCMD_REMOTE_ACTION_DO = 46
SCMD_FACTORY = 250
SCMD_ROM_RECORDER = 251
SCMD_ROM_DATA = 252
SCMD_PING_REPLY = 253
SCMD_PING = 254
SCMD_BROADCAST = 255

# Tune modes accepted by SCMD_TUNE_MODE (vendor wording).
TUNE_MODE_RESET = 0        # 自由/重置
TUNE_MODE_MEMORY = 1       # 内存调谐
TUNE_MODE_FULL = 2         # 完整调谐
TUNE_MODE_FINE = 3         # 微调调谐
TUNE_MODE_NAMES: Dict[int, str] = {
    TUNE_MODE_RESET: "reset",
    TUNE_MODE_MEMORY: "memory",
    TUNE_MODE_FULL: "full",
    TUNE_MODE_FINE: "fine",
}

# METER field scaling (vendor: "fwd / 10", "swr / 100").
METER_POWER_SCALE = 0.1
METER_SWR_SCALE = 0.01
#: ``fwd_adc`` value meaning "not measured yet".  Firmware v2.26.alpha6 puts
#: this in the METER frames of the SYNC burst (twice) together with a forward
#: field of 22216 (2221.6 W).  It is not a reading: decoders keep the marker
#: so the client can discard the frame instead of learning SWR=1.00 from it.
METER_ADC_UNMEASURED = 0x7FF

# ── Documented reply lengths (total frame bytes) ──────────────────
# Vendor ``REPLY_SIZES``.  A command listed here must arrive at exactly one
# of these lengths; anything else is a broken stream, not data.
REPLY_LENGTHS: Dict[int, FrozenSet[int]] = {
    SCMD_METER: frozenset({10, 12, 14}),
    SCMD_TUNE_BYPASS: frozenset({4}),
    SCMD_TUNE_MODE: frozenset({4, 5}),
    SCMD_RELAY: frozenset({10}),
    SCMD_MEM_STATUS: frozenset({7}),
    SCMD_MEM_COUNT: frozenset({6}),
    SCMD_MEM_INFO: frozenset({13, 14, 16}),
    SCMD_WIFI: frozenset({145}),
    SCMD_SYS_INFO: frozenset({23, 30, 32, 52}),
    SCMD_INET_STATUS: frozenset({4}),
    SCMD_INET_REGISTER: frozenset({4, 43}),
    SCMD_OTA: frozenset({5}),
    SCMD_REBOOT: frozenset({4}),
    SCMD_CUSTOM: frozenset({13}),
    SCMD_RADIO_STATUS: frozenset({27, 30}),
    SCMD_RADIO_INFO: frozenset({27, 30}),
    SCMD_RADIO_ADC_OFFSET_CFG: frozenset({10}),
    SCMD_CALIBRATE_ADC_REPORT: frozenset({8}),
    SCMD_CALIBRATE_CFG: frozenset({178}),
    SCMD_CALIBRATE_LOGISTIC_CFG: frozenset({18}),
    SCMD_ANT_STATUS: frozenset({24}),
    SCMD_ANT_INFO: frozenset({24}),
    SCMD_FACTORY: frozenset({5}),
    SCMD_REMOTE_HOTSPOT_CFG: frozenset({71}),
    SCMD_REMOTE_ROUTE_CFG: frozenset({72}),
    SCMD_REMOTE_INTERNET_CFG: frozenset({65}),
    SCMD_REMOTE_JACK_CFG: frozenset({7}),
    SCMD_REMOTE_USB_CFG: frozenset({9}),
    SCMD_REMOTE_STATUS_REPORT: frozenset({10}),
    SCMD_ROM_RECORDER: frozenset({12}),
    SCMD_ROM_DATA: frozenset({56}),
    # v2.26.alpha7 answers PING with a 1-byte payload (``ff fd 01 ff``,
    # from_id 0xFF = the device itself; the vendor UI reads this for its
    # latency test).  v2.26.alpha6 and earlier sent the empty 3-byte form.
    SCMD_PING_REPLY: frozenset({3, 4}),
}


# ── Framing ──────────────────────────────────────────────────────
def build_frame(cmd: int, payload: bytes = b"") -> bytes:
    """Encode one outbound frame."""
    if not 0 <= cmd <= 254:
        raise ValueError(f"ATR-1000 command out of range: {cmd}")
    if len(payload) > 255:
        raise ValueError(f"ATR-1000 payload too long: {len(payload)}")
    return bytes((FLAG, cmd, len(payload))) + bytes(payload)


def parse_frame(data: bytes) -> Optional[Tuple[int, bytes]]:
    """Split a reply into ``(cmd, payload)``; ``None`` when it is not a frame.

    Strict on purpose: flag, length field *and* the documented reply length
    for that command (see ``REPLY_LENGTHS``).  The vendor firmware has one
    known length-field bug (``CALIBRATE_LOGISTIC_CFG`` declares LEN=1 for a
    15-byte payload), which is special-cased exactly like the vendor's own
    ``validReply()``; everything else must add up.
    """
    if len(data) < 3 or data[0] != FLAG:
        return None
    cmd = data[1]
    declared = data[2]

    if cmd == SCMD_CALIBRATE_LOGISTIC_CFG and len(data) == 18 and declared == 1:
        return cmd, data[3:]

    if declared != len(data) - 3:
        return None
    expected = REPLY_LENGTHS.get(cmd)
    if expected is not None and len(data) not in expected:
        return None
    return cmd, data[3:]


# ── Outbound builders (byte-exact, covered by tests) ─────────────
def build_sync_frame() -> bytes:
    """``FF 01 00`` — full state dump (7 reply frames)."""
    return build_frame(SCMD_SYNC)


def build_ping_frame() -> bytes:
    """``FF FE 00`` — heartbeat; the device answers ``FF FD 00``."""
    return build_frame(SCMD_PING)


def build_set_relay_frame(sw: int, ind: int, cap: int) -> bytes:
    """``FF 05 03 sw ind cap`` (sw 0=LC, 1=CL)."""
    return build_frame(SCMD_RELAY, bytes((sw & 0xFF, ind & 0xFF, cap & 0xFF)))


def build_tune_frame(mode: int = TUNE_MODE_FULL) -> bytes:
    """``FF 04 01 mode`` (0=reset 1=memory 2=full 3=fine)."""
    return build_frame(SCMD_TUNE_MODE, bytes((mode & 0xFF,)))


def build_tune_bypass_frame(in_line: bool) -> bytes:
    """``FF 03 01 01|00`` — in line (tuner engaged) or through (bypassed)."""
    return build_frame(SCMD_TUNE_BYPASS, b"\x01" if in_line else b"\x00")


def build_radio_freq_frame(freq_khz: int) -> bytes:
    """``FF 15 03 00 <khz u16 LE>`` — let the device pick the band/memory."""
    try:
        khz = int(freq_khz)
    except (TypeError, ValueError) as e:
        raise ValueError(
            f"ATR-1000 frequency must be integer kHz: {freq_khz!r}") from e
    return build_frame(SCMD_RADIO_FREQ, struct.pack("<BH", 0, max(0, min(0xFFFF, khz))))


def build_mem_select_frame(memory_id: int) -> bytes:
    """``FF 08 01 id`` — recall a memory channel (0 cancels the selection)."""
    return build_frame(SCMD_MEM_SELECT, bytes((memory_id & 0xFF,)))


def build_reboot_frame() -> bytes:
    """``FF 13 01 01`` — reboot the device (replies, then restarts in ~1 s).

    This is the vendor UI's "重启设备" control; the only in-band way to clear
    a wedged/overloaded firmware without touching its power.
    """
    return build_frame(SCMD_REBOOT, b"\x01")


# ── Decoders (payload = frame[3:]) ───────────────────────────────
def decode_meter(payload: bytes) -> Optional[dict]:
    """``METER`` (payload 7 / 9 / 11) → power + SWR snapshot.

    ``power`` is in watts (documented ``fwd / 10``); ``power_raw`` keeps the
    wire value so a field check can settle the unit without guessing, and
    ``rvs``/``max_fwd``/``fwd_adc`` are kept because reverse power is the
    cross-check for SWR (and ``fwd_adc`` is what the calibration table is
    fitted against).
    """
    if len(payload) not in (7, 9, 11):
        return None
    swr_raw = struct.unpack("<H", payload[1:3])[0]
    if swr_raw >= 100:
        swr = swr_raw * METER_SWR_SCALE
    elif swr_raw > 0:
        # Legacy firmware reported whole SWR units below 1.00 — impossible as
        # a x100 encoding, so treat small values as plain units (int → float
        # without a conversion call: the value is already an int).
        swr = swr_raw * 1.0
    else:
        # Nothing radiating yet, or no bridge reading at all.
        swr = 1.0
    fwd_raw = struct.unpack("<H", payload[3:5])[0]
    result = {
        "swr": swr,
        "power": fwd_raw * METER_POWER_SCALE,
        "power_raw": fwd_raw,
        "max_fwd": struct.unpack("<H", payload[5:7])[0],
        "rvs": None,
        "fwd_adc": None,
    }
    if len(payload) >= 9:
        result["rvs"] = struct.unpack("<H", payload[7:9])[0] * METER_POWER_SCALE
    if len(payload) >= 11:
        adc = struct.unpack("<H", payload[9:11])[0]
        result["fwd_adc"] = None if adc == 0xFFFF else adc
    return result


def decode_relay(payload: bytes) -> Optional[dict]:
    """``RELAY`` (payload 7) → network type + L/C.

    Frame offsets 3/4/5 = sw/ind/cap, 6..7 = inductance u16/100 (µH),
    8..9 = capacitance u16 (pF).  Reads one byte later than this used to be
    the (undetected) bug — see the module docstring.
    """
    if len(payload) != 7:
        return None
    return {
        "sw": payload[0],
        "ind": payload[1],
        "cap": payload[2],
        "ind_uh": struct.unpack("<H", payload[3:5])[0] / 100.0,
        "cap_pf": struct.unpack("<H", payload[5:7])[0],
    }


def decode_tune_bypass(payload: bytes) -> Optional[bool]:
    """``TUNE_BYPASS`` (payload 1) → is the tuner in line?

    ``True`` = 调谐开启 (relays in circuit), ``False`` = 直通 (antenna wired
    straight through).  This is a steady state, **not** progress.
    """
    if len(payload) != 1:
        return None
    return payload[0] == 1


def decode_tune_mode(payload: bytes) -> Optional[dict]:
    """``TUNE_MODE`` (payload 1 or 2) → mode + trigger source.

    ``trigger`` is 0 = manual, 1 = SWR-triggered.  The document reports no
    "tuning in progress" field anywhere; progress is inferred from relay
    motion by the client.
    """
    if len(payload) not in (1, 2):
        return None
    mode = payload[0]
    return {
        "mode": mode,
        "mode_name": TUNE_MODE_NAMES.get(mode, f"unknown({mode})"),
        "trigger": payload[1] if len(payload) == 2 else None,
    }


def decode_mem_status(payload: bytes) -> Optional[dict]:
    """``MEM_STATUS`` (payload 4) → current memory channel."""
    if len(payload) != 4:
        return None
    khz = struct.unpack("<H", payload[1:3])[0]
    return {
        "id": payload[0],
        "freq_khz": khz,
        "freq_mhz": khz / 1000.0,
        "max_count": payload[3],
    }


def decode_radio_status(payload: bytes) -> Optional[dict]:
    """``RADIO_STATUS``/``RADIO_INFO`` (payload 24, 27 for STATUS) → identity."""
    if len(payload) not in (24, 27):
        return None
    name = payload[1:21].split(b"\x00", 1)[0].decode("utf-8", "replace")
    result = {
        "id": payload[0],
        "name": name,
        "brand": payload[21],
        "jack": payload[22],
        "power_level": payload[23],
        "freq_khz": None,
        "band": None,
    }
    if len(payload) == 27:
        result["freq_khz"] = struct.unpack("<H", payload[24:26])[0]
        result["band"] = payload[26]
    return result


def decode_sys_info(payload: bytes) -> Optional[dict]:
    """``SYS_INFO`` (payload 20/27/29/49) → firmware + model identity."""
    if len(payload) not in (20, 27, 29, 49):
        return None
    version = payload[0:20].split(b"\x00", 1)[0].decode("utf-8", "replace")
    info = {
        "version": version,
        "sys_main": None,
        "sys_sub": None,
        "hardware": None,
        "config": None,
        "model": None,
    }
    if len(payload) > 20:
        legacy = len(payload) == 27
        info["sys_main"] = struct.unpack("<H", payload[20:22])[0]
        if legacy:
            info["sys_sub"] = struct.unpack("<H", payload[22:24])[0]
            info["hardware"] = struct.unpack("<H", payload[24:26])[0]
            info["config"] = payload[26]
        else:
            info["sys_sub"] = struct.unpack("<I", payload[22:26])[0]
            info["hardware"] = struct.unpack("<H", payload[26:28])[0]
            info["config"] = payload[28]
    if len(payload) == 49:
        info["model"] = payload[29:49].split(b"\x00", 1)[0].decode(
            "utf-8", "replace")
    return info


def decode_rom_recorder(payload: bytes) -> Optional[dict]:
    """``ROM_RECORDER`` (payload 9) → boot count + max-power recorder fields.

    ``power_on_times`` is the device's own "开机次数" counter; reading it
    across a requested reboot is how the client proves the reboot happened
    (field: 23 → 24).
    """
    if len(payload) != 9:
        return None
    return {
        "unlock": payload[0],
        "before_unlock": payload[1],
        "power_on_times": struct.unpack("<H", payload[2:4])[0],
        "max_fwd": struct.unpack("<H", payload[4:6])[0],
        "max_tune_fwd": struct.unpack("<H", payload[6:8])[0],
        "max_fwd_mode": payload[8],
    }
