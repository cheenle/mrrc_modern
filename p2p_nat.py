"""UPnP IGD 端口映射与 IPv6 地址探测（标准库、可注入、无第三方依赖）。

设计：docs/superpowers/specs/2026-12-21-p2p-direct-link-design.md §5.2/§5.3。
"""
from __future__ import annotations

import ipaddress
import re
import socket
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


def _ssdp_locations(timeout: float = 2.0) -> list[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    locs: list[str] = []
    try:
        for st in IGD_SEARCH_TARGETS:
            msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                   "MAN: \"ssdp:discover\"\r\nMX: 1\r\n"
                   f"ST: {st}\r\n\r\n")
            try:
                sock.sendto(msg.encode("ascii"), SSDP_ADDR)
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
    with urllib.request.urlopen(url, timeout=timeout) as resp:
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
