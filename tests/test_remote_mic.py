"""Pure logic of the on-box Bluetooth microphone (remote_mic.py).

The daemon itself needs BlueZ, bleak and the remote in pairing mode; the ADCPM
decoder, the up-sampler and the caps parser are the parts that can be pinned
without hardware — exactly the parts where a wrong nibble order or a wrong
sample rate would otherwise only show up as "sounds like noise" in the field.

``remote_mic`` imports bleak/dbus-fast at module scope, which are Linux-only
requirements, so the whole module skips cleanly on a test host that lacks them.
"""

import asyncio
import os
import tempfile
import unittest

import numpy as np

try:  # noqa: SIM105 - an import guard is the clearest way to express the skip
    import remote_mic as rm
except Exception:  # noqa: BLE001 - absent bleak/dbus_fast on macOS/Windows
    rm = None


@unittest.skipIf(rm is None, "bleak/dbus-fast not installed (Linux-only deps)")
class TestPttUsesOneConnection(unittest.TestCase):
    """服务器的 PTT 仲裁按**连接**认主：on 和 off 必须走同一条 socket。"""

    def test_key_and_unkey_share_one_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ctl.sock")
            seen = []

            async def handler(reader, writer):
                seen.append("conn")
                while True:
                    line = await reader.readline()
                    if not line:
                        break
                    seen.append(line.decode().strip())
                writer.close()

            async def run():
                server = await asyncio.start_unix_server(handler, path)
                old = rm.LOCALCTL_SOCKET
                rm.LOCALCTL_SOCKET = path
                mic = rm.RemoteMic()
                try:
                    await mic._send_ptt(True)
                    await mic._send_ptt(False)
                    await asyncio.sleep(0.1)
                finally:
                    mic._drop_ptt_connection()
                    rm.LOCALCTL_SOCKET = old
                    server.close()
                    await server.wait_closed()

            asyncio.run(run())
            self.assertEqual(seen.count("conn"), 1, seen)
            self.assertEqual(len([x for x in seen if '"ptt"' in x]), 2, seen)


@unittest.skipIf(rm is None, "bleak/dbus-fast not installed (Linux-only deps)")
class TestAdpcmDecoder(unittest.TestCase):
    def test_silence_is_silence(self):
        dec = rm.Decoder()
        dec.reset(0, 0)
        self.assertFalse(dec.decode(bytes(120)).any())

    def test_known_nibbles(self):
        # 0x77 -> nibble 7 twice.  With predictor 0 / step index 0 the standard
        # IMA tables give 11 then 41; this is the vector the macOS reference and
        # audioop.adpcm2lin both produce.
        dec = rm.Decoder()
        dec.reset(0, 0)
        self.assertEqual(dec.decode(b"\x77").tolist(), [11, 41])

    def test_reset_clamps_the_predictor_and_index(self):
        dec = rm.Decoder()
        dec.reset(999999, 999)
        self.assertEqual(dec.predictor, 32767)
        self.assertEqual(dec.step_index, 88)
        dec.reset(-999999, -5)
        self.assertEqual(dec.predictor, -32768)
        self.assertEqual(dec.step_index, 0)


@unittest.skipIf(rm is None, "bleak/dbus-fast not installed (Linux-only deps)")
class TestUpsampler(unittest.TestCase):
    def test_three_times_the_length_and_continuous_across_frames(self):
        up = rm.Upsampler(3)
        first = up.process(np.array([0, 30000], dtype=np.int16))
        self.assertEqual(len(first), 6)
        self.assertEqual(int(first[-1]), 30000)
        second = up.process(np.array([0], dtype=np.int16))
        self.assertEqual(len(second), 3)
        # continues 30000 -> 0 instead of restarting from 0
        self.assertLessEqual(abs(int(second[0]) - 20000), 1)
        self.assertEqual(int(second[-1]), 0)

    def test_ratio_for_eight_khz_caps(self):
        up = rm.Upsampler(6)
        self.assertEqual(len(up.process(np.array([1, 2], dtype=np.int16))), 12)


@unittest.skipIf(rm is None, "bleak/dbus-fast not installed (Linux-only deps)")
class TestCapabilities(unittest.TestCase):
    def test_v1_caps_select_16khz_and_the_wire_frame_size(self):
        mic = rm.RemoteMic()
        mic._parse_caps(bytes.fromhex("0b0100020300780000"))
        self.assertEqual(mic.version, 0x0100)
        self.assertEqual(mic.sample_rate, 16000)
        self.assertEqual(mic.frame_size, 120)
        self.assertEqual(mic.upsampler.ratio, 3)

    def test_older_caps_fall_back_to_eight_khz(self):
        mic = rm.RemoteMic()
        mic._parse_caps(bytes.fromhex("0b0000010100780000"))
        self.assertEqual(mic.sample_rate, 8000)
        self.assertEqual(mic.upsampler.ratio, 6)


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(rm is None, "bleak/dbus-fast not installed (Linux-only deps)")
class TestAudioFraming(unittest.TestCase):
    """按**通知**解码，不按 caps 里报的帧长切帧（谷歌遥控器实测那一课）。"""

    def _mic(self):
        mic = rm.RemoteMic()
        mic.caps_ready = True
        mic.sample_rate = 16000
        mic.upsampler = rm.Upsampler(3)
        mic.frame_size = 247              # 谷歌这支 caps 报的值，与实际 128 不符
        mic.session_active = True
        out = []
        mic._emit = out.append
        mic._latch_ptt = lambda *_a: None      # 这里只测解码，不测发射
        mic._open_sink = lambda: asyncio.sleep(0)
        return mic, out

    def _feed(self, mic, size=128, times=1):
        async def run():
            for _ in range(times):
                mic._handle_audio(None, bytearray(size))
            await asyncio.sleep(0.02)
        asyncio.run(run())

    def test_a_128_byte_notification_is_decoded_despite_the_advertised_frame_size(self):
        mic, out = self._mic()
        self._feed(mic)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].size, 256)          # 128 B → 256 个 4-bit 样本

    def test_skip_swallows_the_first_notifications(self):
        mic, out = self._mic()
        mic.skip = 2
        self._feed(mic, times=3)
        self.assertEqual(len(out), 1)

    def test_the_pcm_sink_is_not_opened_for_an_empty_session(self):
        """空会话（0 帧）不能去连 PCM socket —— 2026-12-12 的 4096 次/分钟风暴。"""
        mic = rm.RemoteMic()
        mic.caps_ready = True
        opened = []
        async def _open():
            opened.append(1)
        mic._open_sink = _open

        async def run():
            mic._handle_control(None, bytearray(b"\x04\x03\x02\x01"))
            await asyncio.sleep(0.05)
            self.assertEqual(opened, [])          # 只有会话，没有音频
            mic._handle_audio(None, bytearray(128))
            await asyncio.sleep(0.05)
            self.assertEqual(len(opened), 1)      # 第一帧才开

        asyncio.run(run())

    def test_nothing_is_decoded_before_the_session_is_active(self):
        mic, out = self._mic()
        mic.session_active = False
        self._feed(mic)
        self.assertEqual(out, [])


@unittest.skipIf(rm is None, "bleak/dbus-fast not installed (Linux-only deps)")
class TestSessionDrivesPtt(unittest.TestCase):
    """遥控器自己发起的语音会话就是 PTT（这支谷歌遥控器的语音键常常没有 HID 事件）。"""

    def _mic(self):
        mic = rm.RemoteMic()
        mic.caps_ready = True
        mic.client = object()
        mic.tx_char = object()
        calls = []
        mic._key_ptt = calls.append
        async def _noop(*_a, **_k):
            return None
        mic._send_mic_open = _noop
        mic._end_session = _noop
        mic._open_sink = _noop
        return mic, calls

    async def _one_frame(self, mic):
        mic._handle_audio(None, bytearray(128))
        await asyncio.sleep(0.02)

    async def _first_frame(self, mic):
        for _ in range(rm.PTT_KEY_FRAMES):
            mic._handle_audio(None, bytearray(128))  # 连续几帧才算说话
        await asyncio.sleep(0.02)

    def _feed(self, mic, payload, settle=0.05):
        async def run():
            mic._handle_control(None, bytearray(payload))
            await asyncio.sleep(settle)
        asyncio.run(run())

    def test_a_press_keys_only_once_the_audio_arrives(self):
        mic, calls = self._mic()
        self._feed(mic, b"\x04\x03\x02\x06")      # 会话建立，但还没有声音
        self.assertTrue(mic.session_active)
        self.assertEqual(calls, [])                 # 空转会话不发射
        asyncio.run(self._first_frame(mic))
        self.assertEqual(calls, [True])
        self._feed(mic, b"\x00\x02")                # 松手
        self.assertEqual(calls, [True, False])

    def test_an_empty_session_does_not_key_at_all(self):
        """遥控器会反复开空转会话（0 帧）——那不该发射。"""
        mic, calls = self._mic()
        self._feed(mic, b"\x04\x00\x02\x00")
        self._feed(mic, b"\x04\x03\x02\x01")
        self.assertEqual(calls, [])

    def test_the_first_audio_frame_keys_the_transmitter(self):
        mic, calls = self._mic()
        self._feed(mic, b"\x04\x03\x02\x01")
        asyncio.run(self._first_frame(mic))          # 语音真的出现了
        self.assertEqual(calls, [True])

    def test_a_session_storm_is_rate_limited(self):
        """谷歌那支会一分钟开 4096 次会话（全 0 帧）——限流只让它自己没声音。"""
        mic, calls = self._mic()
        async def run():
            for _ in range(20):
                mic._handle_control(None, bytearray(b"\x04\x03\x02\x01"))
            await asyncio.sleep(0.02)
        asyncio.run(run())
        self.assertLessEqual(len(mic._session_starts),
                             int(rm.MAX_SESSIONS_PER_S))

    def test_a_single_stray_frame_does_not_key(self):
        """谷歌那支每秒漏一帧就够着发射了 —— 单帧不能键控。"""
        mic, calls = self._mic()
        self._feed(mic, b"\x04\x03\x02\x01")
        asyncio.run(self._one_frame(mic))
        self.assertEqual(calls, [])
        asyncio.run(self._first_frame(mic))          # 累计到阈值才发射
        self.assertEqual(calls, [True])

    def test_a_stream_that_goes_silent_unkeys(self):
        """释放包可能丢 —— 没有音频帧就松开，发射不能等一个不会来的 0x00。"""
        mic, calls = self._mic()
        old = rm.AUDIO_IDLE_TIMEOUT_S
        rm.AUDIO_IDLE_TIMEOUT_S = 0.2
        try:
            async def run():
                mic._handle_control(None, bytearray(b"\x04\x03\x02\x01"))
                await asyncio.sleep(0.05)
                for _ in range(rm.PTT_KEY_FRAMES):
                    mic._handle_audio(None, bytearray(128))   # 流起来了
                await asyncio.sleep(0.05)
                await asyncio.sleep(0.6)                 # 然后一帧都不来
            asyncio.run(run())
        finally:
            rm.AUDIO_IDLE_TIMEOUT_S = old
        self.assertEqual(calls, [True, False])
        self.assertFalse(mic.session_active)



    def test_on_and_off_are_delivered_in_order(self):
        """会话结束得比 PTT-on 任务还快时，也不能把电台留在发射状态。"""
        mic = rm.RemoteMic()          # 不替换 _key_ptt：要测的正是那条队列
        order = []
        async def _send(on):
            order.append(on)
        mic._send_ptt = _send
        async def run():
            mic._latch_ptt(True)
            mic._latch_ptt(False)       # 立刻结束
            await asyncio.sleep(0.05)
        asyncio.run(run())
        self.assertEqual(order, [True, False])
