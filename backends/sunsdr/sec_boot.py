"""MCU 97 会话的 boot 序列模板（实测重放，不是构造）。

来源：2026-12-06 解密自真机会话的 129 条内层帧
（``~/HAM/sunsdr/device/captures/mcu97_inner_sequence.txt``），
取其中 App→电台 的配置类命令、按首次出现顺序去重。

**为什么是模板而不是构造器**：MCU 97 把载荷本身改短了（`HW_INIT` 50→10 字节、
`STREAM_CTRL` 52→0 字节），旧的 ``protocol.build_boot_sequence`` 那套载荷在
2.0 固件上不成立。在有更多样本之前，照实测重放是唯一可靠的做法。

已知限制
--------
``0x0005`` / ``0x000F`` 的 8 字节是**与频率联动的 u64**（同一会话内出现 4 组不同值），
语义尚未确定，因此这里按实测值原样保留；要改频率，需要先确定它的换算关系。
``0x0001``（HW_INIT）的 10 字节含采样率选择，同样待定。
"""

from __future__ import annotations

from typing import Iterable, Optional

from .sec import SecChannel

#: (cmd, 载荷 hex) —— App→电台，按实测顺序。
BOOT_CONFIG: tuple[tuple[int, str], ...] = (
    (0x001A, ""),
    (0x0020, ""),
    (0x001F, ""),
    (0x001A, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0027, ""),
    (0x0028, ""),
    (0x002E, "000000000000"),
    (0x002E, "000000000000"),
    (0x002E, "000000000000"),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0029, ""),
    (0x0001, "40E06CF840E001010101"),
    (0x000F, "C0EA210100000000"),
    (0x0005, "C0EA210100000000"),
    (0x0005, "C0EA210100000000"),
    (0x0005, "C0EA210100000000"),
    (0x0007, "0000"),
    (0x0007, "0000"),
    (0x0008, "00000000"),
    (0x0031, "010100006407BC021E0064002C01640032000000"),
    (0x0016, "B6D20000DC460300"),
    (0x0005, "E85E410400000000"),
    (0x000F, "70EF410400000000"),
    (0x0005, "40B2730800000000"),
    (0x0005, "8061C10C00000000"),
)


def inner_frame(cmd: int, payload: bytes = b"", *, seq: int = 0) -> bytes:
    """拼一个内层帧（18 字节头 + 载荷），CRC 用的是标准 CRC-32。"""
    import struct
    import zlib

    head = (
        struct.pack("<H", 0xFF32)
        + struct.pack("<H", cmd)
        + struct.pack("<H", len(payload))
        + struct.pack("<I", 0)          # arg
        + struct.pack("<I", seq)
    )
    # 与设备一致：CRC 覆盖整帧（18 字节头 + 载荷），计算时 CRC 字段置零。
    crc = zlib.crc32(head + bytes(4) + payload) & 0xFFFFFFFF
    return head + struct.pack("<I", crc) + payload


def build_secured_boot(
    channel: SecChannel,
    *,
    config: Optional[Iterable[tuple[int, str]]] = None,
) -> list[bytes]:
    """把 ``BOOT_CONFIG`` 逐条内层帧过 SEC 封装，返回可直接发送的报文列表。"""
    from .sec import build_sec_frame

    seq = BOOT_CONFIG if config is None else config
    out: list[bytes] = []
    for cmd, hex_payload in seq:
        payload = bytes.fromhex(hex_payload) if hex_payload else b""
        out.append(build_sec_frame(channel.wrap(inner_frame(cmd, payload))))
    return out
