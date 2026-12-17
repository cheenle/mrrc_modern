#!/usr/bin/env python3
"""解密一次 SunSDR2 DX 的 SEC 会话（从盒子上抓到的明文局域网 pcap 即可）。

为什么需要它
------------
厂商的客户端（W103D 上的 `cell` / macOS 上的 ExpertSDR3）每次启动都会**重新握手**，
而 `SecHandshake` 的全部 KDF 输入都在**明文**里：

    identity  = 设备发的 30 字节
    label     = 客户端发的 16 字节随机数
    confirm   = 设备回的 16 字节

所以只要在局域网上抓到握手三段，就能派生会话密钥并解开整条会话 —— 这是今天
（2026-12-11）把「PTT 到底发了什么」查清的唯一办法，不再需要猜命令号。

用法
----
    # 在盒子上抓（设备 IP 换成电台）
    tcpdump -i wlan0 -n -s 0 -U -w /tmp/sess.pcap 'host 192.168.1.53'
    # 回到 Mac 解密
    python3 tools/sunsdr_decrypt_session.py /tmp/sess.pcap [--radio 192.168.1.53]

输出：一行一条命令（时间 / 方向 / 命令号 / 载荷），可直接与我们的引擎逐条对比。
"""

from __future__ import annotations

import argparse
import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backends.sunsdr.sec import derive, make_identity, product_key, unseal  # noqa: E402

SEC_FRAME_HEADER = 18          # 32ff 0200 len arg(4) seq(4) crc(4)
PRODUCT_KEY = 0xFF32


def load_frames(path: str) -> list[tuple[str, str, bytes]]:
    """→ [(时间, 方向, 整帧字节)]，用 tcpdump 解析，省掉自己写 pcap 读取器。"""
    out = subprocess.run(["tcpdump", "-r", path, "-n", "-x"],
                         capture_output=True, text=True).stdout
    frames: list[tuple[str, str, bytes]] = []
    cur = None
    for line in out.splitlines():
        m = re.match(r'^(\d\d:\d\d:\d\d\.\d+) IP (\S+) > (\S+): UDP', line)
        if m:
            cur = {"t": m.group(1), "src": m.group(2), "hex": ""}
            frames.append(cur)  # type: ignore[arg-type]
            continue
        h = re.match(r'^\s+0x[0-9a-f]{4}:\s*(.*)$', line)
        if h and cur is not None:
            cur["hex"] += h.group(1).replace(" ", "")
    out2 = []
    for f in frames:  # type: ignore[assignment]
        raw = bytes.fromhex(f["hex"])
        # tcpdump -x 给的是完整以太网帧：按魔数定位 SUNSDR 载荷，
        # 比按固定偏移跳 Eth(14)+IP(20)+UDP(8) 稳（不同 link-type 头长不一样）。
        idx = raw.find(b"\x32\xff")
        if idx < 0:
            continue
        b = raw[idx:]
        if len(b) < SEC_FRAME_HEADER or int.from_bytes(b[2:4], "little") != 2:
            continue
        out2.append((f["t"], f["src"], b))
    return out2


def derive_keys(frames):
    """找到握手三段并派生密钥；返回 (keys, 说明)。"""
    payloads = [(t, src, b[SEC_FRAME_HEADER:]) for t, src, b in frames]
    dev30 = next(p for _, _, p in payloads if len(p) == 30)
    cli20 = next(p for _, _, p in payloads if len(p) == 20)
    dev36 = next(p for _, _, p in payloads if len(p) == 36)
    identity = make_identity(PRODUCT_KEY,
                             struct.unpack("<I", dev30[26:30])[0],
                             dev30[20:26], dev30[4:20])
    keys = derive(product_key(PRODUCT_KEY), identity, cli20[4:20], dev36[4:20])
    ok = keys.confirm == dev36[20:36]
    return keys, ok


def decrypt(keys, raw: bytes) -> bytes | None:
    blob = raw[SEC_FRAME_HEADER:]
    for key, epoch in ((keys.tx, 0), (keys.rx, 1), (keys.tx, 1), (keys.rx, 0)):
        try:
            plain = unseal(key, epoch, blob)
        except Exception:
            continue
        if len(plain) >= 4 and plain[:2] == b"\x32\xff":
            return plain
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pcap")
    ap.add_argument("--radio", default="192.168.1.53", help="电台 IP（判断方向）")
    args = ap.parse_args()

    frames = load_frames(args.pcap)
    if not frames:
        print("没找到 SEC 帧（0x0002）——抓包滤镜或路径不对", file=sys.stderr)
        return 1
    keys, ok = derive_keys(frames)
    print(f"confirm 校验: {'通过' if ok else '不通过（密钥不对）'}")
    if not ok:
        return 2
    n = 0
    for t, src, raw in frames:
        if len(raw) <= SEC_FRAME_HEADER:
            continue
        plain = decrypt(keys, raw)
        if plain is None:
            continue
        cmd = int.from_bytes(plain[2:4], "little")
        who = "dev" if src.startswith(args.radio) else "cli"
        print(f"{t} {who} 0x{cmd:04X} {plain[18:].hex()}")
        n += 1
    print(f"--- 解出 {n} 条命令")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
