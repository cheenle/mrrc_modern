"""Per-model Kenwood ASCII-CAT facts (design 2026-12-16).

Single source of truth for everything that differs between the two Kenwood
radios this project supports: the TS-590S (new Kenwood CAT, USB virtual COM +
built-in USB sound card) and the TS-450SAT (old Kenwood CAT, 6-pin TTL CAT via
IF-232C-class converter, external sound card).

Nothing here performs I/O.  Every table records the offline source it was
transcribed from in ``provenance``; fields no offline source could settle carry
a ``TODO(hw-verify)`` marker and stay off the capability surface until
``_diag_kenwood.py`` reads them off the real radio (design §8).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Tuple

# Same shapes as the ASCII-CAT family (server.py/Android decode this band
# dict, MeterCal is the piecewise-linear raw->dBm table).  Defined locally so
# importing the Kenwood profiles never drags in the Yaesu backend/pyserial.
BAND_DEFAULT_FREQ: Dict[str, int] = {
    "160m": 1_845_500, "80m": 3_850_000, "60m": 5_350_000,
    "40m": 7_050_000, "30m": 10_140_000, "20m": 14_270_000,
    "17m": 18_132_500, "15m": 21_400_000, "12m": 24_952_500,
    "10m": 28_450_000, "6m": 50_150_000,
}


def band_entry(label: str, low: int, high: int) -> Dict[str, object]:
    return {
        "name": label,
        "start": int(low),
        "end": int(high),
        "default_freq": int(BAND_DEFAULT_FREQ.get(
            label, ((low + high) // 2 // 1000) * 1000)),
    }


@dataclass(frozen=True)
class MeterCal:
    """Piecewise-linear raw -> dBm table (same contract as the Yaesu family)."""

    points: Tuple[Tuple[int, float], ...]
    unit: str = "dBm"

    def value(self, raw: int) -> float:
        pts = self.points
        if raw <= pts[0][0]:
            return pts[0][1]
        if raw >= pts[-1][0]:
            return pts[-1][1]
        for (r0, v0), (r1, v1) in zip(pts, pts[1:]):
            if r0 <= raw <= r1:
                span = r1 - r0
                if span == 0:
                    return v1
                return v0 + (v1 - v0) * ((raw - r0) / span)
        return pts[-1][1]

    def s_unit(self, raw: int) -> str:
        dbm = self.value(raw)
        if dbm >= 0:
            return f"S9+{round(dbm)}"
        s_units = 9 + dbm / 6.0
        if s_units <= 1:
            return "S1"
        return f"S{int(s_units)}"


#: Kenwood `MD` mode digits (Hamlib master rigs/kenwood/kenwood.h:62-73).
#: Registers are the digits themselves: RadioState.mode / set_mode(int) carry
#: these ints, and `mode_codes` is the single source for the wire character.
_KENWOOD_MODE_NUMBERS = {
    "LSB": 1, "USB": 2, "CW-U": 3, "FM": 4, "AM": 5,
    "RTTY-L": 6, "CW-L": 7, "RTTY-U": 9,
}
_KENWOOD_MODE_CODES = {v: str(v) for v in _KENWOOD_MODE_NUMBERS.values()}
_KENWOOD_UI_MODES = ("LSB", "USB", "CW-U", "CW-L", "AM", "FM", "RTTY-L", "RTTY-U")

_HF_BANDS = (
    ("160m", 1_800_000, 2_000_000),
    ("80m", 3_500_000, 4_000_000),
    ("60m", 5_167_500, 5_406_500),
    ("40m", 7_000_000, 7_300_000),
    ("30m", 10_100_000, 10_150_000),
    ("20m", 14_000_000, 14_350_000),
    ("17m", 18_068_000, 18_168_000),
    ("15m", 21_000_000, 21_450_000),
    ("12m", 24_890_000, 24_990_000),
    ("10m", 28_000_000, 29_700_000),
)

# Hamlib ts590.c ts590_slope_filter_high — SSB high-cut step 0..13.
_TS590_SSB_SH = (
    (0, 1000), (1, 1200), (2, 1400), (3, 1600), (4, 1800), (5, 2000),
    (6, 2200), (7, 2400), (8, 2600), (9, 2800), (10, 3000), (11, 3400),
    (12, 4000), (13, 5000),
)
_TS590_AM_SH = ((0, 2500), (1, 3000), (2, 4000), (3, 5000))

# Hamlib ts590.c:265 cw_table / :279 RTTY table — `FW` takes the width in Hz,
# so the table's index IS the width (the controller formats FW%04d with it).
_TS590_CW_FW = (50, 80, 100, 150, 200, 250, 300, 400, 500, 600,
                1000, 1500, 2000, 2500)
_TS590_RTTY_FW = (250, 500, 1000, 1500)


def _hz_indexed(widths: Tuple[int, ...]) -> Tuple[Tuple[int, int], ...]:
    """`(index, hz)` with index == hz — the FW wire form takes the value."""
    return tuple((hz, hz) for hz in widths)


_TS590_FILTER_WIDTHS = {
    "USB": _TS590_SSB_SH, "LSB": _TS590_SSB_SH,
    "AM": _TS590_AM_SH,
    "CW-U": _hz_indexed(_TS590_CW_FW), "CW-L": _hz_indexed(_TS590_CW_FW),
    "RTTY-L": _hz_indexed(_TS590_RTTY_FW), "RTTY-U": _hz_indexed(_TS590_RTTY_FW),
}

# Hamlib kenwood.c:2983-3008 kenwood_set_filter — the TS-450's FL codes.
# Slot -> width is the reverse of that table's get side (kenwood.c:3310+).
_TS450_FL_CODES = {0: "010009", 1: "009009", 2: "007007", 3: "005005", 4: "002002"}
_TS450_FL_WIDTHS = ((0, 250), (1, 500), (2, 2700), (3, 6000), (4, 12000))
_TS450_FL_CODE_TO_WIDTH = {2: 12000, 3: 6000, 5: 6000, 7: 2700, 9: 500, 10: 250}
_TS450_FILTER_WIDTHS = {m: _TS450_FL_WIDTHS for m in _KENWOOD_UI_MODES}

# Hamlib ts590.c:71-81 TS590_STR_CAL — S9 at raw 15, +60 at raw 30.
_TS590_S_METER = MeterCal(points=(
    (0, -60.0), (3, -48.0), (6, -36.0), (9, -24.0), (12, -12.0),
    (15, 0.0), (20, 20.0), (25, 40.0), (30, 60.0),
))
# Hamlib kenwood.c:4494 — family default when no curve is defined: raw*4-54.
_TS450_S_METER = MeterCal(points=((0, -54.0), (255, 966.0)))


@dataclass(frozen=True)
class KenwoodModelProfile:
    """Everything the shared Kenwood core needs to know about one model."""

    model_key: str
    display_name: str
    default_baud: int

    # Serial line shape (Hamlib caps serial_stop_bits/serial_handshake; the
    # TS-590 manual's baud table pairs 4800 with 2 stop bits).
    stopbits: int
    stopbits_by_baud: Dict[int, int]
    rtscts: bool
    rtscts_override_env: str
    cat_rate_ladder: Tuple[int, ...]
    query_timeout_s: float
    retries_first_id: bool
    id_answer: str

    # Modes / filters
    mode_numbers: Dict[str, int]
    mode_codes: Dict[int, str]
    ui_modes: Tuple[str, ...]
    filter_widths: Dict[str, Tuple[Tuple[int, int], ...]]
    filter_mechanism: str                 # "sh_sl" (TS-590) | "fl" (TS-450)
    fl_codes: Dict[int, str] = field(default_factory=dict)
    fl_code_width: Dict[int, int] = field(default_factory=dict)

    # Per-model read paths
    sm_query: str = "SM"                  # "SM0" | "SM"
    mode_read_via: str = "md"             # "sf" | "if" | "md"
    cw_pitch_via: str = ""                # "ex040" | "" (not exposed)

    # Capabilities
    bands: Tuple[Tuple[str, int, int], ...] = ()
    s_meter_cal: MeterCal = MeterCal(points=((0, -54.0), (255, 60.0)))
    power_max_w: int = 100
    has_ps: bool = False
    has_power_set: bool = False
    has_data_submode: bool = False
    has_atu: bool = False
    has_auto_notch: bool = False
    has_noise_reduction: bool = False
    has_noise_blanker: bool = False
    has_compressor: bool = False
    has_squelch: bool = False
    has_rf_gain: bool = False
    has_af_gain: bool = False
    has_mic_gain: bool = False
    has_agc: bool = False
    has_key_speed: bool = False
    has_cw_pitch: bool = False
    has_nr_level: bool = False
    has_nb_level: bool = False
    has_monitor: bool = False
    has_radio_power: bool = False
    has_split: bool = True
    has_vfo_b: bool = True
    vfo_b_direct: bool = True
    has_vd_id_meters: bool = False
    has_rm_meters: bool = False
    tune_via: str = "atu"
    tuner_on_cmd: str = ""
    tuner_off_cmd: str = ""
    tuner_tune_cmd: str = ""
    att_steps: Tuple[int, ...] = ()
    preamp_labels: Dict[int, str] = field(default_factory=dict)

    # Audio
    audio_rx_rate: int = 48000
    audio_tx_rate: int = 48000
    audio_name_hints: Tuple[str, ...] = ()
    audio_gain_boost: float = 1.0

    # Verification boundary (design §3 D8)
    verified: bool = False
    tx_gated: bool = True
    unverified_meters: Tuple[str, ...] = ()
    provenance: Dict[str, str] = field(default_factory=dict)

    def stopbits_for(self, baud: int) -> int:
        """Stop bits for a given rate: per-baud override else the default."""
        return int(self.stopbits_by_baud.get(int(baud), self.stopbits))


TS590 = KenwoodModelProfile(
    model_key="ts590",
    display_name="Kenwood TS-590S",
    default_baud=115200,
    stopbits=1,
    stopbits_by_baud={4800: 2},        # TS-590 手册 baud/stop-bit 表
    rtscts=False,
    rtscts_override_env="",
    cat_rate_ladder=(115200, 57600, 38400, 19200, 9600, 4800),
    query_timeout_s=0.5,               # Hamlib ts590.c .timeout = 500
    retries_first_id=False,
    id_answer="021",                   # `ID;` -> `ID021;` (Hamlib kenwood.c:123)
    mode_numbers=dict(_KENWOOD_MODE_NUMBERS),
    mode_codes=dict(_KENWOOD_MODE_CODES),
    ui_modes=_KENWOOD_UI_MODES,
    filter_widths=dict(_TS590_FILTER_WIDTHS),
    filter_mechanism="sh_sl",
    sm_query="SM0",
    mode_read_via="sf",
    cw_pitch_via="ex040",
    bands=_HF_BANDS + (("6m", 50_000_000, 54_000_000),),
    s_meter_cal=_TS590_S_METER,
    power_max_w=100,
    has_ps=True,
    has_power_set=True,
    has_data_submode=True,
    has_atu=True,
    has_noise_reduction=True,
    has_noise_blanker=True,
    has_compressor=True,
    has_squelch=True,
    has_rf_gain=True,
    has_af_gain=True,
    has_mic_gain=True,
    has_agc=True,
    has_key_speed=True,
    has_cw_pitch=True,
    has_nr_level=True,
    has_nb_level=True,
    has_monitor=True,
    has_radio_power=True,
    has_rm_meters=True,
    tune_via="atu",
    tuner_on_cmd="AC110",
    tuner_off_cmd="AC100",
    tuner_tune_cmd="AC111",
    att_steps=(0, 12),
    preamp_labels={0: "OFF", 1: "AMP1"},
    audio_rx_rate=48000,               # TODO(hw-verify): UAC1 常见值，待 arecord 确认
    audio_tx_rate=48000,               # TODO(hw-verify)
    audio_name_hints=("USB AUDIO CODEC", "USB Audio Device", "TS-590"),
    verified=False,
    tx_gated=True,
    unverified_meters=("s_meter", "power", "swr", "alc", "comp"),
    provenance={
        "mode_numbers": "Hamlib master rigs/kenwood/kenwood.h:62-73 MD_*",
        "filter_widths": "Hamlib master rigs/kenwood/ts590.c:265/279 FW tables "
                         "+ ts590_slope_filter_high (SH 0..13)",
        "s_meter_cal": "Hamlib master rigs/kenwood/ts590.c:71-81 TS590_STR_CAL",
        "bands": "Hamlib master rigs/kenwood/ts590.c tx/rx_range_list1",
        "serial": "Hamlib master ts590.c caps (4800-115200 8N1) + TS-590 "
                  "manual baud/stop-bit table (4800 -> 2 stop)",
        "model_overall": "TODO(hw-verify): 真机验证见设计 §6（W103D 盒子）",
    },
)

TS450 = KenwoodModelProfile(
    model_key="ts450",
    display_name="Kenwood TS-450SAT",
    default_baud=4800,
    stopbits=2,                        # Hamlib ts450s.c .serial_stop_bits = 2
    stopbits_by_baud={},
    rtscts=True,                       # .serial_handshake = HARDWARE
    rtscts_override_env="MRRC_TS450_RTSCTS",
    cat_rate_ladder=(4800, 2400, 1200),   # serial_rate_min/max = 1200/4800
    query_timeout_s=1.0,               # Hamlib ts450s.c .timeout = 1000
    retries_first_id=True,             # kenwood.c:1545 "flaky on the 1st ID call"
    id_answer="010",                   # Hamlib kenwood.c:112
    mode_numbers=dict(_KENWOOD_MODE_NUMBERS),
    mode_codes=dict(_KENWOOD_MODE_CODES),
    ui_modes=_KENWOOD_UI_MODES,
    filter_widths=dict(_TS450_FILTER_WIDTHS),
    filter_mechanism="fl",
    fl_codes=dict(_TS450_FL_CODES),
    fl_code_width=dict(_TS450_FL_CODE_TO_WIDTH),
    sm_query="SM",
    mode_read_via="if",                # Hamlib ts450s.c .get_mode = get_mode_if
    cw_pitch_via="",
    bands=_HF_BANDS,
    s_meter_cal=_TS450_S_METER,
    power_max_w=100,
    has_ps=False,                      # kenwood.c:1425 has_ps = 0
    has_power_set=False,
    has_data_submode=False,
    has_atu=False,                     # SAT 天调无 CAT（Hamlib 无 TUNER func）
    has_noise_reduction=False,
    has_noise_blanker=False,
    has_compressor=False,
    has_squelch=False,                 # TODO(hw-verify): AG/RG/SQ/MG/GT 只读探针
    has_rf_gain=False,
    has_af_gain=False,
    has_mic_gain=False,
    has_agc=False,
    has_key_speed=False,
    has_cw_pitch=False,
    has_nr_level=False,
    has_nb_level=False,
    has_monitor=False,
    has_radio_power=False,
    has_split=True,
    has_vfo_b=True,
    has_rm_meters=False,               # TODO(hw-verify)
    tune_via="atu",
    tuner_tune_cmd="",
    att_steps=(),
    preamp_labels={},
    audio_rx_rate=48000,               # 外置 UAC 声卡通用值
    audio_tx_rate=48000,
    audio_name_hints=(),
    verified=False,
    tx_gated=True,
    unverified_meters=("s_meter", "swr", "alc"),
    provenance={
        "mode_numbers": "Hamlib master rigs/kenwood/kenwood.h:62-73 MD_*",
        "filter_widths": "Hamlib master rigs/kenwood/kenwood.c:2983-3008 "
                         "kenwood_set_filter FL codes",
        "s_meter_cal": "Hamlib master rigs/kenwood/kenwood.c:4494 default "
                       "raw*4-54 curve (no str_cal for TS-450)",
        "bands": "Hamlib master rigs/kenwood/ts450s.c rx_range_list1 (HF only)",
        "serial": "Hamlib master ts450s.c caps (1200-4800 8N2 HARDWARE) + "
                  "TS-450S/690S CAT programming manual",
        "model_overall": "TODO(hw-verify): 真机验证见设计 §6（W103D 盒子）",
    },
)

PROFILES: Dict[str, KenwoodModelProfile] = {p.model_key: p for p in (TS590, TS450)}


def known_models() -> Tuple[str, ...]:
    return tuple(PROFILES)


def get_profile(model_key: str) -> KenwoodModelProfile:
    return PROFILES[str(model_key).strip().lower()]


def band_list(profile: KenwoodModelProfile) -> list:
    """`{name, start, end, default_freq}` — the shape server/Android decode."""
    return [band_entry(*band) for band in profile.bands]
