"""
ATR-1000 remote configuration codec — pure, no I/O.
====================================================

Transcription of the vendor protocol browser (``dev.html``) ``REMOTE_CFG_ITEMS``
into testable builders/decoders.  Mirrors ``atr_frames.py`` conventions:

    frame = FF CMD LEN PAYLOAD
    payload field offsets below are relative to ``frame[3:]``
    multi-byte ints little-endian; char[N] NUL-padded

The five writable remote-function blocks plus WIFI/FACTORY are covered.  Every
builder produces a byte-exact payload; every decoder accepts only the
documented reply length (see ``atr_frames.REPLY_LENGTHS``).

Vendor field source (dev.html, REMOTE_CFG_ITEMS):
  hotspot  (cmd 40, payload 68): enable@0 status@1 name@2[20] pass@22[30]
                                  ip@52[4] gateway@56[4] subnet@60[4] dhcp_start@64[4]
  route    (cmd 41, payload 69): enable@0 status@1 is_dhcp@2 name@3[20] pass@23[30]
                                  ip@53[4] gateway@57[4] subnet@61[4] dns@65[4]
  internet (cmd 42, payload 62): enable@0 status@1 domain@2[20] name@22[20] pass@42[20]
  jack     (cmd 43, payload 4) : enable@0 status@1 brandId@2 jackId@3
  usb      (cmd 44, payload 6) : enable@0 status@1 baudrate@2[4 LE]
  wifi     (cmd 11, payload 142): enable@0 apName@2[20] apPass@22[30]
                                  routeName@52[20] routePass@72[30]
                                  internetName@102[20] internetPass@122[20]

Read-back frames: FLAG CMD LEN PAYLOAD, where the payload has a 3-byte header
(FLAG/CMD/LEN of the echoed request) prepended, so field offsets are +3 from
the write payload.  ``decode_*`` below strips that 3-byte echo before decoding.
"""

from __future__ import annotations

import ipaddress
import struct
from typing import Optional

try:
    from atr_frames import (
        build_frame,
        SCMD_WIFI,
        SCMD_REMOTE_HOTSPOT_CFG,
        SCMD_REMOTE_ROUTE_CFG,
        SCMD_REMOTE_INTERNET_CFG,
        SCMD_REMOTE_JACK_CFG,
        SCMD_REMOTE_USB_CFG,
        SCMD_REMOTE_STATUS_REPORT,
        SCMD_REBOOT,
        SCMD_FACTORY,
        SCMD_WIFI_RESET,
    )
except ImportError:  # pragma: no cover - allows standalone import in tests
    FLAG = 0xFF
    SCMD_WIFI, SCMD_REMOTE_HOTSPOT_CFG, SCMD_REMOTE_ROUTE_CFG = 11, 40, 41
    SCMD_REMOTE_INTERNET_CFG, SCMD_REMOTE_JACK_CFG = 42, 43
    SCMD_REMOTE_USB_CFG, SCMD_REMOTE_STATUS_REPORT = 44, 45
    SCMD_REBOOT, SCMD_FACTORY, SCMD_WIFI_RESET = 19, 250, 12

    def build_frame(cmd, payload=b""):
        return bytes((FLAG, cmd, len(payload))) + bytes(payload)


# ── helpers ──────────────────────────────────────────────────────
def _chars(value: str, n: int) -> bytes:
    """UTF-8 encode, truncate to n bytes, NUL-pad (vendor char[N])."""
    raw = str(value or "").encode("utf-8", "replace")[:n]
    return raw + b"\x00" * (n - len(raw))


def _str(buf: bytes, off: int, n: int) -> str:
    return buf[off:off + n].split(b"\x00", 1)[0].decode("utf-8", "replace")


def _ip(value: str) -> bytes:
    return ipaddress.IPv4Address(value or "0.0.0.0").packed


def _ip_str(buf: bytes, off: int) -> str:
    return str(ipaddress.IPv4Address(bytes(buf[off:off + 4])))


def _echo_strip(payload: bytes) -> bytes:
    """Config replies echo the 3-byte request header; strip it."""
    return payload[3:] if len(payload) >= 3 and payload[0] == 0xFF else payload


# ── WIFI (cmd 11) ───────────────────────────────────────────────
WIFI_PAYLOAD_LEN = 142


def build_wifi_cfg(enable: bool, ap_name: str, ap_pass: str,
                   route_name: str, route_pass: str,
                   internet_name: str = "", internet_pass: str = "") -> bytes:
    """Build the 142-byte WIFI payload (write frame ``FF 0B 8E ...``)."""
    p = bytearray(WIFI_PAYLOAD_LEN)
    p[0] = 1 if enable else 0
    p[1] = 0
    p[2:22] = _chars(ap_name, 20)
    p[22:52] = _chars(ap_pass, 30)
    p[52:72] = _chars(route_name, 20)
    p[72:102] = _chars(route_pass, 30)
    p[102:122] = _chars(internet_name, 20)
    p[122:142] = _chars(internet_pass, 20)
    return bytes(p)


def decode_wifi_cfg(reply_payload: bytes) -> Optional[dict]:
    """Decode a WIFI read-back (145-byte total reply → 142-byte payload)."""
    p = _echo_strip(reply_payload)
    if len(p) < WIFI_PAYLOAD_LEN:
        return None
    return {
        "enable": p[0] == 1,
        "ap_name": _str(p, 2, 20), "ap_pass": _str(p, 22, 30),
        "route_name": _str(p, 52, 20), "route_pass": _str(p, 72, 30),
        "internet_name": _str(p, 102, 20), "internet_pass": _str(p, 122, 20),
    }


# ── hotspot (cmd 40) ────────────────────────────────────────────
def build_hotspot_cfg(enable: bool, name: str, password: str,
                      ip: str = "10.0.0.1", gateway: str = "10.0.0.1",
                      subnet: str = "255.255.255.0",
                      dhcp_start: str = "10.0.0.2") -> bytes:
    p = bytearray(68)
    p[0] = 1 if enable else 0
    p[1] = 0
    p[2:22] = _chars(name, 20)
    p[22:52] = _chars(password, 30)
    p[52:56] = _ip(ip)
    p[56:60] = _ip(gateway)
    p[60:64] = _ip(subnet)
    p[64:68] = _ip(dhcp_start)
    return bytes(p)


def decode_hotspot_cfg(reply_payload: bytes) -> Optional[dict]:
    p = _echo_strip(reply_payload)
    if len(p) < 68:
        return None
    return {
        "enable": p[0] == 1, "status": p[1],
        "name": _str(p, 2, 20), "password": _str(p, 22, 30),
        "ip": _ip_str(p, 52), "gateway": _ip_str(p, 56),
        "subnet": _ip_str(p, 60), "dhcp_start": _ip_str(p, 64),
    }


# ── route (cmd 41) ──────────────────────────────────────────────
def build_route_cfg(enable: bool, is_dhcp: bool, name: str, password: str,
                    ip: str = "0.0.0.0", gateway: str = "0.0.0.0",
                    subnet: str = "0.0.0.0", dns: str = "0.0.0.0") -> bytes:
    p = bytearray(69)
    p[0] = 1 if enable else 0
    p[1] = 0
    p[2] = 1 if is_dhcp else 0
    p[3:23] = _chars(name, 20)
    p[23:53] = _chars(password, 30)
    p[53:57] = _ip(ip)
    p[57:61] = _ip(gateway)
    p[61:65] = _ip(subnet)
    p[65:69] = _ip(dns)
    return bytes(p)


def decode_route_cfg(reply_payload: bytes) -> Optional[dict]:
    p = _echo_strip(reply_payload)
    if len(p) < 69:
        return None
    return {
        "enable": p[0] == 1, "status": p[1], "is_dhcp": p[2] == 1,
        "name": _str(p, 3, 20), "password": _str(p, 23, 30),
        "ip": _ip_str(p, 53), "gateway": _ip_str(p, 57),
        "subnet": _ip_str(p, 61), "dns": _ip_str(p, 65),
    }


# ── internet (cmd 42) ───────────────────────────────────────────
def build_internet_cfg(enable: bool, domain: str, name: str = "",
                       password: str = "") -> bytes:
    p = bytearray(62)
    p[0] = 1 if enable else 0
    p[1] = 0
    p[2:22] = _chars(domain, 20)
    p[22:42] = _chars(name, 20)
    p[42:62] = _chars(password, 20)
    return bytes(p)


def decode_internet_cfg(reply_payload: bytes) -> Optional[dict]:
    p = _echo_strip(reply_payload)
    if len(p) < 62:
        return None
    return {
        "enable": p[0] == 1, "status": p[1],
        "domain": _str(p, 2, 20), "name": _str(p, 22, 20),
        "password": _str(p, 42, 20),
    }


# ── jack (cmd 43) / usb (cmd 44) ───────────────────────────────
def build_jack_cfg(enable: bool, brand_id: int = 0, jack_id: int = 0) -> bytes:
    p = bytearray(4)
    p[0] = 1 if enable else 0
    p[2] = brand_id & 0xFF
    p[3] = jack_id & 0xFF
    return bytes(p)


def decode_jack_cfg(reply_payload: bytes) -> Optional[dict]:
    p = _echo_strip(reply_payload)
    if len(p) < 4:
        return None
    return {"enable": p[0] == 1, "status": p[1],
            "brand_id": p[2], "jack_id": p[3]}


def build_usb_cfg(enable: bool, baudrate: int = 115200) -> bytes:
    p = bytearray(6)
    p[0] = 1 if enable else 0
    p[2:6] = struct.pack("<I", baudrate)
    return bytes(p)


def decode_usb_cfg(reply_payload: bytes) -> Optional[dict]:
    p = _echo_strip(reply_payload)
    if len(p) < 6:
        return None
    return {"enable": p[0] == 1, "status": p[1],
            "baudrate": struct.unpack("<I", p[2:6])[0]}


# ── convenience: wrap into full frames ─────────────────────────
def wifi_cfg_frame(**kw) -> bytes:
    return build_frame(SCMD_WIFI, build_wifi_cfg(**kw))


def hotspot_cfg_frame(**kw) -> bytes:
    return build_frame(SCMD_REMOTE_HOTSPOT_CFG, build_hotspot_cfg(**kw))


def route_cfg_frame(**kw) -> bytes:
    return build_frame(SCMD_REMOTE_ROUTE_CFG, build_route_cfg(**kw))


def internet_cfg_frame(**kw) -> bytes:
    return build_frame(SCMD_REMOTE_INTERNET_CFG, build_internet_cfg(**kw))


def jack_cfg_frame(**kw) -> bytes:
    return build_frame(SCMD_REMOTE_JACK_CFG, build_jack_cfg(**kw))


def usb_cfg_frame(**kw) -> bytes:
    return build_frame(SCMD_REMOTE_USB_CFG, build_usb_cfg(**kw))


def read_frame(cmd: int) -> bytes:
    """Read-back request: FF CMD 00."""
    return build_frame(cmd)


# ── remote status (cmd 45, reply 10 bytes) ─────────────────────
def decode_remote_status(reply_payload: bytes) -> Optional[dict]:
    p = _echo_strip(reply_payload)
    if len(p) < 7:
        return None
    return {
        "hotspot": p[0], "route": p[1], "internet": p[2],
        "reserved": p[3], "jack": p[4], "usb": p[5], "nc": p[6],
    }
