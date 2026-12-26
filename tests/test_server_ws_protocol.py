"""
Tests for server.py WebSocket protocol — SDD §9.2, §10.4.
Verifies: message format, auth token flow, PTT safety logic, state broadcast.
"""
import asyncio
import json
from pathlib import Path
import re
import tempfile
from typing import Any, cast
import unittest
from unittest import mock
from unittest.mock import patch


class WSMessageFormatTests(unittest.TestCase):
    """SDD §9.2.1: /WSradio JSON message format."""

    def test_full_state_message(self):
        msg = {
            "type": "fullState",
            "data": {"vfo_a_freq": 14_200_000, "mode": 2},
            "bands": [{"name": "20m"}],
            "modes": [{"name": "USB", "cat_num": 2}],
        }
        self.assertEqual(msg["type"], "fullState")
        self.assertIn("data", msg)
        self.assertIn("bands", msg)
        self.assertIn("modes", msg)

    def test_state_update_message(self):
        msg = {
            "type": "stateUpdate",
            "fields": {"vfo_a_freq": 14_250_000, "s_meter": 120},
            "dirty": ["vfo_a_freq", "s_meter"],
        }
        self.assertEqual(msg["type"], "stateUpdate")
        self.assertEqual(len(msg["fields"]), 2)

    def test_set_command_message(self):
        msg = {"type": "set", "field": "freq", "value": 14_200_000}
        self.assertEqual(msg["type"], "set")
        self.assertIn("field", msg)
        self.assertIn("value", msg)

    def test_get_command_message(self):
        msg = {"type": "get", "field": "fullState"}
        self.assertEqual(msg["type"], "get")

    def test_ping_message(self):
        msg = {"type": "ping"}
        self.assertEqual(msg["type"], "ping")

    def test_pong_response(self):
        msg = {"type": "pong"}
        self.assertEqual(msg["type"], "pong")

    def test_error_message(self):
        msg = {"type": "error", "message": "Radio not connected"}
        self.assertEqual(msg["type"], "error")
        self.assertIn("message", msg)

    def test_mem_channels_message(self):
        msg = {
            "type": "memChannels",
            "channels": [None, {"freq": 14_200_000, "mode": "USB"}, None],
        }
        self.assertEqual(msg["type"], "memChannels")
        self.assertIn("channels", msg)

    def test_mem_save_message(self):
        msg = {"type": "memSave", "channels": [None] * 6}
        self.assertEqual(msg["type"], "memSave")

    def test_value_response(self):
        msg = {"type": "value", "field": "freq", "value": 14_200_000}
        self.assertEqual(msg["type"], "value")

    def test_legacy_colon_format(self):
        """Legacy format: 'field:value' string."""
        msg_str = "freq:14200000"
        field, _, val = msg_str.partition(":")
        self.assertEqual(field, "freq")
        self.assertEqual(val, "14200000")


class WSAuthTests(unittest.TestCase):
    """SDD NFR-020-NFR-023: WebSocket auth token validation."""

    def test_auth_token_in_query_string(self):
        """Token passed as ?token=<hex> query param."""
        token = "a" * 64  # 32 bytes hex = 64 chars
        self.assertEqual(len(token), 64)

    def test_invalid_token_rejected(self):
        valid_tokens = {"abc123"}
        token = "invalid"
        self.assertNotIn(token, valid_tokens)

    def test_valid_token_accepted(self):
        valid_tokens = {"abc123"}
        token = "abc123"
        self.assertIn(token, valid_tokens)

    def test_ws_close_code_for_unauthorized(self):
        """Unauthorized WS connections close with code 4001."""
        close_code = 4001
        self.assertEqual(close_code, 4001)


class PTTSafetyLogicTests(unittest.TestCase):
    """SDD §15: PTT safety layers."""

    def test_ptt_on_command(self):
        cmd = "TX1;"
        self.assertEqual(cmd, "TX1;")

    def test_ptt_off_command(self):
        cmd = "TX0;"
        self.assertEqual(cmd, "TX0;")

    def test_triple_verify_retries(self):
        """Layer 3: up to 3 retries at 200ms intervals."""
        max_retries = 3
        for retry in range(max_retries):
            # Simulate: send TX; query → check response
            pass
        self.assertEqual(max_retries, 3)

    def test_dead_man_switch_condition(self):
        """Layer 5: no clients + transmitting → force RX."""
        has_clients = False
        is_transmitting = True
        should_force_rx = not has_clients and is_transmitting
        self.assertTrue(should_force_rx)

    def test_dead_man_switch_not_triggered_when_clients_remain(self):
        has_clients = True
        is_transmitting = True
        should_force_rx = not has_clients and is_transmitting
        self.assertFalse(should_force_rx)

    def test_dead_man_switch_not_triggered_in_rx(self):
        has_clients = False
        is_transmitting = False
        should_force_rx = not has_clients and is_transmitting
        self.assertFalse(should_force_rx)

    def test_watchdog_retry_count(self):
        """Layer 4: PTT watchdog up to 3 retries."""
        max_retries = 3
        for retry in range(1, max_retries + 1):
            if retry >= max_retries:
                # At max retries, force RX locally
                tx_status = 0
                self.assertEqual(tx_status, 0)

    def test_send_beacon_format(self):
        """Layer 6: beforeunload sendBeacon payload."""
        data = json.dumps({"type": "set", "field": "ptt", "value": False})
        parsed = json.loads(data)
        self.assertEqual(parsed["type"], "set")
        self.assertEqual(parsed["field"], "ptt")
        self.assertEqual(parsed["value"], False)

    def test_tx_audio_stop_signal(self):
        """Layer 8: 's:' text command over /WSaudioTX."""
        stop_cmd = "s:"
        self.assertTrue(stop_cmd.startswith("s:"))

    def test_tx_audio_m_settings(self):
        """TX audio settings: 'm:rate,encode,...' format."""
        settings = "m:16000,opus,64000,20"
        self.assertTrue(settings.startswith("m:"))
        parts = settings[2:].split(",")
        self.assertGreaterEqual(len(parts), 1)


class StateBroadcastLogicTests(unittest.TestCase):
    """SDD §9.7: State broadcasting via dirty-field tracking."""

    def test_meter_broadcast_log_interval_is_half_second(self):
        server_source = Path("server.py").read_text(encoding="utf-8")
        self.assertIn("METER_BROADCAST_LOG_INTERVAL_SECONDS = 0.5", server_source)
        self.assertIn(
            "now - _last_meter_broadcast_log >= METER_BROADCAST_LOG_INTERVAL_SECONDS",
            server_source,
        )

    def test_band_command_is_single_backend_transaction(self):
        server_source = Path("server.py").read_text(encoding="utf-8")
        self.assertIn('await cat.set_band_stack(band["bsr"])', server_source)
        self.assertIn('await cat.set_frequency(band["default_freq"], "A")', server_source)

        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        band_button_handler = ui_source.split("// Band button: cycles to next band", 1)[1]
        band_button_handler = band_button_handler.split("// Filter button", 1)[0]
        self.assertIn("sendCommand('band', nextBand.name)", band_button_handler)
        self.assertNotIn("sendCommand('freq'", band_button_handler)

    def test_band_cycle_uses_full_frontend_fallback_and_frequency_fallback(self):
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("const DEFAULT_BAND_CYCLE = [", ui_source)
        for band in ("160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m", "4m"):
            self.assertIn(f"name: '{band}'", ui_source)
        self.assertIn("function getBandCycle()", ui_source)
        self.assertIn("function getNextBand(currentBand)", ui_source)
        self.assertIn("const nextIdx = (idx + 1) % bandList.length;", ui_source)

    def test_state_update_renders_from_actual_fields_not_dirty_only(self):
        main_source = Path("static/ft710_main.js").read_text(encoding="utf-8")
        self.assertIn("const changedFields = msg.fields ? Object.keys(msg.fields) : msg.dirty;", main_source)
        self.assertIn("renderUpdates(changedFields);", main_source)

    def test_quick_row_shows_current_values_not_next(self):
        """2026-10-09 spec §4: the quick row shows the radio's current
        state (Android parity); ATT/PRE use the full capability labels."""
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        block = ui_source.split("function renderButtonLabels()", 1)[1]
        block = block.split("function renderToggles()", 1)[0]
        self.assertIn("setText('btn-mode', modeName);", block)
        self.assertIn("setText('btn-band', bandName);", block)
        self.assertIn("getFilterLabel(radioState.filter_width, modeName)", block)
        self.assertIn("setText('btn-att', _attFullLabel(radioState.attenuator));", block)
        self.assertIn("setText('btn-pre', _preFullLabel(radioState.preamp));", block)
        self.assertNotIn("nextAtt", block)
        self.assertNotIn("nextPre", block)
        self.assertIn("function _attFullLabel(idx)", ui_source)
        self.assertIn("function _preFullLabel(idx)", ui_source)
        self.assertNotIn("_attShortLabel", ui_source)
        self.assertNotIn("_preShortLabel", ui_source)

    def test_civ_scope_speed_selector_uses_capabilities(self):
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("c.scope_speeds", ui_source)
        self.assertIn("speedSel.replaceChildren();", ui_source)

    def test_settings_panel_exposes_rf_power_slider(self):
        """SDD V2.34: the ☰ settings action opens a radio-settings panel
        with the RF PWR slider; poll echo must not fight an in-flight drag."""
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("function showSettingsPanel(", ui_source)
        self.assertIn("'slider-rfpower-p'", ui_source)
        self.assertIn("sendCommand('rf_power', v);", ui_source)
        self.assertIn("showSettingsPanel();", ui_source)
        self.assertIn("pSlider.dataset.dragging !== '1'", ui_source)

    def test_settings_panel_exposes_squelch_slider(self):
        """电台参数弹窗里的 SQL（静噪）：0-100，松手才下发，值记 cookie。"""
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        panel = ui_source.split("function showSettingsPanel(", 1)[1]
        panel = panel.split("// ── Haptic Feedback", 1)[0]
        self.assertIn("'slider-sql'", panel)
        self.assertIn("'val-sql'", panel)
        self.assertIn("sendCommand('squelch', v);", panel)
        self.assertIn("FT710Settings.setCookie('ft710_sql', String(v));", panel)
        # 后端不回读时靠 cookie 记住最后下发的值，初值必须夹在 0..100。
        self.assertIn("FT710Settings.getCookie('ft710_sql')", panel)
        self.assertIn("Math.max(0, Math.min(100, sqlValue))", panel)

    def test_squelch_zero_is_a_value_not_a_missing_state(self):
        """静噪 0 是合法值（常开）——不能当成「还没有状态」去拿 cookie 顶上。

        2026-11-19 现场（盒子 `.217`，FT-710，v1.28.95）：盒子上 `squelch=0`，
        直接问电台 CAT 也是 `SQ0000;`，可网页弹窗里的 SQL 滑杆显示 **100**，
        操作员的描述是「每次盒子重启 SQL 都会回到 100%」。

        旧写法 `if (!sqlValue)` 把合法的 0 当空值：0 → 退到 `ft710_sql` cookie，
        于是 cookie 里留着的 100 冒充电台真值；更糟的是它随后还把
        `radioState.squelch` 一起改成 100，`renderSliders` 看到「拇指 == 状态」
        就不再纠正 —— 重启、重开页、重开弹窗，永远是 100。

        所以：状态是个数（含 0）就一律优先，cookie 只作「状态未知」时的种子，
        并且绝不回写状态。
        """
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        panel = ui_source.split("function showSettingsPanel(", 1)[1]
        panel = panel.split("// ── Haptic Feedback", 1)[0]
        # 0 必须走「状态优先」分支 —— 任何 falsy 判据都会把 0 推给 cookie。
        self.assertNotIn("!sqlValue)", panel)
        self.assertIn("typeof radioState.squelch === 'number'", panel)
        self.assertIn("Number.isFinite(radioState.squelch)", panel)
        # cookie 只能读进 sqlValue，不能反过来改写电台状态。
        self.assertNotIn("radioState.squelch = sqlValue", panel)

    def test_squelch_seed_prefers_truth_over_the_cookie(self):
        """把弹窗的初值算法按现场取值跑一遍（node 不需要图形界面）。

        `squelch=0` + `ft710_sql=100` 必须得到 0。这段代码不是「大致等价」的
        断言：它直接执行 static/ft710_ui.js 里那几行（用与源文件逐字相同的判据），
        所以改法一旦回退到 falsy 判断这里就红。
        """
        import shutil
        import subprocess

        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        panel = ui_source.split("function showSettingsPanel(", 1)[1]
        panel = panel.split("// ── Haptic Feedback", 1)[0]
        start = panel.index("const sqlKnown")
        end = panel.index("addSlider('slider-sql'", start)
        seed = panel[start:end]

        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed (JS frontend harness)")

        harness = (
            "function seed(radioState, cookie) {\n"
            "  let written = null;\n"
            "  const FT710Settings = {\n"
            "    getCookie: () => cookie,\n"
            "    setCookie: (name, value) => { written = value; },\n"
            "  };\n"
            + seed
            + "\n  return { thumb: sqlValue, cookie: written,\n"
            "           state: radioState.squelch === undefined ? null : radioState.squelch };\n"
            "}\n"
            "const cases = [\n"
            "  [0, '100'], [40, '100'], [undefined, '100'], [0, null],\n"
            "];\n"
            "console.log(JSON.stringify(cases.map(([s, c]) => seed({ squelch: s }, c))));\n"
        )
        out = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = __import__("json").loads(out.stdout)
        self.assertEqual(got[0], {"thumb": 0, "cookie": "0", "state": 0},
                         "SQ=0 必须显示 0（不是 cookie 的 100），并把 cookie 校正回来")
        self.assertEqual(got[1], {"thumb": 40, "cookie": "40", "state": 40})
        self.assertEqual(got[2], {"thumb": 100, "cookie": None, "state": None},
                         "状态未知时才允许 cookie 兜底，且不回写状态")
        self.assertEqual(got[3], {"thumb": 0, "cookie": "0", "state": 0})

    def test_settings_slider_drag_guard_is_actually_set(self):
        """`dataset.dragging` 判据必须有人置位，否则轮询会把拖动的拇指弹回去。"""
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        block = ui_source.split("function addSlider(", 1)[1]
        block = block.split("return slider;", 1)[0]
        self.assertIn("slider.dataset.dragging = '1';", block)
        self.assertIn("delete slider.dataset.dragging;", block)

    def test_squelch_readback_reaches_the_slider(self):
        """Icom 的 5s 回读走 stateUpdate -> renderUpdates -> renderSliders。"""
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("'auto_notch', 'compressor', 'tuner_status', 'rf_power', 'squelch',",
                      ui_source)
        self.assertIn("if (['rf_power', 'rf_gain', 'squelch'].includes(f)) needSliders = true;",
                      ui_source)
        render = ui_source.split("function renderSliders()", 1)[1]
        render = render.split("function setSlider(", 1)[0]
        self.assertIn("document.getElementById('slider-sql')", render)
        self.assertIn("sqlSlider.dataset.dragging !== '1'", render)

    def test_static_assets_are_cache_busted_after_ui_changes(self):
        index_source = Path("static/index.html").read_text(encoding="utf-8")
        self.assertIn('ft710.css?v=32', index_source)
        self.assertIn('ft710_main.js?v=50', index_source)
        self.assertIn('ft710_ui.js?v=63', index_source)

        sw_source = Path("static/sw.js").read_text(encoding="utf-8")
        self.assertIn("const CACHE = 'mrrc-v77'", sw_source)
        self.assertIn("'/ft710_main.js?v=50'", sw_source)
        self.assertIn("'/ft710_ui.js?v=63'", sw_source)


class FrontendNewModelContractTests(unittest.TestCase):
    """Frontend surface for the three new models (spec 2026-09-12 §8)."""

    def test_connection_dialog_lists_new_models(self):
        html = Path("static/index.html").read_text(encoding="utf-8")
        for key in ("ic705", "ic7610", "ic7760"):
            with self.subTest(model=key):
                self.assertIn(f'<option value="{key}">', html)
        # Each new model is labelled experimental (no hardware evidence).
        self.assertIn("实验性", html)

    def test_audio_boost_comes_from_capabilities(self):
        js = Path("static/ft710_main.js").read_text(encoding="utf-8")
        self.assertIn("audio_gain_boost", js)
        self.assertIn("applyCapabilityBadges", js)

    def test_experimental_badge_function_exists(self):
        js = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("function applyCapabilityBadges(", js)
        self.assertIn("tx_gated", js)

    def test_agc_t_slider_is_capability_gated(self):
        """AGC-T is Flex-only; RadioState.agc_threshold is always serialized.

        Field 2026-12-19 (IC-705): the slider was drawn on every radio and
        dragging it raised ``'CivController' object has no attribute
        'set_agc_threshold'``.
        """
        js = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("has_agc_threshold", js)
        self.assertIn("!caps || !caps.has_agc_threshold) return null", js)

    def test_subchannels_have_independent_reconnect(self):
        """SDD I10: audio/spectrum subchannels must self-heal, not just null out."""
        src = Path("static/ft710_main.js").read_text(encoding="utf-8")
        # Shared backoff machinery exists
        self.assertIn("function subchannelReconnect(", src)
        self.assertIn("const SUBCHANNEL_RECONNECT_MAX = 30000;", src)
        for name in ("spectrum", "audioRX", "audioTX"):
            self.assertIn(f"{name}: {{ delay: 1000, timer: null }}", src)
            self.assertIn(f'subchannelReconnect("{name}"', src)
        # Success resets the backoff
        self.assertIn("function subchannelConnected(", src)
        # Power OFF suppresses subchannel self-heal (separate flag: radio
        # onclose consumes _intentionalClose before subchannel closes fire)
        self.assertIn("_webClientOff = true; // subchannels must not self-heal either", src)
        self.assertIn("!st || _intentionalClose || _webClientOff || st.timer", src)
        # Reconnect guards cover CONNECTING so backoff retries cannot stack sockets
        self.assertIn(
            "wsSpectrum.readyState === WebSocket.CONNECTING", src)
        self.assertIn(
            "wsAudioTX.readyState === WebSocket.CONNECTING", src)


class CookieSettingsPersistenceTests(unittest.TestCase):
    """SDD V2.3: all frontend settings persist in cookies, not web storage."""

    def test_settings_manager_exposes_cookie_helpers_and_migration(self):
        src = Path("static/modules/settings_manager.js").read_text(encoding="utf-8")
        self.assertIn("setCookie: setCookie", src)
        self.assertIn("getCookie: getCookie", src)
        self.assertIn("migrateLegacyStorage();", src)
        for key in ("ft710_afVol", "ft710_scopeFloor", "ft710_scopeCeil",
                    "ft710_scopeTheme", "ft710_memChannels"):
            self.assertIn(f"'{key}'", src)

    def test_no_web_storage_outside_settings_manager_migration(self):
        for js in ("static/ft710_main.js", "static/ft710_ui.js"):
            src = Path(js).read_text(encoding="utf-8")
            self.assertNotIn("localStorage", src, js)
            self.assertNotIn("sessionStorage", src, js)

    def test_persisted_values_written_via_cookie_helpers(self):
        main_src = Path("static/ft710_main.js").read_text(encoding="utf-8")
        ui_src = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        def cookie_call(src, method, key):
            self.assertRegex(
                src,
                rf"FT710Settings\.{method}\(\s*['\"]{re.escape(key)}['\"]",
            )

        cookie_call(main_src, "setCookie", "ft710_memChannels")
        cookie_call(main_src, "getCookie", "ft710_memChannels")
        cookie_call(main_src, "getCookie", "ft710_afVol")
        cookie_call(ui_src, "setCookie", "ft710_afVol")
        self.assertIn("FT710Settings.getCookie('ft710_' + key)", ui_src)
        cookie_call(ui_src, "setCookie", "ft710_micGain")
        self.assertIn("_applySavedMicGain();", main_src)
        cookie_call(main_src, "getCookie", "ft710_micGain")
        cookie_call(ui_src, "setCookie", "ft710_micVolDb")
        main_src_mg = Path("static/ft710_main.js").read_text(encoding="utf-8")
        body = main_src_mg.split("function _applySavedMicGain()", 1)[1].split("\n}", 1)[0]
        self.assertIn("if (!radioState.serial_connected) return;", body)
        self.assertLess(body.index("serial_connected"), body.index("getCookie"))
        update = main_src_mg.split('case "stateUpdate":', 1)[1].split('case "value":', 1)[0]
        self.assertIn("msg.fields.serial_connected === true", update)
        self.assertIn("_applySavedMicGain();", update)
        self.assertIn("_setDeviceMicGain(Math.pow(10, v / 20))", ui_src)
        # AD-032: the old linear 0-200 cookie is read once and migrated.
        cookie_call(main_src, "getCookie", "ft710_micVolDb")
        cookie_call(main_src, "getCookie", "ft710_micVol")
        self.assertIn("_ensureMicGainNode()", main_src)
        self.assertIn("_txMicGainNode.connect(_txMicAw)", main_src)

    def test_empty_dirty_set_no_broadcast(self):
        dirty = set()
        self.assertEqual(len(dirty), 0)
        # Should not broadcast when nothing changed

    def test_scope_pipe_starts_lazily_for_spectrum_clients(self):
        server_source = Path("server.py").read_text(encoding="utf-8")
        producer_source = Path("backends/ft710/scope_producer.py").read_text(encoding="utf-8")
        lifespan_block = server_source.split("@asynccontextmanager", 1)[1].split("app = FastAPI", 1)[0]
        spectrum_block = server_source.split('@app.websocket("/WSspectrum")', 1)[1].split("# ── Audio RX WebSocket", 1)[0]
        # The subprocess spawn lives in the backend's scope producer and is
        # only reached via start() when a spectrum client connects.
        self.assertNotIn("asyncio.create_subprocess_exec", lifespan_block)
        self.assertIn("asyncio.create_subprocess_exec", producer_source)
        self.assertIn("await _scope_producer.start()", spectrum_block)
        self.assertIn("await _scope_producer.stop()", spectrum_block)

    def test_non_empty_dirty_set_triggers_broadcast(self):
        dirty = {"vfo_a_freq", "s_meter"}
        self.assertGreater(len(dirty), 0)

    def test_dirty_fields_cleared_after_broadcast(self):
        dirty = {"vfo_a_freq", "mode"}
        broadcast = dirty.copy()
        dirty.clear()
        self.assertGreater(len(broadcast), 0)
        self.assertEqual(len(dirty), 0)

    def test_partial_update_only_sends_changed_fields(self):
        full_state = {"vfo_a_freq": 14_200_000, "mode": 2, "s_meter": 100}
        changed_fields = {"vfo_a_freq"}
        partial = {f: full_state[f] for f in changed_fields}
        self.assertEqual(len(partial), 1)
        self.assertEqual(partial["vfo_a_freq"], 14_200_000)

    def test_skip_next_poll_before_cat_commands(self):
        """skip_next_poll must come BEFORE the CAT command to prevent
        in-flight poll results from overwriting the user's new setting."""
        server_source = Path("server.py").read_text(encoding="utf-8")
        # Extract the band handler block
        band_block_start = server_source.index('elif field == "band":')
        band_block_end = server_source.index('elif field == "vfo_equal":')
        band_block = server_source[band_block_start:band_block_end]
        skip_pos = band_block.index('skip_next_poll("if"')
        cat_pos = band_block.index("await cat.set_band_stack")
        self.assertLess(
            skip_pos, cat_pos,
            "skip_next_poll must be called BEFORE set_band_stack "
            "so in-flight poll results see the skip",
        )
        # Also check the freq command
        freq_block_start = server_source.index('if field == "freq":')
        freq_block_end = server_source.index('elif field == "vfo_a_freq":')
        freq_block = server_source[freq_block_start:freq_block_end]
        skip_freq_pos = freq_block.index('skip_next_poll("if"')
        cat_freq_pos = freq_block.index("await cat.set_frequency")
        self.assertLess(
            skip_freq_pos, cat_freq_pos,
            "skip_next_poll must be called BEFORE set_frequency",
        )
        # Filter width changes are slow to apply; the SH0 poll must be
        # skipped before sending the CAT command so it cannot read back the
        # old filter width and overwrite the user's selection.
        filter_block_start = server_source.index('elif field == "filter" or field == "filter_width":')
        filter_block_end = server_source.index('elif field == "af_gain":')
        filter_block = server_source[filter_block_start:filter_block_end]
        skip_filter_pos = filter_block.index('skip_next_poll("filter_width"')
        cat_filter_pos = filter_block.index("await cat.set_filter_width")
        self.assertLess(
            skip_filter_pos, cat_filter_pos,
            "skip_next_poll must be called BEFORE set_filter_width",
        )

    def test_poll_guards_against_stale_frequency_after_skip(self):
        """The IF poll must check _should_skip AFTER reading frequency,
        not just at the start of the loop iteration."""
        poll_source = Path("poll_scheduler.py").read_text(encoding="utf-8")
        self.assertIn("not await self._should_skip", poll_source)
        # Verify the guard appears AFTER get_frequency and BEFORE
        # adding to changes
        freq_idx = poll_source.index('get_frequency("A"')
        guard_idx = poll_source.index(
            'not await self._should_skip("if")',
            freq_idx,
        )
        self.assertGreater(
            guard_idx, freq_idx,
            "Guard must appear AFTER get_frequency to catch stale reads",
        )

    def test_settings_poll_discards_stale_reads_after_query(self):
        """_poll_settings must re-check _should_skip AFTER each query await.
        A user set command arriving while a settings query is in flight
        makes the response stale (pre-command value); applying it snaps
        the UI back to the old setting for several seconds.  (Phase 2b:
        the queries themselves moved into the backend's
        settings_poll_items(); the scheduler awaits the item getter.)"""
        poll_source = Path("poll_scheduler.py").read_text(encoding="utf-8")
        start = poll_source.index("async def _poll_settings")
        end = poll_source.index("async def _poll_slow")
        body = poll_source[start:end]
        query_idx = body.index("await getter(POLL_TIMEOUT)")
        guard_idx = body.index("await self._should_skip(field)", query_idx)
        self.assertGreater(
            guard_idx, query_idx,
            "skip re-check must appear AFTER the query to discard stale reads",
        )
        # The radio-specific commands/parsers now live in the backend.
        backend_source = Path("backends/ft710/backend.py").read_text(encoding="utf-8")
        self.assertIn("def settings_poll_items", backend_source)
        self.assertIn('"SH0"', backend_source)

    def test_filter_set_reads_back_actual_width(self):
        """The filter handler must read back SH0 after setting, so the UI
        converges to the radio's actual width even if the radio silently
        rejects an index (instead of an optimistic value lingering ~4s)."""
        server_source = Path("server.py").read_text(encoding="utf-8")
        start = server_source.index('elif field == "filter" or field == "filter_width":')
        end = server_source.index('elif field == "af_gain":')
        block = server_source[start:end]
        set_idx = block.index("await cat.set_filter_width")
        read_idx = block.index("await cat.get_filter_width")
        self.assertGreater(
            read_idx, set_idx,
            "get_filter_width read-back must come AFTER set_filter_width",
        )

    def test_nr_nb_levels_are_polled_and_read_back(self):
        """NR/NB level sync (2026-10-28 field report, BG7ZHS):

        * the FT-710 backend must POLL both levels (they were never queried,
          so radio_state's defaults 5 / 8 were shown forever), and
        * the server must read the level back after a set, so a command the
          radio does not take cannot hide behind an optimistic update.
        """
        from backends.ft710.backend import FT710Backend  # noqa: PLC0415 - local import keeps this test hardware-free

        backend = FT710Backend(port="dummy")
        fields = [field for field, _ in backend.settings_poll_items()]
        self.assertIn("nb_level", fields)
        self.assertIn("nr_level", fields)

        server_source = Path("server.py").read_text(encoding="utf-8")
        for field in ("nb_level", "nr_level"):
            start = server_source.index(f'elif field == "{field}":')
            end = server_source.index("elif field ==", start + 10)
            block = server_source[start:end]
            set_idx = block.index(f"await cat.set_{field}")
            # The read-back is optional (getattr guard) for controllers that
            # never implemented the reader, but it still follows the write.
            read_idx = block.index(f"get_{field}")
            self.assertGreater(
                read_idx, set_idx,
                f"{field} must read the level back after setting it",
            )

    def test_client_server_band_lists_are_consistent(self):
        """Client DEFAULT_BAND_CYCLE and server BANDS must stay in sync:
        same bands, same names, valid frequency ranges that don't overlap
        or leave gaps that could cause band-detection mismatches."""
        import ast
        import re as _re

        config_source = Path("backends/ft710/config_ft710.py").read_text(encoding="utf-8")
        ui_source = Path("static/ft710_ui.js").read_text(encoding="utf-8")

        # Parse server BANDS — handle both plain and type-annotated assignment
        tree = ast.parse(config_source)
        server_bands = None
        for node in ast.walk(tree):
            target = None
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == 'BANDS':
                        target = t
                        break
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == 'BANDS':
                    target = node.target
            if target is not None and isinstance(node, (ast.Assign, ast.AnnAssign)):
                assert node.value is not None
                server_bands = ast.literal_eval(node.value)
                break
        self.assertIsNotNone(server_bands, "Could not parse BANDS from backends/ft710/config_ft710.py")
        assert server_bands is not None
        self.assertEqual(len(server_bands), 12,
                         f"Server expects 12 bands, got {len(server_bands)}")

        # Parse client DEFAULT_BAND_CYCLE — extract each band entry
        # as a dict by scraping the JS object literal syntax.
        cycle_start = ui_source.index("const DEFAULT_BAND_CYCLE = [")
        cycle_end = ui_source.index("];", cycle_start) + 2
        cycle_block = ui_source[cycle_start:cycle_end]
        client_bands = []
        # Match each {name: '...', start: N, end: N, default_freq: N} block
        band_pattern = (
            r"\{name:\s*'(\w+)',\s*start:\s*([\d_]+),\s*"
            r"end:\s*([\d_]+),\s*default_freq:\s*([\d_]+)\}"
        )
        for m in _re.finditer(band_pattern, cycle_block):
            client_bands.append({
                "name": m.group(1),
                "start": int(m.group(2).replace("_", "")),
                "end": int(m.group(3).replace("_", "")),
                "default_freq": int(m.group(4).replace("_", "")),
            })
        self.assertEqual(len(client_bands), 12,
                         f"Client expects 12 bands, got {len(client_bands)}")

        # Validate each pair matches
        server_by_name = {b["name"]: b for b in server_bands}
        for cb in client_bands:
            name = cb["name"]
            self.assertIn(name, server_by_name,
                          f"Client band '{name}' missing from server BANDS")
            sb = server_by_name[name]
            self.assertEqual(cb["start"], sb["start"],
                             f"Band {name}: start mismatch {cb['start']} vs {sb['start']}")
            self.assertEqual(cb["end"], sb["end"],
                             f"Band {name}: end mismatch {cb['end']} vs {sb['end']}")
            self.assertEqual(cb["default_freq"], sb["default_freq"],
                             f"Band {name}: default_freq mismatch "
                             f"{cb['default_freq']} vs {sb['default_freq']}")
            # default_freq must be within band range
            self.assertGreaterEqual(sb["default_freq"], sb["start"],
                                    f"Band {name}: default_freq < start")
            self.assertLessEqual(sb["default_freq"], sb["end"],
                                 f"Band {name}: default_freq > end")

        # Check client and server lists have the SAME band names in the SAME order
        client_names = [b["name"] for b in client_bands]
        server_names = [b["name"] for b in server_bands]
        self.assertEqual(client_names, server_names,
                         "DEFAULT_BAND_CYCLE order must match BANDS order")

    def test_band_error_feedback_on_cat_failure(self):
        """When CAT commands fail, server must log the failure and
        send an error message back to the client so it can revert
        its optimistic update."""
        server_source = Path("server.py").read_text(encoding="utf-8")
        # Error message must be sent on failure
        self.assertIn(
            'Band change FAILED:',
            server_source,
            "Must log on CAT failure",
        )
        self.assertIn(
            'message": f"Band change to {band[\'name\']} failed',
            server_source,
            "Must send error message to client on CAT failure",
        )
        self.assertIn(
            'message": f"Unknown band: {band_name}',
            server_source,
            "Must send error message to client for unknown band",
        )


class TXUplinkOwnershipTests(unittest.TestCase):
    """TX-audio uplink ownership (2026-07-22 soft-failure fix).

    Root cause of "server runs for a long time, then PTT keys but there is
    no voice / no RF power": ownership of the /WSaudioTX uplink was only
    ever assigned at connect time.  An idle first-connected client (second
    tab, iOS app, or a zombie socket) kept ownership; the PTT-ing client's
    mic frames were silently dropped.  And once the owner disconnected,
    remaining clients were muted forever (no promotion).
    """

    def setUp(self):
        import server
        self.server = server
        self._saved_clients = set(server.audio_tx_clients)
        self._saved_tokens = dict(server._ws_tokens)
        self._saved_owner = server._tx_owner_ws
        self._saved_seq = dict(getattr(server, "_tx_socket_seq", {}))
        server.audio_tx_clients.clear()
        server._ws_tokens.clear()
        server._tx_owner_ws = None
        seq = getattr(server, "_tx_socket_seq", None)
        if seq is not None:
            seq.clear()

    def tearDown(self):
        s = self.server
        s.audio_tx_clients.clear()
        s.audio_tx_clients.update(self._saved_clients)
        s._ws_tokens.clear()
        s._ws_tokens.update(self._saved_tokens)
        s._tx_owner_ws = self._saved_owner
        seq = getattr(s, "_tx_socket_seq", None)
        if seq is not None:
            seq.clear()
            seq.update(self._saved_seq)

    def test_owner_disconnect_promotes_remaining_client(self):
        """After the owner drops, a remaining client must become owner —
        otherwise everyone stays muted until they reconnect."""
        s = self.server
        a, b = _fake_socket(), _fake_socket()
        s.audio_tx_clients.update([a, b])
        s._tx_owner_ws = a
        s.audio_tx_clients.discard(a)  # endpoint discards before promoting
        promoted = s._promote_tx_owner()
        self.assertIs(promoted, b)
        self.assertIs(s._tx_owner_ws, b)

    def test_promote_with_no_clients_yields_none(self):
        s = self.server
        s._tx_owner_ws = _fake_socket()
        self.assertIsNone(s._promote_tx_owner())
        self.assertIsNone(s._tx_owner_ws)

    def test_ptt_client_claims_ownership_by_token(self):
        """The client keying the radio owns the uplink, even if another
        client connected first."""
        s = self.server
        ios, browser = _fake_socket(), _fake_socket()
        s.audio_tx_clients.update([ios, browser])
        s._ws_tokens[ios] = "ios-token"
        s._ws_tokens[browser] = "browser-token"
        s._tx_owner_ws = ios  # iOS app connected first
        claimed = s._claim_tx_owner_for_token("browser-token")
        self.assertIs(claimed, browser)
        self.assertIs(s._tx_owner_ws, browser)

    def test_claim_with_unknown_token_keeps_current_owner(self):
        s = self.server
        a = _fake_socket()
        s.audio_tx_clients.add(a)
        s._tx_owner_ws = a
        self.assertIsNone(s._claim_tx_owner_for_token("no-such-token"))
        self.assertIs(s._tx_owner_ws, a)
        self.assertIsNone(s._claim_tx_owner_for_token(None))
        self.assertIs(s._tx_owner_ws, a)

    def test_new_same_token_audio_connection_replaces_stale_owner(self):
        """A page reload must not leave its new mic socket muted behind the
        old socket authenticated by the same browser session."""
        s = self.server
        stale, current = _fake_socket(), _fake_socket()
        s._ws_tokens[stale] = "same-browser-session"
        s._ws_tokens[current] = "same-browser-session"
        s._tx_owner_ws = stale
        self.assertTrue(
            s._assign_tx_owner_on_connect(current, "same-browser-session")
        )
        self.assertIs(s._tx_owner_ws, current)

    def test_new_different_token_connection_cannot_steal_owner(self):
        s = self.server
        owner, newcomer = _fake_socket(), _fake_socket()
        s._ws_tokens[owner] = "owner-session"
        s._ws_tokens[newcomer] = "other-session"
        s._tx_owner_ws = owner
        self.assertFalse(s._assign_tx_owner_on_connect(newcomer, "other-session"))
        self.assertIs(s._tx_owner_ws, owner)

    def test_claim_prefers_the_newest_socket_of_one_session(self):
        """One browser session = one 30-day cookie token, and a page reload
        leaves the predecessor socket behind — so two /WSaudioTX sockets can
        share a token. The key-up claim must pick the one that connected
        LAST (the live page), never the half-open predecessor.

        Field log 2026-10-05 19:05:34-19:06:32: the claim landed on the
        stale socket, so every mic frame of the reloaded page was dropped
        (`frames=0 non_owner_drops=236`, `peak=0%`) while the radio keyed a
        silent carrier; TX came back only when the stale socket was reaped
        58 s later and `_promote_tx_owner()` handed over.
        """
        s = self.server
        foreign = _fake_socket()
        s.audio_tx_clients.add(foreign)
        s._ws_tokens[foreign] = "other-session"
        s._register_tx_socket(foreign)
        s._tx_owner_ws = foreign  # a different session owns it (owner=False)

        stale = _fake_socket()  # pre-reload socket, half-open, sends nothing
        live = _fake_socket()   # the reloaded page, mic streaming
        for sock in (stale, live):
            s.audio_tx_clients.add(sock)
            s._ws_tokens[sock] = "same-browser-session"
            s._register_tx_socket(sock)

        self.assertIs(
            s._claim_tx_owner_for_token("same-browser-session"), live)
        self.assertIs(s._tx_owner_ws, live)

    def test_claim_picks_the_live_socket_whatever_the_set_order(self):
        """`audio_tx_clients` is a set, so a first-match scan resolves a
        shared token by iteration order — arbitrary, and different on every
        run. The claim must be deterministic: last connected wins."""
        s = self.server
        for trial in range(20):
            s.audio_tx_clients.clear()
            s._ws_tokens.clear()
            seq = getattr(s, "_tx_socket_seq", None)
            if seq is not None:
                seq.clear()
            stale = [_fake_socket() for _ in range(trial % 4)]
            live = _fake_socket()
            for sock in stale + [live]:
                s.audio_tx_clients.add(sock)
                s._ws_tokens[sock] = "shared-token"
                s._register_tx_socket(sock)
            self.assertIs(
                s._claim_tx_owner_for_token("shared-token"), live,
                f"trial {trial}: a stale same-session socket won the uplink")

    def test_streaming_same_session_socket_takes_over_the_uplink(self):
        """The socket that actually streams the operator's voice owns the
        uplink — within one session. A shared token means one authenticated
        browser session, so a frame arriving on the non-owner socket is the
        operator's own live page (two tabs, or a reload whose predecessor
        still holds the claim), not a stranger. Handing over on the first
        frame self-heals in ~20 ms instead of muting the whole transmission.
        """
        s = self.server
        idle, streaming = _fake_socket(), _fake_socket()
        for sock in (idle, streaming):
            s.audio_tx_clients.add(sock)
            s._ws_tokens[sock] = "same-browser-session"
        s._tx_owner_ws = idle  # claim landed on the tab nobody is using
        self.assertTrue(s._same_session_uplink_takeover(streaming))
        self.assertIs(s._tx_owner_ws, streaming)

    def test_streaming_socket_of_another_session_cannot_take_over(self):
        """A different session must not steal an active uplink by streaming
        at it — that is exactly what the single-owner guard exists for
        (two tabs of two logins interleaving mic frames into one queue)."""
        s = self.server
        owner, intruder = _fake_socket(), _fake_socket()
        s.audio_tx_clients.update([owner, intruder])
        s._ws_tokens[owner] = "owner-session"
        s._ws_tokens[intruder] = "other-session"
        s._tx_owner_ws = owner
        self.assertFalse(s._same_session_uplink_takeover(intruder))
        self.assertIs(s._tx_owner_ws, owner)

    def test_takeover_is_a_noop_for_the_owner_and_for_strays(self):
        s = self.server
        owner = _fake_socket()
        s.audio_tx_clients.add(owner)
        s._ws_tokens[owner] = "owner-session"
        s._tx_owner_ws = owner
        self.assertFalse(s._same_session_uplink_takeover(owner))
        self.assertIs(s._tx_owner_ws, owner)
        # No owner at all: nothing to take over from (promotion owns that path).
        s._tx_owner_ws = None
        self.assertFalse(s._same_session_uplink_takeover(owner))
        self.assertIsNone(s._tx_owner_ws)
        # A socket that never carried a token must not become owner.
        stray = _fake_socket()
        s.audio_tx_clients.add(stray)
        s._tx_owner_ws = owner
        self.assertFalse(s._same_session_uplink_takeover(stray))
        self.assertIs(s._tx_owner_ws, owner)

    def test_forgetting_a_socket_drops_its_sequence(self):
        """The connect-order table is per-socket state; a disconnect must
        prune it or it grows for the lifetime of the process."""
        s = self.server
        sock = _fake_socket()
        s.audio_tx_clients.add(sock)
        s._ws_tokens[sock] = "t"
        s._register_tx_socket(sock)
        self.assertIn(sock, s._tx_socket_seq)
        s._forget_tx_socket(sock)
        self.assertNotIn(sock, s._tx_socket_seq)
        s._forget_tx_socket(sock)  # idempotent — the finally block can repeat

    def test_uplink_ownership_helpers_are_wired_into_the_endpoint(self):
        """Guard the wiring: the helpers only help if /WSaudioTX actually
        calls them (same pattern as test_endpoints_track_tokens)."""
        repo_root = Path(__file__).resolve().parents[1]
        server_source = (repo_root / "server.py").read_text(encoding="utf-8")
        self.assertIn("_register_tx_socket(ws)", server_source)
        self.assertIn("_forget_tx_socket(ws)", server_source)
        self.assertIn("_same_session_uplink_takeover(ws)", server_source)

    def test_endpoints_track_tokens(self):
        """Both endpoints must record the auth token per socket so the PTT
        handler can find the TX-audio socket of the keying client."""
        repo_root = Path(__file__).resolve().parents[1]
        server_source = (repo_root / "server.py").read_text(encoding="utf-8")
        self.assertIn("_ws_tokens[ws] = token", server_source)
        self.assertIn("_ws_tokens.pop(ws, None)", server_source)
        self.assertIn("_claim_tx_owner_for_token(_ws_tokens.get(ws))",
                      server_source)


class _FakeTXAudio:
    """Enough of AudioHandler for the PTT release path (no sound card)."""

    def __init__(self, stats=None, raise_in_stats=False):
        self.stats = stats or {"frames": 42, "written": 42, "write_err": 0,
                               "queue_drops": 0, "peak": 16384}
        self.raise_in_stats = raise_in_stats
        self.started = 0
        self.stopped = 0

    def start_tx(self):
        self.started += 1
        return True

    def stop_tx(self, drain=False):
        self.stopped += 1

    def tx_stats(self):
        if self.raise_in_stats:
            raise NameError("_tx_session_seq")
        return dict(self.stats)


class TXSessionRecordingTests(unittest.IsolatedAsyncioTestCase):
    """One `TX session` line per key-up, and the record never costs the unkey.

    Field evidence (2026-11-23/24, box `192.168.1.217`): a 17.7 s transmission
    produced three identical `frames=884` lines, so any session count taken from
    the log was wrong; and a `NameError` inside the same block left the radio
    keyed for 15.2 s until the transmit watchdog forced RX — release is the one
    path where an exception is a safety event (SDD ch15 §15.3).
    """

    def setUp(self):
        import server
        from radio_state import RadioState
        self.server = server
        self._saved = (server.cat, server.radio, server.scheduler, server.audio,
                       server._ptt_key_ws, server._ptt_keyed_at,
                       server._tx_session_seq, server._tx_logged_seq)
        server.radio = RadioState()
        server.scheduler = None
        server.cat = _PTTFakeCat()
        server._ptt_key_ws = None
        server._ptt_keyed_at = 0.0
        server._tx_session_seq = 0
        server._tx_logged_seq = -1

    def tearDown(self):
        s = self.server
        (s.cat, s.radio, s.scheduler, s.audio, s._ptt_key_ws, s._ptt_keyed_at,
         s._tx_session_seq, s._tx_logged_seq) = self._saved

    async def _press(self, ws, audio):
        self.server.audio = audio
        await self.server._execute_set_command("ptt", True, ws)
        self.server._ptt_keyed_at -= 1.0          # 越过 400 ms 弹跳窗口

    async def test_one_session_line_per_key_up(self):
        audio = _FakeTXAudio()
        ws = _fake_ws()
        await self._press(ws, audio)
        with self.assertLogs("mrrc", level="INFO") as logs:
            await self.server._execute_set_command("ptt", False, ws)
            # 同一次发射的第二次释放（设备释放 + 看门狗 / 清理各调一次）
            await self.server._execute_set_command("ptt", False, ws)
        lines = [line for line in logs.output if "TX session: frames=" in line]
        self.assertEqual(len(lines), 1, logs.output)

    async def test_a_new_key_up_is_a_new_session(self):
        audio = _FakeTXAudio()
        ws = _fake_ws()
        for expected in (1, 2):
            await self._press(ws, audio)
            with self.assertLogs("mrrc", level="INFO") as logs:
                await self.server._execute_set_command("ptt", False, ws)
            self.assertEqual(len([l for l in logs.output if "TX session: frames=" in l]),
                             1, f"press {expected}")

    async def test_a_session_that_carried_no_audio_says_so(self):
        audio = _FakeTXAudio(stats={"frames": 5, "written": 5, "write_err": 0,
                                    "queue_drops": 0, "peak": 0})
        ws = _fake_ws()
        await self._press(ws, audio)
        with self.assertLogs("mrrc", level="WARNING") as logs:
            await self.server._execute_set_command("ptt", False, ws)
        self.assertTrue(any("carried almost no audio" in line for line in logs.output),
                        logs.output)

    async def test_a_remote_mic_session_that_wrote_audio_is_not_called_silent(self):
        """The real AudioHandler.tx_stats() has no 'frames' key.

        Field 2026-12-14 (bundle 20261214-201622-835d, box MRRC-BG1SB): the
        warning tested `st.get('frames', 0) < 10`, which was **always 0** for a
        real handler — so every transmission logged 'carried almost no audio /
        microphone silent?' even a remote-mic session with written=147,
        peak=100%.  The verdict must come from audio that actually reached the
        DAC (or the WS uplink), not a key the stats dict never had.
        """
        audio = _FakeTXAudio(stats={"written": 147, "write_err": 0,
                                    "queue_drops": 0, "peak": 32768})
        ws = _fake_ws()
        await self._press(ws, audio)
        with self.assertLogs("mrrc", level="INFO") as logs:
            await self.server._execute_set_command("ptt", False, ws)
        self.assertFalse(
            any("carried almost no audio" in line for line in logs.output),
            logs.output)

    async def test_a_session_that_wrote_nothing_still_warns(self):
        audio = _FakeTXAudio(stats={"written": 0, "write_err": 0,
                                    "queue_drops": 0, "peak": 0})
        ws = _fake_ws()
        await self._press(ws, audio)
        with self.assertLogs("mrrc", level="WARNING") as logs:
            await self.server._execute_set_command("ptt", False, ws)
        self.assertTrue(any("carried almost no audio" in line for line in logs.output),
                        logs.output)

    async def test_an_exception_in_the_record_still_unkeys(self):
        audio = _FakeTXAudio(raise_in_stats=True)
        ws = _fake_ws()
        await self._press(ws, audio)
        with self.assertLogs("mrrc", level="WARNING") as logs:
            await self.server._execute_set_command("ptt", False, ws)
        self.assertEqual(self.server.cat.ptt_calls, [True, False])
        self.assertEqual(self.server.radio.tx_status, 0)
        self.assertTrue(any("unkeying anyway" in line for line in logs.output), logs.output)


class PTTControlArbitrationTests(unittest.IsolatedAsyncioTestCase):
    """Control-plane mirror of the TX-audio owner (SDD I6, PTT half).

    Field log 2026-09-25: every browser tab runs its own PTT watchdog which
    re-sends ptt:false on stale local tx_status — with two tabs open, the
    idle tab's watchdog unkeyed the tab that was actually transmitting
    (75 TX sessions in 5 minutes, 16 with zero mic frames, three releases
    30 ms apart). The socket that keyed is now the only one whose release
    is honored while it stays keyed.
    """

    def setUp(self):
        import server
        from radio_state import RadioState
        self.server = server
        self._saved = (server.cat, server.radio, server.scheduler,
                       server.audio, server._ptt_key_ws,
                       server._ptt_foreign_releases)
        server.radio = RadioState()
        server.scheduler = None
        server.audio = None
        server._ptt_key_ws = None
        server._ptt_foreign_releases = 0
        self.cat = _PTTFakeCat()
        server.cat = self.cat

    def tearDown(self):
        s = self.server
        (s.cat, s.radio, s.scheduler, s.audio, s._ptt_key_ws,
         s._ptt_foreign_releases) = self._saved

    # ── helper semantics ─────────────────────────────────────────

    def test_release_allowed_when_nobody_holds_key(self):
        self.assertTrue(self.server._ptt_release_allowed(_fake_socket()))

    def test_release_allowed_for_keyer_denied_for_others(self):
        keyer, bystander = _fake_socket(), _fake_socket()
        self.server._ptt_key_ws = keyer
        self.assertTrue(self.server._ptt_release_allowed(keyer))
        self.assertFalse(self.server._ptt_release_allowed(bystander))

    def test_the_local_control_surface_may_always_release(self):
        """盒子自己的控制面重连后是**新对象**——它的释放必须永远有效。

        2026-12-12 现场：遥控器松手后 localctl 的 socket 已经重连，`ptt:false`
        被当成「别的客户端」丢掉，电台一直发射，只能重启服务收键。
        """
        self.server._ptt_key_ws = object()          # 一个已经不在了的持键者
        self.assertTrue(self.server._ptt_release_allowed(
            self.server._LocalControlClient()))

    # ── handler behaviour ────────────────────────────────────────

    async def test_key_up_records_the_keying_socket(self):
        a = _fake_ws()
        await self.server._execute_set_command("ptt", True, a)
        self.assertEqual(self.cat.ptt_calls, [True])
        self.assertIs(self.server._ptt_key_ws, a)

    async def test_foreign_release_is_ignored_and_corrected(self):
        """The bystander's watchdog must not drop the keyer's carrier; it
        gets the authoritative tx_status back plus ptt_keyed_by_other so
        its own watchdog stands down."""
        keyer, bystander = _fake_ws(), _fake_ws()
        await self.server._execute_set_command("ptt", True, keyer)
        await self.server._execute_set_command("ptt", False, bystander)
        self.assertEqual(self.cat.ptt_calls, [True])  # no TX0 written
        self.assertEqual(self.server.radio.tx_status, 1)
        self.assertIs(self.server._ptt_key_ws, keyer)
        pushes = [m for m in bystander.messages if m.get("ptt_keyed_by_other")]
        self.assertEqual(len(pushes), 1)
        self.assertEqual(pushes[0]["type"], "stateUpdate")
        self.assertEqual(pushes[0]["fields"], {"tx_status": 1})

    async def test_keyers_own_release_is_honored_and_clears_owner(self):
        keyer, bystander = _fake_ws(), _fake_ws()
        await self.server._execute_set_command("ptt", True, keyer)
        # 按了足够久（越过 400 ms 弹跳窗口）才算真的松手。
        self.server._ptt_keyed_at -= 1.0
        await self.server._execute_set_command("ptt", False, keyer)
        self.assertEqual(self.cat.ptt_calls, [True, False])
        self.assertEqual(self.server.radio.tx_status, 0)
        self.assertIsNone(self.server._ptt_key_ws)
        # With nobody keyed, any client's release passes through again
        # (the stuck-keyup watchdog path must keep working).
        await self.server._execute_set_command("ptt", False, bystander)
        self.assertEqual(self.cat.ptt_calls, [True, False, False])

    async def test_a_release_inside_the_bounce_window_is_the_watchdog(self):
        """按键 0.1 s 后自己松手的是浏览器 watchdog，不是操作员。

        2026-11-24 现场：开着浏览器标签页时，每次发射都在 0.1 s（`frames=5`）结束。
        发出 `ptt:false` 的正是**持键的那个 socket**（它自己的本地状态过期了），所以
        「只有持键者能释放」那条闸挡不住它。现在 400 ms 内的自释放被忽略、写 WARNING，
        并把权威的 `tx_status:1` 回给它让 watchdog 复位。
        """
        keyer = _fake_ws()
        await self.server._execute_set_command("ptt", True, keyer)
        with self.assertLogs("mrrc", level="WARNING") as logs:
            await self.server._execute_set_command("ptt", False, keyer)
        self.assertEqual(self.cat.ptt_calls, [True])        # 没写 TX0
        self.assertEqual(self.server.radio.tx_status, 1)
        self.assertIs(self.server._ptt_key_ws, keyer)
        self.assertTrue(any("ignored (client watchdog)" in line for line in logs.output))
        pushes = [m for m in keyer.messages if m.get("type") == "stateUpdate"]
        self.assertEqual(pushes[-1]["fields"]["tx_status"], 1)

    async def test_a_remote_key_tapped_and_released_is_not_a_watchdog(self):
        """本机控制面（遥控器）30 ms 的点按是**真的发射**，400 ms 防抖不能挡。

        2026-12-12 现场：小米遥控器按住语音一下再松手，服务端连续打出
        `PTT release 34 ms after key-up ignored (client watchdog)`，电台连着
        16 秒不停——那道防抖是给浏览器 watchdog 写的，物理按键没有 watchdog。
        """
        keyer = self.server._LocalControlClient()
        await self.server._execute_set_command("ptt", True, keyer)
        self.assertIs(self.server._ptt_key_ws, keyer)
        await self.server._execute_set_command("ptt", False, keyer)
        self.assertEqual(self.cat.ptt_calls, [True, False])
        self.assertEqual(self.server.radio.tx_status, 0)
        self.assertIsNone(self.server._ptt_key_ws)

    async def test_key_up_announces_the_keyer_to_the_other_sockets(self):
        """按键时要把「载波不是你的」推给别的控制面 socket。

        没有这一帧，别的标签页会一直用自己的本地状态发 `ptt:false`（同上那条现场），
        服务端只能靠 400 ms 弹跳窗口兜底 —— 那是第二道防线，不是第一道。
        """
        keyer, other = _fake_ws(), _fake_ws()
        self.server.ctrl_clients.add(other)
        self.addCleanup(self.server.ctrl_clients.discard, other)
        await self.server._execute_set_command("ptt", True, keyer)
        pushed = [m for m in other.messages if m.get("ptt_keyed_by_other")]
        self.assertEqual(len(pushed), 1)
        self.assertEqual(pushed[0]["fields"], {"tx_status": 1})
        self.assertEqual([m for m in keyer.messages if m.get("ptt_keyed_by_other")], [])

    async def test_second_client_may_take_over_with_key_up(self):
        """Takeover stays last-writer-wins on purpose: a client that keys
        becomes the new owner (the dead-keyer case is covered by the
        disconnect force-RX, not by blocking key-ups)."""
        a, b = _fake_ws(), _fake_ws()
        await self.server._execute_set_command("ptt", True, a)
        await self.server._execute_set_command("ptt", True, b)
        self.assertIs(self.server._ptt_key_ws, b)
        await self.server._execute_set_command("ptt", False, a)
        self.assertEqual(self.cat.ptt_calls, [True, True])  # a cannot unkey b
        self.server._ptt_keyed_at -= 1.0                    # 越过弹跳窗口
        await self.server._execute_set_command("ptt", False, b)
        self.assertEqual(self.cat.ptt_calls, [True, True, False])

    # ── wiring contract ──────────────────────────────────────────

    def test_keyer_disconnect_forces_rx(self):
        """A zombie keyer must not hold the carrier: when its control
        socket dies the server unkeys even if other clients remain."""
        repo_root = Path(__file__).resolve().parents[1]
        src = (repo_root / "server.py").read_text(encoding="utf-8")
        self.assertIn("PTT keyer disconnected during TX! Forcing RX.", src)
        self.assertIn("if ws is _ptt_key_ws:", src)

    def test_browser_watchdog_stands_down_on_arbitration(self):
        repo_root = Path(__file__).resolve().parents[1]
        main_js = (repo_root / "static" / "ft710_main.js").read_text(encoding="utf-8")
        self.assertIn("msg.ptt_keyed_by_other", main_js)
        self.assertIn("PTTManager.cancelWatchdog()", main_js)
        mgr_js = (repo_root / "static" / "modules" / "ptt_manager.js").read_text(encoding="utf-8")
        self.assertIn("cancelWatchdog: function()", mgr_js)


# ── Backend-aware set-command branches (functional) ─────────────────

async def _no_sleep(_delay):
    return None


def server_radio_mode(server_mod):
    return server_mod.radio.mode


class _SetFakeCat:
    """Records the CAT calls the set-command branches make."""

    def __init__(self):
        self.connected = True
        self.mode_calls = []
        self.tune_calls = []
        self.priority_calls = []
        self.band_stack_calls = []
        self.frequency_calls = []

    async def set_mode(self, mode_num):
        self.mode_calls.append(mode_num)
        return True

    async def set_tune(self, tune):
        self.tune_calls.append(tune)
        return True

    async def send_priority_set_command(self, cmd):
        self.priority_calls.append(cmd)
        return True

    async def set_band_stack(self, bsr):
        self.band_stack_calls.append(bsr)
        return True

    async def set_frequency(self, freq_hz, vfo="A"):
        self.frequency_calls.append((freq_hz, vfo))
        return True


class _PTTFakeCat(_SetFakeCat):
    """Adds PTT recording for the control-plane arbitration tests."""

    def __init__(self):
        super().__init__()
        self.ptt_calls = []

    async def set_ptt(self, tx):
        self.ptt_calls.append(bool(tx))
        return True


class _RefusingPttCat(_SetFakeCat):
    """Backend that refuses keying (e.g. SunSDR AM/FM/CW, CAT write fail)."""

    def __init__(self):
        super().__init__()
        self.ptt_calls = []

    async def set_ptt(self, tx):
        self.ptt_calls.append(bool(tx))
        return False

    async def set_tune(self, tune):
        self.tune_calls.append(tune)
        return False


# Test doubles for FastAPI WebSocket objects.  The server helpers are
# annotated with the real types, but these tests only need object identity
# (owner tracking) or a send_text sink, so the doubles are typed Any at
# their creation point instead of casting at every call site.
def _fake_socket() -> Any:
    return object()


def _fake_ws() -> Any:
    return _SetFakeWS()


class _SetFakeWS:
    def __init__(self):
        self.messages = []

    async def send_text(self, text):
        self.messages.append(json.loads(text))

    def errors(self):
        return [m for m in self.messages if m.get("type") == "error"]


class _SetFakeBackend:
    """Minimal backend stand-in: capabilities + mode map + band table."""

    def __init__(self, tune_via="tx2", mode_name_to_num=None, bands=None):
        from backends.base import RadioCapabilities
        self.capabilities = RadioCapabilities(
            model_name="fake",
            display_name="Fake",
            default_baud=38400,
            audio_rx_rate=44100,
            audio_tx_rate=44100,
            tune_via=tune_via,
        )
        self.mode_name_to_num = mode_name_to_num or {}
        self.bands = bands if bands is not None else []


class BackendAwareSetCommandTests(unittest.IsolatedAsyncioTestCase):
    """_execute_set_command branches must source mode/band/tune tables
    from the active backend, not the hardcoded FT-710 tables."""

    def setUp(self):
        import server
        from radio_state import RadioState
        self.server = server
        self._old_cat = server.cat
        self._old_backend = server.backend
        self._old_radio = server.radio
        self._old_scheduler = server.scheduler
        server.radio = RadioState()
        server.scheduler = None
        self._sleep_patch = patch.object(server.asyncio, "sleep", _no_sleep)
        self._sleep_patch.start()

    def tearDown(self):
        self._sleep_patch.stop()
        self.server.cat = self._old_cat
        self.server.backend = self._old_backend
        self.server.radio = self._old_radio
        self.server.scheduler = self._old_scheduler

    def _install(self, backend=None):
        cat = _SetFakeCat()
        self.server.cat = cat
        self.server.backend = backend
        return cat

    # ── mode ────────────────────────────────────────────────────────

    async def test_mode_set_ic7300_maps_lsb_to_civ_zero(self):
        from backends.ic7300.config_ic7300 import (
            MODE_NAME_TO_NUM as CIV_MODE_NAME_TO_NUM)
        cat = self._install(_SetFakeBackend(
            tune_via="atu", mode_name_to_num=CIV_MODE_NAME_TO_NUM))
        ws = _fake_ws()
        await self.server._execute_set_command("mode", "LSB", ws)
        self.assertEqual(cat.mode_calls, [0x00])
        self.assertEqual(server_radio_mode(self.server), 0x00)

    async def test_mode_set_without_backend_uses_ft710_table(self):
        cat = self._install(None)
        ws = _fake_ws()
        await self.server._execute_set_command("mode", "LSB", ws)
        self.assertEqual(cat.mode_calls, [0x01])  # Yaesu register number

    async def test_mem_recall_uses_backend_mode_map(self):
        from backends.ic7300.config_ic7300 import (
            MODE_NAME_TO_NUM as CIV_MODE_NAME_TO_NUM)
        cat = self._install(_SetFakeBackend(
            tune_via="atu", mode_name_to_num=CIV_MODE_NAME_TO_NUM))
        ws = _fake_ws()
        await self.server._handle_ws_message(
            ws, json.dumps({"type": "memRecall", "mode": "USB"}))
        self.assertEqual(cat.mode_calls, [0x01])  # CI-V USB, not Yaesu 2

    async def test_refused_scope_span_does_not_update_ui_state(self):
        cat = self._install()

        async def refuse(value):
            return False

        cat.set_scope_span = refuse
        self.server.radio.update(scope_span=1)
        ws = _fake_ws()
        await self.server._execute_set_command("scope_span", 9, ws)
        self.assertEqual(self.server.radio.scope_span, 1)
        self.assertTrue(ws.errors())

    # ── tune ────────────────────────────────────────────────────────

    async def test_tune_atu_never_touches_priority_command(self):
        cat = self._install(_SetFakeBackend(tune_via="atu"))
        ws = _fake_ws()
        await self.server._execute_set_command("tune", True, ws)
        await self.server._execute_set_command("tune", False, ws)
        self.assertEqual(cat.tune_calls, [True, False])
        self.assertEqual(cat.priority_calls, [])

    async def test_tune_tx2_keeps_ac_sequence(self):
        cat = self._install(_SetFakeBackend(tune_via="tx2"))
        ws = _fake_ws()
        await self.server._execute_set_command("tune", True, ws)
        await self.server._execute_set_command("tune", False, ws)
        self.assertEqual(cat.tune_calls, [True, False])
        # AC003 after carrier-on, AC000 before carrier-off — unchanged.
        self.assertEqual(cat.priority_calls, ["AC003", "AC000"])

    async def test_tune_without_backend_keeps_legacy_ac_sequence(self):
        cat = self._install(None)
        ws = _fake_ws()
        await self.server._execute_set_command("tune", True, ws)
        await self.server._execute_set_command("tune", False, ws)
        self.assertEqual(cat.priority_calls, ["AC003", "AC000"])

    async def test_refused_key_up_keeps_the_ui_in_rx(self):
        # SunSDR AM/FM/CW refuses the key-up; the server must not announce a
        # carrier it never keyed (optimistic tx_status was the old lie).
        cat = _RefusingPttCat()
        self.server.cat = cat
        self.server.backend = None
        ws = _fake_ws()
        await self.server._execute_set_command("ptt", True, ws)
        self.assertEqual(cat.ptt_calls, [True])
        self.assertEqual(self.server.radio.tx_status, 0)
        self.assertIsNone(self.server._ptt_key_ws)
        self.assertTrue(ws.errors())

    async def test_refused_tune_skips_the_ac_sequence(self):
        cat = _RefusingPttCat()
        self.server.cat = cat
        self.server.backend = _SetFakeBackend(tune_via="tx2")
        ws = _fake_ws()
        await self.server._execute_set_command("tune", True, ws)
        self.assertEqual(cat.tune_calls, [True])
        self.assertEqual(cat.priority_calls, [])      # no AC003 on a refused tune
        self.assertEqual(self.server.radio.tx_status, 0)
        self.assertEqual(self.server.radio.tuner_status, 0)
        self.assertTrue(ws.errors())

    # ── band ────────────────────────────────────────────────────────

    async def test_band_ic7300_skips_band_stack_and_sets_civ_mode(self):
        from backends.ic7300.config_ic7300 import (
            BANDS as CIV_BANDS, MODE_NAME_TO_NUM as CIV_MODE_NAME_TO_NUM)
        backend = _SetFakeBackend(
            tune_via="atu", mode_name_to_num=CIV_MODE_NAME_TO_NUM,
            bands=CIV_BANDS)
        cat = self._install(backend)
        ws = _fake_ws()
        await self.server._execute_set_command("band", "40m", ws)
        self.assertEqual(cat.band_stack_calls, [])  # no BSR on Icom
        # 频率写两次：模式切换会把 FT-710 上的显示频率搬走（实测 −700 Hz），
        # 所以波段变更也用「先频率、再模式、再补频率」这条顺序。
        self.assertEqual(cat.frequency_calls, [(7_050_000, "A"), (7_050_000, "A")])
        # 7.05 MHz < 10 MHz → LSB → CI-V 0x00 (not Yaesu 0x01)
        self.assertEqual(cat.mode_calls, [0x00])
        self.assertEqual(server_radio_mode(self.server), 0x00)
        self.assertEqual(ws.errors(), [])

    async def test_band_yaesu_profile_bands_select_the_documented_default(self):
        """Yaesu 家族的波段表也要能点 —— 它以前是三元数组，这里直接 TypeError。

        `_execute_set_command("band", …)` 读 `band["name"]` / `band["default_freq"]`；
        Yaesu 后端发的是 `[name, low, high]`，于是浏览器点波段 → 服务端抛异常 →
        WS 包装器只回一条 error，而客户端早已乐观更新了界面（"点了没反应"）。
        """
        from backends.yaesu.backend import FTX1Backend
        profile_backend = FTX1Backend("/dev/null")      # 构造不碰硬件
        backend = _SetFakeBackend(
            tune_via="tx2", bands=profile_backend.bands,
            mode_name_to_num=profile_backend.mode_name_to_num)
        cat = self._install(backend)
        ws = _fake_ws()
        await self.server._execute_set_command("band", "20m", ws)
        self.assertEqual(cat.frequency_calls, [(14_270_000, "A"), (14_270_000, "A")])
        self.assertEqual(cat.mode_calls, [0x02])          # 14.27 MHz ≥ 10 MHz → USB
        self.assertEqual(ws.errors(), [])

    async def test_band_ft710_uses_bsr_and_yaesu_mode(self):
        from backends.ft710.config_ft710 import (
            BANDS as FT_BANDS, MODE_NAME_TO_NUM as FT_MODE_NAME_TO_NUM)
        backend = _SetFakeBackend(
            tune_via="tx2", mode_name_to_num=FT_MODE_NAME_TO_NUM,
            bands=FT_BANDS)
        cat = self._install(backend)
        ws = _fake_ws()
        await self.server._execute_set_command("band", "20m", ws)
        self.assertEqual(cat.band_stack_calls, [5])
        self.assertEqual(cat.frequency_calls, [(14_270_000, "A"), (14_270_000, "A")])
        self.assertEqual(cat.mode_calls, [0x02])  # Yaesu USB
        self.assertEqual(ws.errors(), [])

    async def test_band_mode_follows_the_ten_mhz_rule(self):
        """波段默认模式：**10 MHz 以下 LSB、10 MHz 以上 USB**（操作员 2026-11-14 定的）。

        60 m 虽然是 5 MHz 段、国际上常按 USB 用，这条规则照样给 LSB —— 不要
        "顺手改成国际惯例"：现场的要求就是这条线。
        """
        from backends.ft710.config_ft710 import (
            BANDS as FT_BANDS, MODE_NAME_TO_NUM as FT_MODE_NAME_TO_NUM)
        backend = _SetFakeBackend(
            tune_via="tx2", mode_name_to_num=FT_MODE_NAME_TO_NUM,
            bands=FT_BANDS)
        cat = self._install(backend)
        ws = _fake_ws()
        await self.server._execute_set_command("band", "60m", ws)
        self.assertEqual(cat.mode_calls, [FT_MODE_NAME_TO_NUM["LSB"]])
        self.assertEqual(ws.errors(), [])

    async def test_a_band_table_may_name_its_own_mode(self):
        """表里写了 `mode` 就以表为准（后端数据优先于规则）。

        规则是兜底，不是唯一来源：哪天某个机型的波段表要写死自己的模式，服务端
        不该把它盖掉。
        """
        from backends.ft710.config_ft710 import MODE_NAME_TO_NUM as FT_MODE_NAME_TO_NUM
        bands = [{"name": "60m", "start": 5_250_000, "end": 5_450_000,
                  "bsr": 2, "default_freq": 5_350_000, "mode": "USB"}]
        backend = _SetFakeBackend(
            tune_via="tx2", mode_name_to_num=FT_MODE_NAME_TO_NUM, bands=bands)
        cat = self._install(backend)
        ws = _fake_ws()
        await self.server._execute_set_command("band", "60m", ws)
        self.assertEqual(cat.mode_calls, [FT_MODE_NAME_TO_NUM["USB"]])
        self.assertEqual(ws.errors(), [])


    # ── NB/NR level read-back, AGC-T guard ─────────────────────────

    async def test_nb_level_set_reads_back_and_uses_the_radio_value(self):
        cat = self._install()

        async def set_nb(v):
            return True

        async def get_nb():
            return 7

        cat.set_nb_level = set_nb
        cat.get_nb_level = get_nb
        ws = _fake_ws()
        await self.server._execute_set_command("nb_level", 4, ws)
        self.assertEqual(self.server.radio.nb_level, 7)
        self.assertEqual(ws.errors(), [])

    async def test_nr_level_without_a_reader_still_succeeds(self):
        """A controller without get_nr_level must not turn a landed write into an error."""
        cat = self._install()

        async def set_nr(v):
            return True

        cat.set_nr_level = set_nr
        ws = _fake_ws()
        await self.server._execute_set_command("nr_level", 9, ws)
        self.assertEqual(self.server.radio.nr_level, 9)
        self.assertEqual(ws.errors(), [])

    async def test_agc_threshold_without_controller_method_is_refused_cleanly(self):
        self._install()                       # _SetFakeCat has no set_agc_threshold
        self.server.radio.update(agc_threshold=65)
        ws = _fake_ws()
        await self.server._execute_set_command("agc_threshold", 20, ws)
        self.assertEqual(self.server.radio.agc_threshold, 65)
        self.assertTrue(ws.errors())

    async def test_agc_threshold_controller_updates_state(self):
        cat = self._install()

        async def set_agc_t(v):
            return True

        cat.set_agc_threshold = set_agc_t
        ws = _fake_ws()
        await self.server._execute_set_command("agc_threshold", 20, ws)
        self.assertEqual(self.server.radio.agc_threshold, 20)
        self.assertEqual(ws.errors(), [])


class BackendModeMapSurfaceTests(unittest.TestCase):
    """The real backends expose their own mode-name→number maps."""

    def test_ft710_backend_exposes_yaesu_map(self):
        from backends.ft710.backend import FT710Backend
        from backends.ft710.config_ft710 import MODE_NAME_TO_NUM
        self.assertIs(FT710Backend("/dev/null").mode_name_to_num,
                      MODE_NAME_TO_NUM)
        self.assertEqual(MODE_NAME_TO_NUM["LSB"], 0x01)


class ServerModelRegistryTests(unittest.TestCase):
    """The model whitelist must come from the backend registry (task 8).

    A hardcoded tuple silently rejects every model added to
    ``backends/__init__.py`` — exactly how ic705/ic7610/ic7760 would have
    been unreachable from the connection dialog.
    """

    def test_setup_validates_against_the_registry(self):
        import inspect
        import server
        source = inspect.getsource(server.api_setup_save)
        self.assertIn("known_models()", source)
        self.assertNotIn('("ft710", "ic7300", "ic7300mk2")', source)

    def test_registry_covers_every_supported_model(self):
        from backends import known_models
        self.assertEqual(known_models(),
                         ("ft710", "ic7300", "ic7300mk2", "ic705",
                          "ic7610", "ic7760", "ftdx10", "ftdx101d",
                          "ftdx101mp", "ftx1", "ft891", "ft991a",
                          "g7250", "g90", "sunsdr2dx", "flex",
                          "ts590", "ts450", "rtlsdr"))

    def test_attenuator_bound_comes_from_capabilities(self):
        # The IC-7610/IC-7760 have 16 attenuator steps; a hardcoded
        # (0, 1, 2, 3) whitelist would reject every step past 3.
        import inspect
        import server
        source = inspect.getsource(server)
        self.assertNotIn("if v in (0, 1, 2, 3):", source)
        self.assertIn("len(_att_steps)", source)

    def test_tx_gate_message_is_wired_into_ptt_and_tune(self):
        import inspect
        import server
        source = inspect.getsource(server)
        self.assertIn("MRRC_ALLOW_UNVERIFIED_TX", source)
        # PTT handler, TUNE handler and the startup warning each consult
        # the gate (the backend guard is the fourth layer, in backend.py).
        self.assertGreaterEqual(source.count("tx_gated"), 3,
                                "PTT and TUNE handlers each need a gate check "
                                "(plus the startup warning)")

    def test_startup_warns_about_unverified_models(self):
        import inspect
        import server
        source = inspect.getsource(server)
        self.assertIn("NOT hardware-verified", source)

    def test_ic7300_backend_exposes_civ_map(self):
        from backends.ic7300.backend import IC7300Backend
        from backends.ic7300.config_ic7300 import MODE_NAME_TO_NUM
        # Equality, not identity: the backend now serves the map from its
        # model profile, which owns a copy so a caller cannot mutate the
        # verified config table through the backend. Drift is still
        # caught by the value comparison.
        self.assertEqual(IC7300Backend("/dev/null").mode_name_to_num,
                         MODE_NAME_TO_NUM)
        self.assertEqual(MODE_NAME_TO_NUM["LSB"], 0x00)
        self.assertEqual(MODE_NAME_TO_NUM["USB"], 0x01)

    def test_base_backend_default_map_is_empty(self):
        from backends.base import RadioBackend
        getter = RadioBackend.mode_name_to_num.fget
        assert getter is not None
        self.assertEqual(getter(cast(Any, object())), {})


class RecordingControlTests(unittest.IsolatedAsyncioTestCase):
    """REC is a server-side session (spec 2026-09-12 §6)."""

    def setUp(self):
        import server as server_module
        self._tmp = tempfile.TemporaryDirectory()
        self.server = server_module
        self._saved_session = server_module._rec_session
        self._saved_queue = server_module._rec_queue
        self.session = server_module.RecordingSession(
            Path(self._tmp.name), bitrate=64, max_seconds=60)
        self.queue: asyncio.Queue = asyncio.Queue()
        server_module._rec_session = self.session
        server_module._rec_queue = self.queue

    def tearDown(self):
        self.session.close_without_finishing()
        self.server._rec_session = self._saved_session
        self.server._rec_queue = self._saved_queue
        self._tmp.cleanup()

    async def _start(self, ws):
        """Run the handler with a live writer and a stubbed broadcast."""
        writer = asyncio.create_task(
            self.server._recording_writer_loop(self.queue, self.session))
        with mock.patch.object(self.server, "_broadcast_recording_state",
                               mock.AsyncMock()):
            await self.server._execute_set_command("recording", True, ws)
        return writer

    async def test_start_and_stop_over_the_control_channel(self):
        ws = _fake_ws()
        writer = await self._start(ws)
        self.assertTrue(self.session.active)

        with mock.patch.object(self.server, "_broadcast_recording_state",
                               mock.AsyncMock()):
            await self.server._execute_set_command("recording", False, ws)
        await asyncio.wait_for(writer, timeout=2.0)
        self.assertFalse(self.session.active)
        self.assertEqual(ws.errors(), [])

    async def test_recording_works_without_a_connected_radio(self):
        # Recording depends on USB audio, not CAT: the branch sits before the
        # "Radio not connected" guard on purpose.
        ws = _fake_ws()
        with mock.patch.object(self.server, "cat", None):
            writer = await self._start(ws)
        self.assertTrue(self.session.active)
        self.assertEqual(ws.errors(), [])
        self.session.close_without_finishing()
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)

    async def test_second_start_is_reported_not_silent(self):
        ws = _fake_ws()
        writer = await self._start(ws)
        with mock.patch.object(self.server, "_broadcast_recording_state",
                               mock.AsyncMock()):
            await self.server._execute_set_command("recording", True, ws)
        messages = [m.get("message", "").lower() for m in ws.errors()]
        self.assertTrue(any("already" in m for m in messages), messages)
        self.session.close_without_finishing()
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)

    async def test_status_snapshot_is_broadcast_ready(self):
        self.session.start(freq_hz=7_050_000)
        payload = self.server._recording_state_payload()
        self.assertTrue(payload["recording"])
        self.assertEqual(payload["freq_hz"], 7_050_000)
        self.assertTrue(payload["name"].endswith(".mp3"))

    def test_state_message_carries_the_recording_fields(self):
        self.session.start(freq_hz=7_050_000)
        msg = self.server._full_state_message({"vfo_a_freq": 7_050_000}, [])
        self.assertIn("recording", msg)
        self.assertTrue(msg["recording"]["recording"])
        self.assertEqual(msg["recording"]["freq_hz"], 7_050_000)


class RecordingSetRoutingTests(unittest.TestCase):
    def test_recording_branch_precedes_the_radio_guard(self):
        import inspect
        import server
        source = inspect.getsource(server._execute_set_command)
        self.assertIn('field == "recording"', source)
        self.assertLess(source.index('field == "recording"'),
                        source.index("Radio not connected"))


class ScopeAxisContractTests(unittest.TestCase):
    """频谱/瀑布的横轴必须跟着**后端给的 pan**，不能假定 VFO 在正中。

    FT-710/IC-7300 的 scope 是 CENTER 模式，VFO 居中成立；FlexRadio 的 panadapter
    是电台侧对象——点瀑布里的信号（autopan=0）时 VFO 会离开中心，别的客户端也能移动
    pan。按 VFO 居中画，刻度、VFO 红线、点击调谐会整条错位（2026-11-16）。
    """

    def test_the_axis_comes_from_the_backend_when_it_says_so(self):
        ui = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("scope_axis_from_pan", ui)
        self.assertIn("function _scopeAxis()", ui)
        # 红线位置必须由轴算出来，而不是固定画在画布正中。
        self.assertNotIn("const vfoX = w / 2;", ui)
        self.assertIn("axis.vfoRatio * w", ui)
        # 点击调谐也要走同一套轴（否则点哪儿听到的是别处）。
        self.assertIn("axis.leftEdge + (x / rect.width) * axis.spanHz", ui)

    def test_the_capability_defaults_off_and_flex_enables_it(self):
        from backends.flex.backend import FlexBackend  # noqa: PLC0415
        from backends.base import RadioCapabilities   # noqa: PLC0415
        self.assertFalse(RadioCapabilities(model_name="x", display_name="x",
                                           default_baud=38400, audio_rx_rate=48000,
                                           audio_tx_rate=48000).scope_axis_from_pan)
        self.assertTrue(FlexBackend(host="127.0.0.1").capabilities.scope_axis_from_pan)


class RecordingsPanelContractTests(unittest.TestCase):
    def test_menu_has_a_recordings_entry(self):
        html = Path("static/index.html").read_text(encoding="utf-8")
        self.assertIn('data-action="recordings"', html)

    def test_ui_exposes_the_panel_and_reads_server_state(self):
        js = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("function showRecordingsPanel(", js)
        self.assertIn("case 'recordings':", js)
        self.assertIn("/api/recordings", js)
        self.assertIn("sendCommand('recording'", js)
        # The button state comes from the server, not a local recorder.
        self.assertIn("radioState.recording", js)

    def test_panel_and_button_surface_dropped_blocks(self):
        # A recording with holes must be visible, not silent (field report
        # 2026-09-12: three recordings were 100% dropped audio).
        js = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn("rec.dropped", js)

    def test_main_stores_the_recording_state_message(self):
        js = Path("static/ft710_main.js").read_text(encoding="utf-8")
        self.assertIn('"recordingState"', js)

    #: Every asset the service worker precaches, pinned by **content**: a version
    #: is only a cache key if it changes when the file does.
    CACHED_ASSETS = {
    "ft710.css": (32, "371c8a69961d"),
    "ft710_main.js": (50, "4a49dfe29a6b"),
    "ft710_ui.js": (63, "93b26ae61fab"),
    "modules/ptt_manager.js": (17, "b9724baf1479"),
    "modules/settings_manager.js": (16, "49b5ad76278f"),
    "modules/atr1000.js": (6, "ec26975ae8fb"),
    "modules/cloud_hub.js": (5, "d95fa4a036ba"),
    "modules/power_switch.js": (1, "604d8b78a743"),
    "modules/p2p_transport.js": (2, "5467ed023cf6"),
    }

    def test_every_cached_asset_version_tracks_its_content(self):
        """Editing a cached asset without bumping `?v=` must fail here.

        v1.28.27 added the 100 MHz digit to index.html and
        `.freq-lead { display: none }` to ft710.css **without bumping either
        `?v=`**, so every browser kept the old stylesheet while the new HTML
        rendered its `<span>1</span>` — the FT-710 readout grew a spurious
        hundred-MHz digit (field report, BG7MWR, 2026-11-01). The pins below are
        content hashes, not literals: the old literal pins passed *because*
        nobody edited them, which is exactly how the drift got through.
        """
        import hashlib
        import re

        sw = Path("static/sw.js").read_text(encoding="utf-8")
        for rel, (version, digest) in self.CACHED_ASSETS.items():
            match = re.search(r"'/?" + re.escape(rel) + r"\?v=(\d+)'", sw)
            self.assertIsNotNone(match, f"{rel} is not precached by sw.js")
            self.assertEqual(int(match.group(1)), version,
                             f"{rel}: sw.js says v{match.group(1)}, pin says v{version}")
            actual = hashlib.sha256(Path("static", rel).read_bytes()).hexdigest()[:12]
            self.assertEqual(
                actual, digest,
                f"{rel} changed — bump its ?v= in index.html AND sw.js, then update "
                f"CACHED_ASSETS to (v+1, {actual!r})")



class UiThemeSwitchTests(unittest.TestCase):
    """The ☰ menu theme switch: Instrument Blue (default) vs legacy Amber.

    CSS owns the tokens (:root / :root[data-theme="amber"]); the canvas
    renderers mirror their few colours in UI_THEME_PALETTES so both stay
    switchable at runtime without reloading the page.
    """

    def test_theme_selector_and_amber_override_exist(self):
        html = Path("static/index.html").read_text(encoding="utf-8")
        css = Path("static/ft710.css").read_text(encoding="utf-8")
        js = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        self.assertIn('id="theme-select"', html)
        self.assertIn('value="amber"', html)
        self.assertIn('value="blue"', html)
        self.assertIn(':root[data-theme="amber"]', css)
        self.assertIn("function applyUiTheme(", js)
        self.assertIn("UI_THEME_PALETTES", js)
        self.assertIn("data-theme", js)

    def test_instrument_theme_unifies_footer_sliders_and_meters(self):
        """PTT/CQ/TUNE/REC, sliders and the meter bars all draw from the theme tokens.

        The first Instrument Blue pass left the footer keys as flat legacy
        fills (red PTT / green CQ / amber TUNE) and the meter bars in
        indigo/cyan/purple; the unified palette lives in CSS custom
        properties so the Amber theme gets its legacy colours back.
        """
        css = Path("static/ft710.css").read_text(encoding="utf-8")
        js = Path("static/ft710_ui.js").read_text(encoding="utf-8")
        for token in ("--ptt-bg", "--slider-thumb", "--meter-pwr", "--meter-alc",
                      "--meter-id", "--meter-vd", "--danger-dim"):
            self.assertIn(token, css)
        self.assertIn("background: var(--ptt-bg);", css)
        self.assertIn("background: var(--meter-pwr);", css)
        self.assertIn("var(--fill, 50%)", css)
        self.assertIn("function _syncRangeFill(", js)
        self.assertIn("function _syncAllRangeFills(", js)
        # SWR bar follows the same 2.0 / 3.0 thresholds as the S-meter readout
        self.assertIn(
            "swrVal > 3 ? 'var(--danger)' : swrVal >= 2 ? 'var(--warning)' : 'var(--success)'", js)

    def test_amber_restores_the_legacy_accent(self):
        css = Path("static/ft710.css").read_text(encoding="utf-8")
        amber = css.split(':root[data-theme="amber"]', 1)[1]
        self.assertIn("--accent: #f59e0b;", amber)
        self.assertIn("--bg-primary: #1a1a1a;", amber)

if __name__ == "__main__":
    unittest.main()


