"""SunSDR2 DX DSP worker subprocess — round-trip smoke tests.

The worker (backends/sunsdr/dsp_worker.py) takes the DSP chain off the
engine's event loop: the engine sends raw 24-bit IQ batches, the worker
unpacks, demodulates and answers spectrum requests.  These tests drive it
directly over its stdin/stdout protocol.
"""
import asyncio
import unittest

import numpy as np

from backends.sunsdr import dsp_worker as dw
from backends.sunsdr import protocol as sdp


def _tone_payload(fs, n, hz, amp=0.5):
    k = np.arange(n, dtype=np.float64)
    iq = (np.exp(2j * np.pi * hz * k / fs) * amp).astype(np.complex64)
    return sdp.pack_iq_24bit(iq)


def _dominant(audio_i16, rate=48000):
    x = audio_i16.astype(np.float64)
    x = x - x.mean()
    if x.size < 16:
        return 0.0
    w = np.hanning(x.size)
    sp = np.abs(np.fft.rfft(x * w))
    f = np.fft.rfftfreq(x.size, 1.0 / rate)
    return float(f[np.argmax(sp)])


class DspWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.audio = []
        # NOTE: on_audio is called synchronously from the reader task; the
        # worker takes ~5 s to import numpy/scipy on the target box, so the
        # wait helpers below use a generous 20 s budget.
        self.client = dw.DspWorkerClient(on_audio=self.audio.append)
        self.assertTrue(await self.client.start())

    async def asyncTearDown(self):
        await self.client.close()

    async def _wait_for(self, cond, timeout=20.0):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            if cond():
                return True
            await asyncio.sleep(0.01)
        return False

    async def _feed_until_audio(self, payload, timeout=20.0):
        """send_iq drops during the worker's ~5 s import warm-up (returns
        False) — keep re-sending the payload until the worker answers."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            if self.audio:
                return True
            if not self.client.send_iq(payload):
                await asyncio.sleep(0.05)
            else:
                await asyncio.sleep(0.01)
        return False

    async def test_usb_tone_roundtrip(self):
        fs = 96000
        self.client.send_rate(float(fs))
        self.client.send_if_offset(0.0)
        self.client.send_mode("USB")
        self.client.send_agc(0)
        self.client.send_block(3125)
        self.assertTrue(await self._feed_until_audio(
            _tone_payload(fs, 3125, 1500.0)))
        pcm = b"".join(self.audio)
        audio = np.frombuffer(pcm, dtype="<i2")
        self.assertGreater(audio.size, 1000)
        self.assertLess(abs(_dominant(audio) - 1500.0), 60.0)

    async def test_spectrum_request(self):
        fs = 96000
        self.client.send_rate(float(fs))
        self.client.send_if_offset(0.0)
        # fill the 2048-sample spectrum ring: 1 batch = 3125 samples
        # (re-sent while the worker is still importing — see send_iq)
        self.assertTrue(await self._feed_until_audio(
            _tone_payload(fs, 3125, 30000.0)))
        spec = await self.client.request_spectrum(850)
        self.assertEqual(len(spec), 850)
        self.assertTrue(all(isinstance(v, int) and 0 <= v <= 255 for v in spec))
        # A +30 kHz tone at 96 kHz sample rate sits right of centre.
        self.assertGreater(spec.index(max(spec)), 425)

    async def test_mode_switch_takes_effect(self):
        fs = 96000
        self.client.send_rate(float(fs))
        self.client.send_if_offset(0.0)
        self.client.send_block(3125)
        self.client.send_mode("AM")
        self.client.send_agc(0)
        k = np.arange(3125, dtype=np.float64)
        env = 0.5 * (1.0 + 0.5 * np.sin(2 * np.pi * 1000.0 * k / fs))
        payload = sdp.pack_iq_24bit(env.astype(np.complex64))
        self.assertTrue(await self._feed_until_audio(payload))
        audio = np.frombuffer(b"".join(self.audio), dtype="<i2")
        self.assertLess(abs(_dominant(audio) - 1000.0), 60.0)



class BlockDrainTests(unittest.TestCase):
    """The IQ batch size is a LOWER bound: ``_iq_batch_bytes`` = 18750 B
    arrives as 16 packets = 19200 B = 3200 samples against a 3125-sample
    demod block.  Consuming only one block per call leaked 75 samples per
    batch → audio ran at 0.977x real time → measured 0.9768 s of audio per
    second, the client jitter buffer slid further behind every second
    (jz02v10, 2027-01-01: ~5.5 s late after four minutes).  Every complete
    block must be consumed on each feed."""

    def test_rx_core_consumes_every_complete_block(self):
        core = dw._RxCore()
        core.demod.set_sample_rate(96000.0)
        core.demod.if_offset_hz = 0.0
        core.demod.set_mode("USB")
        payload = _tone_payload(96000, 3200, 1500.0)
        total = 0
        for _ in range(60):
            total += len(core.feed_raw(payload)) // 2
        # 60 × 3200 = 192000 samples = 61 complete blocks of 3125 →
        # 61 × 1562.5 = 95312 audio samples at 48 kHz; the one-block-per-call
        # leak produces only 60 blocks ≈ 93750.
        self.assertGreaterEqual(total, 61 * 1560)
        self.assertLess(core.rx_len, core.demod_block)

    def test_engine_handle_iq_consumes_every_complete_block(self):
        from backends.sunsdr.engine import SunSDREngine
        engine = SunSDREngine(host="", sample_rate=96000)
        k = np.arange(3200, dtype=np.float64)
        iq = (np.exp(2j * np.pi * 1500.0 * k / 96000.0) * 1e-3
              ).astype(np.complex64)
        for _ in range(60):
            engine._handle_iq(iq)
        total = sum(len(b) for b in engine.rx_audio) // 2
        self.assertGreaterEqual(total, 61 * 1560)
        self.assertLess(engine._rx_len, engine.rx_demod_block)


if __name__ == "__main__":
    unittest.main()
