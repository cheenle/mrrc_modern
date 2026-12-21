"""p2p_agent.py / cloud_hub P2P 封装的测试。"""
from __future__ import annotations

import datetime
import json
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


if __name__ == "__main__":
    unittest.main()
