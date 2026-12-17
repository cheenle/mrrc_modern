#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ATR-1000 remote configuration tool (B path: device-side customization).

Reads / writes the vendor's REMOTE_*_CFG blocks and WIFI config over the
device WebSocket (port 60001), using byte-exact frames from atr_config.py.

IMPORTANT: the device runs arduino-WebSocketsServer, which rejects
``websocket-client`` frames in some environments.  We therefore speak raw
RFC6455 with a masked binary frame (verified working against the device).

Usage:
    python3 atr_config_tool.py --host 192.168.1.6 read            # all blocks
    python3 atr_config_tool.py --host 192.168.1.6 read wifi       # one block
    python3 atr_config_tool.py --host 192.168.1.6 backup cfg.json # snapshot
    python3 atr_config_tool.py --host 192.168.1.6 restore cfg.json
    python3 atr_config_tool.py --host 192.168.1.6 set-wifi --route-name CMCC-cnham --route-pass xy.cheenle
    python3 atr_config_tool.py --host 192.168.1.6 set-hotspot --name ATR-1000 --pass 12345678
    python3 atr_config_tool.py --host 192.168.1.6 reboot

Config writes take effect immediately (device applies to NVS); a reboot may
be required for network changes to reconnect.  Keep a backup before editing.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import struct
import sys
import time
from typing import Dict, Optional

import atr_config as C

READ_COMMANDS = {
    "wifi": C.SCMD_WIFI,
    "hotspot": C.SCMD_REMOTE_HOTSPOT_CFG,
    "route": C.SCMD_REMOTE_ROUTE_CFG,
    "internet": C.SCMD_REMOTE_INTERNET_CFG,
    "jack": C.SCMD_REMOTE_JACK_CFG,
    "usb": C.SCMD_REMOTE_USB_CFG,
    "status": C.SCMD_REMOTE_STATUS_REPORT,
}

DECODERS = {
    "wifi": C.decode_wifi_cfg,
    "hotspot": C.decode_hotspot_cfg,
    "route": C.decode_route_cfg,
    "internet": C.decode_internet_cfg,
    "jack": C.decode_jack_cfg,
    "usb": C.decode_usb_cfg,
    "status": C.decode_remote_status,
}


class RawWS:
    """Minimal masked-binary WebSocket client (RFC6455) for the device."""

    def __init__(self, host: str, port: int = 60001, timeout: float = 5.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock: Optional[socket.socket] = None

    def connect(self) -> None:
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET / HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        s.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = s.recv(1024)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed")
            resp += chunk
        if b"101" not in resp.split(b"\r\n", 1)[0]:
            raise RuntimeError(f"WebSocket handshake failed: {resp[:200]!r}")
        self.sock = s

    def send_frame(self, payload: bytes) -> None:
        n = len(payload)
        h = bytearray([0x82])  # FIN + binary opcode
        if n < 126:
            h.append(0x80 | n)
        elif n < 65536:
            h.append(0x80 | 126); h += struct.pack("!H", n)
        else:
            h.append(0x80 | 127); h += struct.pack("!Q", n)
        mask = os.urandom(4)
        h += mask
        self.sock.sendall(bytes(h) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv_frames(self, seconds: float = 2.0) -> list:
        out, t0 = [], time.time()
        while time.time() - t0 < seconds:
            try:
                d = self.sock.recv(8192)
                if not d:
                    break
                # device frames are unmasked server->client: FF CMD LEN ...
                i = d.find(b"\xff")
                if i >= 0 and len(d) - i >= 3:
                    out.append(d[i:])
            except socket.timeout:
                break
        return out

    def request(self, frame: bytes, wait: float = 2.0, expect_cmd: int | None = None) -> Optional[tuple]:
        """Send a device frame, return (cmd, payload) of the matching reply.

        When ``expect_cmd`` is given, ignore broadcast/leftover frames from a
        previous request (the device pushes METER/RELAY broadcasts) and only
        accept a reply whose command matches.  Also drains the socket before
        sending so a late frame cannot be mistaken for this reply.
        """
        # drain anything already buffered ( broadcasts, previous replies )
        try:
            self.sock.setblocking(False)
            while True:
                try:
                    if not self.sock.recv(8192):
                        break
                except (BlockingIOError, socket.timeout):
                    break
        finally:
            self.sock.setblocking(True)
            self.sock.settimeout(self.timeout)

        want = expect_cmd if expect_cmd is not None else (frame[1] if len(frame) >= 2 else None)
        self.send_frame(frame)
        for d in self.recv_frames(wait):
            if len(d) >= 3 and d[0] == 0xFF:
                cmd, ln = d[1], d[2]
                if ln == len(d) - 3 and (want is None or cmd == want):
                    return cmd, d[3:]
        return None

    def close(self) -> None:
        if self.sock:
            self.sock.close()
            self.sock = None


def read_all(ws: RawWS, only: Optional[str] = None) -> Dict:
    result = {}
    for name, cmd in READ_COMMANDS.items():
        if only and name != only:
            continue
        reply = ws.request(C.read_frame(cmd), wait=1.5)
        if reply is None:
            result[name] = {"error": "no reply"}
            continue
        _, payload = reply
        dec = DECODERS[name]
        result[name] = dec(payload) or {"raw": payload.hex()}
    return result


def cmd_read(args) -> int:
    ws = RawWS(args.host, args.port)
    ws.connect()
    try:
        data = read_all(ws, None if args.block == "all" else args.block)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    finally:
        ws.close()
    return 0


def cmd_backup(args) -> int:
    ws = RawWS(args.host, args.port)
    ws.connect()
    try:
        data = read_all(ws)
    finally:
        ws.close()
    with open(args.file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"backup -> {args.file}")
    return 0


def cmd_restore(args) -> int:
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    ws = RawWS(args.host, args.port)
    ws.connect()
    try:
        if "wifi" in data:
            w = data["wifi"]
            ws.request(C.wifi_cfg_frame(
                enable=w.get("enable", True),
                ap_name=w.get("ap_name", ""), ap_pass=w.get("ap_pass", ""),
                route_name=w.get("route_name", ""), route_pass=w.get("route_pass", ""),
                internet_name=w.get("internet_name", ""),
                internet_pass=w.get("internet_pass", "")))
            print("restored wifi")
        if "hotspot" in data:
            h = data["hotspot"]
            ws.request(C.hotspot_cfg_frame(
                enable=h.get("enable", True), name=h.get("name", ""),
                password=h.get("password", ""), ip=h.get("ip", "10.0.0.1"),
                gateway=h.get("gateway", "10.0.0.1"),
                subnet=h.get("subnet", "255.255.255.0"),
                dhcp_start=h.get("dhcp_start", "10.0.0.2")))
            print("restored hotspot")
        if "route" in data:
            r = data["route"]
            ws.request(C.route_cfg_frame(
                enable=r.get("enable", True), is_dhcp=r.get("is_dhcp", True),
                name=r.get("name", ""), password=r.get("password", ""),
                ip=r.get("ip", "0.0.0.0"), gateway=r.get("gateway", "0.0.0.0"),
                subnet=r.get("subnet", "0.0.0.0"), dns=r.get("dns", "0.0.0.0")))
            print("restored route")
        if "internet" in data:
            n = data["internet"]
            ws.request(C.internet_cfg_frame(
                enable=n.get("enable", False), domain=n.get("domain", ""),
                name=n.get("name", ""), password=n.get("password", "")))
            print("restored internet")
        if "jack" in data:
            j = data["jack"]
            ws.request(C.jack_cfg_frame(
                enable=j.get("enable", False),
                brand_id=j.get("brand_id", 0), jack_id=j.get("jack_id", 0)))
            print("restored jack")
        if "usb" in data:
            u = data["usb"]
            ws.request(C.usb_cfg_frame(
                enable=u.get("enable", False), baudrate=u.get("baudrate", 115200)))
            print("restored usb")
    finally:
        ws.close()
    return 0


def cmd_set_wifi(args) -> int:
    ws = RawWS(args.host, args.port)
    ws.connect()
    try:
        cur = read_all(ws, "wifi").get("wifi", {})
        ws.request(C.wifi_cfg_frame(
            enable=True,
            ap_name=args.ap_name if args.ap_name is not None else cur.get("ap_name", ""),
            ap_pass=args.ap_pass if args.ap_pass is not None else cur.get("ap_pass", ""),
            route_name=args.route_name if args.route_name is not None else cur.get("route_name", ""),
            route_pass=args.route_pass if args.route_pass is not None else cur.get("route_pass", ""),
            internet_name=args.internet_name if args.internet_name is not None else cur.get("internet_name", ""),
            internet_pass=args.internet_pass if args.internet_pass is not None else cur.get("internet_pass", "")))
        time.sleep(0.5)
        try:
            print(json.dumps(read_all(ws, "wifi"), ensure_ascii=False, indent=2))
        except (ConnectionResetError, BrokenPipeError, OSError):
            # Device drops the WS after applying a network config write.
            print("write accepted; device closed WS (config applied)")
    finally:
        ws.close()
    return 0


def cmd_set_block(args) -> int:
    ws = RawWS(args.host, args.port)
    ws.connect()
    try:
        if args.block == "hotspot":
            cur = read_all(ws, "hotspot").get("hotspot", {})
            ws.request(C.hotspot_cfg_frame(
                enable=args.enable if args.enable is not None else cur.get("enable", True),
                name=args.name if args.name is not None else cur.get("name", ""),
                password=args.password if args.password is not None else cur.get("password", ""),
                ip=args.ip if args.ip else cur.get("ip", "10.0.0.1"),
                gateway=args.gateway if args.gateway else cur.get("gateway", "10.0.0.1"),
                subnet=args.subnet if args.subnet else cur.get("subnet", "255.255.255.0"),
                dhcp_start=args.dhcp_start if args.dhcp_start else cur.get("dhcp_start", "10.0.0.2")))
        elif args.block == "route":
            cur = read_all(ws, "route").get("route", {})
            ws.request(C.route_cfg_frame(
                enable=args.enable if args.enable is not None else cur.get("enable", True),
                is_dhcp=args.dhcp if args.dhcp is not None else cur.get("is_dhcp", True),
                name=args.name if args.name is not None else cur.get("name", ""),
                password=args.password if args.password is not None else cur.get("password", ""),
                ip=args.ip if args.ip else cur.get("ip", "0.0.0.0"),
                gateway=args.gateway if args.gateway else cur.get("gateway", "0.0.0.0"),
                subnet=args.subnet if args.subnet else cur.get("subnet", "0.0.0.0"),
                dns=args.dns if args.dns else cur.get("dns", "0.0.0.0")))
        elif args.block == "internet":
            cur = read_all(ws, "internet").get("internet", {})
            ws.request(C.internet_cfg_frame(
                enable=args.enable if args.enable is not None else cur.get("enable", False),
                domain=args.domain if args.domain is not None else cur.get("domain", ""),
                name=args.name if args.name is not None else cur.get("name", ""),
                password=args.password if args.password is not None else cur.get("password", "")))
        elif args.block == "jack":
            cur = read_all(ws, "jack").get("jack", {})
            ws.request(C.jack_cfg_frame(
                enable=args.enable if args.enable is not None else cur.get("enable", False),
                brand_id=args.brand_id if args.brand_id is not None else cur.get("brand_id", 0),
                jack_id=args.jack_id if args.jack_id is not None else cur.get("jack_id", 0)))
        elif args.block == "usb":
            cur = read_all(ws, "usb").get("usb", {})
            ws.request(C.usb_cfg_frame(
                enable=args.enable if args.enable is not None else cur.get("enable", False),
                baudrate=args.baudrate if args.baudrate is not None else cur.get("baudrate", 115200)))
        else:
            print(f"unsupported block for set: {args.block}", file=sys.stderr)
            return 2
        try:
            print(json.dumps(read_all(ws, args.block), ensure_ascii=False, indent=2))
        except (ConnectionResetError, BrokenPipeError, OSError):
            print("write accepted; device closed WS (config applied)")
    finally:
        ws.close()
    return 0


def cmd_reboot(args) -> int:
    ws = RawWS(args.host, args.port)
    ws.connect()
    try:
        ws.request(C.build_frame(C.SCMD_REBOOT, b"\x01"))
        print("reboot requested")
    finally:
        ws.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="ATR-1000 remote configuration tool")
    ap.add_argument("--host", default="192.168.1.6", help="device IP")
    ap.add_argument("--port", type=int, default=60001)
    sub = ap.add_subparsers(dest="action", required=True)

    p = sub.add_parser("read", help="read config blocks")
    p.add_argument("block", nargs="?", default="all",
                   choices=["all"] + list(READ_COMMANDS))
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("backup", help="dump all config to JSON")
    p.add_argument("file")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("restore", help="restore config from JSON")
    p.add_argument("file")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("set-wifi", help="set WIFI (incl. router SSID/password)")
    p.add_argument("--ap-name"); p.add_argument("--ap-pass")
    p.add_argument("--route-name"); p.add_argument("--route-pass")
    p.add_argument("--internet-name"); p.add_argument("--internet-pass")
    p.set_defaults(func=cmd_set_wifi)

    p = sub.add_parser("set", help="set one remote block")
    p.add_argument("block", choices=["hotspot", "route", "internet", "jack", "usb"])
    p.add_argument("--enable", type=lambda x: x.lower() in ("1", "true", "yes", "on"))
    p.add_argument("--name"); p.add_argument("--password"); p.add_argument("--domain")
    p.add_argument("--ip"); p.add_argument("--gateway"); p.add_argument("--subnet")
    p.add_argument("--dns"); p.add_argument("--dhcp-start", dest="dhcp_start")
    p.add_argument("--dhcp", type=lambda x: x.lower() in ("1", "true", "yes", "on"))
    p.add_argument("--brand-id", dest="brand_id", type=int)
    p.add_argument("--jack-id", dest="jack_id", type=int)
    p.add_argument("--baudrate", type=int)
    p.set_defaults(func=cmd_set_block)

    p = sub.add_parser("reboot")
    p.set_defaults(func=cmd_reboot)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
