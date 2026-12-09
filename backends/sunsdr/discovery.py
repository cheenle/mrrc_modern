"""Find a SunSDR2 DX whose LAN address changed (DHCP, new router, re-cable).

The DX has no hostname: ExpertSDR3 addresses it by IPv4, and the address is
whatever DHCP handed out — on 2026-12-09 this box saw the same radio answer on
192.168.16.200, then 192.168.1.52, then 192.168.1.53 within one afternoon.
Every move broke the start-up with a log line that reads like the radio is
broken ("cannot resolve device host"), so the backend needs a way to *find* it
instead of being told where it is.

Two mechanisms, cheapest first:

1. **The vendor's discovery probe** (`32 FF 00 1A …`), broadcast on UDP 50001.
   An idle radio answers 24 bytes carrying its serial and its own IP.  This is
   what ExpertSDR3 does; the bytes below are a verbatim capture.
2. **MAC match in the ARP cache.**  A radio that is already streaming to
   another client still answers ARP, and its MAC never changes.  Sending one
   UDP datagram to every address in the /24 forces the kernel to resolve them,
   then the ARP table names the owner of that MAC.

Stdlib only, every external effect behind an injectable runner: the tests need
neither a radio nor a network.
"""
from __future__ import annotations

import logging
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

#: Discovery probe captured from ExpertSDR3 2.0.2 (2026-12-09, UDP 50001).
#: magic ``32 FF`` + cmd ``00 1A`` + 18 zero bytes + CRC32 ``CC E6``.
PROBE_FRAME = bytes.fromhex(
    "32ff001a" + "00" * 18 + "cce6")

#: The reply's command word is the probe's, byte-swapped: ``32 FF 01 1A``.
REPLY_CMD = b"\x01\x1a"

#: UDP port every SunSDR listens on for control/discovery.
DISCOVERY_PORT = 50001


@dataclass(frozen=True)
class Device:
    """One radio that answered, with what the two mechanisms can see."""

    ip: str
    serial: int = 0
    source: str = "discovery"      # "discovery" | "arp"

    @property
    def serial_hex(self) -> str:
        return f"{self.serial:04X}"


def parse_reply(data: bytes) -> Optional[Device]:
    """Parse a discovery answer; ``None`` when it is not one.

    Layout (24 B, capture-verified)::

        32 ff | 01 1a | serial(u16 LE) | 00 00 | 42 25 | ip(u32) | ip(u32) | crc
    """
    if len(data) < 18 or data[:2] != b"\x32\xff" or data[2:4] != REPLY_CMD:
        return None
    serial = struct.unpack_from("<H", data, 4)[0]
    # Two copies of the device's own IPv4 follow the fixed 0x0000 0x4225 pair.
    ip_bytes = data[10:14]
    ip = ".".join(str(b) for b in ip_bytes) if len(ip_bytes) == 4 else ""
    return Device(ip=ip, serial=serial, source="discovery")


def normalize_mac(text: str) -> str:
    """``0:ee:0:0:4e:6e`` / ``00-EE-00-4E-6E`` → ``00:ee:00:4e:6e``."""
    raw = text.strip().lower().replace("-", ":").replace(".", ":")
    parts = [p for p in raw.split(":") if p]
    if len(parts) != 6:
        return ""
    try:
        return ":".join(f"{int(p, 16):02x}" for p in parts)
    except ValueError:
        return ""


def parse_arp_table(text: str) -> dict:
    """MAC → IP from ``arp -an`` (macOS) or ``/proc/net/arp`` (Linux).

    macOS: ``? (192.168.1.53) at 0:ee:0:0:4e:6e on en0 ifscope [ethernet]``
    Linux: ``192.168.1.53  0x1  0x2  00:ee:00:4e:6e  *  eth0``
    Rows without a complete address (``(incomplete)``) are skipped.
    """
    table: dict[str, str] = {}
    for line in text.splitlines():
        ip = ""
        mac = ""
        if " at " in line:
            head, _, tail = line.partition(" at ")
            if "(" in head and ")" in head:
                ip = head.split("(")[1].split(")")[0].strip()
            mac = tail.split()[0] if tail.split() else ""
        else:
            cols = line.split()
            if len(cols) >= 4 and cols[0].count(".") == 3:
                ip, mac = cols[0], cols[3]
        norm = normalize_mac(mac)
        if ip and norm:
            table.setdefault(norm, ip)
    return table


def local_ipv4() -> str:
    """The address of the default-route interface (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 53))
            return s.getsockname()[0]
    except OSError:
        return ""


def _prefix(ip: str) -> str:
    """``192.168.1.53`` → ``192.168.1`` (the /24 every home LAN here uses)."""
    parts = ip.split(".")
    return ".".join(parts[:3]) if len(parts) == 4 else ""


def sweep(prefix: str, port: int = 9) -> None:
    """Touch every host in the /24 so the kernel fills its ARP cache."""
    if not prefix:
        return
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for host in range(1, 255):
            try:
                s.sendto(b"\x00", (f"{prefix}.{host}", port))
            except OSError:
                pass


def _default_arp_reader() -> str:
    try:
        return subprocess.run(["arp", "-an"], capture_output=True, text=True,
                              timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        try:
            with open("/proc/net/arp", "r", encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return ""


def find_by_mac(mac: str, *,
                arp_reader: Optional[Callable[[], str]] = None,
                sweeper: Optional[Callable[[str], None]] = None,
                prefix: str = "",
                settle_s: float = 1.2) -> Optional[Device]:
    """Locate the radio by its (immutable) MAC address."""
    want = normalize_mac(mac)
    if not want:
        return None
    prefix = prefix or _prefix(local_ipv4())
    (sweeper or sweep)(prefix)
    if settle_s:
        time.sleep(settle_s)
    table = parse_arp_table((arp_reader or _default_arp_reader)())
    ip = table.get(want)
    return Device(ip=ip, source="arp") if ip else None


def probe(timeout: float = 1.5,
          targets: Optional[Iterable[str]] = None,
          sender: Optional[Callable[[socket.socket, Iterable[str]], None]] = None,
          receiver: Optional[Callable[[socket.socket, float], list]] = None,
          ) -> list:
    """Broadcast the vendor probe and collect every answer.

    The radio answers only while it is idle; a radio that is already streaming
    to another client stays silent — use :func:`find_by_mac` for that case.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.25)
        dests = list(targets) if targets is not None else (
            "255.255.255.255", f"{_prefix(local_ipv4())}.255")

        def _send(s: socket.socket, where: Iterable[str]) -> None:
            for dst in where:
                try:
                    s.sendto(PROBE_FRAME, (dst, DISCOVERY_PORT))
                except OSError as e:
                    logger.debug("SunSDR discovery: send to %s failed: %s", dst, e)

        def _recv(s: socket.socket, seconds: float) -> list:
            out = []
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    data, addr = s.recvfrom(2048)
                except OSError as e:
                    # socket.timeout is TimeoutError on 3.10+; anything else
                    # means the socket went away mid-call.
                    if isinstance(e, TimeoutError):
                        continue
                    break
                dev = parse_reply(data)
                if dev is not None:
                    out.append(Device(ip=addr[0] or dev.ip,
                                      serial=dev.serial, source="discovery"))
            return out

        (sender or _send)(sock, dests)
        return (receiver or _recv)(sock, timeout)
    finally:
        sock.close()


def discover(mac: str = "", *, prefer_serial: int = 0,
             mac_finder: Optional[Callable[[str], Optional[Device]]] = None,
             prober: Optional[Callable[[], list]] = None) -> Optional[Device]:
    """One call the engine makes: probe first, MAC second, serial wins.

    ``prefer_serial`` filters answers to a radio the operator named (two DX
    boxes on one LAN is a real bench setup); 0 accepts the first answer.
    """
    found = list((prober or probe)() or [])
    if prefer_serial:
        found = [d for d in found if d.serial == prefer_serial]
    if found:
        return found[0]
    if mac:
        return (mac_finder or find_by_mac)(mac)
    return None
