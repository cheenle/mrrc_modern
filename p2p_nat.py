"""UPnP IGD 端口映射与 IPv6 地址探测（标准库、可注入、无第三方依赖）。

设计：docs/superpowers/specs/2026-12-21-p2p-direct-link-design.md §5.2/§5.3。
"""
from __future__ import annotations

import ipaddress
import re
import socket
import ssl
import struct
from pathlib import Path
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urljoin
from xml.sax.saxutils import escape as _xml_escape

SSDP_ADDR = ("239.255.255.250", 1900)
IGD_SEARCH_TARGETS = (
    "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
    "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
)
WAN_SERVICES = (
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
)
ENVELOPE = (
    '<?xml version="1.0"?>'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
    '<u:{action} xmlns:u="{service}">{args}</u:{action}>'
    '</s:Body></s:Envelope>'
)


class UpnpError(RuntimeError):
    def __init__(self, code: int, message: str):
        super().__init__(f"UPnP {code}: {message}")
        self.code = code
        self.message = message


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _text(root: ET.Element, local_name: str) -> str:
    for el in root.iter():
        if _local(el.tag) == local_name:
            return (el.text or "").strip()
    return ""


def is_public_ipv4(text: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(str(text).strip())
    except ValueError:
        return False
    return bool(ip.is_global and not ip.is_multicast and not ip.is_unspecified)


def parse_default_gateway(route_text: str) -> str:
    """`/proc/net/route` → default gateway IPv4（拿不到返回空串）。"""
    for line in (route_text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "00000000":
            try:
                return socket.inet_ntoa(struct.pack("<L", int(parts[2], 16)))
            except (ValueError, struct.error):
                continue
    return ""


def default_gateway_ipv4() -> str:
    try:
        text = Path("/proc/net/route").read_text(encoding="utf-8")
    except OSError:
        return ""
    return parse_default_gateway(text)


def _ssdp_locations(timeout: float = 2.0) -> list[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    locs: list[str] = []
    # 有些家宽/中继拓扑下组播 M-SEARCH 会丢（例如盒子上游是 Wi-Fi 中继），
    # 但网关本机对单播 M-SEARCH 一定答——两者都问，发现才不靠运气。
    targets = [SSDP_ADDR]
    gw = default_gateway_ipv4()
    if gw:
        targets.append((gw, 1900))
    try:
        for st in IGD_SEARCH_TARGETS:
            msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                   "MAN: \"ssdp:discover\"\r\nMX: 1\r\n"
                   f"ST: {st}\r\n\r\n")
            for target in targets:
                try:
                    sock.sendto(msg.encode("ascii"), target)
                except OSError:
                    pass
        while True:
            try:
                data, _addr = sock.recvfrom(65507)
            except (socket.timeout, OSError):
                break
            for line in data.decode("latin-1", "replace").splitlines():
                if line.lower().startswith("location:"):
                    loc = line.split(":", 1)[1].strip()
                    if loc and loc not in locs:
                        locs.append(loc)
        return locs
    finally:
        sock.close()


def _http_get(url: str, timeout: float = 3.0) -> str:
    with urllib.request.urlopen(url, timeout=timeout, context=ssl.create_default_context()) as resp:
        return resp.read().decode("utf-8", "replace")


def parse_igd_description(xml_text: str, location: str) -> dict | None:
    """从设备描述 XML 里找 WANIPConnection/WANPPPConnection 服务。"""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    for svc in root.iter():
        if _local(svc.tag) != "service":
            continue
        st = cu = ""
        for child in svc:
            name = _local(child.tag)
            if name == "serviceType":
                st = (child.text or "").strip()
            elif name == "controlURL":
                cu = (child.text or "").strip()
        if st in WAN_SERVICES and cu:
            return {"service_type": st, "control_url": urljoin(location, cu),
                    "location": location}
    return None


def discover_igd(*, timeout: float = 2.0, search=None, fetch=None) -> dict | None:
    """找一个可用的 IGD 服务；找不到返回 None（调用方记原因）。"""
    search_fn = search or _ssdp_locations
    fetch_fn = fetch or _http_get
    try:
        locations = list(search_fn(timeout))
    except Exception:                                  # noqa: BLE001
        return None
    for loc in locations:
        try:
            xml = fetch_fn(loc)
        except Exception:                              # noqa: BLE001
            continue
        info = parse_igd_description(xml, loc)
        if info:
            return info
    return None


def local_ipv4() -> str:
    """出站接口的 LAN IPv4（不真的发包）。拿不到返回空串。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def _http_post(url: str, body: bytes, headers: dict, timeout: float = 3.0) -> str:
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as resp:
        return resp.read().decode("utf-8", "replace")


class UpnpIgd:
    """一个 IGD 服务上的 SOAP 客户端；`post(url, body, headers, timeout)` 可注入。"""

    def __init__(self, info: dict, *, post=None, timeout: float = 3.0, lease: int = 3600):
        self.service_type = info["service_type"]
        self.control_url = info["control_url"]
        self._post = post or _http_post
        self.timeout = timeout
        self.lease = int(lease)

    def _soap(self, action: str, args: dict[str, str]) -> ET.Element:
        arg_xml = "".join(f"<{k}>{_xml_escape(str(v))}</{k}>" for k, v in args.items())
        body = ENVELOPE.format(action=action, service=self.service_type, args=arg_xml).encode("utf-8")
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"{self.service_type}#{action}"',
        }
        text = self._post(self.control_url, body, headers, self.timeout)
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise UpnpError(-1, f"SOAP 响应无法解析: {exc}") from exc
        for el in root.iter():
            if _local(el.tag) == "UPnPError":
                code, desc = -1, ""
                for child in el:
                    name = _local(child.tag)
                    if name == "errorCode":
                        try:
                            code = int((child.text or "").strip())
                        except ValueError:
                            pass
                    elif name == "errorDescription":
                        desc = (child.text or "").strip()
                raise UpnpError(code, desc or "UPnP error")
        return root

    def get_external_ip(self) -> str:
        root = self._soap("GetExternalIPAddress", {})
        return _text(root, "NewExternalIPAddress")

    def add_mapping(self, external_port: int, internal_client: str, internal_port: int,
                    description: str = "MRRC P2P", lease: int | None = None) -> None:
        self._soap("AddPortMapping", {
            "NewRemoteHost": "",
            "NewExternalPort": str(int(external_port)),
            "NewProtocol": "TCP",
            "NewInternalPort": str(int(internal_port)),
            "NewInternalClient": internal_client,
            "NewEnabled": "1",
            "NewPortMappingDescription": description,
            "NewLeaseDuration": str(int(self.lease if lease is None else lease)),
        })

    def delete_mapping(self, external_port: int) -> None:
        self._soap("DeletePortMapping", {
            "NewRemoteHost": "",
            "NewExternalPort": str(int(external_port)),
            "NewProtocol": "TCP",
        })

    def verify_mapping(self, external_port: int) -> bool:
        try:
            root = self._soap("GetSpecificPortMappingEntry", {
                "NewRemoteHost": "",
                "NewExternalPort": str(int(external_port)),
                "NewProtocol": "TCP",
            })
        except UpnpError as exc:
            if exc.code == 714:
                return False
            raise
        return bool(_text(root, "NewInternalClient"))


_IPV6_LINE = re.compile(r"inet6\s+([0-9a-fA-F:]+)/(\d+)\s+.*scope global")


def parse_ipv6_global(text: str, limit: int = 3) -> list[str]:
    """从 `ip -o -6 addr show scope global` 的文本里取全局地址（跳过 temporary/deprecated）。"""
    out: list[str] = []
    for line in (text or "").splitlines():
        if "temporary" in line or "deprecated" in line:
            continue
        m = _IPV6_LINE.search(line)
        if not m:
            continue
        try:
            ip = ipaddress.IPv6Address(m.group(1))
        except ValueError:
            continue
        if not ip.is_global:
            continue
        if str(ip) not in out:
            out.append(str(ip))
        if len(out) >= limit:
            break
    return out


def read_ipv6_addresses(runner=None, limit: int = 3) -> list[str]:
    """Linux 盒子上的全局 IPv6 地址；命令失败/非 Linux 返回 []（调用方当作无 IPv6 候选）。"""
    run = runner or subprocess.run
    try:
        proc = run(["ip", "-o", "-6", "addr", "show", "scope", "global"],
                   capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    if getattr(proc, "returncode", 1) != 0:
        return []
    return parse_ipv6_global(proc.stdout or "", limit=limit)
