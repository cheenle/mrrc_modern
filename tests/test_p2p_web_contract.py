"""网页侧 P2P transport 的静态契约（仓内没有 JS 单测框架；行为靠浏览器现场验收）。"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class WebP2PContractTests(unittest.TestCase):
    def test_index_loads_p2p_transport_before_main(self):
        index = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("modules/p2p_transport.js", index)
        self.assertLess(index.index("p2p_transport.js"), index.index("ft710_main.js"))

    def test_listen_page_loads_p2p_transport_before_listen_js(self):
        listen_html = ROOT / "static" / "listen.html"
        if not listen_html.exists():
            self.skipTest("listen.html 不存在")
        listen = listen_html.read_text(encoding="utf-8")
        self.assertIn("p2p_transport.js", listen)
        self.assertLess(listen.index("p2p_transport.js"), listen.index("listen.js"))

    def test_main_js_uses_transport_for_all_five_channels(self):
        main = (ROOT / "static" / "ft710_main.js").read_text(encoding="utf-8")
        self.assertIn("MRRCP2P", main)
        for path in ("/WSradio", "/WSspectrum", "/WSaudioRX", "/WSaudioTX"):
            self.assertRegex(main, r"openChannelWS\(\s*[\"']" + re.escape(path))

    def test_listen_and_atr_use_transport_when_present(self):
        listen = (ROOT / "static" / "listen.js").read_text(encoding="utf-8")
        self.assertIn("MRRCP2P", listen)
        for path in ("/WSradio", "/WSspectrum", "/WSaudioRX"):
            self.assertRegex(listen, r"openChannelWS\(\s*['\"]" + re.escape(path))
        atr = (ROOT / "static" / "modules" / "atr1000.js").read_text(encoding="utf-8")
        self.assertIn("MRRCP2P", atr)
        self.assertIn("/WSatr1000", atr)

    def test_module_fetches_api_p2p_and_uses_subprotocol_token(self):
        js = (ROOT / "static" / "modules" / "p2p_transport.js").read_text(encoding="utf-8")
        self.assertIn("/api/p2p", js)
        self.assertIn("mrrc-token.", js)
        self.assertIn("cooldownUntil", js)
        self.assertIn("settled", js)
        self.assertIn("new WebSocket(", js)


if __name__ == "__main__":
    unittest.main()
