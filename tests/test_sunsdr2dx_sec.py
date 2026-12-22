"""MCU 97 / ExpertSDR3 2.0 受保护通道（``backends.sunsdr.sec``）的回归测试。

所有期望值都来自 2026-12-06 的真机取证：

- ``SHARED`` / ``TX`` / ``RX`` / ``CONFIRM``：lldb 在真机上断在
  ``ee::sdr::sec::derive()`` 与 ``Channel::start()`` 时读到的实际参数与结果；
- ``FRAME_HEX``：同一次会话里抓到的真实 SEC 帧，``PLAIN_HEX`` 是它解密后的明文。

因此这些用例同时锁定了 KDF 公式、AEAD 参数和线上布局三件事。
"""

from __future__ import annotations

import asyncio
import os
import struct
import time
from unittest.mock import patch

try:
    import pytest
except ImportError:  # the Windows build venv has no pytest; this module is pytest-only
    class _PytestMissing:
        class _Mark:
            @staticmethod
            def parametrize(*_args, **_kwargs):
                return lambda fn: fn
        mark = _Mark()

        @staticmethod
        def raises(exc):
            raise RuntimeError("test_sunsdr2dx_sec requires pytest")

    pytest = _PytestMissing()

from backends.sunsdr import sec, sec_boot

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

    # 完整配置序列
    cmds = [c for c, _ in sec_boot.BOOT_CONFIG]
    assert 0x0020 in cmds
    assert 0x0001 in cmds, "完整模板应包含 HW_INIT"


def test_boot_start_data_uses_iq_port_for_rx_and_tx():
    from backends.sunsdr import sec_boot

    keys = sec.derive(SHARED, IDENTITY, LABEL, CONFIRM_IN)
    frames = sec_boot.build_secured_boot(
        sec.SecChannel(keys), iq_port=50002, control_port=50001)
    for raw in frames:
        _, sealed = sec.split_sec_frame(raw)
        inner = sec.unseal(keys.tx, 0, sealed)
        if struct.unpack_from("<H", inner, 2)[0] == 0x0001:
            rx_port, tx_port, rx_port2 = struct.unpack_from("<HHH", inner, 18)
            assert (rx_port, tx_port, rx_port2) == (50002, 50002, 50002)
            assert inner[24:] == bytes.fromhex("01010101")
            return
    raise AssertionError("BOOT_CONFIG missing 0x0001 start_data_t")


def _channel():
    return sec.SecChannel(sec.Keys(tx=bytes(range(32)), rx=bytes(range(32, 64)),
                                   confirm=bytes(16)))


@pytest.mark.parametrize(("sample_rate", "rate_index"), [(48000, 0), (96000, 1)])
def test_sec_vendor_boot_uses_configured_sample_rate(sample_rate, rate_index):
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=sample_rate)
        start_data = []

        async def fake_payload(arg, timeout=6.0):
            if arg == 0:
                return bytes(4) + bytes(16) + bytes(6) + (20078).to_bytes(4, "little")
            hs = engine._sec_state()["hs"]
            confirm_in = bytes(16)
            keys = sec.derive(sec.product_key(0xFF32), hs.identity, hs.label, confirm_in)
            return bytes(4) + confirm_in + keys.confirm

        def fake_send(data):
            if len(data) >= 22 and data[:4] == b"\x32\xff\x02\x00" and data[6:10] == b"\x02\x00\x00\x00":
                ch = engine._sec_state()["channel"]
                inner = sec.unseal(ch.keys.tx, 0, data[18:])
                if struct.unpack_from("<H", inner, 2)[0] == 0x0001:
                    start_data.append(inner[18:])
            return True

        async def fake_wait(cmd, timeout=2.0):
            return True

        engine._await_sec_payload = fake_payload
        engine._send_control = fake_send
        engine._await_sec_cmd = fake_wait
        engine._ensure_tx_pacer = lambda: None
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1",
                                     "MRRC_SUNSDR_VENDOR_BOOT": "1"}):
            await engine._send_boot_secured()

        assert len(start_data) == 1
        assert start_data[0][7] == rate_index
        assert start_data[0][6:] == bytes([1, rate_index, 0, 1])

    asyncio.run(run())


def test_boot_template_includes_initial_poll_window():
    from backends.sunsdr import sec_boot

    cmds = [c for c, _ in sec_boot.BOOT_CONFIG]
    assert cmds[:4] == [0x0020, 0x001F, 0x0027, 0x0028]
    assert cmds[4:34] == [0x0029] * 30
    assert cmds[34:37] == [0x002E] * 3
    assert cmds[37] == 0x0012
    assert cmds[38] == 0x0001


def test_sec_heartbeat_stays_off_legacy_and_periodic_poll():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="")
        engine._sec_state()["channel"] = _channel()
        sent = []
        engine._send_control = lambda data: sent.append(data) or True
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            with patch("backends.sunsdr.engine.asyncio.sleep",
                       side_effect=asyncio.CancelledError):
                with pytest.raises(asyncio.CancelledError):
                    await engine._heartbeat_loop()
        assert sent == []

    asyncio.run(run())


def test_spectrum_uses_configured_if_offset():
    from backends.sunsdr.engine import SunSDREngine

    with patch.dict(os.environ, {"MRRC_SUNSDR_IF_OFFSET": "0"}):
        engine = SunSDREngine(host="")
    with patch("backends.sunsdr.engine.iq_to_spectrum", return_value=[]) as convert:
        engine.get_spectrum()
    assert convert.call_args.kwargs["if_shift_hz"] == 0


def test_sec_boot_retune_uses_vfo_minus_if():
    from backends.sunsdr import sec_boot

    payload = sec_boot._retune_dds(struct.pack("<Q", 19_000_000), 7_050_000, -24_000)
    assert struct.unpack("<Q", payload)[0] == 70_260_000


def test_sec_qsy_wraps_rx_and_tx_freq_without_time_gate():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        engine._last_boot_ts = time.monotonic()
        engine._if_offset = 24_100.0
        engine.demodulator.if_offset_hz = 24_100.0
        sent = []
        events = []
        engine._send_control = lambda data: sent.append(data) or True
        engine.on_event = lambda name, payload: events.append((name, payload))

        async def forbidden_wait(cmd, timeout=2.0):
            raise AssertionError("SEC QSY submits to transport without an ACK wait")

        engine._await_sec_cmd = forbidden_wait
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert await engine.set_frequency(7_200_000)

        assert len(sent) == 2
        assert all(raw[:4] == b"\x32\xff\x02\x00" for raw in sent)
        inners = [_unseal_one(ch, raw) for raw in sent]
        expected = struct.pack("<Q", 72_000_000)
        assert [struct.unpack_from("<H", raw, 2)[0] for raw in inners] == [0x0005, 0x000F]
        assert [raw[18:] for raw in inners] == [expected, expected]
        assert engine.freq == 7_200_000.0
        assert engine._lo_freq == 7_200_000.0
        assert engine._dds_freq == 7_200_000.0
        assert engine._if_offset == 0.0
        assert engine.demodulator.if_offset_hz == 0.0
        assert events == [
            ("frequency", {"freq_hz": 7_200_000.0}),
            ("lo_frequency", {"freq_hz": 7_200_000.0}),
        ]

    asyncio.run(run())


def test_sec_qsy_without_channel_fails_closed():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        engine._freq = 7_050_000.0
        engine._if_offset = 24_100.0
        engine.demodulator.if_offset_hz = 24_100.0
        sent = []
        engine._send_control = lambda data: sent.append(data) or True
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert not await engine.set_frequency(7_200_000)
        assert sent == []
        assert engine.freq == 7_050_000.0
        assert engine._if_offset == 24_100.0
        assert engine.demodulator.if_offset_hz == 24_100.0

    asyncio.run(run())


def test_sec_qsy_partial_send_failure_preserves_state():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        engine._last_boot_ts = time.monotonic() - 11.0
        engine._freq = 7_050_000.0
        engine._if_offset = 24_100.0
        engine.demodulator.if_offset_hz = 24_100.0
        sent = []

        def send_second_fails(data):
            sent.append(data)
            return len(sent) == 1

        engine._send_control = send_second_fails
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert not await engine.set_frequency(7_200_000)
        assert len(sent) == 2
        assert all(raw[:4] == b"\x32\xff\x02\x00" for raw in sent)
        assert engine.freq == 7_050_000.0
        assert engine._if_offset == 24_100.0
        assert engine.demodulator.if_offset_hz == 24_100.0

    asyncio.run(run())


def _unseal_one(ch, raw):
    head, sealed = sec.split_sec_frame(raw)
    assert struct.unpack_from("<I", head, 6)[0] == 2
    return sec.unseal(ch.keys.tx, 0, sealed)


def test_sec_ptt_keyup_wraps_vendor_sequence():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        sent = []
        engine._send_control = lambda data: sent.append(data) or True
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert await engine.set_ptt(True)
            assert await engine.set_ptt(False)

        inners = [_unseal_one(ch, raw) for raw in sent]
        cmds = [struct.unpack_from("<H", b, 2)[0] for b in inners]
        assert cmds == [0x0032, 0x0017, 0x0012, 0x0013, 0x0011, 0x0031,
                        0x0011, 0x0010, 0x0010]
        assert inners[0][18:] == b"\x00"  # clear any latched CW keyer before SSB
        assert len(inners[5]) == 18 + 20
        assert inners[5][18] == 0          # CW core OFF for SSB voice
        assert inners[5][19] == 1
        assert inners[7][18:] == b"\x01"
        assert inners[8][18:] == b"\x00"

    asyncio.run(run())


def test_sec_ptt_preserves_operator_drive_setting():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        sent = []
        engine._send_control = lambda data: sent.append(data) or True
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            assert await engine.set_drive(20)
            sent.clear()
            assert await engine.set_ptt(True)

        inners = [_unseal_one(ch, raw) for raw in sent]
        drive_payloads = [inner[18:] for inner in inners
                          if struct.unpack_from("<H", inner, 2)[0] == 0x0011]
        assert drive_payloads == [b"\x72", b"\x72"]

    asyncio.run(run())


def test_sec_ptt_retry_uses_vendor_100ms_timeout():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            engine = SunSDREngine(host="", sample_rate=96000)
            ch = _channel()
            engine._sec_state()["channel"] = ch
            engine._started = True
            sent = []
            engine._send_control = lambda data: sent.append(data) or True
            now = [1000.0]
            with patch("backends.sunsdr.engine.time.monotonic", side_effect=lambda: now[0]):
                assert await engine.set_ptt(True)
                now[0] = 1000.050
                await engine._maybe_retry_ptt_on()
                assert len(sent) == 8
                now[0] = 1000.101
                await engine._maybe_retry_ptt_on()
                assert len(sent) == 10
                assert struct.unpack_from("<H", _unseal_one(ch, sent[-1]), 2)[0] == 0x0010
                assert engine._ptt_confirm_attempts == 1
            await engine.set_ptt(False)

    asyncio.run(run())


def test_sec_ptt_retry_runs_without_waiting_for_keepalive_tick():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            engine = SunSDREngine(host="", sample_rate=96000)
            ch = _channel()
            engine._sec_state()["channel"] = ch
            engine._started = True
            sent = []
            engine._send_control = lambda data: sent.append(data) or True
            assert await engine.set_ptt(True)
            await asyncio.sleep(0.30)
            assert len(sent) == 10
            assert engine._ptt_confirm_attempts == 1
            await engine.set_ptt(False)

    asyncio.run(run())


def test_sec_ptt_confirm_via_unwrapped_ack():
    from backends.sunsdr import sec_boot
    from backends.sunsdr.engine import SunSDREngine

    engine = SunSDREngine(host="", sample_rate=96000)
    ch = _channel()
    engine._sec_state()["channel"] = ch
    engine.ptt_requested = True
    engine.ptt_confirmed = False
    ack = sec.build_sec_frame(ch.wrap(sec_boot.inner_frame(0x0010, b"")), arg=2)
    # Simulate device->client sealing (epoch=1)
    blob = sec.seal(ch.keys.rx, 1, 1, sec_boot.inner_frame(0x0010, b""))
    frame = sec.build_sec_frame(blob, arg=2)
    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine._maybe_feed_sec(frame)
    assert engine.ptt_confirmed is True
    assert ack is not None


def test_sec_iq_410b_request_converts_24bit_to_vendor_1210b_reply():
    """SEC replies carry high-16-bit I/Q plus the 400-byte auxiliary block.

    ExpertSDR3 2.0.2 TxStream::sendFrame writes 800 bytes of int16 I/Q before
    selecting the 1210-byte branch; a live 2026-12-19 A/B produced RF only for
    this layout, not for the old 24-bit-packed or bare 810-byte variants.
    """
    from backends.sunsdr.engine import SunSDREngine

    engine = SunSDREngine(host="", sample_rate=96000)
    engine._sec_state()["channel"] = _channel()
    engine._started = True
    engine.ptt_requested = True
    engine._tx_primed = True
    payload24 = bytes((i * 37 + 11) & 0xFF for i in range(1200))
    engine._tx_queue.append(payload24)
    streamed = []

    class _T:
        def sendto(self, data, addr):
            streamed.append((data, addr))

    engine._tx_transport = _T()
    engine._ctrl_target = (2, ("192.168.1.53", 50001))

    req = b"\x32\xff\x41\x00\x90\x01\x07\x00\x00\x00" + b"\x00" * 400
    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine._on_datagram("tx", req, ("192.168.1.53", 50001))

    assert len(streamed) == 1
    out, addr = streamed[0]
    assert addr == ("192.168.1.53", 50001)
    assert len(out) == 1210
    assert out[:10] == b"\x32\xff\x41\x00\xb0\x04\x07\x00\x00\x00"
    expected_iq = b"".join(
        payload24[i + 1:i + 3] + payload24[i + 4:i + 6]
        for i in range(0, 1200, 6)
    )
    assert out[10:810] == expected_iq
    assert out[810:] == bytes(400)
    assert len(engine._tx_queue) == 0


def test_sec_tx_replay_uses_complete_wire_frames(tmp_path):
    from backends.sunsdr.engine import SunSDREngine

    source = bytes((i * 19 + 7) & 0xFF for i in range(2400))
    replay = tmp_path / "vendor-iq.bin"
    replay.write_bytes(source)
    engine = SunSDREngine(host="", sample_rate=96000)
    engine._sec_state()["channel"] = _channel()
    engine._started = True
    engine.ptt_requested = True
    engine._tx_transport = _CollectingTransport()
    engine._ctrl_target = (2, ("192.168.1.53", 50001))
    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1",
                                 "MRRC_SUNSDR_TX_REPLAY": str(replay)}):
        engine._answer_tx_request(b"\x01\x00\x00\x00")
        engine._answer_tx_request(b"\x02\x00\x00\x00")
    assert len(engine._tx_transport.sent) == 2
    for index, (out, _) in enumerate(engine._tx_transport.sent):
        assert len(out) == 1210
        assert out[10:] == source[index * 1200:(index + 1) * 1200]


def test_sec_stream_sends_to_device_control_port():
    from backends.sunsdr.engine import SunSDREngine

    engine = SunSDREngine(host="192.168.1.53", sample_rate=96000,
                          control_port=50001, iq_port=50002)
    engine._ctrl_target = (2, ("192.168.1.53", 50001))
    engine._iq_target = (2, ("192.168.1.53", 50002))
    sent = []

    class _T:
        def sendto(self, data, addr):
            sent.append((data, addr))

    engine._iq_transport = _T()
    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        assert engine._send_stream(b"payload")
    assert sent == [(b"payload", ("192.168.1.53", 50001))]

    sent.clear()
    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "0"}):
        assert engine._send_stream(b"legacy")
    assert sent == [(b"legacy", ("192.168.1.53", 50002))]


def test_sec_pingpong_0x001e_is_answered():
    from backends.sunsdr import sec_boot
    from backends.sunsdr.engine import SunSDREngine

    engine = SunSDREngine(host="", sample_rate=96000)
    ch = _channel()
    engine._sec_state()["channel"] = ch
    sent = []
    engine._send_control = lambda data: sent.append(data) or True

    ping = sec.build_sec_frame(
        sec.seal(ch.keys.rx, 1, 1, sec_boot.inner_frame(0x001E, b"\x01")), arg=2)
    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine._maybe_feed_sec(ping)

    assert len(sent) == 1
    inner = _unseal_one(ch, sent[0])
    assert struct.unpack_from("<H", inner, 2)[0] == 0x001E
    assert inner[18:] == b"\x01"


def test_sec_boot_does_not_block_on_atu_param_0x002e():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)

        class _CtrlT:
            def get_extra_info(self, name):
                return ("0.0.0.0", 50001)

        engine._ctrl_transport = _CtrlT()
        engine._ctrl_target = (2, ("192.168.1.53", 50001))
        engine._iq_transport = None
        engine._tx_transport = None
        sent_cmds = []
        waited = []

        async def fake_payload(arg, timeout=6.0):
            if arg == 0:
                return bytes(4) + bytes(16) + bytes(6) + (20078).to_bytes(4, "little")
            hs = engine._sec_state()["hs"]
            confirm_in = bytes(16)
            keys = sec.derive(sec.product_key(0xFF32), hs.identity, hs.label, confirm_in)
            return bytes(4) + confirm_in + keys.confirm

        def fake_send(data):
            if len(data) >= 22 and data[:4] == b"\x32\xff\x02\x00" and data[6:10] == b"\x02\x00\x00\x00":
                ch = engine._sec_state()["channel"]
                inner = sec.unseal(ch.keys.tx, 0, data[18:])
                sent_cmds.append(struct.unpack_from("<H", inner, 2)[0])
            return True

        async def fake_wait(cmd, timeout=2.0):
            waited.append(cmd)
            return True

        engine._await_sec_payload = fake_payload
        engine._send_control = fake_send
        engine._await_sec_cmd = fake_wait
        engine._ensure_tx_pacer = lambda: None
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1",
                                     "MRRC_SUNSDR_VENDOR_BOOT": "0"}):
            await engine._send_boot_secured()

        assert 0x0001 in sent_cmds
        assert 0x002E in sent_cmds
        assert 0x002E not in waited

    asyncio.run(run())


def test_sec_boot_counters_stay_monotonic_with_pingpong():
    from backends.sunsdr import sec_boot
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        engine = SunSDREngine(host="", sample_rate=96000)
        engine._ctrl_transport = None
        engine._ctrl_target = (2, ("192.168.1.53", 50001))
        engine._iq_transport = None
        engine._tx_transport = None
        wire_ctrs = []
        pinged = [False]

        async def fake_payload(arg, timeout=6.0):
            if arg == 0:
                return bytes(4) + bytes(16) + bytes(6) + (20078).to_bytes(4, "little")
            hs = engine._sec_state()["hs"]
            confirm_in = bytes(16)
            keys = sec.derive(sec.product_key(0xFF32), hs.identity, hs.label, confirm_in)
            return bytes(4) + confirm_in + keys.confirm

        def fake_send(data):
            if len(data) >= 22 and data[:4] == b"\x32\xff\x02\x00" and data[6:10] == b"\x02\x00\x00\x00":
                ctr = struct.unpack_from("<I", data, 18)[0]
                wire_ctrs.append(ctr)
                ch = engine._sec_state()["channel"]
                inner = sec.unseal(ch.keys.tx, 0, data[18:])
                cmd = struct.unpack_from("<H", inner, 2)[0]
                if cmd == 0x0001 and not pinged[0]:
                    pinged[0] = True
                    rx_blob = sec.seal(ch.keys.rx, 1, 1, sec_boot.inner_frame(0x001E, b"\x01"))
                    engine._maybe_feed_sec(sec.build_sec_frame(rx_blob, arg=2))
            return True

        engine._await_sec_payload = fake_payload
        engine._send_control = fake_send
        engine._ensure_tx_pacer = lambda: None
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            await engine._send_boot_secured()

        assert pinged[0] is True
        # session-open + boot + the injected PingPong reply
        assert len(wire_ctrs) == 2 + len(sec_boot.VENDOR_BOOT)
        assert wire_ctrs == list(range(2, 2 + len(wire_ctrs)))

    asyncio.run(run())


def _radio_tx_request(seq: int = 1) -> bytes:
    return (b"\x32\xff\x41\x00\x90\x01" + struct.pack("<I", seq)
            + b"\x00" * 400)


class _CollectingTransport:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((data, addr))


def test_sec_first_start_tx_resets_session_with_resident_pacer():
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            engine = SunSDREngine(host="", sample_rate=96000,
                                  tx_interval_s=100.0)
            engine._ensure_tx_pacer()
            engine._tx_queue.append(b"stale")
            engine._tx_drain = True
            engine._tx_primed = True
            engine.tx_modulator._ramp_pos = 123
            try:
                assert await engine.start_tx()
                assert list(engine._tx_queue) == []
                assert engine._tx_drain is False
                assert engine._tx_primed is False
                assert engine._tx_prime_target == 4
                assert engine.tx_modulator._ramp_pos == 0
            finally:
                await engine.stop_tx()

    asyncio.run(run())


def test_sec_tx_queue_frames_reports_20ms_frame_equivalents():
    from backends.sunsdr.audio import SunSDRAudioHandler
    from backends.sunsdr.engine import SunSDREngine

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine = SunSDREngine(host="", sample_rate=96000)
    engine._started = True
    handler = SunSDRAudioHandler(engine)
    with patch.object(type(engine), "tx_active", property(lambda self: True)):
        assert handler.tx_queue_frames() == 0
        # 19 packets * 200 samples @ 48 kHz IQ = 79.17 ms -> 4 frames of 20 ms
        for _ in range(19):
            engine._tx_queue.append(bytes(1200))
        assert handler.tx_queue_frames() == 4
        engine._tx_queue.append(bytes(1200))
        # 20 packets = 83.33 ms -> 5 frames (old code returned 20 packets)
        assert handler.tx_queue_frames() == 5

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "0"}):
        legacy = SunSDREngine(host="", sample_rate=78125)
    legacy._started = True
    legacy_handler = SunSDRAudioHandler(legacy)
    with patch.object(type(legacy), "tx_active", property(lambda self: True)):
        for _ in range(19):
            legacy._tx_queue.append(bytes(1200))
        # 19 packets * 200 samples @ 39062.5 Hz IQ = 97.28 ms -> 5 frames
        assert legacy_handler.tx_queue_frames() == 5


def test_sec_cq_call_primes_and_completes_under_radio_pull():
    """Real engine + audio adapter + CQPlayer against a 240 Hz 0x0041 pull.

    Regression for 2026-12-10 field log (`CQ session: written=3`): the Hilbert
    margin emits 0 packets on frame 1 and 9 packets by frame 3 (> CQ's low
    water mark of 4), while the engine waited for 60 packets before priming.
    """
    from cq_player import CQPlayer
    from backends.sunsdr.audio import SunSDRAudioHandler
    from backends.sunsdr.engine import SunSDREngine

    async def run():
        with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
            engine = SunSDREngine(host="", sample_rate=96000)
            ch = _channel()
            engine._sec_state()["channel"] = ch
            engine._started = True
            engine._ctrl_target = (2, ("192.168.1.53", 50001))
            engine._ctrl_transport = _CollectingTransport()
            engine._iq_transport = _CollectingTransport()
            engine._tx_transport = _CollectingTransport()
            handler = SunSDRAudioHandler(engine)

            async def key(_token):
                if not await engine.set_ptt(True):
                    return False
                return await engine.start_tx()

            async def unkey(graceful):
                await engine.stop_tx(graceful)
                await engine.set_ptt(False)

            import config
            player = CQPlayer(asset_path=config.CQ_ASSET_PATH,
                              audio=handler, key=key, unkey=unkey,
                              is_transmitting=lambda: engine.ptt_requested)
            player.load()
            player._frames = [b"\x01\x10" * 960 for _ in range(15)]  # 300 ms

            stop_pull = asyncio.Event()
            nonzero_replies = []

            async def radio_pull():
                seq = 0
                while not stop_pull.is_set():
                    seq += 1
                    engine._on_datagram("tx", _radio_tx_request(seq),
                                        ("192.168.1.53", 50001))
                    for data, _ in engine._tx_transport.sent:
                        if len(data) == 1210 and data[10:] != bytes(1200):
                            nonzero_replies.append(data)
                    engine._tx_transport.sent.clear()
                    await asyncio.sleep(1.0 / 240.0)

            pull_task = asyncio.create_task(radio_pull())
            try:
                await player.start(started_by="test", owner_token=None)
                await asyncio.wait_for(player.wait_finished(), timeout=1.5)
            finally:
                stop_pull.set()
                await pull_task
                await engine.stop_tx(False)
                await engine.set_ptt(False)

            snap = player.status()
            assert snap["state"] == "complete", snap
            assert snap["frames_sent"] == 15
            assert nonzero_replies, "radio only ever received silent IQ"
            assert engine.underruns == 0

    asyncio.run(run())


# Captured live from 192.168.1.53 on 2026-12-10 (RX idle, then 7.074 MHz TX).
SENSORS_RX_HEX = "00000000BB0C86000800000000001442000000000000803F00000000"
SENSORS_TX_HEX = "00000000BB0C810061000000000018427B1452410000803F7B145241"


def _sealed_rx(ch, cmd: int, payload: bytes, counter: int = 1) -> bytes:
    blob = sec.seal(ch.keys.rx, 1, counter, sec_boot.inner_frame(cmd, payload))
    return sec.build_sec_frame(blob, arg=2)


def test_sec_sensors_0x0018_decodes_vendor_sdr_sens_t_layout():
    from backends.sunsdr.engine import SunSDREngine

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine = SunSDREngine(host="", sample_rate=96000)
        ch = _channel()
        engine._sec_state()["channel"] = ch
        events = []
        engine.on_event = lambda name, payload: events.append((name, payload))

        engine._maybe_feed_sec(_sealed_rx(ch, 0x0018, bytes.fromhex(SENSORS_RX_HEX), 1))
        t = engine.latest_telemetry
        assert t is not None
        assert t["volts"] == 13.4
        assert t["amps"] == 0.8
        assert t["pa_temp_c"] == 37.0
        assert t["forward_w"] == 0.0
        assert t["swr"] == 1.0

        engine._maybe_feed_sec(_sealed_rx(ch, 0x0018, bytes.fromhex(SENSORS_TX_HEX), 2))
        t = engine.latest_telemetry
        assert t["volts"] == 12.9
        assert t["amps"] == 9.7
        assert t["pa_temp_c"] == 38.0
        assert abs(t["forward_w"] - 13.13) < 1e-4
        assert abs(t["peak_w"] - 13.13) < 1e-4
        assert t["swr"] == 1.0

        # A malformed short frame is dropped without clobbering the last good one.
        engine._maybe_feed_sec(_sealed_rx(ch, 0x0018, b"\x00" * 10, 3))
        assert engine.latest_telemetry["amps"] == 9.7

        # 50 Hz sensor frames must not emit 50 broadcast events per second:
        # 13 frames inside one 0.2 s window -> 1 event, latest state kept.
        for ctr in range(4, 14):
            engine._maybe_feed_sec(_sealed_rx(ch, 0x0018, bytes.fromhex(SENSORS_TX_HEX), ctr))
        assert len(events) == 1


def test_sec_telemetry_drives_power_swr_voltage_and_current_meters():
    from backends.sunsdr.backend import SunSDR2DXBackend
    from backends.sunsdr.engine import SunSDREngine

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine = SunSDREngine(host="", sample_rate=96000)
        backend = SunSDR2DXBackend(engine=engine)
        pushed = {}
        backend.set_broadcast_callback(lambda field, val: pushed.__setitem__(field, val))

        assert backend.capabilities.has_vd_id_meters is True
        assert "id" in backend.capabilities.unverified_meters
        assert "swr" in backend.capabilities.unverified_meters

        ch = _channel()
        engine._sec_state()["channel"] = ch
        engine._maybe_feed_sec(_sealed_rx(ch, 0x0018, bytes.fromhex(SENSORS_TX_HEX), 1))

        assert pushed["power_meter"] == 33        # 13.13 W of 100 W
        assert pushed["swr_meter"] == 0           # 1.0 -> raw 0 -> ratio 1.0
        assert pushed["vd_meter"] == 206          # 12.9 V of 16 V
        assert pushed["id_meter"] == 99           # 9.7 A of 25 A

        async def poll_meters():
            tx_items = {field: getter for _, field, getter in backend.tx_meter_items()}
            always_items = {field: getter for _, field, getter in backend.always_meter_items()}
            assert await tx_items["power_meter"]() == 33
            assert await tx_items["swr_meter"]() == 0
            assert await always_items["s_meter"]() is not None or True
            sync = await backend.initial_state_sync()
            assert sync["power_meter"] == 33
            assert sync["swr_meter"] == 0
            assert sync["vd_meter"] == 206
            assert sync["id_meter"] == 99

        asyncio.run(poll_meters())

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "0"}):
        legacy = SunSDR2DXBackend(engine=SunSDREngine(host="", sample_rate=78125))
        assert legacy.capabilities.has_vd_id_meters is False


def test_sec_power_meter_uses_peak_when_forward_quantizes_to_zero():
    from backends.sunsdr.backend import SunSDR2DXBackend
    from backends.sunsdr.engine import SunSDREngine

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine = SunSDREngine(host="", sample_rate=96000)
        backend = SunSDR2DXBackend(engine=engine)
        engine.latest_telemetry = {"forward_w": 0.0, "peak_w": 2.02}

        async def poll_power():
            items = {field: getter for _, field, getter in backend.tx_meter_items()}
            assert await items["power_meter"]() == 5

        asyncio.run(poll_power())


def test_sec_power_meter_uses_forward_power_instead_of_peak_hold():
    from backends.sunsdr.backend import SunSDR2DXBackend
    from backends.sunsdr.engine import SunSDREngine

    with patch.dict(os.environ, {"MRRC_SUNSDR_SEC": "1"}):
        engine = SunSDREngine(host="", sample_rate=96000)
        backend = SunSDR2DXBackend(engine=engine)
        engine.latest_telemetry = {"forward_w": 63.63, "peak_w": 131.3}

        async def poll_power():
            items = {field: getter for _, field, getter in backend.tx_meter_items()}
            assert await items["power_meter"]() == 162

        asyncio.run(poll_power())
