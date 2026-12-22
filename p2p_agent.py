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


class P2PAgent:
    """后台循环：门户 /status → 证书 → UPnP/IPv6 候选 → /p2p/report → 快照。"""

    def __init__(self, *, portal: str, callsign: str, token: str, entry_hosts: list[str],
                 web_port: int, cert_path: Path, key_path: Path, pending_key_path: Path,
                 status_fn, report_fn, cert_fn, discover_fn=None, ipv6_fn=None,
                 local_ipv4_fn=None, on_cert_installed=None, clock=time.time,
                 sleep_fn=time.sleep, interval: float = 30.0, enabled: bool = True,
                 static_ipv4: str = ""):
        import p2p_nat

        self.portal = portal
        self.callsign = callsign
        self.token = token
        self.entry_hosts = [str(h).lower() for h in entry_hosts if str(h).strip()]
        self.web_port = int(web_port)
        self.cert_path = Path(cert_path)
        self.key_path = Path(key_path)
        self.pending_key_path = Path(pending_key_path)
        self._status_fn = status_fn
        self._report_fn = report_fn
        self._cert_fn = cert_fn
        self._discover_fn = discover_fn or p2p_nat.discover_igd
        self._ipv6_fn = ipv6_fn or p2p_nat.read_ipv6_addresses
        self._local_ipv4_fn = local_ipv4_fn or p2p_nat.local_ipv4
        self._on_cert_installed = on_cert_installed
        self._clock = clock
        self._sleep = sleep_fn
        self.interval = max(1.0, float(interval))
        self.enabled = bool(enabled)
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._snapshot = {"enabled": False, "state": "disabled", "urls": [], "reason": ""}
        self._static_ipv4 = str(static_ipv4 or "").strip()
        self._igd = None
        self._external_ip = ""
        self._mapping_at = 0.0
        self._mapping_port = 0
        self._pending_csr = ""
        self._pending_names: list[str] = []
        self._cert_retry_at = 0.0
        self._cert_reason = ""
        self._nat_reason = ""

    # ---- 快照 ----
    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._snapshot)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="p2p-agent", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._igd is not None and self._mapping_port:
            try:
                self._igd.delete_mapping(self._mapping_port)
            except Exception:                          # noqa: BLE001
                pass

    def _run(self):
        while True:
            try:
                self.run_once()
            except Exception as exc:                   # noqa: BLE001
                logger.warning("p2p agent cycle failed: %s", exc)
            if self._stop.wait(self.interval):
                return

    # ---- 证书 ----
    def _cert_report(self, names: list[str]) -> dict:
        cert_pem = key_pem = ""
        try:
            cert_pem = self.cert_path.read_text(encoding="utf-8")
            key_pem = self.key_path.read_text(encoding="utf-8")
            ok, _ = cert_is_usable(cert_pem, key_pem, names, now=self._clock())
        except OSError:
            ok = False
        not_after = 0
        try:
            from cryptography import x509
            cert = x509.load_pem_x509_certificate(cert_pem.encode())
            na = (cert.not_valid_after_utc if hasattr(cert, "not_valid_after_utc")
                  else cert.not_valid_after.replace(tzinfo=datetime.timezone.utc))
            not_after = int(na.timestamp())
        except Exception:                              # noqa: BLE001
            pass
        return {"not_after": not_after, "names_ok": bool(ok)}

    def _ensure_cert(self, names: list[str], now: float) -> None:
        try:
            cert_pem = self.cert_path.read_text(encoding="utf-8")
            key_pem = self.key_path.read_text(encoding="utf-8")
        except OSError:
            cert_pem = key_pem = ""
        ok, _reason = cert_is_usable(cert_pem, key_pem, names, now=now)
        if ok:
            self._cert_reason = ""
            return
        if now < self._cert_retry_at:
            return
        if not self._pending_csr or self._pending_names != names:
            self._pending_csr = make_key_and_csr(names, self.pending_key_path)
            self._pending_names = list(names)
        try:
            reply = self._cert_fn(self._pending_csr) or {}
        except Exception as exc:                       # noqa: BLE001 — 门户不可达下次再试
            self._cert_reason = f"证书请求失败：{exc}"
            return
        status = str(reply.get("status") or "")
        if status == "pending":
            self._cert_reason = "等待门户签发证书"
            return
        if status == "error":
            self._cert_reason = str(reply.get("error") or "证书签发失败")
            try:
                self._cert_retry_at = now + float(reply.get("retry_after") or 600)
            except (TypeError, ValueError):
                self._cert_retry_at = now + 600
            return
        if status != "ready":
            self._cert_reason = f"证书接口未知状态：{status!r}"
            return
        fullchain = str(reply.get("cert") or "")
        try:
            key_pem = self.pending_key_path.read_text(encoding="utf-8")
        except OSError:
            self._cert_reason = "pending.key 丢失"
            return
        good, why = cert_is_usable(fullchain, key_pem, names, now=now)
        if not good:
            self._cert_reason = f"拒绝安装证书：{why}"
            self._pending_csr = ""
            self._pending_names = []
            return
        self._write_pair(fullchain, key_pem)
        self._pending_csr = ""
        self._pending_names = []
        self._cert_reason = ""
        if self._on_cert_installed:
            try:
                self._on_cert_installed(fullchain)
            except Exception as exc:                   # noqa: BLE001
                logger.warning("p2p on_cert_installed failed: %s", exc)

    def _write_pair(self, cert_pem: str, key_pem: str) -> None:
        self.cert_path.parent.mkdir(parents=True, exist_ok=True)
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        ktmp = self.key_path.with_name(self.key_path.name + ".new")
        ctmp = self.cert_path.with_name(self.cert_path.name + ".new")
        fd = os.open(ktmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, key_pem.encode())
        finally:
            os.close(fd)
        ctmp.write_text(cert_pem, encoding="utf-8")
        ktmp.replace(self.key_path)
        ctmp.replace(self.cert_path)

    # ---- 候选 ----
    def _ipv4_candidate(self, now: float) -> dict | None:
        import p2p_nat
        if not self.enabled:
            return None
        if self._igd is None:
            info = self._discover_fn()
            if not info:
                self._nat_reason = "UPnP 不可用（未发现 IGD）"
                return None
            self._igd = p2p_nat.UpnpIgd(info) if isinstance(info, dict) else info
        igd = self._igd
        try:
            if now - self._mapping_at >= 1500 or self._mapping_port != self.web_port:
                ext = igd.get_external_ip()
                if not p2p_nat.is_public_ipv4(ext):
                    self._nat_reason = "无公网 IPv4（CGNAT/私网）"
                    return None
                internal = self._local_ipv4_fn() or ""
                if not internal:
                    self._nat_reason = "无法确定盒子 LAN 地址"
                    return None
                try:
                    igd.add_mapping(self.web_port, internal, self.web_port)
                except Exception as exc:               # noqa: BLE001
                    code = getattr(exc, "code", None)
                    if code == 718:
                        self._nat_reason = f"UPnP 端口 {self.web_port} 被占用"
                    else:
                        self._nat_reason = f"UPnP 映射失败：{exc}"
                    return None
                if not igd.verify_mapping(self.web_port):
                    self._nat_reason = "UPnP 映射核对失败"
                    return None
                self._external_ip = ext
                self._mapping_at = now
                self._mapping_port = self.web_port
            if not p2p_nat.is_public_ipv4(self._external_ip):
                self._nat_reason = "无公网 IPv4（CGNAT/私网）"
                return None
            self._nat_reason = ""
            return {"kind": "ipv4_upnp", "ip": self._external_ip, "port": self.web_port}
        except Exception as exc:                       # noqa: BLE001
            self._nat_reason = f"UPnP 失败：{exc}"
            return None

    def _candidates(self, now: float) -> tuple[list[dict], str]:
        import p2p_nat
        out = []
        v4 = self._ipv4_candidate(now)
        if not v4 and self._static_ipv4 and p2p_nat.is_public_ipv4(self._static_ipv4):
            v4 = {"kind": "ipv4_static", "ip": self._static_ipv4, "port": self.web_port}
            self._nat_reason = ""
        if v4:
            out.append(v4)
        try:
            addrs = list(self._ipv6_fn() or [])[:3]
        except Exception:                              # noqa: BLE001
            addrs = []
        for addr in addrs:
            out.append({"kind": "ipv6", "ip": str(addr), "port": self.web_port})
        reasons = []
        if not v4 and self._nat_reason:
            reasons.append(self._nat_reason)
        if not addrs:
            reasons.append("无公网 IPv6")
        return out[:4], "；".join(reasons)

    # ---- 一轮 ----
    def run_once(self) -> None:
        now = self._clock()
        if not self.enabled:
            with self._lock:
                self._snapshot = {"enabled": False, "state": "disabled", "urls": [],
                                  "reason": "MRRC_P2P=0"}
            return
        try:
            state = self._status_fn() or {}
        except Exception as exc:                       # noqa: BLE001
            with self._lock:
                cur = dict(self._snapshot)
                cur["reason"] = f"门户不可达：{exc}"
                self._snapshot = cur
            return
        p2p_info = state.get("p2p") if isinstance(state, dict) else None
        if state.get("status") != "granted" or not isinstance(p2p_info, dict) \
                or not p2p_info.get("enabled") or not p2p_info.get("host"):
            with self._lock:
                self._snapshot = {"enabled": False, "state": "disabled", "urls": [],
                                  "reason": "门户未启用 P2P 或尚未批准"}
            return
        host = str(p2p_info["host"]).lower()
        names = sorted(set(self.entry_hosts) | {host})
        self._ensure_cert(names, now)
        candidates, local_reason = self._candidates(now)
        cert_report = self._cert_report(names)
        payload = {"candidates": candidates, "cert": cert_report}
        try:
            reply = self._report_fn(payload) or {}
        except Exception as exc:                       # noqa: BLE001
            with self._lock:
                cur = dict(self._snapshot)
                cur["enabled"] = True
                # 丢包/超时下上报失败是瞬态的（2026-12-22 bg2hco：Hub↔盒子 50–70% 丢包）。
                # 保留上一次已验证的直连 URL，否则一次请求超时就会让 /api/p2p 暂时
                # 变成空列表，客户端白白回到中转；真失效时客户端直连失败会立即回落。
                if not cur.get("urls"):
                    cur["state"] = "pending"
                cur["reason"] = f"上报失败：{exc}"
                self._snapshot = cur
            return
        p2p = reply.get("p2p") if isinstance(reply, dict) else None
        if not isinstance(p2p, dict):
            p2p = {}
        reason = str(p2p.get("reason") or "")
        if not reason and not p2p.get("urls"):
            reason = local_reason or self._cert_reason or ""
        with self._lock:
            self._snapshot = {
                "enabled": bool(p2p.get("enabled", True)),
                "state": str(p2p.get("state") or "pending"),
                "urls": list(p2p.get("urls") or []),
                "reason": reason,
            }
