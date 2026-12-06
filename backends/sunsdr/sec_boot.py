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
    # MCU 97 的完整配置序列（实测重放）。注意：其中 HW_INIT(0x0001) 会重初始化
    # DDC、SET_5(0x0005) 带衰减/前置，二者很可能把 RX 重新静音 ——
    # 实测重放后 IQ 采样值只有满量程 6e-6（±10 count）。下一步应逐条剔除定位。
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


def inner_frame(cmd: int, payload: bytes = b"", *, seq: int = 0,
                arg: int = 0) -> bytes:
    """拼一个内层帧（18 字节头 + 载荷），CRC 用的是标准 CRC-32。

``arg`` 是接收机/通道索引：ExpertSDR3 用 RX A2 时该值为 1（见协议笔记 §2.1
「0x08 的 arg=1 即第二接收机」）。此前硬编码 0，等于一直在配置第一接收机 ——
实测该路 IQ 比 ExpertSDR3 的低约 40 dB（stdev 3.3e3 vs 我们 max 75）。
"""
    import struct
    import zlib

    head = (
        struct.pack("<H", 0xFF32)
        + struct.pack("<H", cmd)
        + struct.pack("<H", len(payload))
        + struct.pack("<I", arg)        # arg = 接收机/通道索引
        + struct.pack("<I", seq)
    )
    # 与设备一致：CRC 覆盖整帧（18 字节头 + 载荷），计算时 CRC 字段置零。
    crc = zlib.crc32(head + bytes(4) + payload) & 0xFFFFFFFF
    return head + struct.pack("<I", crc) + payload


HW_INIT_IQ_PORT_OFFSET = 0
"""``HW_INIT (0x0001)`` 载荷的 [0:2] 是**小端 u16 的 IQ 目标端口**。

实测：模板里是 ``40 E0`` = 57408 —— 原会话的 IQ 端口。原样重放会让设备把 IQ
推到一个没人监听的端口（盒子 eth1 上能看到 596 KB/s 全发往 57408）。
起流前必须替换成本机真实绑定的端口。
"""


#: 模板里 0x0005 / 0x000F 载荷的 u64 是 DDS 频率。实测原会话的基波
#: 为 71,392,488（= (VFO + IF) × 10），另有 2×、3× 两个谐波用于选波段。
_TEMPLATE_DDS_BASE = 71_392_488
_DDS_CMDS = frozenset({0x0005, 0x000F})


def _retune_dds(payload: bytes, freq_hz: float, if_offset: float) -> bytes:
    """把模板里的 DDS 值按目标频率重算（只改基波与整数倍谐波）。"""
    import struct as _struct

    if len(payload) < 8:
        return payload
    original = _struct.unpack_from("<Q", payload, 0)[0]
    if original == 0:
        return payload
    ratio = original / _TEMPLATE_DDS_BASE
    k = round(ratio)
    if k < 1 or k > 4 or abs(ratio - k) > 0.02 * k:
        return payload          # 不是基波/谐波，原样保留
    new = int(round((k * float(freq_hz) + float(if_offset)) * 10.0))
    return _struct.pack("<Q", new & 0xFFFFFFFFFFFFFFFF) + payload[8:]


def build_secured_boot(
    channel: SecChannel,
    *,
    iq_port: int | None = None,
    freq_hz: float | None = None,
    if_offset: float | None = None,
    arg: int = 0,
    config: Optional[Iterable[tuple[int, str]]] = None,
) -> list[bytes]:
    """把 ``BOOT_CONFIG`` 逐条内层帧过 SEC 封装，返回可直接发送的报文列表。

    ``iq_port`` 给出时，会把 ``HW_INIT`` 里的 IQ 目标端口改成本机端口。
    """
    import struct as _struct

    from .sec import build_sec_frame

    import os as _os

    seq = BOOT_CONFIG if config is None else config
    _skip = {int(x, 16) for x in _os.getenv("MRRC_SUNSDR_SKIP_CMDS", "").replace(",", " ").split() if x}
    out: list[bytes] = []
    for cmd, hex_payload in seq:
        if cmd in _skip:
            continue
        payload = bytes.fromhex(hex_payload) if hex_payload else b""
        if cmd in _DDS_CMDS and freq_hz is not None:
            payload = _retune_dds(payload, freq_hz, if_offset or 0.0)
        if cmd == 0x0001 and iq_port is not None and len(payload) >= 2:
            payload = (
                _struct.pack("<H", iq_port & 0xFFFF)
                + payload[2:]
            )
        out.append(build_sec_frame(channel.wrap(inner_frame(cmd, payload, arg=arg))))
    return out
