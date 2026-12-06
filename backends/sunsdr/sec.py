"""MCU 97 / ExpertSDR3 2.0 受保护通道（SDR3 SEC）。

协议由 2026-12-06 的实测 + 反编译得出（见 ``docs/sunsdr2dx-protocol.md`` §10）：

- 密钥：``productKey(product) = a ^ b``，两个 32 字节常量硬编码在
  ``libSunSDR2dx.dylib`` 的 ``__TEXT`` 只读段里，按产品码挑选；**与设备无关**，
  不需要任何设备私钥或硬件认证。
- KDF：keyed **BLAKE2b-512**，输入为
  ``b"ESDR3-SEC-v0" || Identity-like || label(16) || confirm(16)``；
  输出前 64 字节切成 tx/rx 两个 32 字节通道密钥，
  再用 ``rx`` 做 keyed BLAKE2b-128 得到 16 字节确认标签。
- AEAD：**ChaCha20-Poly1305（IETF，12 字节 nonce）**。
- 线上：``明文 18 字节帧头 || u32 计数器 || 密文 || 16 字节 tag``，
  nonce = ``{u32 a, u32 计数器, 0, 0, 0, 0}``，
  ``a=0`` 表示 App→电台（tx 密钥），``a=1`` 表示 电台→App（rx 密钥）。

三个派生值已用 lldb 在真机上抓到的入参/出参逐位验证（见单元测试）。
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

# ── 产品密钥常量（反编译取自 libSunSDR2dx.dylib __TEXT）─────────────
# 每组两个 32 字节常量，产品密钥 = a ^ b。文件偏移见注释。
_PRODUCT_KEYS: dict[int, tuple[bytes, bytes]] = {
    0xFF32: (  # SunSDR2DX   a @0xD4E1D, b @0xD4E3D
        bytes.fromhex("95d47d51b451eb4051fb79285efd561594539c6f465e48af37a49d657c6eefaf"),
        bytes.fromhex("ad65dcc885ebf0f72a64f8ca271745b756cb1a603e346832efe4be19759cd2f8"),
    ),
    0xFF01: (  # 组1
        bytes.fromhex("8b5ab9e5a86e01170e657414f1050ad265cc65208eadf7f042a7d1b6cfdb269e"),
        bytes.fromhex("a276a29e490f51facebac0f74ed4f8bf6eb6047df4574b5e2f5dba258967f046"),
    ),
    0xFF22: (  # 组2
        bytes.fromhex("e672fe593681aa56a722aac9f6d526ffc1f02997464c6774b7daaedb5350bc36"),
        bytes.fromhex("63453a02054fea910b2d8b419eeb976aaea3633b5a07fcfbd1c7a70efe957a80"),
    ),
    0xFF12: (  # 组3
        bytes.fromhex("4e49dcca5d9129878e739fdec639ff9237ee807bde9fc8ae0d1e6ad2a798cdb4"),
        bytes.fromhex("d6582d589447e6f55dffc94f59d7fc52f62b3ff5ad0868d37c6985c3a9661838"),
    ),
}

LABEL = b"ESDR3-SEC-v0"          # 12 字节，@0xD4E00
CONFIRM_LABEL = b"ESDR3-SEC-confirm"   # 17 字节，@0xD4E0C

HEADER_SIZE = 18
"""明文帧头长度：magic(2) cmd(2) len(2) arg(4) seq(4) crc(4)。"""

SEC_CMD = 0x0002
"""受保护通道的外层命令号；``arg`` 字段承载握手阶段（0/1/2）。"""

SEC_MAGIC = 0xFF32


def product_key(product: int) -> bytes:
    """返回该产品码的 32 字节产品密钥（``a ^ b``）；未知产品码返回全 0。"""
    pair = _PRODUCT_KEYS.get(product)
    if pair is None:
        return bytes(32)
    a, b = pair
    return bytes(x ^ y for x, y in zip(a, b))


@dataclass(frozen=True)
class Keys:
    """一次会话的通道密钥。``confirm`` 是对端握手确认标签。"""

    tx: bytes
    rx: bytes
    confirm: bytes


def make_identity(
    product: int,
    serial_tail: int,
    hw_id: bytes,
    nonce: bytes,
    *,
    marker: int = 0x07CE,
) -> bytes:
    """构造 30 字节 Identity。

    布局（实测 ``libSunSDR2dx`` 的 ``open()`` 组装方式）::

        [0:2]   product (u16 LE)
        [2:4]   marker（实测 0x07CE，含义未定）
        [4:8]   serial_tail (u32 LE)      —— 序列号低 16/32 位，实测 20078
        [8:14]  hw_id（6 字节，实测为 MAC 形态 ``00 ee 00 00 4e 6e``）
        [14:30] nonce（16 字节）

    ``derive`` 只喂 ``[0:2]``、``[4:8]``、``[8:14]``、``[14:30]``，
    ``[2:4]`` 被跳过。
    """
    if len(hw_id) != 6:
        raise ValueError("hw_id 必须是 6 字节")
    if len(nonce) != 16:
        raise ValueError("nonce 必须是 16 字节")
    return (
        struct.pack("<H", product)
        + struct.pack("<H", marker)
        + struct.pack("<I", serial_tail)
        + hw_id
        + nonce
    )


def derive(shared: bytes, identity: bytes, label: bytes, confirm_input: bytes) -> Keys:
    """按实测 KDF 派生通道密钥。

    ``identity`` 为 :func:`make_identity` 返回的 30 字节；
    ``label`` / ``confirm_input`` 各 16 字节（由握手交换得到）。
    """
    if len(shared) != 32:
        raise ValueError("shared 必须是 32 字节")
    if len(identity) != 30:
        raise ValueError("identity 必须是 30 字节")
    if len(label) != 16 or len(confirm_input) != 16:
        raise ValueError("label / confirm 必须各 16 字节")

    msg = (
        LABEL
        + identity[0:2]
        + identity[4:8]
        + identity[8:14]
        + identity[14:30]
        + label
        + confirm_input
    )
    digest = hashlib.blake2b(msg, key=shared, digest_size=64).digest()
    tx, rx = digest[0:32], digest[32:64]
    confirm = hashlib.blake2b(CONFIRM_LABEL, key=rx, digest_size=16).digest()
    return Keys(tx=tx, rx=rx, confirm=confirm)


def _nonce(epoch: int, counter: int) -> bytes:
    return struct.pack("<II", epoch & 0xFFFFFFFF, counter & 0xFFFFFFFF) + bytes(4)


def seal(key: bytes, epoch: int, counter: int, plaintext: bytes) -> bytes:
    """加密一段载荷，返回``计数器 || 密文 || tag``（即外层帧头之后的内容）。"""
    ct = ChaCha20Poly1305(key).encrypt(_nonce(epoch, counter), plaintext, None)
    return struct.pack("<I", counter) + ct


def unseal(key: bytes, epoch: int, blob: bytes) -> bytes:
    """解密``计数器 || 密文 || tag``，返回明文。"""
    if len(blob) < 4 + 16:
        raise ValueError("载荷过短")
    counter = struct.unpack_from("<I", blob, 0)[0]
    return ChaCha20Poly1305(key).decrypt(_nonce(epoch, counter), blob[4:], None)


class SecChannel:
    """一次受保护会话的封装/解封（tx 用 :data:`Keys.tx`，rx 用 :data:`Keys.rx`）。

    计数器从 1 开始，双向各自独立递增——与实测一致。
    """

    def __init__(self, keys: Keys) -> None:
        self.keys = keys
        # 实测：challenge（arg=1）占用计数器 0，第一帧密封数据从 2 开始。
        self._tx = 1
        self._rx = 0

    def wrap(self, plaintext: bytes) -> bytes:
        self._tx += 1
        return seal(self.keys.tx, 0, self._tx, plaintext)

    def unwrap(self, blob: bytes) -> bytes:
        counter = struct.unpack_from("<I", blob, 0)[0]
        plain = unseal(self.keys.rx, 1, blob)
        if counter <= self._rx:
            raise ValueError(f"计数器回退：{counter} <= {self._rx}")
        self._rx = counter
        return plain


def build_sec_frame(
    payload: bytes, *, arg: int = 2, seq: int = 0, length_field: Optional[int] = None
) -> bytes:
    """拼外层 SEC 帧：18 字节明文头 + 载荷。

    实测 ``len`` 字段比真实载荷多 1（``len = len(payload) + 1``），
    这里默认复刻该行为；``length_field`` 可显式覆盖。
    """
    # 实测：len 字段 == 真实载荷长度（曾按 +1 发，设备直接静默丢弃）。
    length = len(payload) if length_field is None else length_field
    head14 = (
        struct.pack("<H", SEC_MAGIC)
        + struct.pack("<H", SEC_CMD)
        + struct.pack("<H", length)
        + struct.pack("<I", arg)    # 握手阶段：0=begin 1=challenge 2=密封数据
        + struct.pack("<I", seq)
    )
    # 实测：CRC 覆盖整帧（18 字节头 + 载荷），计算时 CRC 字段本身置 0。
    crc = _crc32(head14 + bytes(4) + payload)
    return head14 + struct.pack("<I", crc) + payload


def _crc32(data: bytes) -> int:
    import zlib

    return zlib.crc32(data) & 0xFFFFFFFF


def split_sec_frame(raw: bytes) -> tuple[bytes, bytes]:
    """拆外层 SEC 帧，返回 ``(18 字节头, 头之后的载荷)``。"""
    if len(raw) < HEADER_SIZE:
        raise ValueError(f"帧过短：{len(raw)} 字节")
    magic, cmd = struct.unpack_from("<HH", raw, 0)
    if magic != SEC_MAGIC or cmd != SEC_CMD:
        raise ValueError(f"不是 SEC 帧：magic=0x{magic:04X} cmd=0x{cmd:04X}")
    return raw[:HEADER_SIZE], raw[HEADER_SIZE:]


DEVICE_ID_PAYLOAD_SIZE = 30
DEVICE_CONFIRM_PAYLOAD_SIZE = 36
IDENTITY_MARKER = 0x07CE


class HandshakeError(RuntimeError):
    """握手失败（器件回包格式不符或确认标签不匹配）。"""


class SecHandshake:
    """MCU 97 受保护通道的客户端握手状态机（实测时序，见文档 §10.11）。

    用法::

        hs = SecHandshake(product=0xFF32, rng=secrets.token_bytes)
        send(hs.begin())                        # arg=0，空载荷
        hs.on_device_begin(payload_30)          # arg=0 的 30 字节 → 得到身份素材
        send(hs.challenge())                    # arg=1，u32 0 + label
        channel = hs.on_device_confirm(payload_36)   # arg=1 的 36 字节 → SecChannel

    ``rng`` 可注入，默认 ``secrets.token_bytes``（测试传固定源）。
    """

    def __init__(self, product: int, rng=None) -> None:
        import secrets

        self.product = product
        self._rng = rng or secrets.token_bytes
        self.identity: bytes | None = None
        self.label: bytes | None = None
        self.keys: Keys | None = None
        self.channel: SecChannel | None = None

    # ── ① App → 电台：arg=0，空载荷 ──────────────────────────────
    def begin(self) -> bytes:
        return build_sec_frame(b"", arg=0, length_field=0)

    # ── ② 电台 → App：arg=0，30 字节身份素材 ──────────────────────
    def on_device_begin(self, payload: bytes) -> bytes:
        if len(payload) != DEVICE_ID_PAYLOAD_SIZE:
            raise HandshakeError(
                f"身份素材应为 {DEVICE_ID_PAYLOAD_SIZE} 字节，实得 {len(payload)}"
            )
        nonce = payload[4:20]      # → Identity[14:30]
        hw_id = payload[20:26]     # → Identity[8:14]
        serial = payload[26:30]    # → Identity[4:8]（u32 LE）
        self.identity = (
            struct.pack("<H", self.product)
            + struct.pack("<H", IDENTITY_MARKER)
            + serial
            + hw_id
            + nonce
        )
        return self.identity

    # ── ③ App → 电台：arg=1，u32 0 + 16B label ────────────────────
    def challenge(self) -> bytes:
        if self.identity is None:
            raise HandshakeError("必须先调用 on_device_begin()")
        self.label = self._rng(16)
        body = struct.pack("<I", 0) + self.label
        # 实测：arg=1 帧的 len 字段 == 真实载荷长度（20）；
        # 只有 arg=2 的密封帧才是 len == 载荷+1。
        return build_sec_frame(body, arg=1, length_field=len(body))

    # ── ④ 电台 → App：arg=1，u32 0 + 16B 入参 + 16B tag ────────────
    def on_device_confirm(self, payload: bytes) -> SecChannel:
        if self.identity is None or self.label is None:
            raise HandshakeError("必须先完成 begin → challenge")
        if len(payload) < DEVICE_CONFIRM_PAYLOAD_SIZE:
            raise HandshakeError(
                f"确认帧至少 {DEVICE_CONFIRM_PAYLOAD_SIZE} 字节，实得 {len(payload)}"
            )
        confirm_input = payload[4:20]
        expected_tag = payload[20:36]
        keys = derive(product_key(self.product), self.identity, self.label, confirm_input)
        if keys.confirm != expected_tag:
            raise HandshakeError(
                "确认标签不匹配："
                f"本地 {keys.confirm.hex()} ≠ 器件 {expected_tag.hex()}"
            )
        self.keys = keys
        self.channel = SecChannel(keys)
        return self.channel

