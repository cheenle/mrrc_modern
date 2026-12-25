"""Profile-driven RadioBackend for the Kenwood ASCII-CAT family.

Structure follows `backends/yaesu/backend.py`: every table, capability and
poll item is derived from ``self._profile``; the unverified-model boundary
(AD-019) is `_tx_allowed()` — PTT/TUNE refused until verified (or the operator
sets MRRC_ALLOW_UNVERIFIED_TX=1), release never gated.
"""
from __future__ import annotations

import logging
from typing import Optional

import config

from backends.base import RadioBackend, RadioCapabilities
from backends.kenwood.cat_core import KenwoodCatController
from backends.kenwood.kenwood_profiles import (
    KenwoodModelProfile, band_list, get_profile,
)

logger = logging.getLogger(__name__)

_TX_GATE_WARNED = False


def _log_tx_gate_once(profile: KenwoodModelProfile) -> None:
    global _TX_GATE_WARNED
    if _TX_GATE_WARNED:
        return
    _TX_GATE_WARNED = True
    logger.warning(
        "%s is not hardware-verified — transmit refused. Set "
        "MRRC_ALLOW_UNVERIFIED_TX=1 and restart to enable TX after checking "
        "the radio with _diag_kenwood.py.", profile.display_name)


class KenwoodBackend(RadioBackend):
    """RadioBackend for Kenwood ASCII-CAT radios (profile-driven)."""

    _profile: KenwoodModelProfile = get_profile("ts590")
    _display_name = "Kenwood"

    def __init__(self, port: str, baud_rate: Optional[int] = None):
        self._port = port
        self._cat = KenwoodCatController(port, baud_rate, profile=self._profile)

    # ── Capabilities ────────────────────────────────────────────────

    @property
    def capabilities(self) -> RadioCapabilities:
        p = self._profile
        return RadioCapabilities(
            model_name=p.model_key,
            display_name=self._display_name,
            default_baud=p.default_baud,
            audio_rx_rate=p.audio_rx_rate,
            audio_tx_rate=p.audio_tx_rate,
            audio_name_hints=p.audio_name_hints,
            power_max_w=p.power_max_w,
            has_atu=p.has_atu,
            has_auto_notch=p.has_auto_notch,
            has_noise_reduction=p.has_noise_reduction,
            has_noise_blanker=p.has_noise_blanker,
            has_compressor=p.has_compressor,
            has_squelch=p.has_squelch,
            has_rf_gain=p.has_rf_gain,
            has_split=p.has_split,
            has_vfo_b=p.has_vfo_b,
            has_radio_power=p.has_radio_power,
            has_af_gain=p.has_af_gain,
            has_mic_gain=p.has_mic_gain,
            has_nr_level=p.has_nr_level,
            has_nb_level=p.has_nb_level,
            has_monitor=p.has_monitor,
            has_vd_id_meters=p.has_vd_id_meters,
            vfo_b_direct=p.vfo_b_direct,
            filter_model="width_table",
            att_steps=p.att_steps,
            preamp_steps=tuple(p.preamp_labels.values()),
            scope_type="none",
            scope_spans={},
            scope_speeds=(),
            tune_via=p.tune_via,
            tuner_tune_cmd=p.tuner_tune_cmd,
            verified=p.verified,
            tx_gated=not self._tx_allowed(),
            unverified_meters=p.unverified_meters,
            audio_gain_boost=p.audio_gain_boost,
        )

    def _tx_allowed(self) -> bool:
        if config.ALLOW_UNVERIFIED_TX:
            return True
        if not self._profile.verified:
            _log_tx_gate_once(self._profile)
            return False
        return True

    # ── UI tables ───────────────────────────────────────────────────

    @property
    def bands(self) -> list:
        return band_list(self._profile)

    @property
    def ui_modes(self) -> list:
        return list(self._profile.ui_modes)

    @property
    def mode_name_to_num(self) -> dict:
        return dict(self._profile.mode_numbers)

    def filter_tables(self) -> dict:
        p = self._profile
        voice, narrow, fixed = [], [], {}
        narrow_modes = ("CW-U", "CW-L", "RTTY-U", "RTTY-L", "DATA-U", "DATA-L")
        for mode, widths in p.filter_widths.items():
            distinct = {hz for _step, hz in widths}
            if len(widths) > 1 and len(distinct) == 1:
                fixed[mode] = distinct.pop()
                continue
            target = narrow if mode in narrow_modes else voice
            target.extend(w for w in widths if w not in target)
        return {"voice": voice, "narrow": narrow,
                "narrowModes": sorted(narrow_modes), "fixed": fixed}

    def state_tables(self) -> dict:
        p = self._profile
        cal = p.s_meter_cal
        return {
            "mode_num_to_name": {v: k for k, v in p.mode_numbers.items()},
            "preamp_labels": {str(k): v for k, v in p.preamp_labels.items()},
            "attenuator_labels": ({i: (f"{db} dB" if db else "OFF")
                                   for i, db in enumerate(p.att_steps)}),
            "get_band_for_frequency": self._band_for_frequency,
            "get_filter_hz": self._filter_hz,
            "raw_to_dbm": cal.value,
            "raw_to_s_unit": cal.s_unit,
            "raw_to_power": config.RAW_TO_METER_TABLES["power"](p.power_max_w),
            "raw_to_swr": config.RAW_TO_METER_TABLES["swr"](),
            "raw_to_voltage": config.RAW_TO_METER_TABLES["voltage"](),
            "raw_to_current": config.RAW_TO_METER_TABLES["current"](),
        }

    def _band_for_frequency(self, freq_hz: int) -> Optional[dict]:
        for label, low, high in self._profile.bands:
            if low <= freq_hz <= high:
                return {"name": label, "low": low, "high": high}
        return None

    def _filter_hz(self, mode_name: str, index: int) -> Optional[int]:
        for idx, hz in self._profile.filter_widths.get(mode_name, ()):
            if idx == index:
                return hz
        return None

    # ── Poll items ──────────────────────────────────────────────────

    def settings_poll_items(self) -> list:
        p = self._profile
        cat = self._cat
        items = []
        if p.has_af_gain:
            items.append(("af_gain", lambda t=None: cat.get_af_gain(timeout=t)))
        if p.has_rf_gain:
            items.append(("rf_gain", lambda t=None: cat.get_rf_gain(timeout=t)))
        if p.has_power_set:
            items.append(("rf_power", lambda t=None: cat.get_rf_power(timeout=t)))
        items.append(("filter_width", lambda t=None: cat.get_filter_width(timeout=t)))
        if p.has_agc:
            items.append(("agc", lambda t=None: cat.get_agc(timeout=t)))
        if p.has_squelch:
            items.append(("squelch", lambda t=None: cat.get_squelch(timeout=t)))
        if p.has_mic_gain:
            items.append(("mic_gain", lambda t=None: cat.get_mic_gain(timeout=t)))
        if p.has_nb_level:
            items.append(("nb_level", lambda t=None: cat.get_nb_level(timeout=t)))
        if p.has_nr_level:
            items.append(("nr_level", lambda t=None: cat.get_nr_level(timeout=t)))
        return items

    def slow_poll_items(self) -> list:
        cat = self._cat

        async def _freq_mode(timeout=None):
            values: dict = {}
            if (f := await cat.get_frequency("A", timeout=timeout)) is not None:
                values["vfo_a_freq"] = f
            if (m := await cat.get_mode(timeout=timeout)) is not None:
                values["mode"] = m
            return values

        return [("freq_mode", _freq_mode)]

    def tx_meter_items(self) -> list:
        if not self._profile.has_rm_meters:
            return []
        cat = self._cat
        return [
            ("SWR", "swr_meter", lambda t=None: cat.get_meter("RM1", timeout=t)),
            ("COMP", "comp_meter", lambda t=None: cat.get_meter("RM2", timeout=t)),
            ("ALC", "alc_meter", lambda t=None: cat.get_meter("RM3", timeout=t)),
        ]

    def always_meter_items(self) -> list:
        cat = self._cat
        return [("S", "s_meter", lambda t=None: cat.get_s_meter(timeout=t))]

    # ── Connection / command surface (delegating) ───────────────────

    @property
    def cat(self) -> KenwoodCatController:
        return self._cat

    @property
    def connected(self) -> bool:
        return self._cat.connected

    @property
    def model(self) -> str:
        return self._profile.model_key

    async def connect(self) -> bool:
        ok = await self._cat.connect()
        if ok:
            await self._check_model_identity()
        return ok

    async def disconnect(self) -> None:
        await self._cat.disconnect()

    async def reconnect_loop(self) -> bool:
        return await self._cat.reconnect_loop()

    async def init_scope(self) -> None:
        logger.debug("%s: no CAT scope stream (S-meter synthesis)",
                     self._display_name)

    async def boot_verify(self, cat=None, timeout: float = 0.4) -> bool:
        return bool(await self._cat.query("FA", timeout=timeout))

    async def _check_model_identity(self) -> Optional[str]:
        observed = await self._cat.get_model_id()
        p = self._profile
        if observed is None:
            logger.debug("%s: no answer to ID; (optional command)", p.display_name)
            return None
        if not p.id_answer:
            logger.info("%s: model ID observed: %s (no expectation recorded)",
                        p.display_name, observed)
            return observed
        if observed.upper() == p.id_answer.upper():
            logger.info("%s: model ID %s matches the profile",
                        p.display_name, observed)
        else:
            logger.warning("%s: model ID mismatch — radio answered %s, profile "
                           "expects %s. Check the selected model in the "
                           "connection dialog; control continues.",
                           p.display_name, observed, p.id_answer)
        return observed

    async def initial_state_sync(self) -> dict:
        return await self._cat.initial_state_sync()


def make_backend(model: str) -> type:
    return _CLASSES[model]


# ── Mechanical delegates for the rest of the abstract surface ───────

_GATED_METHODS = {"set_ptt", "set_tune"}


def _make_delegate(name: str):
    async def _delegate(self, *args, **kwargs):
        if name in _GATED_METHODS and args and args[0] and not self._tx_allowed():
            return False
        if name in _GATED_METHODS and kwargs.get("tx") and not self._tx_allowed():
            return False
        return await getattr(self._cat, name)(*args, **kwargs)

    _delegate.__name__ = name
    _delegate.__qualname__ = f"KenwoodBackend.{name}"
    return _delegate


_EXPLICIT = {
    "capabilities", "bands", "ui_modes", "mode_name_to_num", "filter_tables",
    "state_tables", "settings_poll_items", "slow_poll_items", "tx_meter_items",
    "always_meter_items", "connected", "model", "connect", "disconnect",
    "reconnect_loop", "init_scope", "boot_verify", "initial_state_sync",
    "_tx_allowed", "_check_model_identity",
}

for _name in sorted(RadioBackend.__abstractmethods__ - _EXPLICIT):
    setattr(KenwoodBackend, _name, _make_delegate(_name))

KenwoodBackend.__abstractmethods__ = frozenset()


class TS590Backend(KenwoodBackend):
    _profile = get_profile("ts590")
    _display_name = "Kenwood TS-590S"


class TS450Backend(KenwoodBackend):
    _profile = get_profile("ts450")
    _display_name = "Kenwood TS-450SAT"


_CLASSES = {
    "ts590": TS590Backend,
    "ts450": TS450Backend,
}
