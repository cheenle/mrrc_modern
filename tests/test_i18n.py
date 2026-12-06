"""English UI (i18n) — language resolution, the dictionary, and how pages load it.

The web UI was written in Chinese. static/i18n.js translates the rendered UI to
English with the dictionary in static/i18n_en.js (keys = original Chinese text).
Resolution order: localStorage "mrrc_lang" > MRRC_UI_LANG (server default, injected
into /i18n.js) > browser language (zh* → Chinese, otherwise English).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import server
from tests.test_server_box_window import FakeRequest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
HAN = re.compile(r"[\u3400-\u9fff]")


def run(coro):
    return asyncio.run(coro)


def load_dictionary() -> dict:
    text = (STATIC / "i18n_en.js").read_text(encoding="utf-8")
    return json.loads(text[text.index("{"):text.rindex("}") + 1])


class DictionaryTests(unittest.TestCase):
    def test_the_dictionary_is_a_flat_string_map(self):
        d = load_dictionary()
        self.assertGreater(len(d), 1000)
        for key, value in d.items():
            with self.subTest(key=key):
                self.assertIsInstance(value, str)
                self.assertTrue(value.strip())
                self.assertEqual(key, key.strip())

    def test_english_values_carry_no_chinese(self):
        d = load_dictionary()
        leaked = {k: v for k, v in d.items() if HAN.search(v) and v != "中文"}
        self.assertEqual(leaked, {})


class PageTests(unittest.TestCase):
    def test_every_page_loads_the_dictionary_then_the_translator_in_head(self):
        for page in sorted(STATIC.glob("*.html")):
            text = page.read_text(encoding="utf-8")
            with self.subTest(page=page.name):
                head = text[:text.index("</head>")]
                self.assertIn('src="i18n_en.js?v=', head)
                self.assertIn('src="i18n.js?v=', head)
                self.assertLess(head.index("i18n_en.js"), head.index('src="i18n.js'))

    def test_settings_and_main_page_offer_a_language_selector(self):
        for name in ("index.html", "settings.html"):
            text = (STATIC / name).read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertIn("data-mrrc-lang-select", text)
                for value in ("auto", "en", "zh"):
                    self.assertIn(f'<option value="{value}"', text)

    def test_the_server_rendered_login_pages_load_the_translator(self):
        source = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('<title>MRRC Modern Login</title>\n    <script src="i18n_en.js', source)
        sdr = server._SDR_LOGIN_HTML
        self.assertIn("i18n.js", sdr)

    def test_the_service_worker_precaches_the_dictionary_but_not_the_dynamic_script(self):
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        assets = sw[sw.index("const ASSETS = ["):sw.index("];", sw.index("const ASSETS = ["))]
        self.assertIn("'/i18n_en.js?v=1'", assets)
        self.assertNotIn("'/i18n.js", assets)


class ServerDefaultTests(unittest.TestCase):
    def test_env_values(self):
        cases = {None: "auto", "": "auto", "auto": "auto", "EN": "en", "en-US": "en",
                 "zh": "zh", "zh-CN": "zh", "fr": "auto"}
        for value, expected in cases.items():
            env = {} if value is None else {"MRRC_UI_LANG": value}
            with self.subTest(value=value), mock.patch.dict(os.environ, env, clear=False):
                if value is None:
                    os.environ.pop("MRRC_UI_LANG", None)
                self.assertEqual(server._ui_lang_default(), expected)

    def test_the_script_route_injects_the_default(self):
        with mock.patch.dict(os.environ, {"MRRC_UI_LANG": "en"}):
            response = run(server.i18n_script())
        body = response.body.decode("utf-8")
        self.assertTrue(body.startswith('window.MRRC_UI_LANG_DEFAULT = "en";'))
        self.assertIn("window.MRRC_I18N", body)
        self.assertEqual(response.headers["cache-control"], server.CACHE_CONTROL_DOC)

    def test_the_script_route_sits_above_the_spa_fallback(self):
        source = (ROOT / "server.py").read_text(encoding="utf-8")
        fallback = source.index('app.add_api_route("/{path:path}", serve_static')
        self.assertLess(source.index('@app.get("/i18n.js"'), fallback)

    def test_assistant_language(self):
        with mock.patch.dict(os.environ, {"MRRC_UI_LANG": "auto"}):
            self.assertEqual(server._assistant_ui_lang("en"), "en")
            self.assertEqual(server._assistant_ui_lang("zh-CN"), "zh")
            self.assertEqual(server._assistant_ui_lang(None), "zh")
        with mock.patch.dict(os.environ, {"MRRC_UI_LANG": "en"}):
            self.assertEqual(server._assistant_ui_lang(None), "en")
            self.assertEqual(server._assistant_prompt_state()["ui_lang"], "en")


class UnauthenticatedTests(unittest.TestCase):
    """The login, setup and SDR pages load the translator before any session exists."""

    def test_the_middleware_passes_both_scripts(self):
        async def call_next(request):
            return "served"
        for path in ("/i18n.js", "/i18n_en.js"):
            with self.subTest(path=path):
                response = run(server.auth_middleware(FakeRequest(path=path, client=None), call_next))
                self.assertEqual(response, "served")

    def test_serve_static_serves_the_dictionary_without_a_session(self):
        response = run(server.serve_static("i18n_en.js", FakeRequest(path="/i18n_en.js", client=None)))
        self.assertEqual(getattr(response, "status_code", 200), 200)
        self.assertEqual(str(response.media_type), "application/javascript")


NODE_HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const [dictPath, libPath, scenario] = process.argv.slice(1);
const sc = JSON.parse(scenario);
const store = Object.assign({}, sc.stored ? {mrrc_lang: sc.stored} : {});
const html = {};
const ctx = {
  console,
  navigator: {languages: sc.languages, language: (sc.languages || [])[0]},
  localStorage: {getItem: k => (k in store ? store[k] : null),
                 setItem: (k, v) => { store[k] = String(v); },
                 removeItem: k => { delete store[k]; }},
  document: {documentElement: html, readyState: 'complete', body: null, title: '',
             querySelector: () => null, querySelectorAll: () => [],
             addEventListener() {}},
  location: {reload() {}},
  Map,
};
ctx.window = ctx;
if (sc.serverDefault) ctx.MRRC_UI_LANG_DEFAULT = sc.serverDefault;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(dictPath, 'utf8'), ctx);
vm.runInContext(fs.readFileSync(libPath, 'utf8'), ctx);
const I = ctx.MRRC_I18N;
console.log(JSON.stringify({lang: I.lang, htmlLang: html.lang,
  out: (sc.strings || []).map(s => I.translate(s)),
  t: I.t('{n} 秒', {n: 5})}));
"""


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ClientResolutionTests(unittest.TestCase):
    def resolve(self, **scenario):
        out = subprocess.run(
            ["node", "-e", NODE_HARNESS, str(STATIC / "i18n_en.js"), str(STATIC / "i18n.js"),
             json.dumps(scenario)],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=30)
        return json.loads(out.stdout)

    def test_an_english_browser_gets_english(self):
        r = self.resolve(languages=["en-US", "en"])
        self.assertEqual((r["lang"], r["htmlLang"]), ("en", "en"))

    def test_a_chinese_browser_gets_chinese_and_nothing_is_rewritten(self):
        r = self.resolve(languages=["zh-CN", "en"], strings=["保存", "电台电源：开"])
        self.assertEqual((r["lang"], r["htmlLang"]), ("zh", "zh-CN"))
        self.assertEqual(r["out"], ["保存", "电台电源：开"])

    def test_other_browser_languages_fall_back_to_english(self):
        self.assertEqual(self.resolve(languages=["de-DE"])["lang"], "en")

    def test_the_server_default_beats_the_browser(self):
        self.assertEqual(self.resolve(languages=["en-US"], serverDefault="zh")["lang"], "zh")
        self.assertEqual(self.resolve(languages=["zh-TW"], serverDefault="en")["lang"], "en")
        self.assertEqual(self.resolve(languages=["zh-TW"], serverDefault="auto")["lang"], "zh")

    def test_the_stored_choice_beats_everything(self):
        r = self.resolve(languages=["en-US"], serverDefault="en", stored="zh")
        self.assertEqual(r["lang"], "zh")
        r = self.resolve(languages=["zh-CN"], serverDefault="zh", stored="en")
        self.assertEqual(r["lang"], "en")

    def test_exact_concatenated_and_unknown_strings(self):
        r = self.resolve(languages=["en-US"], strings=[
            "保存", "  保存失败：  ", "电台电源：开", "12 秒", "完全未知的句子", "PTT",
            "迹线 3 格式", "正在配对，等这一轮结束再点「搜索」。",
            "这台设备上没有 root helper（桌面版就是这样），所以重启与改时区不可用。\n      网络相关的操作不受影响。"])
        self.assertEqual(r["out"][0], "Save")
        self.assertEqual(r["out"][1], "  Save failed:  ")
        self.assertEqual(r["out"][2], "Radio power: on")
        self.assertEqual(r["out"][3], "12 s")
        self.assertEqual(r["out"][4], "完全未知的句子")
        self.assertEqual(r["out"][5], "PTT")
        self.assertEqual(r["out"][6], "Trace 3 format")
        self.assertEqual(r["out"][7],
                         'Pair in progress; wait for this round to finish before tapping "Search".')
        self.assertTrue(r["out"][8].startswith("There's no root helper on this device"))
        self.assertEqual(r["t"], "5 s")


if __name__ == "__main__":
    unittest.main()
