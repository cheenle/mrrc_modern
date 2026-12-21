"""The FT8 engine switch in the menu (AD-028 follow-up).

The engine runs in the background from boot, which on a small box costs a real
core of DSP.  The menu therefore carries an on/off switch.  What must hold:

* the switch is bound to the **engine** (`/api/ft8/engine`), not to the on-air
  mode — the station can be on SSB while the engine decodes;
* its displayed state comes from the server (`/api/ft8/state` →
  ``engine.enabled``), so a reload shows the truth instead of a guess;
* the existing one-way "go to FT8" menu action stays as it is (it moves the
  radio and navigates), because the two answer different questions.
"""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HTML = (REPO / "static" / "index.html").read_text(encoding="utf-8")
UI = (REPO / "static" / "ft710_ui.js").read_text(encoding="utf-8")


class MenuMarkupTests(unittest.TestCase):
    def test_the_switch_lives_in_the_settings_block(self):
        start = HTML.index('<h3 class="menu-section-title">Settings</h3>')
        end = HTML.index("menu-version")          # the footer of the same panel
        self.assertIn('id="menu-ft8-engine"', HTML[start:end])

    def test_the_switch_starts_in_the_on_state(self):
        button = re.search(r'<button\s+id="menu-ft8-engine".*?</button>', HTML, re.S)
        self.assertIsNotNone(button)
        self.assertIn('data-enabled="true"', button.group(0))
        self.assertIn("ON", button.group(0))


class SwitchBehaviourTests(unittest.TestCase):
    def test_it_posts_to_the_engine_endpoint(self):
        self.assertIn("/api/ft8/station", UI)
        self.assertIn("body: JSON.stringify({engine_always_on: next})", UI)
        self.assertIn("method: 'PUT'", UI)

    def test_it_reads_its_state_from_the_server(self):
        self.assertIn("/api/ft8/station", UI)
        self.assertIn("engine_always_on", UI)

    def test_it_is_bound_once_at_startup(self):
        self.assertIn("initFt8EngineSwitch();", UI)
        self.assertIn("btn.dataset.bound === '1'", UI)

    def test_it_does_not_hijack_the_one_way_ft8_mode_action(self):
        # the navigation action keeps its own endpoint
        self.assertIn("case 'ft8-mode':", UI)
        self.assertIn("JSON.stringify({mode: 'ft8'})", UI)

    def test_ft8_switch_failure_toast_surfaces_the_server_detail(self):
        # "FT8 切换失败：mode_switch_failed" hid the exception; the body's
        # detail is what makes a field report actionable.
        self.assertIn("payload.detail", UI)
        self.assertIn("FT8 切换失败：", UI)

    def test_ft8_page_start_button_reports_failure_and_refreshes_on_success(self):
        # The cockpit's 「启动 FT8」 swallowed a 500 (button just re-enabled):
        # the operator saw "no feedback".
        main = (REPO / "static" / "ft8" / "main.js").read_text(encoding="utf-8")
        self.assertIn("启动失败：", main)
        self.assertIn("result.detail", main)
        self.assertIn("location.reload()", main)


class SnapshotEngineStateTests(unittest.TestCase):
    def test_rest_snapshot_seeds_engine_running(self):
        # The page's boot snapshot carries engine_running; without applying
        # it the "engine not running" hint waited for the WS hello.
        state = (REPO / "static" / "ft8" / "state.js").read_text(encoding="utf-8")
        self.assertIn("snapshot.engine_running", state)


if __name__ == "__main__":
    unittest.main()
