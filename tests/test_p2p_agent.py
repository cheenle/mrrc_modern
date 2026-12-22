"""p2p_agent.py / cloud_hub P2P 封装的测试。"""
from __future__ import annotations

import datetime
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cloud_hub
import p2p_agent
import p2p_nat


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


def _make_self_signed(names):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=90))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]),
                           critical=False)
            .sign(key, hashes.SHA256()))
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return cert_pem, key_pem


class CertHelperTests(unittest.TestCase):
    def test_cert_covers_names_and_not_near_expiry(self):
        cert, key = _make_self_signed(["a.example.net", "b.example.net"])
        ok, reason = p2p_agent.cert_is_usable(
            cert, key, ["a.example.net", "b.example.net"],
            now=datetime.datetime.now(datetime.timezone.utc))
        self.assertTrue(ok, reason)
        ok, reason = p2p_agent.cert_is_usable(
            cert, key, ["a.example.net", "c.example.net"],
            now=datetime.datetime.now(datetime.timezone.utc))
        self.assertFalse(ok)
        self.assertIn("SAN", reason)

    def test_csr_has_requested_sans_and_key_matches(self):
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.hazmat.primitives.asymmetric import ec
        with tempfile.TemporaryDirectory() as td:
            key_path = Path(td) / "pending.key"
            csr = p2p_agent.make_key_and_csr(["a.example.net", "a-p2p.example.net"], key_path)
            key_bytes = key_path.read_bytes()
        req = x509.load_pem_x509_csr(csr.encode())
        self.assertTrue(req.is_signature_valid)
        san = req.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertEqual(set(san.get_values_for_type(x509.DNSName)),
                         {"a.example.net", "a-p2p.example.net"})
        key = load_pem_private_key(key_bytes, password=None)
        self.assertIsInstance(key, ec.EllipticCurvePrivateKey)
        self.assertEqual(key.public_key().public_numbers(), req.public_key().public_numbers())


class _FakeIgd:
    def __init__(self, ext="8.8.8.8", fail_add=None):
        self.ext = ext
        self.fail_add = fail_add
        self.added = []
        self.deleted = []
        self.verified = []
        self.verified_flag = True

    def get_external_ip(self):
        return self.ext

    def add_mapping(self, external_port, internal_client, internal_port, **kw):
        if self.fail_add:
            raise self.fail_add
        self.added.append((external_port, internal_client, internal_port))

    def delete_mapping(self, external_port):
        self.deleted.append(external_port)

    def verify_mapping(self, external_port):
        self.verified.append(external_port)
        return self.verified_flag


class _FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


def _cert_for_key(key_path: Path, names):
    """用 pending.key 签一张自签证书（单测 `cert_is_usable` 的配对/SAN 检查）。"""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    key = load_pem_private_key(key_path.read_bytes(), password=None)
    now = datetime.datetime.now(datetime.timezone.utc)
    subject = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, names[0])])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=90))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]),
                           critical=False)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


class AgentTests(unittest.TestCase):
    def _agent(self, tmp: Path, *, status=None, report=None, cert=None, igd=None, v6=None):
        self.status_calls = []
        self.report_payloads = []
        self.cert_replies = list(cert or [])

        def status_fn():
            self.status_calls.append(1)
            return status or {"status": "granted",
                              "p2p": {"enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net"}}

        def report_fn(payload):
            self.report_payloads.append(payload)
            if callable(report):
                return report(payload)
            return {"ok": True, "p2p": {"enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net",
                                        "state": "pending", "urls": [], "reason": ""}}

        def cert_fn(csr):
            return self.cert_replies.pop(0) if self.cert_replies else {"status": "pending"}

        return p2p_agent.P2PAgent(
            portal="https://p.example", callsign="BG1ZZ", token="tok",
            entry_hosts=["bg1zz.mrrc.vlsc.net"],
            web_port=8888, cert_path=tmp / "server.crt", key_path=tmp / "server.key",
            pending_key_path=tmp / "pending.key",
            status_fn=status_fn, report_fn=report_fn, cert_fn=cert_fn,
            discover_fn=lambda: (igd or _FakeIgd()),
            ipv6_fn=lambda: (v6 if v6 is not None else ["2606:4700::1111"]),
            local_ipv4_fn=lambda: "192.168.1.50",
            clock=_FakeClock(), sleep_fn=lambda s: None)

    def test_disabled_p2p_in_status_reports_disabled_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            agent = self._agent(tmp, status={"status": "granted",
                                             "p2p": {"enabled": False, "host": ""}})
            agent.run_once()
            snap = agent.snapshot()
        self.assertFalse(snap["enabled"])
        self.assertEqual(snap["state"], "disabled")
        self.assertEqual(snap["urls"], [])
        self.assertEqual(self.report_payloads, [])

    def test_reports_upnp_and_ipv6_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            igd = _FakeIgd()
            agent = self._agent(tmp, igd=igd, v6=["2606:4700::1111"])
            agent.run_once()
            payload = self.report_payloads[0]
            snap = agent.snapshot()
        kinds = {c["kind"] for c in payload["candidates"]}
        self.assertEqual(kinds, {"ipv4_upnp", "ipv6"})
        self.assertIn((8888, "192.168.1.50", 8888), igd.added)
        self.assertTrue(snap["enabled"])
        self.assertEqual(snap["state"], "pending")

    def test_transient_report_failure_keeps_last_direct_url(self):
        """丢包导致一次上报超时，不得把上次已验证的直连 URL 清空。"""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            calls = []

            def report(payload):
                calls.append(payload)
                if len(calls) == 1:
                    return {"ok": True, "p2p": {
                        "enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net",
                        "state": "direct",
                        "urls": ["https://bg1zz-p2p.mrrc.vlsc.net:8888"],
                        "reason": ""}}
                raise RuntimeError("timed out")

            agent = self._agent(tmp, report=report)
            agent.run_once()
            first = agent.snapshot()
            self.assertEqual(first["state"], "direct")
            self.assertEqual(first["urls"], ["https://bg1zz-p2p.mrrc.vlsc.net:8888"])
            agent.run_once()
            snap = agent.snapshot()
        self.assertTrue(snap["enabled"])
        self.assertEqual(snap["state"], "direct")
        self.assertEqual(snap["urls"], ["https://bg1zz-p2p.mrrc.vlsc.net:8888"])
        self.assertIn("上报失败", snap["reason"])

    def test_static_ipv4_candidate_when_upnp_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cert_pem, key_pem = _make_self_signed(
                ["bg1zz.mrrc.vlsc.net", "bg1zz-p2p.mrrc.vlsc.net"])
            (tmp / "server.crt").write_text(cert_pem, encoding="utf-8")
            (tmp / "server.key").write_text(key_pem, encoding="utf-8")
            agent = p2p_agent.P2PAgent(
                portal="https://p.example", callsign="BG1ZZ", token="tok",
                entry_hosts=["bg1zz.mrrc.vlsc.net"], web_port=8888,
                cert_path=tmp / "server.crt", key_path=tmp / "server.key",
                pending_key_path=tmp / "pending.key",
                status_fn=lambda: {"status": "granted",
                                   "p2p": {"enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net"}},
                report_fn=lambda payload: (self.report_payloads.append(payload) or {
                    "ok": True, "p2p": {"enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net",
                                        "state": "pending", "urls": [], "reason": ""}}),
                cert_fn=lambda csr: {"status": "pending"},
                discover_fn=lambda: None, ipv6_fn=lambda: [], local_ipv4_fn=lambda: "",
                clock=_FakeClock(), sleep_fn=lambda s: None, static_ipv4="8.8.8.8")
            self.report_payloads = []
            agent.run_once()
            payload = self.report_payloads[0]
        self.assertEqual(payload["candidates"],
                         [{"kind": "ipv4_static", "ip": "8.8.8.8", "port": 8888}])

    def test_upnp_718_gives_reason_and_no_ipv4_candidate(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            igd = _FakeIgd(fail_add=p2p_nat.UpnpError(718, "Conflict"))
            agent = self._agent(tmp, igd=igd, v6=[])
            cert_pem, key_pem = _make_self_signed(
                ["bg1zz.mrrc.vlsc.net", "bg1zz-p2p.mrrc.vlsc.net"])
            (tmp / "server.crt").write_text(cert_pem, encoding="utf-8")
            (tmp / "server.key").write_text(key_pem, encoding="utf-8")
            agent.run_once()
            payload = self.report_payloads[0]
            reason = agent.snapshot()["reason"]
        self.assertEqual(payload["candidates"], [])
        self.assertIn("UPnP", reason)

    def test_cert_request_flow_installs_once_and_calls_callback(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            installed = []
            agent = p2p_agent.P2PAgent(
                portal="https://p.example", callsign="BG1ZZ", token="tok",
                entry_hosts=["bg1zz.mrrc.vlsc.net"], web_port=8888,
                cert_path=tmp / "server.crt", key_path=tmp / "server.key",
                pending_key_path=tmp / "pending.key",
                status_fn=lambda: {"status": "granted",
                                   "p2p": {"enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net"}},
                report_fn=lambda payload: {"ok": True, "p2p": {
                    "enabled": True, "host": "bg1zz-p2p.mrrc.vlsc.net",
                    "state": "pending", "urls": [], "reason": ""}},
                cert_fn=lambda csr: {"status": "pending"},
                discover_fn=lambda: None, ipv6_fn=lambda: [], local_ipv4_fn=lambda: "",
                on_cert_installed=installed.append,
                clock=_FakeClock(), sleep_fn=lambda s: None)
            agent.run_once()
            self.assertTrue((tmp / "pending.key").exists())
            self.assertFalse((tmp / "server.crt").exists())
            self.assertEqual(installed, [])
            names = ["bg1zz.mrrc.vlsc.net", "bg1zz-p2p.mrrc.vlsc.net"]
            ready_cert = _cert_for_key(tmp / "pending.key", names)
            agent._cert_fn = lambda csr: {"status": "ready", "cert": ready_cert}
            agent.run_once()
            self.assertTrue((tmp / "server.crt").exists())
            if os.name == "posix":
                self.assertEqual((tmp / "server.key").stat().st_mode & 0o777, 0o600)
            self.assertEqual(len(installed), 1)
            self.assertIn("BEGIN CERTIFICATE", installed[0])
            agent.run_once()
            self.assertEqual(len(installed), 1)


if __name__ == "__main__":
    unittest.main()
