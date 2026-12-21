"""server.py 的 P2P 接线测试（不启动 uvicorn、不碰网络）。"""
from __future__ import annotations

import unittest
from unittest import mock

import server


class P2PPayloadTests(unittest.TestCase):
    def test_no_agent_returns_disabled_shape(self):
        with mock.patch.object(server, "_p2p_agent", None):
            payload = server._p2p_payload()
        self.assertEqual(payload, {"enabled": False, "state": "disabled",
                                   "urls": [], "reason": ""})

    def test_agent_snapshot_is_returned_verbatim_copy(self):
        class FakeAgent:
            def snapshot(self):
                return {"enabled": True, "state": "direct",
                        "urls": ["https://bg1zz-p2p.mrrc.vlsc.net:8888"], "reason": ""}

        with mock.patch.object(server, "_p2p_agent", FakeAgent()):
            payload = server._p2p_payload()
        self.assertEqual(payload["state"], "direct")
        self.assertEqual(payload["urls"], ["https://bg1zz-p2p.mrrc.vlsc.net:8888"])

    def test_route_is_registered_and_not_public(self):
        paths = {getattr(r, "path", "") for r in server.app.routes}
        self.assertIn("/api/p2p", paths)
        self.assertNotIn("/api/p2p", server.PUBLIC_PATHS)

    def test_entry_hosts_derives_from_cloud_entries(self):
        settings = {
            "MRRC_CLOUD_ENTRY": "https://bg1zz.mrrc.vlsc.net/",
            "MRRC_CLOUD_ENTRY_HAM": "https://bg1zz.mrrc6.vlsc.net:1396/",
        }
        self.assertEqual(server._p2p_entry_hosts(settings),
                         ["bg1zz.mrrc.vlsc.net", "bg1zz.mrrc6.vlsc.net"])


if __name__ == "__main__":
    unittest.main()
