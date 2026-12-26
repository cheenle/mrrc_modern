"""Tests for the Phase 1 backend wiring: model factory, capabilities,
per-backend UI tables, and the fullState capabilities fields."""
import json
import re
import unittest
from pathlib import Path

from backends import create_backend, known_models
from backends.base import RadioCapabilities
from backends.ft710.backend import FT710Backend
from backends.ft710 import config_ft710
from backends.ic7300.backend import IC7300Backend
import config

try:
    import server
except ImportError:
    server = None  # fastapi not available in test environment


ROOT = Path(__file__).resolve().parents[1]


class ModelChooserTests(unittest.TestCase):
    """The connection dialog's model list is hand-written HTML.

    It is the one place a new backend can be registered, serve fine through the
    API, and still be **unpickable** — which is exactly what happened to `flex`
    on 2026-11-15: registry, `/api/setup`, the profile and the host field all
    shipped, and the dropdown never offered it, so an operator had no way to
    select that radio.  This test is the missing half of the registry.
    """

    def _select(self) -> str:
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        start = html.index('id="cs-model"')
        return html[start:html.index("</select>", start)]

    def test_the_dialog_offers_exactly_the_registered_models(self):
        options = re.findall(r'<option value="([A-Za-z0-9_]+)"', self._select())
        self.assertEqual(set(options), set(known_models()))
        self.assertEqual(len(options), len(set(options)), "duplicate <option> value")

    def test_every_option_has_a_label(self):
        for block in re.findall(r"<option [^>]*>(.*?)</option>", self._select(), re.S):
            self.assertTrue(block.strip(), "an <option> carries no text")


class CreateBackendTests(unittest.TestCase):
    def test_ft710_returns_ft710_backend(self):
        backend = create_backend("ft710", port="/dev/null", baud_rate=38400)
        self.assertIsInstance(backend, FT710Backend)

    def test_model_key_is_normalized(self):
        backend = create_backend("  FT710\n", port="/dev/null")
        self.assertIsInstance(backend, FT710Backend)

    def test_unknown_model_raises_value_error(self):
        with self.assertRaises(ValueError):
            create_backend("no-such-radio", port="/dev/null")

    def test_ic7300_returns_ic7300_backend(self):
        from backends.ic7300.backend import IC7300Backend
        backend = create_backend("ic7300", port="/dev/null")
        self.assertIsInstance(backend, IC7300Backend)

    def test_ic7300mk2_alias(self):
        from backends.ic7300.backend import IC7300Backend, IC7300MK2Backend
        backend = create_backend("ic7300mk2", port="/dev/null")
        self.assertIsInstance(backend, IC7300Backend)
        self.assertIsInstance(backend, IC7300MK2Backend)
        self.assertEqual(backend.capabilities.display_name, "Icom IC-7300MK2")

    def test_ic7300mk2_uses_mk2_civ_address(self):
        # MK2 factory CI-V address is 0xB6 (IC-7300MK2 CI-V Reference),
        # not the IC-7300's 0x94 — otherwise a stock MK2 never answers.
        from backends.ic7300.backend import IC7300MK2Backend
        from backends.ic7300.config_ic7300 import MK2_CIV_ADDR
        backend = IC7300MK2Backend(port="/dev/null")
        self.assertIsInstance(backend, IC7300MK2Backend)
        self.assertEqual(backend._civ.civ_addr, MK2_CIV_ADDR)
        self.assertEqual(MK2_CIV_ADDR, 0xB6)

    def test_ic7300_uses_ic7300_civ_address(self):
        from backends.ic7300.backend import IC7300Backend
        from backends.ic7300.config_ic7300 import CIV_ADDR
        backend = IC7300Backend(port="/dev/null")
        self.assertEqual(backend._civ.civ_addr, CIV_ADDR)
        self.assertEqual(CIV_ADDR, 0x94)

    def test_radio_model_default_from_env(self):
        # MRRC_RADIO_MODEL is unset in the test environment
        self.assertEqual(config.RADIO_MODEL, "ft710")


class CapabilitiesTests(unittest.TestCase):
    def setUp(self):
        self.backend = create_backend("ft710", port="/dev/null")
        self.caps = self.backend.capabilities

    def test_capabilities_keys_and_values(self):
        d = self.caps.to_dict()
        self.assertEqual(d["model_name"], "ft710")
        self.assertEqual(d["display_name"], "Yaesu FT-710")
        self.assertEqual(d["default_baud"], 38400)
        self.assertEqual(d["audio_rx_rate"], 44100)
        self.assertEqual(d["audio_tx_rate"], 44100)
        self.assertEqual(d["scope_type"], "ft4222")
        self.assertEqual(d["filter_model"], "width_table")
        self.assertEqual(d["tune_via"], "tx2")
        self.assertTrue(d["has_atu"])
        self.assertTrue(d["has_auto_notch"])
        self.assertTrue(d["has_vd_id_meters"])
        self.assertTrue(d["vfo_b_direct"])
        self.assertEqual(d["att_steps"], [0, 6, 12, 18])
        self.assertEqual(d["preamp_steps"], ["OFF", "AMP1", "AMP2"])
        self.assertEqual(d["scope_spans"], config_ft710.SCOPE_SPANS)
        # tuples are converted to lists for JSON
        self.assertIsInstance(d["audio_name_hints"], list)

    def test_capabilities_to_dict_is_json_serializable(self):
        json.dumps(self.caps.to_dict())

    def test_radio_capabilities_dataclass_round_trip(self):
        caps = RadioCapabilities(
            model_name="x", display_name="X", default_baud=1,
            audio_rx_rate=1, audio_tx_rate=1,
        )
        d = caps.to_dict()
        self.assertEqual(d["model_name"], "x")
        json.dumps(d)


class BackendUiTableTests(unittest.TestCase):
    def setUp(self):
        self.backend = create_backend("ft710", port="/dev/null")

    def test_bands_match_config_ft710(self):
        self.assertEqual(self.backend.bands, config_ft710.BANDS)

    def test_ui_modes_match_config(self):
        self.assertEqual(self.backend.ui_modes, config.UI_MODES)

    def test_filter_tables_match_config(self):
        tables = self.backend.filter_tables()
        self.assertEqual(tables["voice"], config_ft710.FILTER_WIDTHS_VOICE)
        self.assertEqual(tables["narrow"], config_ft710.FILTER_WIDTHS_NARROW)
        self.assertEqual(tables["narrowModes"], sorted(config.NARROW_MODES))
        json.dumps(tables)

    def test_scope_producer_created(self):
        producer = self.backend.create_scope_producer(scope_handler=None)
        self.assertIsNotNone(producer)
        # ScopeProducer protocol surface
        for attr in ("start", "stop", "notify_tx", "set_on_frame"):
            self.assertTrue(hasattr(producer, attr), attr)


class IC7300CapabilitiesTests(unittest.TestCase):
    def setUp(self):
        self.backend = create_backend("ic7300", port="/dev/null")
        self.caps = self.backend.capabilities

    def test_capabilities_values(self):
        d = self.caps.to_dict()
        self.assertEqual(d["model_name"], "ic7300")
        self.assertEqual(d["display_name"], "Icom IC-7300")
        self.assertEqual(d["default_baud"], 115200)
        self.assertEqual(d["audio_rx_rate"], 48000)
        self.assertEqual(d["audio_tx_rate"], 48000)
        self.assertEqual(d["scope_type"], "civ27")
        self.assertEqual(d["filter_model"], "fil123")
        self.assertEqual(d["tune_via"], "atu")
        self.assertTrue(d["has_atu"])
        self.assertFalse(d["has_auto_notch"])
        self.assertFalse(d["has_vd_id_meters"])
        self.assertFalse(d["vfo_b_direct"])
        self.assertEqual(d["att_steps"], [0, 20])
        self.assertEqual(d["preamp_steps"], ["OFF", "AMP1", "AMP2"])
        json.dumps(d)

    def test_scope_producer_created(self):
        from backends.ic7300.civ_scope import CivScopeProducer
        producer = self.backend.create_scope_producer(scope_handler=None)
        self.assertIsInstance(producer, CivScopeProducer)
        # ScopeProducer protocol surface
        for attr in ("start", "stop", "notify_tx", "set_on_frame"):
            self.assertTrue(hasattr(producer, attr), attr)
        # Producer consumes the backend's own controller queue.
        self.assertIsInstance(producer, CivScopeProducer)
        assert isinstance(producer, CivScopeProducer)   # narrow for the checker
        backend = self.backend
        assert isinstance(backend, IC7300Backend)       # narrow for the checker
        self.assertIs(producer._civ, backend.cat)

    def test_ui_tables(self):
        from backends.ic7300 import config_ic7300
        self.assertEqual(self.backend.bands, config_ic7300.BANDS)
        self.assertNotIn("DATA-L", self.backend.ui_modes)
        tables = self.backend.filter_tables()
        self.assertEqual(tables["model"], "fil123")
        self.assertEqual(tables["voice"][0], (1, 3000))   # FIL1 SSB default
        self.assertIn("narrowModes", tables)
        json.dumps(tables)

    def test_backend_exposes_cat_surface(self):
        # server.py does `cat = backend.cat`
        from backends.ic7300.civ_controller import CivController
        backend = self.backend
        assert isinstance(backend, IC7300Backend)   # narrow for the checker
        self.assertIsInstance(backend.cat, CivController)


@unittest.skipIf(server is None, "fastapi not available in test environment")
class FullStateCapabilitiesTests(unittest.TestCase):
    """server._full_state_message() must include the Phase 1 fields."""

    def _build(self, backend):
        assert server is not None            # guarded by the class skipIf
        old = server.backend
        server.backend = backend
        try:
            return server._full_state_message({"vfo_a_freq": 14_200_000}, [None] * 6)
        finally:
            server.backend = old

    def test_fullstate_includes_radio_model_and_capabilities(self):
        backend = create_backend("ft710", port="/dev/null")
        msg = self._build(backend)
        self.assertEqual(msg["type"], "fullState")
        self.assertEqual(msg["radioModel"], "ft710")
        self.assertEqual(msg["radioDisplayName"], "Yaesu FT-710")
        self.assertEqual(msg["capabilities"]["model_name"], "ft710")
        self.assertEqual(msg["capabilities"]["scope_type"], "ft4222")
        # Whole payload stays JSON-serializable (WS send path)
        json.dumps(msg)

    def test_fullstate_tables_come_from_backend(self):
        backend = create_backend("ft710", port="/dev/null")
        msg = self._build(backend)
        self.assertEqual(msg["bands"], config_ft710.BANDS)
        self.assertEqual(msg["modes"], config.UI_MODES)
        self.assertEqual(msg["filterTables"]["voice"], config_ft710.FILTER_WIDTHS_VOICE)
        self.assertEqual(msg["filterTables"]["narrowModes"], sorted(config.NARROW_MODES))

    def test_fullstate_falls_back_without_backend(self):
        msg = self._build(None)
        self.assertEqual(msg["radioModel"], config.RADIO_MODEL)
        self.assertEqual(msg["capabilities"], {})
        self.assertEqual(msg["bands"], config_ft710.BANDS)
        self.assertEqual(msg["modes"], config.UI_MODES)
        json.dumps(msg)


    def test_new_icom_models_construct(self):
        from backends.ic7300.backend import (
            IC705Backend, IC7610Backend, IC7760Backend)
        self.assertIsInstance(create_backend("ic705", port="/dev/null"),
                              IC705Backend)
        self.assertIsInstance(create_backend("ic7610", port="/dev/null"),
                              IC7610Backend)
        self.assertIsInstance(create_backend("ic7760", port="/dev/null"),
                              IC7760Backend)

    def test_known_models_covers_every_backend(self):
        from backends import known_models
        self.assertEqual(known_models(),
                         ("ft710", "ic7300", "ic7300mk2", "ic705",
                          "ic7610", "ic7760", "ftdx10", "ftdx101d",
                          "ftdx101mp", "ftx1", "ft891", "ft991a",
                          "g7250", "g90", "sunsdr2dx",
                             "flex", "ts590", "ts450", "rtlsdr",
                         ))


class CapabilityVerificationFieldsTests(unittest.TestCase):
    """Verification-boundary capability fields (spec 2026-09-12 §4.2/§6)."""

    def test_defaults_are_conservative(self):
        caps = RadioCapabilities(
            model_name="x", display_name="X", default_baud=38400,
            audio_rx_rate=44100, audio_tx_rate=44100)
        self.assertTrue(caps.verified)
        self.assertFalse(caps.tx_gated)
        self.assertFalse(caps.dual_rx)
        self.assertEqual(caps.unverified_meters, ())
        self.assertEqual(caps.audio_gain_boost, 1.0)

    def test_to_dict_serializes_new_fields(self):
        caps = RadioCapabilities(
            model_name="x", display_name="X", default_baud=38400,
            audio_rx_rate=48000, audio_tx_rate=48000,
            verified=False, tx_gated=True,
            unverified_meters=("power", "voltage"), audio_gain_boost=1.0)
        data = caps.to_dict()
        self.assertFalse(data["verified"])
        self.assertTrue(data["tx_gated"])
        self.assertEqual(data["unverified_meters"], ["power", "voltage"])
        self.assertEqual(data["audio_gain_boost"], 1.0)
        json.dumps(data)

    def test_ft710_capabilities_serialize_with_new_fields(self):
        caps = create_backend("ft710", port="/dev/null").capabilities
        data = caps.to_dict()
        self.assertIn("verified", data)
        self.assertIn("tx_gated", data)
        self.assertIn("audio_gain_boost", data)

    def test_ft710_keeps_its_10x_rx_boost(self):
        # Regression guard: the browser now takes the RX playback boost from
        # capabilities, so a bare dataclass default of 1.0 would silently
        # make the FT-710 ten times quieter than before V2.41.
        self.assertEqual(
            create_backend("ft710", port="/dev/null")
            .capabilities.audio_gain_boost, 10.0)
        for model in ("ic7300", "ic7300mk2", "ic705", "ic7610", "ic7760"):
            with self.subTest(model=model):
                self.assertEqual(
                    create_backend(model, port="/dev/null")
                    .capabilities.audio_gain_boost, 1.0)


class RadioStateModelMismatchTests(unittest.TestCase):
    def test_default_is_false_and_field_is_tracked(self):
        from radio_state import RadioState
        state = RadioState()
        self.assertFalse(state.model_mismatch)
        state.update(model_mismatch=True)
        self.assertIn("model_mismatch", state._dirty_fields)
        self.assertTrue(state.to_dict()["model_mismatch"])

    def test_sync_result_can_carry_the_field(self):
        from radio_state import RadioState
        state = RadioState.from_sync_result({"model_mismatch": True,
                                           "mode": 1})
        self.assertTrue(state.model_mismatch)
        self.assertEqual(state.mode, 1)


if __name__ == "__main__":
    unittest.main()
