"""
Xiegu CI-V model profiles (Icom-style command set)
==================================================
Xiegu's whole current range speaks **Icom CI-V** over USB serial — the
X6100/X6200 extended manuals document the same framing, BCD frequency
encoding and command numbers that Icom uses, which is also why Hamlib keeps
them in ``rigs/icom/xiegu.c`` and why wfview drives an X6100/IC-705 rig file.

The ``CivModelProfile`` dataclass lives in ``backends/ic7300/civ_profiles.py``
and is reused here unchanged: the directory name there is historical (it hosts
the shared CI-V core, see its docstring), the fields are model facts, not Icom
facts.  Everything Xiegu-specific is *data* in this module, so a new Xiegu
model is one profile entry plus a backend subclass — the same shape as the
IC-705/IC-7610/IC-7760 round.

Provenance (spec ``docs/superpowers/specs/2026-11-07-xiegu-g7250-design.md``)
---------------------------------------------------------------------------
Xiegu has **not published a G7250 CI-V document** and no upstream driver
exists (checked 2026-11-07: wfview ``master`` ``rigs/`` has no Xiegu file,
Hamlib ``master`` ``rigs/icom/xiegu.c`` stops at the X6200, GitHub has exactly
one G7250 project).  Every value below is therefore one of:

``[RE]``  third-party reverse engineering with hardware evidence, published in
          ``github.com/nathan86daniels-commits/xiegu-g7250-open-control``
          (LAN protocol tagged ``[HW]`` = seen on a real radio there; CI-V side
          follows the X6100/X6200 Icom subset, commands the radio refuses are
          recorded as ``FA`` NAK).
``[X6]``  documented for the X6100/X6200 (Radioddity extended manuals) and
          assumed to carry over.
``[TODO]`` inherited from the IC-7300 tables — wrong until a real G7250 says
          otherwise; such fields are also listed in ``unverified_meters`` /
          reported through ``_diag_xiegu.py`` on the first hardware session.

This model is ``verified=False``: the server refuses PTT/TUNE until the
operator sets ``MRRC_ALLOW_UNVERIFIED_TX=1`` (AD-019 / NFR-067), exactly like
the three unverified Icom models.
"""
from __future__ import annotations

from backends.ic7300.civ_codec import MODE_DATA_FLAG
from backends.ic7300.civ_profiles import CivModelProfile, MeterCal
from backends.ic7300.config_ic7300 import (
    BANDS as ICOM_BANDS,
    FIL_DEFAULT_WIDTHS_HZ,
    FIL_WIDTH_RANGE_HZ,
    PREAMP_LABELS,
)

# ── CI-V addressing ────────────────────────────────────────────────
# [RE] The G7250's address is not documented.  The community CAT link probes
# these three in order: 0xA4 is the X6200/X6100 address (and IC-705's, which is
# why wfview's 705 rig file works on those radios), 0x88 the stock G90/G106,
# 0x70 a legacy G90 variant.  The backend resolves the live address at connect
# time and logs the one that answered; ``civ_addr`` below is only the first
# candidate so a fixed-address override stays possible.
# 0xA4 is the address the USB port answers on hardware (field, BG7YQV
# 2026-11-12: ``Connected to IC-7300 (CI-V 0xA4) on COM3``).  0xA0 is what the
# radio reports over its **network** side — the vendor rig file in
# ``docs/wfview-g7250.rig`` says ``CIVAddress=160`` and wfview logs
# ``Received radio capabilities … CIV: a0`` — so it is tried too, after the
# addresses with field evidence.
CANDIDATE_CIV_ADDRESSES: tuple[int, ...] = (0xA4, 0x88, 0x70, 0xA0)

DEFAULT_CIV_ADDRESS = CANDIDATE_CIV_ADDRESSES[0]

# X6100/X6200 ship 19200 for CAT, but the G7250's USB port runs at 115200
# [RE] (boot/console traffic on the same bridge at 115200, and the community
# project's default CAT rate is 115200).  config.DEFAULT_BAUD_RATE carries the
# same value for MRRC_BAUD_RATE.
DEFAULT_BAUD_RATE = 115200

# The G90's CAT bridge is fixed at 19200 (Hamlib ``g90_caps``: serial_rate_min
# == serial_rate_max == 19200; the Digirig G90 notes and the vendor manual
# agree).  There is no rate menu to mismatch on this radio.
G90_BAUD_RATE = 19200

# ── The network link: Icom's protocol, not raw IQ ─────────────────
# A third-party reverse-engineering note described a raw IQ stream (14-byte
# tune frame to 50002, 768-byte IQ payloads from 50001).  **This firmware does
# not do that** — measured 2026-11-12 on a live unit: sixteen 14-byte frame
# variants to 50001/50002, ten-second listens on 50000/50003/50004 and
# CH9121-style probes all drew zero responses, while wfview on the same machine
# worked.  Its log shows the truth: the radio speaks **Icom's network-radio
# protocol** (RS-BA1) — 50001 control (``I am here`` → login → token →
# capabilities, announcing itself as an *IC-7300*), 50002 CI-V tunnel, 50003
# audio at 16 kHz.  See ``docs/g7250-wfview-analysis.md``.
#
# The constants below are kept because the port numbers are real; the tune
# frame layout is only of historical interest.
LAN_DEFAULT_IP = "192.168.3.199"
LAN_IQ_PORT = 50001
LAN_CONTROL_PORT = 50002
LAN_IQ_RATE_HZ = 48_000
LAN_IQ_HALF_SPAN_HZ = 24_000
LAN_TUNE_HEADER = b"\xAA\x55\x55\xAA\x00\x01"
LAN_TUNE_MIN_HZ = 100_000
LAN_TUNE_MAX_HZ = 54_000_000

# Modes the G7250 documents (SSB, CW, NFM, AM, DIG).  Register numbers are the
# Icom CI-V ones [X6]; RTTY (0x04/0x08) is deliberately absent — the radio does
# not list RTTY, and an unsupported mode register comes back as FA anyway.
_G7250_MODES = {
    0x00: "LSB",
    0x01: "USB",
    0x02: "AM",
    0x03: "CW-U",
    0x05: "FM",
    0x07: "CW-L",
}

# HF + 50 MHz only (0.5-30 MHz / 50-54 MHz); the G7250 has no 4 m/70 cm, so the
# IC-7300 band table minus its non-HF entries is exactly right.
_G7250_BANDS = tuple(dict(b) for b in ICOM_BANDS if b["name"] in {
    "160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m",
})

_SOURCE = (
    "https://github.com/nathan86daniels-commits/xiegu-g7250-open-control "
    "(README 'Protocol', g7250/civ.py, g7250/cat.py) — no vendor CI-V document "
    "for the G7250 exists yet; CI-V surface assumed from the X6100/X6200 "
    "Icom subset; meter curves inherited from the verified IC-7300 tables"
)

# ── G90 ───────────────────────────────────────────────────────────
# A documented radio, unlike the G7250: the vendor's own CAT chapter settles
# the commands, and Hamlib carries a maintained caps entry with field history.
# Both are quoted here because they disagree in exactly one place that matters
# (the default address), and an operator needs to know which one we followed.
_G90_SOURCE = (
    "official 'Xiegu G90 User Manual V4.32' CAT chapter (commands 0x11/0x14/"
    "0x15/0x1C/0x25/0x26, data-mode notes, ATU); Hamlib master "
    "rigs/icom/xiegu.c g90_caps (address 0x88, 19200 8N1, timeout 1000 ms, "
    "X108G S-meter curve, filter widths, attenuator/preamp, capability list); "
    "Digirig G90 wiring notes (CAT jack on the display unit, several CI-V "
    "addresses answer)"
)

# Radioddity/Hamlib curve (Hamlib ``X108G_STR_CAL``, reused verbatim by
# ``g90_caps.str_cal``): raw 0-255 -> dB relative to S9.  This is *not* the
# IC-7300 table — the G90's ADC scaling is its own, and inheriting the Icom
# table would put every S reading tens of dB off.  TODO(hw-verify): one
# known-signal point to confirm the ends.
_G90_S_METER_CAL = (
    (0, -54.0), (5, -29.0), (15, -27.0), (43, -22.0), (68, -17.0),
    (92, -12.0), (120, -6.0), (141, 2.0), (162, 13.0), (182, 25.0),
    (202, 38.0), (222, 47.0), (241, 57.0), (255, 63.0),
)

# HF only: 0.5-30 MHz receive, HF + 60 m transmit.  **No 6 m** — a G90 on a
# 50 MHz band button would transmit outside its front end.
#
# Each band names its default SSB **data mode** (LSB-D below 10 MHz, USB-D
# above): a band change on this radio lands in plain USB/LSB otherwise, and
# plain SSB does not route ACC LINE IN, so the operator's very next PTT would
# be a carrier with no audio.  server.py's band handler reads ``band["mode"]``
# first (the FT-710's 60 m row uses the same hook), so this is data, not a
# model branch.
def _g90_band(band: dict) -> dict:
    out = dict(band)
    out["mode"] = "LSB-D" if band["default_freq"] < 10_000_000 else "USB-D"
    return out


_G90_BANDS = tuple(_g90_band(b) for b in ICOM_BANDS if b["name"] in {
    "160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m",
})

# No RTTY and no WFM on this radio (Hamlib G90_ALL_RX_MODES).  CW-L stays
# reachable by name — the radio can be put in CW-R on its panel — it is just
# not in the UI cycle.
#
# **USB-D / LSB-D are their own entries** (``MODE_DATA_FLAG | register``), not
# a hidden flag: the vendor extended manual's Table 3 lists eight combinations
# — mode 0x00/0x01 with data 0x00 is plain LSB/USB, the same register with
# data 0x01 is LSB-D/USB-D — and the operator has to be able to choose.  The
# data mode is what routes ACC LINE IN to the transmitter (the hand mic is
# muted there), so it is the *default* choice in the UI cycle, not the only
# one.
_G90_MODES = {
    0x00: "LSB",
    MODE_DATA_FLAG | 0x00: "LSB-D",
    0x01: "USB",
    MODE_DATA_FLAG | 0x01: "USB-D",
    0x02: "AM",
    0x03: "CW-U",
    0x05: "FM",
    0x07: "CW-L",
}

# FIL1-3 per mode, from Hamlib ``g90_caps.filters`` (kHz there, Hz here).
# TODO(hw-verify): the manual says command 0x26 ignores its filter byte, so
# whether these three slots are reachable *while in a data mode* is exactly
# what the first hardware session has to answer — see the design's §7.
_G90_FILTERS_HZ = {
    "LSB": (2400, 1800, 3000),
    "LSB-D": (2400, 1800, 3000),
    "USB": (2400, 1800, 3000),
    "USB-D": (2400, 1800, 3000),
    "CW-U": (500, 250, 1200),
    "CW-L": (500, 250, 1200),
    "AM": (6000, 3000, 9000),
    "FM": (10000, 15000, 7000),
}

PROFILES: dict[str, CivModelProfile] = {
    "g7250": CivModelProfile(
        model_key="g7250",
        display_name="Xiegu G7250",
        source=_SOURCE,
        civ_addr=DEFAULT_CIV_ADDRESS,
        civ_addr_candidates=CANDIDATE_CIV_ADDRESSES,
        # 1A 05 <item>: not documented for the G7250 and the X6100/X6200 did not
        # publish one either.  Empty means "send nothing" — CivController skips
        # the enable step, and the backend polls instead of relying on
        # transceive broadcasts.  TODO(hw-verify): record the working item.
        transceive_item=b"",
        bands=_G7250_BANDS,
        mode_num_to_name=dict(_G7250_MODES),
        mode_name_to_num={v: k for k, v in _G7250_MODES.items()},
        # Icom FIL1/FIL2/FIL3 semantics [X6]; widths are TODO(hw-verify).
        fil_default_widths_hz=dict(FIL_DEFAULT_WIDTHS_HZ),
        fil_width_range_hz=dict(FIL_WIDTH_RANGE_HZ),
        preamp_labels=dict(PREAMP_LABELS),
        # 0x11 00/20 is the Icom on/off attenuator form [X6].  TODO(hw-verify):
        # the G7250 may expose no attenuator at all — a FA answer leaves the
        # control inert (CivNakError) rather than mis-setting it.
        att_steps=(0, 20),
        # The G7250 is a 100 W HF radio like the IC-7300, so the verified
        # 100 W curves are the closest offline starting point.  TODO(hw-verify).
        meter_cal=MeterCal(rated_power_w=100.0),
        # Scope geometry from the vendor rig file
        # (docs/wfview-g7250.rig): SpectrumLenMax=475, SpectrumAmpMax=160.
        # The division count is **1, not the rig file's 11**: measured through
        # the LAN tunnel (2026-11-13, 1.28.58 field probe) the radio ships the
        # whole 475-bin sweep in a single 497-byte `27 00` frame with
        # seq_max=0x01, about 8.5 frames/s.  Keeping the rig file's 11 only
        # produced one "segment count 1 != profile expectation 11" warning per
        # session; ScopeAssembler already treats seq_max==1 as a whole sweep.
        scope_bins=475,
        scope_seq_max=1,
        scope_amp_max=160,
        audio_rx_rate=48_000,
        audio_tx_rate=48_000,
        # Built-in USB sound card [X6].  The exact ALSA/CoreAudio/Windows name
        # is not published; these are the three strings the Xiegu and generic
        # USB-audio stacks have used.  TODO(hw-verify) — a wrong hint only means
        # the operator picks the device by hand.
        audio_name_hints=("xiegu", "usb audio device", "usb audio codec"),
        has_atu=True,                 # 20-150 ohm internal ATU
        filter_model="fil123",
        tune_via="atu",
        dual_rx=False,
        mainsub_vfo=False,
        verified=False,
        # Everything a meter shows comes from the inherited IC-7300 curve.  The
        # *presence* of the meters is no longer a guess: the vendor rig file
        # lists 15 02 / 15 11 / 15 12 / 15 13 / 15 15 / 15 16, i.e. S-meter,
        # power, SWR, ALC, Vd and Id.
        unverified_meters=("s_meter", "power", "swr", "alc",
                           "voltage", "current"),
        # No expectation recorded: a fabricated model-ID would raise false
        # mismatch warnings (spec §6.2).  `_diag_xiegu.py` records the real
        # 19 00 bytes on the first hardware session.
        model_id_bytes=None,
    ),
    "g90": CivModelProfile(
        model_key="g90",
        display_name="Xiegu G90",
        source=_G90_SOURCE,
        # Three addresses are attested for this radio and they disagree:
        #   * 0x70 — what a measured unit answered (Hamlib's users, and the
        #     Digirig G90 notes call it the default);
        #   * 0x88 — Hamlib's shipped default ("stock G90");
        #   * 0xA4 — the Radioddity extended manual's own preamble is
        #     `FE FE A4 00`, and Hamlib's comment records units answering it.
        # We probe in that order (field → wrapper default → vendor document)
        # and log whichever answered; a pin (`MRRC_G90_CIV_ADDR`) skips this.
        civ_addr=0x70,
        civ_addr_candidates=(0x70, 0x88, 0xA4),
        # No published 1A 05 item for this radio either: an empty payload makes
        # CivController skip the transceive step instead of guessing one that
        # might set an unrelated parameter.
        transceive_item=b"",
        # Hamlib's g90_caps.timeout = 1000 ms exists because this firmware takes
        # seconds to answer the first mode read after power-on; 0.3 s (the
        # controller default) would time out every session's opening query.
        query_timeout_s=1.0,
        att_is_on_off=True,
        # G90 firmware v1.8 (2023-05-12) added 0x25/0x26.  Without 0x26 there is
        # no way to select a data mode from CAT — and only a data mode makes the
        # radio take ACC LINE IN as transmit audio (the hand mic is muted).
        #
        # ``ssb_data_mode`` stays OFF now that USB/USB-D are separate entries:
        # the data bit comes from the mode number (MODE_DATA_FLAG) so a plain
        # USB/LSB choice really sends data=0 — forcing the flag here would make
        # the two entries indistinguishable on the wire.
        mode_set_with_data=True,
        ssb_data_mode=False,
        # 1C 01 00/01 is a **toggle** on the G90 (manual: "Should only be
        # issued after ATU state is checked as being on, otherwise this will
        # toggle the state"), so the controller reads 1C 01 before writing.
        tuner_write_toggles=True,
        # The G90 extended manual (v1.0.0, command 0x06): "Set active mode.
        # (06 preferred over 01 as it updates the displayed mode on the radio)"
        # — so the pre-v1.8 fallback uses 0x06, not the 0x01 the Icom family
        # keeps.
        fallback_mode_set_cmd=0x06,
        bands=_G90_BANDS,
        mode_num_to_name=dict(_G90_MODES),
        mode_name_to_num={v: k for k, v in _G90_MODES.items()},
        fil_default_widths_hz=dict(_G90_FILTERS_HZ),
        fil_width_range_hz=dict(FIL_WIDTH_RANGE_HZ),
        # One preamp step (10 dB per Hamlib, which flags it a guess): the CI-V
        # form is still 16 02 00/01, so index 1 = on.
        preamp_labels={0: "OFF", 1: "AMP"},
        att_steps=(0, 12),
        meter_cal=MeterCal(rated_power_w=20.0, s_meter=_G90_S_METER_CAL),
        audio_rx_rate=48_000,
        audio_tx_rate=48_000,
        # **No built-in sound card**: the USB socket is CAT only and audio
        # arrives through a separate interface (Digirig / CE-19 + dongle).  So
        # the hints are the generic USB-audio names, not "xiegu".
        audio_name_hints=("usb audio device", "usb audio codec"),
        has_atu=True,
        filter_model="fil123",
        tune_via="atu",
        dual_rx=False,
        mainsub_vfo=False,
        verified=False,
        # S-meter (15 02) and SWR (15 12) answer but no curve has met a real
        # unit yet.  **Power is not listed at all**: the extended manual's
        # command table says 15 11 "Always returns 255 or 000 in BCD format" —
        # 255 through the 20 W curve is a constant 20.0 W on the display, a
        # fabricated reading rather than an uncalibrated one.  ALC/COMP/Vd/Id
        # are not claimed either (Hamlib's G90_LEVELS lists none of them).
        unverified_meters=("s_meter", "swr"),
        model_id_bytes=None,
    ),
}


def get_profile(model_key: str) -> CivModelProfile:
    """Return the profile for ``model_key`` (KeyError on unknown models)."""
    return PROFILES[model_key]
