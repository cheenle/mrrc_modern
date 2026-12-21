"""WS 子协议令牌（浏览器直连 WS 用）：解析、优先级、accept 回显与全端点守卫。"""
from __future__ import annotations

import asyncio
import re
import unittest
from pathlib import Path

import server

SERVER_SOURCE = Path("server.py").read_text(encoding="utf-8")


class _FakeWS:
    def __init__(self, *, headers=None, cookies=None, query=None):
        self.headers = headers or {}
        self.cookies = cookies or {}
        self.query_params = query or {}
        self.accepted_with = "UNSET"

    async def accept(self, subprotocol=None):
        self.accepted_with = subprotocol


class WSSubprotocolTokenTests(unittest.TestCase):
    def setUp(self):
        server._query_token_warned = False
        self.addCleanup(setattr, server, "_query_token_warned", False)

    def test_subprotocol_token_is_extracted_after_cookie_before_query(self):
        ws = _FakeWS(headers={"sec-websocket-protocol": "mrrc-token.abc123"},
                     query={"token": "from-query"})
        self.assertEqual(server._token_from_ws_handshake(ws), "abc123")
        ws = _FakeWS(headers={"sec-websocket-protocol": "mrrc-token.abc123"},
                     cookies={"mrrc_auth": "from-cookie"})
        self.assertEqual(server._token_from_ws_handshake(ws), "from-cookie")
        ws = _FakeWS(headers={"sec-websocket-protocol": "other, mrrc-token.abc123"})
        self.assertEqual(server._token_from_ws_handshake(ws), "abc123")

    def test_invalid_subprotocol_characters_are_ignored(self):
        ws = _FakeWS(headers={"sec-websocket-protocol": "mrrc-token.has space"})
        self.assertEqual(server._token_from_ws_handshake(ws), "")

    def test_accept_echoes_the_offered_protocol(self):
        ws = _FakeWS(headers={"sec-websocket-protocol": "mrrc-token.abc123"})
        asyncio.run(server._ws_accept(ws))
        self.assertEqual(ws.accepted_with, "mrrc-token.abc123")

    def test_accept_without_subprotocol_keeps_none(self):
        ws = _FakeWS()
        asyncio.run(server._ws_accept(ws))
        self.assertIsNone(ws.accepted_with)

    def test_no_bare_ws_accept_remains_except_the_helper(self):
        bare = re.findall(r"await\s+ws\.accept\(\)", SERVER_SOURCE)
        self.assertEqual(len(bare), 1, "端点里仍有裸 await ws.accept()，改用 await _ws_accept(ws)")
        self.assertIn("await _ws_accept(ws)", SERVER_SOURCE)
        self.assertGreaterEqual(SERVER_SOURCE.count("await _ws_accept(ws)"), 7)


if __name__ == "__main__":
    unittest.main()
