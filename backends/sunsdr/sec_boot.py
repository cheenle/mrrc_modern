"""MCU 97 会话的 boot 序列模板（实测重放，不是构造）。

来源：2026-12-06 解密自真机会话的 129 条内层帧
（``~/HAM/sunsdr/device/captures/mcu97_inner_sequence.txt``），
取其中 App→电台 的配置类命令、按首次出现顺序去重。

**为什么是模板而不是构造器**：MCU 97 把载荷本身改短了（`HW_INIT` 50→10 字节、
`STREAM_CTRL` 52→0 字节），旧的 ``protocol.build_boot_sequence`` 那套载荷在
2.0 固件上不成立。在有更多样本之前，照实测重放是唯一可靠的做法。

已知限制
--------
``0x0005`` / ``0x000F`` 均为频率 ×10 的 u64（RX / TX 频率，明文内层帧下发）。
``0x0001`` 的 10 字节是 ``start_data_t``（见 ``SunSDR2dx::toStartData`` @ 0x71708）：
``rx_port, tx_port, rx_port, channels, rate_idx, duplex, 0x01``；byte[7] 即采样率索引
（0=48k, 1=96k, 2=192k, 3=384k, 4=768k），切采样率需同步改该字节。
"""

from __future__ import annotations

from typing import Iterable, Optional

from .sec import SecChannel

#: (cmd, 载荷 hex) —— App→电台，按实测顺序。
#: 厂商客户端（W103D 上的 `cell`）实测的起流序列 —— 2026-12-12 从解密会话
#: （sess3.pcap）逐字节抄出。所有标量载荷都是 **11 字节 = 10 个零 + 值**。
#: 与下面的 BOOT_CONFIG（另一套 51 帧模板）不同：这套里 0x0006=2 / 0x000D=1 /
#: 0x000C=0、且 0x0017 是 0（它不是 PA 使能）。
VENDOR_BOOT: tuple[tuple[int, str], ...] = (
    # 逐条抄自解密会话 sess4（2026-12-12 11:22:52.964 → .53.626），
    # 标量载荷 11 字节（10 零 + 值）；0x0005/0x000F 是 20 字节（10 零 + freq u32 + 4 零），
    # 频率由引擎按当前 VFO 填入（占位 C0EA2101 = 19 MHz×10）。
    (0x0001, "00" * 10 + "0000" * 3 + "01000001"),   # start_data，端口由引擎覆盖
    (0x0005, "00" * 10 + "C0EA2101" + "00000000"),
    (0x0009, "00" * 12),
    (0x000F, "00" * 10 + "C0EA2101" + "00000000"),
    (0x0006, "00" * 10 + "02"),
    (0x000D, "00" * 10 + "01"),
    (0x000C, "00" * 10 + "00"),
    (0x0007, "00" * 10 + "00"),
    (0x0007, "00" * 10 + "00"),
    (0x0008, "00" * 10),
    (0x0011, "00" * 10 + "00"),
    (0x0017, "00" * 10 + "00"),
    (0x0012, "00" * 10 + "01"),
    (0x0013, "00" * 10 + "43"),
    (0x0007, "00" * 10 + "00"),
    (0x0007, "00" * 10 + "00"),
    (0x0011, "00" * 10 + "ff"),
    (0x0031, "00000000000000000000" "000100006407bc021e0064002c01640032000000"),
)

BOOT_CONFIG: tuple[tuple[int, str], ...] = (
    # MCU 97 起流配置序列（实测重放）。0x0018 心跳 / 0x001A PING 不进入模板；
    # HW_INIT 前的 30 条 0x0029 是必需的初始化轮询，缺了它们时 IQ 能起流，
    # 但后续运行时命令全部没有 ACK。
    (0x0020, ""),
    (0x001F, ""),
    (0x0027, ""),
    (0x0028, ""),
    *([(0x0029, "")] * 30),
    (0x002E, "000000000000"),
    (0x002E, "000000000000"),
    (0x002E, "000000000000"),
    (0x0012, "00"),
    (0x0001, "40E06CF840E001010101"),
    (0x000F, "C0EA210100000000"),
    (0x0005, "C0EA210100000000"),
    (0x0005, "C0EA210100000000"),
    (0x0005, "C0EA210100000000"),
    (0x0007, "0000"),
    (0x0007, "0000"),
    (0x0008, "00000000"),
    (0x0011, "FF"),
    (0x0017, "00"),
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
"""``0x0001``（``start_data_t``）载荷的 [0:2] 是小端 u16 的 ``rx_port``，
[2:4] 是 ``tx_port``（``0x0041`` 的源端口），[4:6] 重复 ``rx_port``。

实测：模板里是 ``40 E0`` = 57408 —— 原会话的端口。原样重放会让设备把 IQ
推到没人监听的端口，并按错误的 ``tx_port`` 丢弃我们发出的 ``0x0041``。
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
    # 模板里的 DDS 是旧会话的固定值（LO = 7,139,248.8 Hz）。引擎的 VFO 是
    # 7,074,000 —— 差 65 kHz，已超出 96 kHz 采样的 ±48 kHz 半带宽，于是只能
    # 收到带外噪声（「有瀑布但全是噪音」）。这里**无条件**改成当前 freq×10，
    # 让 LO 永远等于 VFO，解调的 IF 偏移随之归零，频率轴与频谱也就天然对齐。
    _ = original
    new = int(round((float(freq_hz) + float(if_offset)) * 10.0))
    return _struct.pack("<Q", new & 0xFFFFFFFFFFFFFFFF) + payload[8:]


def build_secured_boot(
    channel: SecChannel,
    *,
    iq_port: int | None = None,
    control_port: int | None = None,
    tx_port: int | None = None,
    freq_hz: float | None = None,
    if_offset: float | None = None,
    arg: int = 0,
    drive_byte: int | None = None,
    pa_byte: int | None = None,
    config: Optional[Iterable[tuple[int, str]]] = None,
) -> list[bytes]:
    """把 ``BOOT_CONFIG`` 逐条内层帧过 SEC 封装，返回可直接发送的报文列表。

    ``iq_port`` / ``tx_port`` 给出时，会把 ``0x0001``（``start_data_t``）里的
    流端口改成本机端口。MRRC 用同一个 ``_iq_transport`` 收发 RX/TX 流，所以
    ``tx_port`` 默认等于 ``iq_port``，绝不能填 ``control_port``。
    """
    import struct as _struct

    from .sec import build_sec_frame

    import os as _os

    seq = BOOT_CONFIG if config is None else config
    _rx5_seen = 0
    _ant7_seen = 0
    out: list[bytes] = []
    for cmd, hex_payload in seq:
        frame = build_secured_frame(
            channel, cmd, hex_payload,
            iq_port=iq_port, tx_port=tx_port,
            freq_hz=freq_hz, if_offset=if_offset, arg=arg,
            drive_byte=drive_byte, pa_byte=pa_byte,
            rx_index=_rx5_seen, ant_index=_ant7_seen)
        if frame is not None:
            out.append(frame)
        if cmd == 0x0005:
            _rx5_seen += 1
        elif cmd == 0x0007:
            _ant7_seen += 1
    return out


def build_secured_frame(
    channel: SecChannel,
    cmd: int,
    hex_payload: str = "",
    *,
    iq_port: int | None = None,
    tx_port: int | None = None,
    freq_hz: float | None = None,
    if_offset: float | None = None,
    arg: int = 0,
    drive_byte: int | None = None,
    pa_byte: int | None = None,
    rx_index: int = 0,
    ant_index: int = 0,
) -> bytes | None:
    """Build and SEC-wrap ONE boot frame, consuming one TX counter at call time.

    Wrapping lazily per send keeps the on-wire SEC counter strictly monotonic
    even when a 1 Hz 0x001E PingPong reply is emitted during a paced boot.
    """
    import os as _os
    import struct as _struct

    from .sec import build_sec_frame

    _skip = {int(x, 16) for x in _os.getenv("MRRC_SUNSDR_SKIP_CMDS", "").replace(",", " ").split() if x}
    if cmd in _skip:
        return None
    payload = bytes.fromhex(hex_payload) if hex_payload else b""
    if cmd in _DDS_CMDS and freq_hz is not None:
        payload = _retune_dds(payload, freq_hz, if_offset or 0.0)
    # SunSDR2dx::toStartData(rx_port, tx_port, channels, rate, duplex) @ 0x71708:
    #   [0:2] rx_port  [2:4] tx_port (dedicated 0x0041 request socket)
    #   [4:6] rx_port  [6] channels  [7] rate_idx  [8] duplex  [9] 0x01
    if cmd == 0x0001 and iq_port is not None and len(payload) >= 6:
        _tx = iq_port if tx_port is None else tx_port
        payload = (
            _struct.pack("<H", iq_port & 0xFFFF)
            + _struct.pack("<H", _tx & 0xFFFF)
            + _struct.pack("<H", iq_port & 0xFFFF)
            + payload[6:]
        )
    if cmd == 0x0011 and len(payload) == 1 and drive_byte is not None:
        payload = bytes([drive_byte])
    if cmd == 0x0017 and len(payload) == 1 and pa_byte is not None:
        payload = bytes([pa_byte])
    _arg = arg
    if cmd == 0x0005:
        _arg = rx_index % 3
    elif cmd == 0x0007:
        _arg = ant_index % 2
    return build_sec_frame(channel.wrap(inner_frame(cmd, payload, arg=_arg)))
