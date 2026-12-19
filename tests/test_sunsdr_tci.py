"""TCI 客户端（backends/sunsdr/tci.py）离线单测。

真实 hello 用仓库里的实抓文件（`docs/tci-hello-expertsdr3-2.0.2.txt`）—— 那份文件
本来就是为了让解析逻辑能对着真数据验，而不是对着我以为的格式验。
"""

import pathlib
import struct
import unittest
from unittest import mock

from backends.sunsdr import tci

ROOT = pathlib.Path(__file__).resolve().parent.parent
HELLO = ROOT / "docs" / "tci-hello-expertsdr3-2.0.2.txt"


class HelloParseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hello = tci.parse_hello(HELLO.read_text())

    def test_reads_the_real_capture(self):
        self.assertEqual(self.hello["device"][0], ["SunSDR2DX"])
        self.assertEqual(tci.first_int(self.hello, "iq_samplerate", 0), 48000)
        self.assertEqual(tci.first_int(self.hello, "audio_samplerate", 0), 48000)
        self.assertEqual(tci.first_int(self.hello, "trx_count", 0), 3)

    def test_repeated_keys_keep_every_entry(self):
        # vfo 在 hello 里按 (trx, channel) 出现多次，丢掉任何一条都会把频率读错
        vfos = self.hello["vfo"]
        self.assertGreaterEqual(len(vfos), 3)
        self.assertEqual(vfos[0], ["0", "0", "7050000"])

    def test_modulation_list_is_complete(self):
        mods = self.hello["modulations_list"][0]
        for expected in ("LSB", "USB", "CW", "NFM"):
            self.assertIn(expected, mods)

    def test_garbage_does_not_raise(self):
        parsed = tci.parse_hello("nonsense line\nstart;\n:empty;\nok:1,2;\n")
        self.assertEqual(parsed["ok"], [["1", "2"]])


class CommandTests(unittest.TestCase):
    def test_every_command_ends_with_semicolon(self):
        for cmd in (
            tci.Cmd.vfo(7050000),
            tci.Cmd.modulation("lsb"),
            tci.Cmd.trx(True),
            tci.Cmd.trx(False),
            tci.Cmd.drive(50),
            tci.Cmd.monitor(True),
            tci.Cmd.audio_start(),
            tci.Cmd.tx_stream(True),
        ):
            self.assertTrue(cmd.endswith(";"), cmd)

    def test_ptt_release_is_spelled_out(self):
        # AD-019：释放路径必须是显式命令，不能靠"不发"来隐含
        self.assertEqual(tci.Cmd.trx(False), "trx:0,false;")

    def test_mode_is_uppercased_and_drive_clamped(self):
        self.assertEqual(tci.Cmd.modulation("lsb"), "modulation:0,LSB;")
        self.assertEqual(tci.Cmd.drive(250), "drive:0,100;")
        self.assertEqual(tci.Cmd.drive(-5), "drive:0,0;")


class ClientHelloTests(unittest.IsolatedAsyncioTestCase):
    async def test_ready_terminates_current_expertsdr3_hello(self):
        class FakeWs:
            def __init__(self):
                self.messages = ["device:SunSDR2DX;", "ready;"]

            async def recv(self):
                if self.messages:
                    return self.messages.pop(0)
                raise AssertionError("client continued reading after ready;")

            async def close(self):
                return None

        async def fake_connect(*args, **kwargs):
            return FakeWs()

        with mock.patch("websockets.connect", side_effect=fake_connect):
            async with tci.TciClient(timeout=0.1) as client:
                self.assertEqual(client.device, "SunSDR2DX")


class FrameParserTests(unittest.TestCase):
    @staticmethod
    def _frame(receiver, rate, stype, samples):
        body = struct.pack(f"<{len(samples)}f", *samples)
        return struct.pack("<QII", (receiver << 32) | rate, stype, len(samples)) + body

    def test_split_frames_reassembled(self):
        parser = tci.FrameParser()
        frame = self._frame(0, 48000, tci.STREAM_RX_AUDIO, [0.1, 0.2, 0.3])
        self.assertEqual(list(parser.feed(frame[:10])), [])
        got = list(parser.feed(frame[10:]))
        self.assertEqual(len(got), 1)
        receiver, rate, stype, samples = got[0]
        self.assertEqual((receiver, rate, stype), (0, 48000, tci.STREAM_RX_AUDIO))
        self.assertAlmostEqual(samples[0], 0.1, places=5)

    def test_two_frames_in_one_read(self):
        parser = tci.FrameParser()
        data = self._frame(0, 48000, tci.STREAM_IQ, [1.0, 2.0]) + self._frame(
            1, 48000, tci.STREAM_RX_AUDIO, [3.0]
        )
        frames = list(parser.feed(data))
        self.assertEqual([f[2] for f in frames], [tci.STREAM_IQ, tci.STREAM_RX_AUDIO])
        self.assertEqual(frames[1][0], 1)

    def test_empty_payload_frame(self):
        parser = tci.FrameParser()
        frames = list(parser.feed(self._frame(0, 48000, tci.STREAM_RX_AUDIO, [])))
        self.assertEqual(frames[0][3], ())


if __name__ == "__main__":
    unittest.main()
