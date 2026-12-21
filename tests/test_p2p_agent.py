"""p2p_agent.py / cloud_hub P2P 封装的测试。"""
from __future__ import annotations

import json
import unittest
from unittest import mock

import cloud_hub


class CloudHubP2PTests(unittest.TestCase):
    def test_p2p_report_encodes_json_fields_and_route(self):
        with mock.patch.object(cloud_hub, "_post", return_value={"ok": True}) as post:
            cloud_hub.p2p_report("https://p.example", "BG1ZZ", "tok",
                                 {"candidates": [{"kind": "ipv6", "ip": "2606:4700::1",
                                                  "port": 8888}],
                                  "cert": {"not_after": 1, "names_ok": True}})
        portal, route, payload = post.call_args[0]
        self.assertEqual(route, "/p2p/report")
        self.assertEqual(payload["callsign"], "BG1ZZ")
        self.assertEqual(payload["token"], "tok")
        self.assertEqual(json.loads(payload["candidates"])[0]["ip"], "2606:4700::1")
        self.assertEqual(json.loads(payload["cert"])["names_ok"], True)
        self.assertEqual(payload["agent_version"], "1")

    def test_p2p_cert_posts_csr(self):
        with mock.patch.object(cloud_hub, "_post", return_value={"status": "pending"}) as post:
            reply = cloud_hub.p2p_cert("https://p.example", "BG1ZZ", "tok", "CSR-PEM")
        self.assertEqual(reply, {"status": "pending"})
        _, route, payload = post.call_args[0]
        self.assertEqual(route, "/p2p/cert")
        self.assertEqual(payload, {"callsign": "BG1ZZ", "token": "tok", "csr": "CSR-PEM"})


if __name__ == "__main__":
    unittest.main()
