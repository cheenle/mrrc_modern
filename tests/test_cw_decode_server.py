"""Server wiring for the CW decoder (cwDecode message, mode gate, RX feed).

The Morse algorithm is covered in test_cw_decoder.py; these tests pin the
server half: toggle/level/clear handling, the CW-mode gate, the KP pitch
lookup, feeding a synthetic dit into the shared text, and the listen-role
allowance (RX-only feature).
"""
import json
import math
import unittest

import server
from radio_state import RadioState


class _WS:
    def __init__(self):
        self.messages = []

    async def send_text(self, text):
        self.messages.append(json.loads(text))

    def errors(self):
        return [m for m in self.messages if m.get("type") == "error"]

    def cw(self):
        return [m for m in self.messages if m.get("type") == "cwDecode"]


class _FakeCat:
    def __init__(self, kp="KP040"):
        self.connected = True
        self._kp = kp

    async def query(self, cmd, timeout=None):
        if cmd == "KP":
            return self._kp
        return None


def _dit_pcm(pitch=700.0, dit_s=0.06, sr=48000, amp=0.3):
    n = int(dit_s * sr)
    t = [amp * math.sin(2 * math.pi * pitch * i / sr) for i in range(n)]
    import array
    samples = array.array("h", [0] * int(0.20 * sr))
    samples.extend(int(max(-1.0, min(1.0, v)) * 32767) for v in t)
    samples.extend([0] * int(0.30 * sr))
    return samples.tobytes()


class CwDecodeServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._saved = (server.radio, server.cat, server.backend,
                       server.ctrl_clients, server._cw_state,
                       server._ws_tokens, server._listen_tokens)
        server.radio = RadioState()
        server.cat = _FakeCat()
        server.backend = None            # fallback to the FT-710 mode table
        server.ctrl_clients = set()
        server._cw_state = server._CwDecodeState()
        server._ws_tokens = {}
        server._listen_tokens = set()

    def tearDown(self):
        (server.radio, server.cat, server.backend, server.ctrl_clients,
         server._cw_state, server._ws_tokens, server._listen_tokens) = self._saved

    async def test_enable_is_refused_outside_cw(self):
        server.radio.update(mode=1)      # LSB
        ws = _WS()
        await server._handle_cw_decode_message(ws, {"action": "on"})
        self.assertFalse(server._cw_state.enabled)
        self.assertTrue(any("CW 模式" in e["message"] for e in ws.errors()))

    async def test_enable_in_cw_reads_the_pitch_and_broadcasts(self):
        server.radio.update(mode=3)      # CW-U
        ws = _WS()
        server.ctrl_clients = {ws}
        await server._handle_cw_decode_message(ws, {"action": "on"})
        self.assertTrue(server._cw_state.enabled)
        self.assertIsNotNone(server._cw_state.decoder)
        self.assertEqual(server._cw_state.decoder.pitch_hz, 700.0)  # KP040
        self.assertEqual(server._cw_state.tone_hz, 700.0)
        self.assertEqual(ws.cw()[-1]["cwDecode"]["enabled"], True)

    async def test_level_is_validated_and_applied(self):
        server.radio.update(mode=3)
        ws = _WS()
        await server._handle_cw_decode_message(ws, {"action": "level", "level": 12})
        self.assertTrue(ws.errors())
        await server._handle_cw_decode_message(ws, {"action": "level", "level": 3})
        self.assertEqual(server._cw_state.level, 3)
        await server._handle_cw_decode_message(ws, {"action": "on"})
        self.assertEqual(server._cw_state.decoder.level, 3)

    async def test_fed_dit_lands_in_the_shared_text(self):
        server.radio.update(mode=3)
        await server._handle_cw_decode_message(_WS(), {"action": "on"})
        pcm = _dit_pcm()
        for i in range(0, len(pcm), 1920):
            server._cw_decode_feed(pcm[i:i + 1920])
        self.assertIn("E", server._cw_state.text)
        self.assertGreater(server._cw_state.wpm, 0)

    async def test_clear_and_off(self):
        server.radio.update(mode=3)
        await server._handle_cw_decode_message(_WS(), {"action": "on"})
        server._cw_state.text = "CQ"
        await server._handle_cw_decode_message(_WS(), {"action": "clear"})
        self.assertEqual(server._cw_state.text, "")
        await server._handle_cw_decode_message(_WS(), {"action": "off"})
        self.assertFalse(server._cw_state.enabled)

    async def test_listen_session_may_toggle_the_decoder(self):
        """RX-only feature: a listen-only token is allowed to send cwDecode."""
        ws = _WS()
        server._ws_tokens[ws] = "listen-token"
        server._listen_tokens.add("listen-token")
        server.ctrl_clients = {ws}
        await server._handle_ws_message(ws, json.dumps({
            "type": "cwDecode", "action": "clear"}))
        self.assertFalse(any(e.get("message") == server.LISTEN_ONLY_MESSAGE
                             for e in ws.errors()))

    async def test_listen_session_still_cannot_swr_scan(self):
        ws = _WS()
        server._ws_tokens[ws] = "listen-token"
        server._listen_tokens.add("listen-token")
        server.ctrl_clients = {ws}
        await server._handle_ws_message(ws, json.dumps({
            "type": "swrScan", "action": "start"}))
        self.assertTrue(any(e.get("message") == server.LISTEN_ONLY_MESSAGE
                            for e in ws.errors()))
        self.assertIsNone(server._swr_scan)

    def test_mode_gate_matches_cw_modes(self):
        server.radio.update(mode=3)
        self.assertTrue(server._cw_mode_ok())
        server.radio.update(mode=7)      # CW-L
        self.assertTrue(server._cw_mode_ok())
        server.radio.update(mode=2)      # USB
        self.assertFalse(server._cw_mode_ok())


if __name__ == "__main__":
    unittest.main()
