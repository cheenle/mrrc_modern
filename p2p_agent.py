"""盒子侧 P2P agent：UPnP/IPv6 候选、证书生命周期、上报与状态缓存。

设计：docs/superpowers/specs/2026-12-21-p2p-direct-link-design.md §5。
所有门户/网络/时钟入口可注入；只有 `cert_is_usable`/`make_key_and_csr` 依赖现有
`cryptography`（`ssl_bootstrap` 已经用它）。
"""
from __future__ import annotations

import datetime
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger("mrrc.p2p")

CERT_MIN_REMAIN_DAYS = 30


def _parse_now(now):
    if now is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if isinstance(now, datetime.datetime):
        return now if now.tzinfo else now.replace(tzinfo=datetime.timezone.utc)
    return datetime.datetime.fromtimestamp(float(now), tz=datetime.timezone.utc)


def cert_is_usable(cert_pem: str, key_pem: str, names, now=None, min_days: int = CERT_MIN_REMAIN_DAYS):
    """(ok, reason)：证书 SAN 覆盖 names、未临期、与私钥配对。"""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
    except ImportError:
        return False, "cryptography 不可用"
    try:
        cert = x509.load_pem_x509_certificate(cert_pem.encode())
        key = serialization.load_pem_private_key(key_pem.encode(), password=None)
    except Exception as exc:                           # noqa: BLE001
        return False, f"证书/私钥无法解析：{exc}"
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        present = {n.lower() for n in san.get_values_for_type(x509.DNSName)}
    except x509.ExtensionNotFound:
        present = set()
    wanted = {n.lower() for n in names}
    if not wanted <= present:
        return False, f"SAN 不全：缺 {sorted(wanted - present)}"
    not_after = (cert.not_valid_after_utc if hasattr(cert, "not_valid_after_utc")
                 else cert.not_valid_after.replace(tzinfo=datetime.timezone.utc))
    days = (not_after - _parse_now(now)).total_seconds() / 86400
    if days < min_days:
        return False, f"证书剩余 {days:.1f} 天（<{min_days}）"
    pub_cert = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pub_key = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if pub_cert != pub_key:
        return False, "证书与私钥不配对"
    return True, ""


def make_key_and_csr(names, key_path: Path) -> str:
    """生成 ECDSA P-256 私钥（0600）与 CSR（SAN 恰好是 names），返回 CSR PEM。"""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    clean = sorted({str(n).strip().lower() for n in names if str(n).strip()})
    key_path = Path(key_path)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    tmp = key_path.with_name(key_path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, key_pem)
    finally:
        os.close(fd)
    tmp.replace(key_path)
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name(
               [x509.NameAttribute(NameOID.COMMON_NAME, clean[0] if clean else "mrrc")]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in clean]),
                          critical=False)
           .sign(key, hashes.SHA256()))
    return csr.public_bytes(serialization.Encoding.PEM).decode("ascii")
