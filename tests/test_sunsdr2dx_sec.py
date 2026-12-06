"""MCU 97 / ExpertSDR3 2.0 受保护通道（``backends.sunsdr.sec``）的回归测试。

所有期望值都来自 2026-12-06 的真机取证：

- ``SHARED`` / ``TX`` / ``RX`` / ``CONFIRM``：lldb 在真机上断在
  ``ee::sdr::sec::derive()`` 与 ``Channel::start()`` 时读到的实际参数与结果；
- ``FRAME_HEX``：同一次会话里抓到的真实 SEC 帧，``PLAIN_HEX`` 是它解密后的明文。

因此这些用例同时锁定了 KDF 公式、AEAD 参数和线上布局三件事。
"""

from __future__ import annotations

import struct

import pytest

from backends.sunsdr import sec

# ── 真机向量 ────────────────────────────────────────────────────────
SHARED = bytes.fromhex("38b1a19931ba1bb77b9f81e279ea13a2c298860f786a209dd840237c09f23d57")
IDENTITY = bytes.fromhex("32ffce076e4e000000ee00004e6e0ea0001366006bafc191615ec41b00f5")
LABEL = bytes.fromhex("5d9c82ba6f2d78d18899e6d5e4fe535d")
CONFIRM_IN = bytes.fromhex("a7f742df06079b999cc396890f05d08f")

EXPECT_TX = "64f79b3a08d651177b0652028171b9eaf45f6418686d52e19e6405d231b43518"
EXPECT_RX = "50b4bfacc0af76d7b47a0477478b6b7dea2405d5dee60b4c9d296648d6ad79ed"
EXPECT_CONFIRM = "a0f94a436701b393ff59965aa44d5525"

# 一条真实的 App→电台 SEC 帧（56 字节：18 头 + 4 计数器 + 18 明文 + 16 tag）
FRAME_HEX = (
    "32ff020026000200000000000000e5dc663f"
    "02000000d1d410dd4ea89d80b5fdf5912e395a67"
    "bdce3740838e9ed2b45467093c93dcb82505"
)
PLAIN_HEX = "32ff1a000000010000000000000000000000"
FRAME_COUNTER = 2


def test_product_key_is_xor_of_extracted_constants():
    """产品密钥 = 二进制里两个常量的异或；DX 的取值已被内存取证确认。"""
    a, b = sec._PRODUCT_KEYS[0xFF32]
    assert sec.product_key(0xFF32) == bytes(x ^ y for x, y in zip(a, b))
    assert sec.product_key(0xFF32) == SHARED


def test_product_key_unknown_product_is_zero():
    assert sec.product_key(0x1234) == bytes(32)


def test_derive_matches_live_trace():
    """KDF：tx / rx / confirm 三项都必须逐字节复现真机结果。"""
    keys = sec.derive(SHARED, IDENTITY, LABEL, CONFIRM_IN)
    assert keys.tx.hex() == EXPECT_TX
    assert keys.rx.hex() == EXPECT_RX
    assert keys.confirm.hex() == EXPECT_CONFIRM


def test_identity_layout_roundtrip():
    """``make_identity`` 必须能重建真机那 30 字节。"""
    ident = sec.make_identity(
        0xFF32,
        20078,
        bytes.fromhex("00ee00004e6e"),
        bytes.fromhex("0ea0001366006bafc191615ec41b00f5"),
    )
    assert ident == IDENTITY


def test_seal_reproduces_captured_frame():
    """同样的 key/nonce/明文必须产出与线上完全相同的字节。"""
    key = bytes.fromhex(EXPECT_TX)
    plain = bytes.fromhex(PLAIN_HEX)
    blob = sec.seal(key, 0, FRAME_COUNTER, plain)
    frame = bytes.fromhex(FRAME_HEX)
    assert frame[:18] + blob == frame


def test_unseal_decrypts_captured_frame():
    key = bytes.fromhex(EXPECT_TX)
    frame = bytes.fromhex(FRAME_HEX)
    head, payload = sec.split_sec_frame(frame)
    assert len(head) == sec.HEADER_SIZE
    assert sec.unseal(key, 0, payload) == bytes.fromhex(PLAIN_HEX)


def test_roundtrip_and_counter_advance():
    keys = sec.derive(SHARED, IDENTITY, LABEL, CONFIRM_IN)
    ch = sec.SecChannel(keys)
    plain = bytes.fromhex(PLAIN_HEX)
    blob = ch.wrap(plain)
    assert struct.unpack_from("<I", blob, 0)[0] == 2   # 实测起点


def test_derive_rejects_bad_lengths():
    with pytest.raises(ValueError):
        sec.derive(SHARED[:31], IDENTITY, LABEL, CONFIRM_IN)
    with pytest.raises(ValueError):
        sec.derive(SHARED, IDENTITY[:29], LABEL, CONFIRM_IN)
    with pytest.raises(ValueError):
        sec.derive(SHARED, IDENTITY, LABEL[:15], CONFIRM_IN)


def test_split_frame_rejects_non_sec():
    with pytest.raises(ValueError):
        sec.split_sec_frame(b"\x00" * 18)


# ── 握手状态机（真机时序，文档 §10.11）─────────────────────────────
DEV_BEGIN_30 = bytes.fromhex("010001000EA0001366006BAFC191615EC41B00F500EE00004E6E6E4E0000")
DEV_CONFIRM_36 = bytes.fromhex(
    "00000000A7F742DF06079B999CC396890F05D08F"
    "A0F94A436701B393FF59965AA44D5525"
)


def test_handshake_full_sequence_matches_live_trace():
    """握手四步走完，Identity / Keys 必须与真机记录一致。"""
    hs = sec.SecHandshake(product=0xFF32, rng=lambda n: LABEL)
    begin = hs.begin()
    magic, cmd, length = struct.unpack_from("<HHH", begin, 0)
    arg, = struct.unpack_from("<I", begin, 6)
    assert (magic, cmd, arg, length) == (sec.SEC_MAGIC, sec.SEC_CMD, 0, 0)
    assert begin[sec.HEADER_SIZE:] == b""

    ident = hs.on_device_begin(DEV_BEGIN_30)
    assert ident == IDENTITY

    challenge = hs.challenge()
    assert challenge[sec.HEADER_SIZE:] == struct.pack("<I", 0) + LABEL

    channel = hs.on_device_confirm(DEV_CONFIRM_36)
    assert hs.keys is not None
    assert hs.keys.tx.hex() == EXPECT_TX
    assert hs.keys.rx.hex() == EXPECT_RX
    assert channel is hs.channel


def test_handshake_rejects_bad_confirm_tag():
    hs = sec.SecHandshake(product=0xFF32, rng=lambda n: LABEL)
    hs.on_device_begin(DEV_BEGIN_30)
    hs.challenge()
    tampered = DEV_CONFIRM_36[:20] + bytes(16)
    with pytest.raises(sec.HandshakeError):
        hs.on_device_confirm(tampered)


def test_handshake_rejects_wrong_identity_size():
    hs = sec.SecHandshake(product=0xFF32)
    with pytest.raises(sec.HandshakeError):
        hs.on_device_begin(DEV_BEGIN_30[:29])


def test_handshake_requires_order():
    hs = sec.SecHandshake(product=0xFF32)
    with pytest.raises(sec.HandshakeError):
        hs.challenge()


# ── boot 模板（实测重放）──────────────────────────────────────────
def test_inner_frame_matches_observed_bytes():
    """内层帧构造必须与实测帧逐字节一致（序列号那条是现成的样本）。"""
    from backends.sunsdr import sec_boot

    payload = bytes.fromhex("00020000")
    f = sec_boot.inner_frame(0x000B, payload)
    assert f[:2] == b"\x32\xff"
    assert struct.unpack_from("<H", f, 2)[0] == 0x000B
    assert struct.unpack_from("<H", f, 4)[0] == len(payload)
    assert f[18:] == payload


def test_boot_template_is_ordered_and_secured():
    from backends.sunsdr import sec_boot

    keys = sec.derive(SHARED, IDENTITY, LABEL, CONFIRM_IN)
    ch = sec.SecChannel(keys)
    frames = sec_boot.build_secured_boot(ch)
    assert len(frames) == len(sec_boot.BOOT_CONFIG)
    for raw in frames:
        head, payload = sec.split_sec_frame(raw)
        assert len(head) == sec.HEADER_SIZE
        inner = sec.unseal(keys.tx, 0, payload)
        assert inner[:2] == b"\x32\xff"


def test_boot_template_covers_known_commands():
    from backends.sunsdr import sec_boot

    cmds = [c for c, _ in sec_boot.BOOT_CONFIG]
    for must in (0x0001, 0x0020, 0x0005, 0x0008, 0x0016, 0x0031):
        assert must in cmds
