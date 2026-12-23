"""单连接终端（/WSterminal）：帧格式、分流、生命周期、扇出策略。

设计：docs/superpowers/specs/2026-11-17-ws-terminal-single-connection-design.md
全部用例都不需要电台或声卡：handler 用假 socket 驱动，扇出直接调真实函数。
"""
import ast
import asyncio
import contextlib
import json
import time
import unittest
from pathlib import Path
from typing import Any, Callable, Optional, cast
from unittest import mock

import audio_levels
import server


class _FakeWS:
    """Starlette WebSocket 的最小替身：能收、能发、能记。"""

    def __init__(self, *, token=None, incoming=None):
        self.headers = {}
        self.cookies = {"mrrc_auth": token} if token else {}
        self.query_params = {}
        self.texts = []
        self.bytes = []
        self.closed = None
        self.accepted = False
        #: 每次 receive() 前拍一张注册表快照（handler 的 finally 会把它们清掉，
        #: 所以「连接期间注册了哪些表」只能在循环里看）。
        self.on_receive: Optional[Callable[[], None]] = None
        self._incoming = list(incoming or [])

    async def accept(self):
        self.accepted = True

    async def close(self, code=1000, reason=""):
        self.closed = (code, reason)

    async def receive(self):
        if self.on_receive is not None:
            self.on_receive()
        if self._incoming:
            return self._incoming.pop(0)
        return {"type": "websocket.disconnect"}

    async def send_text(self, data):
        self.texts.append(data)

    async def send_bytes(self, data):
        self.bytes.append(data)


def _payload(item) -> bytes:
    """队列条目 → 线上字节。

    自 2026-11-23 起条目带入队时间（`(enqueued_at, bytes)`）：「这一帧在队列里
    等了多久」是唯一能把「socket 不接」和「pump 轮不到」分开的数。旧的队列内容
    是裸 bytes，所以任何读队列的地方都要从这里取。
    """
    return item[1] if isinstance(item, tuple) else item


def _fake_ws(**kwargs) -> Any:
    """A socket stand-in: deliberately outside the WebSocket type system."""
    return _FakeWS(**kwargs)


def _stuck_ws(**kwargs) -> Any:
    return _StuckWS(**kwargs)


class _StuckWS(_FakeWS):
    """A socket whose TCP buffer never drains."""

    async def send_bytes(self, data):
        await asyncio.sleep(0.05)


class _YieldingWS(_FakeWS):
    """A socket whose send yields to the loop, like every real send does.

    The yield is the window: that is where another coroutine joins or leaves a
    client registry while a broadcast is still iterating it.
    """

    def __init__(self, mutate=None, **kwargs):
        super().__init__(**kwargs)
        self.mutate = mutate
        self.sends = 0

    async def send_text(self, data):
        await asyncio.sleep(0)
        self.sends += 1
        if self.mutate is not None:
            fn, self.mutate = self.mutate, None
            fn()
        self.texts.append(data)


def _sent_types(ws):
    return [json.loads(t).get("type") for t in ws.texts]


class TerminalFrameSplitTests(unittest.TestCase):
    def test_rx_audio_channel_keeps_the_legacy_payload(self):
        chan, body = server._terminal_split(b"\x00\x01opus")
        self.assertEqual(chan, server.TERMINAL_CHAN_RX_AUDIO)
        self.assertEqual(body, b"\x01opus")

    def test_tx_audio_channel_keeps_the_codec_tag(self):
        chan, body = server._terminal_split(b"\x01\x00pcm")
        self.assertEqual(chan, server.TERMINAL_CHAN_TX_AUDIO)
        self.assertEqual(body, b"\x00pcm")

    def test_spectrum_channel(self):
        chan, body = server._terminal_split(b"\x02\x01" + b"\x00" * 850)
        self.assertEqual(chan, server.TERMINAL_CHAN_SPECTRUM)
        self.assertEqual(len(body), 851)

    def test_empty_and_single_byte_frames_are_rejected(self):
        for frame in (b"", b"\x01"):
            self.assertEqual(server._terminal_split(frame), (-1, b""))

    def test_offer_prefixes_the_frame(self):
        import asyncio
        q = asyncio.Queue(maxsize=2)
        self.assertTrue(server._terminal_offer(q, server.TERMINAL_CHAN_RX_AUDIO, b"abc"))
        self.assertEqual(_payload(q.get_nowait()), b"\x00abc")

    def test_a_full_queue_keeps_the_newest_audio(self):
        """溢出策略（2026-11-23）：音频**挤掉最旧**的那一帧，不是拒绝最新的。

        旧实现丢的是最新帧、留下最多 64 格（1.28 s）**最老的**音频：实测一条
        1430 s 的蜂窝链路上终端只拿到 48.2 帧/秒（电台产 50），而队列一直不满
        回来 —— 操作员听到的是越来越旧的历史。
        """
        import asyncio
        q = asyncio.Queue(maxsize=1)
        self.assertTrue(server._terminal_offer(q, server.TERMINAL_CHAN_RX_AUDIO, b"old"))
        self.assertTrue(server._terminal_offer(q, server.TERMINAL_CHAN_RX_AUDIO, b"new"))
        self.assertEqual(_payload(q.get_nowait()), b"\x00new")   # 最新的活下来了

    def test_spectrum_never_displaces_audio(self):
        """瀑布可重复，语音不可重复：满队列时频谱让路，并且如实返回 False。"""
        import asyncio
        q = asyncio.Queue(maxsize=1)
        self.assertTrue(server._terminal_offer(q, server.TERMINAL_CHAN_RX_AUDIO, b"voice"))
        self.assertFalse(server._terminal_offer(q, server.TERMINAL_CHAN_SPECTRUM, b"wf"))
        self.assertEqual(_payload(q.get_nowait()), b"\x00voice")


class TerminalWiringTests(unittest.TestCase):
    def test_ws_path_is_never_redirected(self):
        # WS 升级跟不了 302：漏了这一步，客户端只会看到一次登录跳转
        self.assertIn("/WSterminal", server.WS_PATHS)

    def test_metrics_knows_the_terminal_kind(self):
        import session_metrics
        self.assertIn("terminal", session_metrics.KINDS)
        # 字节仍记在 audio_rx / spectrum 上：那才是这两条路的真实出流量
        self.assertNotIn("terminal", session_metrics.METERED_KINDS)


class TXUplinkSharedPathTests(unittest.TestCase):
    def test_both_endpoints_call_the_shared_uplink_helper(self):
        import inspect
        src = inspect.getsource(server.ws_audio_tx)
        self.assertIn("_feed_tx_uplink_frame", src)
        # 解码与 owner 判定不允许在这条端点里再写一遍
        self.assertNotIn("_tx_session_frames += 1", src)
        # 单连接端点走同一个 helper（经二进制分流），不是第二份解码
        self.assertIn("_feed_tx_uplink_frame",
                      inspect.getsource(server._terminal_handle_binary))


class _TerminalTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        s = server
        self._saved = {
            "tokens": set(s._auth_tokens),
            "listen": set(s._listen_tokens),
            "ws_tokens": dict(s._ws_tokens),
            "ctrl": set(s.ctrl_clients),
            "rx": set(s.audio_rx_clients),
            "tx": set(s.audio_tx_clients),
            "spectrum": set(s.spectrum_clients),
            "profiles": dict(s._spectrum_profiles),
            "rx_profiles": dict(s._audio_rx_profiles),
            "tx_profiles": dict(s._audio_tx_profiles),
            "pcm16_encoder": s._pcm16_rx_encoder,
            "terminal": set(s._terminal_ws),
            "terminal_out": dict(s._terminal_out),
            "owner": s._tx_owner_ws,
            "keyer": s._ptt_key_ws,
            "audio": s.audio,
            "cat": s.cat,
            "tx_status": s.radio.tx_status,
            "full_state": s._full_state_message,
            "seq": dict(getattr(s, "_tx_socket_seq", {})),
        }
        s._auth_tokens.clear()
        s._auth_tokens.add("op-token")
        s._listen_tokens.clear()
        s._ws_tokens.clear()
        s.ctrl_clients.clear()
        s.audio_rx_clients.clear()
        s.audio_tx_clients.clear()
        s.spectrum_clients.clear()
        s._spectrum_profiles.clear()
        s._audio_rx_profiles.clear()
        s._audio_tx_profiles.clear()
        s._pcm16_rx_encoder = None
        s._terminal_ws.clear()
        s._terminal_out.clear()
        s._tx_owner_ws = None
        s._ptt_key_ws = None
        s.audio = None
        s.cat = None
        s.radio.update(tx_status=0)
        s._full_state_message = lambda data, channels: {
            "type": "fullState", "data": {},
        }
        seq = getattr(s, "_tx_socket_seq", None)
        if seq is not None:
            seq.clear()

    def tearDown(self):
        s = server
        s._auth_tokens.clear()
        s._auth_tokens.update(self._saved["tokens"])
        s._listen_tokens.clear()
        s._listen_tokens.update(self._saved["listen"])
        s._ws_tokens.clear()
        s._ws_tokens.update(self._saved["ws_tokens"])
        s.ctrl_clients.clear()
        s.ctrl_clients.update(self._saved["ctrl"])
        s.audio_rx_clients.clear()
        s.audio_rx_clients.update(self._saved["rx"])
        s.audio_tx_clients.clear()
        s.audio_tx_clients.update(self._saved["tx"])
        s.spectrum_clients.clear()
        s.spectrum_clients.update(self._saved["spectrum"])
        s._spectrum_profiles.clear()
        s._spectrum_profiles.update(self._saved["profiles"])
        s._audio_rx_profiles.clear()
        s._audio_rx_profiles.update(self._saved["rx_profiles"])
        s._audio_tx_profiles.clear()
        s._audio_tx_profiles.update(self._saved["tx_profiles"])
        s._pcm16_rx_encoder = self._saved["pcm16_encoder"]
        s._terminal_ws.clear()
        s._terminal_ws.update(self._saved["terminal"])
        s._terminal_out.clear()
        s._terminal_out.update(self._saved["terminal_out"])
        s._tx_owner_ws = self._saved["owner"]
        s._ptt_key_ws = self._saved["keyer"]
        s.audio = self._saved["audio"]
        s.cat = self._saved["cat"]
        s.radio.update(tx_status=self._saved["tx_status"])
        s._full_state_message = self._saved["full_state"]
        seq = getattr(s, "_tx_socket_seq", None)
        if seq is not None:
            seq.clear()
            seq.update(self._saved["seq"])

    async def run_terminal(self, ws):
        await server.ws_terminal(ws)


class TerminalConnectTests(_TerminalTestBase):
    async def test_rejected_without_a_valid_token(self):
        ws = _fake_ws(token="nope")
        await self.run_terminal(ws)
        self.assertEqual(ws.closed[0], 4001)
        self.assertNotIn(ws, server._terminal_ws)

    async def test_registers_in_every_registry_and_pushes_full_state(self):
        ws = _fake_ws(token="op-token")
        seen = {}

        def snapshot():
            seen.update({
                "ctrl": ws in server.ctrl_clients,
                "rx": ws in server.audio_rx_clients,
                "tx": ws in server.audio_tx_clients,
                "terminal": ws in server._terminal_ws,
                "token": server._ws_tokens.get(ws),
            })

        ws.on_receive = snapshot
        await self.run_terminal(ws)
        self.assertTrue(ws.accepted)
        self.assertEqual(seen, {"ctrl": True, "rx": True, "tx": True,
                                "terminal": True, "token": "op-token"})
        self.assertIn("fullState", _sent_types(ws))

    async def test_full_state_is_compact_for_esp32_tls_buffer(self):
        """2026-12-24: 10.6 KB browser fullState overflows the terminal's 6144 B
        mbedTLS record buffer (Passport) -> -0x7100 + reconnect every 1.5 s.
        Even when the browser message is huge, /WSterminal must send the lean one."""
        server._full_state_message = lambda d, c: {
            "type": "fullState", "data": d, "swrScan": {"points": [1] * 2000},
            "capabilities": {"x": "y" * 3000}, "filterTables": {"v": [1] * 500},
        }
        ws = _fake_ws(token="op-token")
        await self.run_terminal(ws)
        fs = [json.loads(t) for t in ws.texts if '"fullState"' in t]
        self.assertEqual(len(fs), 1)
        self.assertIn("data", fs[0])
        self.assertIn("modes", fs[0])
        self.assertIn("memChannels", fs[0])
        for heavy in ("swrScan", "capabilities", "filterTables", "audioLevels"):
            self.assertNotIn(heavy, fs[0])
        raw = next(t for t in ws.texts if '"fullState"' in t)
        self.assertLess(len(raw.encode("utf-8")), 6144,
                        "must fit the ESP32 terminal's 6144-byte TLS receive record")

    async def test_browser_only_broadcasts_skip_terminal_sockets(self):
        class _Sink:
            def __init__(self):
                self.sent = []

            async def send_text(self, text):
                self.sent.append(text)

        browser, terminal = _Sink(), _Sink()
        server.ctrl_clients.clear()
        server.ctrl_clients.update({browser, terminal})
        server._terminal_ws.clear()
        server._terminal_ws.add(terminal)

        class _Scan:
            def snapshot(self):
                return {"status": "done", "points": [{"freq": 1, "swr": 1.0}]}

        old = server._swr_scan
        server._swr_scan = _Scan()
        try:
            await server._broadcast_swr_scan()
        finally:
            server._swr_scan = old
        self.assertEqual(len(browser.sent), 1)
        self.assertEqual(terminal.sent, [])

    async def test_text_frames_go_through_the_wsradio_protocol(self):
        ws = _fake_ws(token="op-token", incoming=[
            {"type": "websocket.receive", "text": '{"type":"ping"}'},
        ])
        await self.run_terminal(ws)
        self.assertIn("pong", _sent_types(ws))

    async def test_disconnect_leaves_no_registry_behind(self):
        ws = _fake_ws(token="op-token")
        await self.run_terminal(ws)
        self.assertNotIn(ws, server.ctrl_clients)
        self.assertNotIn(ws, server.audio_rx_clients)
        self.assertNotIn(ws, server.audio_tx_clients)
        self.assertNotIn(ws, server._terminal_ws)
        self.assertNotIn(ws, server._ws_tokens)


class TerminalDisconnectTests(_TerminalTestBase):
    async def test_every_registry_is_cleaned_and_rx_forced_once(self):
        ws = _fake_ws(token="op-token")
        forced = []

        class _Cat:
            connected = True

            async def set_ptt(self, on):
                forced.append(on)
                return True

        server.ctrl_clients.add(ws)
        server.audio_rx_clients.add(ws)
        server.audio_tx_clients.add(ws)
        server.spectrum_clients.add(ws)
        server._terminal_ws.add(ws)
        server._ws_tokens[ws] = "op-token"
        server._tx_owner_ws = ws
        server._ptt_key_ws = ws
        server.cat = _Cat()
        server.audio = mock.Mock()
        server.radio.update(tx_status=1)

        await server._terminal_disconnect(ws, "operator", "op-token")

        self.assertEqual(forced, [False])          # 一次，不是两次
        self.assertNotIn(ws, server.ctrl_clients)
        self.assertNotIn(ws, server.audio_rx_clients)
        self.assertNotIn(ws, server.audio_tx_clients)
        self.assertNotIn(ws, server.spectrum_clients)
        self.assertNotIn(ws, server._terminal_ws)
        self.assertIsNone(server._tx_owner_ws)
        self.assertIsNone(server._ptt_key_ws)

    async def test_a_plain_rx_disconnect_does_not_touch_ptt(self):
        ws = _fake_ws(token="op-token")
        forced = []

        class _Cat:
            connected = True

            async def set_ptt(self, on):
                forced.append(on)
                return True

        server.cat = _Cat()
        server.radio.update(tx_status=1)
        await server._terminal_disconnect(ws, "operator", "op-token")
        self.assertEqual(forced, [])


class TerminalFanoutTests(_TerminalTestBase):
    """媒体到终端的唯一通道是它自己的有界队列（FP77）。

    为什么不是「短超时就丢帧」：`send_bytes()` 先把整帧写进 transport 再
    `await drain()`，`wait_for(..., 12 ms)` 到点时**帧已经在缓冲区里**，所谓
    「丢帧」只是不再等它 —— 缓冲区继续涨，最后把没有超时的频谱扇出一起拖住，
    卡的是所有客户端。满队列才是真的丢。
    """

    async def test_audio_frames_are_queued_with_the_channel_prefix(self):
        ws = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=8)
        server._terminal_out[ws] = q
        dead = await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        self.assertEqual(dead, set())
        self.assertEqual(_payload(q.get_nowait()), b"\x00\x01opus")

    async def test_legacy_socket_keeps_the_byte_for_byte_payload(self):
        ws = _fake_ws(token="op-token")
        await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        self.assertEqual(ws.bytes, [b"\x01opus"])

    async def test_a_full_queue_keeps_the_freshest_frame_and_the_socket(self):
        """满队列时音频挤掉最旧的一格：socket 保留、队列仍 1 格、但里面是新的。"""
        ws = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=1)
        q.put_nowait((time.monotonic(), b"\x00old"))
        server._terminal_out[ws] = q
        dead = await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        self.assertEqual(dead, set())
        self.assertEqual(q.qsize(), 1)
        self.assertEqual(_payload(q.get_nowait()), b"\x00\x01opus")

    async def test_a_stalled_pure_audio_socket_is_still_evicted(self):
        ws = _stuck_ws(token="op-token")
        dead = await server._send_audio_frames_to_clients(
            [b"\x01opus"], {ws}, per_frame_timeout=0.001)
        self.assertEqual(dead, {ws})

    async def test_a_keyed_socket_gets_no_downlink_audio(self):
        """AD-040: 半双工。持键的 socket 收不到 RX 音频。

        为什么不是「客户端 mute 就够」：设备确实 mute 了，服务端照发。同一条
        TCP 上 30 KB/s 下行与 32 KB/s 上行抢窗口，移动链路上行单帧阻塞 1 秒，
        websocket 客户端把写失败当致命错误拆连接 —— 现场表现为「按住 PTT 却
        自己松开」（2026-11-22，按住 16.5 秒，`sendfail=71/78`）。
        """
        ws = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=8)
        server._terminal_out[ws] = q
        server._ptt_key_ws = ws
        before = server._terminal_drops["audio"]

        dead = await server._send_audio_frames_to_clients([b"\x01opus"], {ws})

        self.assertEqual(dead, set())
        self.assertEqual(q.qsize(), 0)                       # 一帧都没进队列
        # 停发不是丢帧：电台在这段时间没有可交付的音频。
        self.assertEqual(server._terminal_drops["audio"], before)

    async def test_unkeying_resumes_the_downlink_immediately(self):
        ws = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=8)
        server._terminal_out[ws] = q
        server._ptt_key_ws = ws
        await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        self.assertEqual(q.qsize(), 0)

        server._ptt_key_ws = None                            # 松手
        await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        self.assertEqual(_payload(q.get_nowait()), b"\x00\x01opus")

    async def test_another_sockets_keying_does_not_silence_an_audience(self):
        """只有持键那一个 socket 停发；同会话 takeover 与浏览器听众照收。"""
        keyer = _fake_ws(token="op-token")
        listener = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=8)
        server._terminal_out[listener] = q
        server._ptt_key_ws = keyer

        await server._send_audio_frames_to_clients([b"\x01opus"], {listener})
        self.assertEqual(_payload(q.get_nowait()), b"\x00\x01opus")

    async def test_the_guard_is_pinned_to_the_keyer(self):
        """源码守卫：扇出处必须比对 `_ptt_key_ws`，不是「有人在发射」。"""
        import inspect
        src = inspect.getsource(server._send_audio_frames_to_clients)
        self.assertIn("if _ptt_key_ws is ws:", src)

    async def test_spectrum_frames_are_queued_with_the_channel_prefix(self):
        ws = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=8)
        server._terminal_out[ws] = q
        server.spectrum_clients.add(ws)
        await server._spectrum_fanout({"full": b"\x01" + b"\x00" * 850}, 0)
        frame = _payload(q.get_nowait())
        self.assertEqual(frame[0], server.TERMINAL_CHAN_SPECTRUM)
        self.assertEqual(len(frame), 852)

    async def test_a_full_spectrum_queue_drops_and_keeps_the_socket(self):
        ws = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=1)
        q.put_nowait(b"old")
        server._terminal_out[ws] = q
        server.spectrum_clients.add(ws)
        before = server._terminal_drops["spectrum"]
        dead = await server._spectrum_fanout({"full": b"\x01" + b"\x00" * 850}, 0)
        self.assertEqual(dead, set())
        self.assertGreater(server._terminal_drops["spectrum"], before)

    async def test_the_pump_writes_queued_frames_in_order(self):
        ws = _fake_ws(token="op-token")
        q: asyncio.Queue = asyncio.Queue()
        # 条目自带排队时间（见 `_terminal_offer`）
        q.put_nowait((time.monotonic(), b"\x02one"))
        q.put_nowait((time.monotonic(), b"\x02two"))
        task = asyncio.create_task(
            server._terminal_pump(ws, q, server._TerminalMailbox()))
        for _ in range(50):
            if len(ws.bytes) >= 2:
                break
            await asyncio.sleep(0.005)
        task.cancel()
        with self.subTest():
            self.assertEqual(ws.bytes, [b"\x02one", b"\x02two"])

    async def test_the_pump_survives_a_send_error_and_stops(self):
        class _Broken(_FakeWS):
            async def send_bytes(self, data):
                raise RuntimeError("gone")

        ws = _Broken(token="op-token")
        q: asyncio.Queue = asyncio.Queue()
        q.put_nowait((time.monotonic(), b"x"))
        await server._terminal_pump(cast(Any, ws), q, server._TerminalMailbox())   # 不抛，直接返回


class TerminalSpectrumAndRoleTests(_TerminalTestBase):
    async def test_no_spectrum_before_the_declaration(self):
        ws = _fake_ws(token="op-token", incoming=[
            {"type": "websocket.receive", "text": '{"type":"ping"}'},
        ])
        await self.run_terminal(ws)
        self.assertNotIn(ws, server.spectrum_clients)

    async def test_declaration_subscribes_and_sets_the_tier(self):
        ws = _fake_ws(token="op-token")
        await server._terminal_handle_text(
            ws, '{"type":"spectrumCaps","profile":"low"}')
        self.assertIn(ws, server.spectrum_clients)
        self.assertEqual(server._spectrum_profiles[ws], "low")

    async def test_unknown_profile_is_ignored(self):
        ws = _fake_ws(token="op-token")
        await server._terminal_handle_text(
            ws, '{"type":"spectrumCaps","profile":"turbo"}')
        self.assertNotIn(ws, server.spectrum_clients)

    async def test_listen_session_cannot_stream_mic_frames(self):
        server._listen_tokens.add("listen-token")
        ws = _fake_ws(token="listen-token")
        before = server._terminal_drops["tx"]
        await server._terminal_handle_binary(ws, b"\x01\x00pcm", listen_only=True)
        self.assertEqual(server._terminal_drops["tx"], before + 1)
        self.assertIn(server.LISTEN_ONLY_MESSAGE, ws.texts[0])

    async def test_unknown_channel_is_counted_not_raised(self):
        ws = _fake_ws(token="op-token")
        before = server._terminal_drops["unknown"]
        await server._terminal_handle_binary(ws, b"\x7f\x00", listen_only=False)
        self.assertEqual(server._terminal_drops["unknown"], before + 1)

    async def test_listen_session_never_registers_an_uplink(self):
        server._listen_tokens.add("listen-token")
        ws = _fake_ws(token="listen-token")
        await self.run_terminal(ws)
        self.assertNotIn(ws, server.audio_tx_clients)


class TerminalPageContractTests(unittest.TestCase):
    """参考页的静态契约（文件在任务 9 落地）。"""

    def test_page_is_not_wired_into_the_guarded_frontend(self):
        js = Path("static/terminal.js").read_text(encoding="utf-8")
        self.assertNotIn("ft710_main.js", js)
        self.assertNotIn("ft710_ui.js", js)

    def test_page_derives_its_base_path(self):
        js = Path("static/terminal.js").read_text(encoding="utf-8")
        self.assertIn("lastIndexOf('/terminal')", js)

    def test_page_talks_to_the_single_socket_endpoint(self):
        js = Path("static/terminal.js").read_text(encoding="utf-8")
        self.assertIn("/WSterminal", js)


class _PageReq:
    def __init__(self, *, listen=False, sdr=False):
        cookies = {}
        if listen:
            cookies["mrrc_auth"] = "listen-token"
        if sdr:
            cookies["mrrc_sdr"] = "sdr-token"
        self.headers = {}
        self.cookies = cookies
        self.query_params = {}


class TerminalPageGateTests(unittest.TestCase):
    def test_listen_session_is_refused(self):
        server._listen_tokens.add("listen-token")
        try:
            self.assertIsNotNone(server._terminal_forbidden(cast(Any, _PageReq(listen=True))))
        finally:
            server._listen_tokens.discard("listen-token")

    def test_operator_session_is_allowed(self):
        self.assertIsNone(server._terminal_forbidden(cast(Any, _PageReq())))


if __name__ == "__main__":
    unittest.main()


class TerminalPageTxWiringTests(unittest.TestCase):
    """页面侧的 TX 封装：`encode_float()` 给的是 ArrayBuffer，不是 typed array。

    2026-11-17 的 FP73 现场：`new Uint8Array(1 + 1 + packet.length)` 里
    `ArrayBuffer.length` 是 undefined ⇒ 目标缓冲 0 字节 ⇒ `set()` 抛
    RangeError ⇒ catch 只加一个丢弃计数。症状是「PTT 键上了，服务端一个字节
    都没收到」，而页面没有任何提示。守卫钉住两件事：按 ArrayBuffer 包装、
    失败要能被看见。
    """

    def setUp(self):
        self.js = Path("static/terminal.js").read_text(encoding="utf-8")

    def test_packet_is_wrapped_as_bytes_not_length_indexed(self):
        body = self.js.split("function sendTxPacket(packet)", 1)[1].split("\n}", 1)[0]
        self.assertIn("packet instanceof ArrayBuffer", body)
        self.assertIn("new Uint8Array(packet)", body)
        # 旧写法：把 ArrayBuffer 当数组用（.length 是 undefined）
        self.assertNotIn("packet.length", body)

    def test_every_frame_carries_channel_and_codec_tag(self):
        body = self.js.split("function sendTxPacket(packet)", 1)[1].split("\n}", 1)[0]
        self.assertIn("CHAN_TX_AUDIO", body)
        self.assertIn("AUDIO_TAG_OPUS", body)
        self.assertIn("body.set(opus, 2)", body)

    def test_encode_failure_is_visible_not_just_counted(self):
        block = self.js.split("txNode.port.onmessage", 1)[1].split("};", 1)[0]
        self.assertIn("showStatus(", block)


class TerminalPageWaterfallRateTests(unittest.TestCase):
    """瀑布的观感 = 画布行数 + 配色/窗口，两样都必须与主界面一致。

    2026-11-17 现场先后两次：先是画布 320 行（同样帧率看着慢 4 倍），再是同
    一份数据两边「差距不小」—— 离线把两条渲染管线画出来对比，左侧几乎全黑
    （噪底 RGB(30,0,0)），右侧噪底亮蓝、载波青绿红。差的是配色与窗函数。
    """

    def setUp(self):
        self.js = Path("static/terminal.js").read_text(encoding="utf-8")
        self.html = Path("static/terminal.html").read_text(encoding="utf-8")

    def test_canvas_has_the_product_row_count(self):
        self.assertIn("const WF_ROWS = 80;", self.js)
        self.assertIn('height="80"', self.html)

    def test_scrolls_down_and_paints_the_new_row_at_the_top(self):
        # 与 ft710_ui.js 同方向：新数据在顶部，历史向下流（2026-12-01 起；
        # 两个页面必须一起改，否则同一份帧在两边看到的运动方向相反）
        self.assertIn("drawImage(el.waterfall, 0, 0, w, wfH - 1, 0, 1, w, wfH - 1)", self.js)
        self.assertIn("putImageData(row, 0, 0)", self.js)

    def test_uses_the_product_palette_and_window(self):
        # jet + scopeFloor/scopeCeil（5..220）—— 不套窗口就只有一片黑
        self.assertIn("function jet(v)", self.js)
        self.assertIn("const SCOPE_FLOOR = 5;", self.js)
        self.assertIn("const SCOPE_CEIL = 220;", self.js)
        self.assertIn("jet(scopeValue(wf1, x, w))", self.js)
        self.assertNotIn("colormap[wf1[i]", self.js)

    def test_fft_line_matches_the_product(self):
        self.assertIn("'#06b6d4'", self.js)                 # 青色描边
        self.assertIn("mapped * 2.0", self.js)             # 2× 幅度

    def test_canvas_height_self_heals_to_the_constant(self):
        self.assertIn("el.waterfall.height = WF_ROWS", self.js)

    def test_the_page_asks_for_a_new_js_build(self):
        self.assertIn("terminal.js?v=6", self.html)


class TerminalSpectrumParityTests(_TerminalTestBase):
    """`/WSterminal` 的频谱与 `/WSspectrum` **同一帧、同一个门**（只是投递方式不同）。

    现场疑虑（2026-11-17）：「/WSterminal 是不是把帧率缩减了？我记得是 30」。
    30 是 `SPECTRUM_BROADCAST_FPS`（循环滴答率），不是数据帧率；真实帧率是电台
    扫描率。两条 socket 都在 `spectrum_clients` 里、走同一个 `frame_due` —— 终端
    只是把帧放进队列由 pump 写，帧数一帧不少。
    """

    async def test_both_kinds_get_every_frame_on_the_same_tick(self):
        plain = _fake_ws(token="op-token")
        terminal = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=32)
        server._terminal_out[terminal] = q
        server.spectrum_clients.update({plain, terminal})

        payload = b"\x01" + b"\x00" * 850
        for tick in range(1, 6):
            dead = await server._spectrum_fanout({"full": payload}, tick)
            self.assertEqual(dead, set())

        self.assertEqual(len(plain.bytes), 5)
        self.assertEqual(q.qsize(), 5)
        self.assertEqual(plain.bytes[0], payload)
        self.assertEqual(_payload(q.get_nowait()),
                         bytes((server.TERMINAL_CHAN_SPECTRUM,)) + payload)

    async def test_a_lower_tier_throttles_both_kinds_identically(self):
        plain_high = _fake_ws(token="op-token")
        plain_low = _fake_ws(token="op-token")
        terminal_low = _fake_ws(token="op-token")
        q = asyncio.Queue(maxsize=32)
        server._terminal_out[terminal_low] = q
        server.spectrum_clients.update({plain_high, plain_low, terminal_low})
        server._spectrum_profiles[plain_low] = "low"
        server._spectrum_profiles[terminal_low] = "low"

        for tick in range(1, 9):
            await server._spectrum_fanout({"full": b"\x01", "wf1": b"\x02"}, tick)

        self.assertEqual(len(plain_high.bytes), 8)       # divider 1
        self.assertEqual(len(plain_low.bytes), 2)        # divider 4: tick 4, 8
        self.assertEqual(q.qsize(), 2)


class TerminalAudioCapsTests(_TerminalTestBase):
    """ESP32-C3 终端只有两个档位：PCM48 与 PCM16，没有 Opus。

    一条 socket 同时承载 RX/TX，所以一次 ``audioCaps`` 声明必须把两个方向
    一起登记、只回一次应答。专用端点（/WSaudioRX、/WSaudioTX）仍然只认
    pcm16 —— 终端的双档位解析是它自己的契约，不放宽旧端点。
    """

    def _register(self, ws, *, listen=False):
        server.audio_rx_clients.add(ws)
        if not listen:
            server.audio_tx_clients.add(ws)

    def _tx_ok_audio(self):
        audio = mock.Mock()
        audio.tx_audio_available = True
        audio.device_rates = {"rx": 48000, "tx": 48000}
        server.audio = audio
        return audio

    async def test_pcm48_registers_both_directions_and_answers_once(self):
        ws = _fake_ws(token="op-token")
        self._register(ws)
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"pcm48"}')
        self.assertEqual(len(ws.texts), 1)
        payload = json.loads(ws.texts[0])
        self.assertEqual(payload["type"], "audioCaps")
        self.assertTrue(payload["accepted"])
        self.assertEqual(payload["profile"], "pcm48")
        self.assertEqual(payload["rate"], 48000)
        self.assertEqual(payload["format"], "s16le")
        self.assertEqual(server._audio_rx_profiles.get(ws), "pcm48")
        self.assertEqual(server._audio_tx_profiles.get(ws), "pcm48")

    async def test_pcm16_registers_both_directions_and_answers_once(self):
        self._tx_ok_audio()
        ws = _fake_ws(token="op-token")
        self._register(ws)
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"pcm16"}')
        self.assertEqual(len(ws.texts), 1)
        payload = json.loads(ws.texts[0])
        self.assertTrue(payload["accepted"])
        self.assertEqual(payload["profile"], "pcm16")
        self.assertEqual(payload["rate"], 16000)
        self.assertEqual(server._audio_rx_profiles.get(ws), "pcm16")
        self.assertEqual(server._audio_tx_profiles.get(ws), "pcm16")

    async def test_pcm16_rejected_when_tx_unsupported(self):
        server.audio = None
        ws = _fake_ws(token="op-token")
        self._register(ws)
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"pcm16"}')
        self.assertEqual(len(ws.texts), 1)
        payload = json.loads(ws.texts[0])
        self.assertFalse(payload["accepted"])
        self.assertEqual(payload["reason"], "pcm16-tx-unsupported")
        self.assertNotIn(ws, server._audio_rx_profiles)
        self.assertNotIn(ws, server._audio_tx_profiles)

    async def test_unknown_profile_is_rejected_not_silent(self):
        ws = _fake_ws(token="op-token")
        self._register(ws)
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"opus"}')
        self.assertEqual(len(ws.texts), 1)
        payload = json.loads(ws.texts[0])
        self.assertFalse(payload["accepted"])
        self.assertEqual(payload["reason"], "unknown-profile")
        self.assertNotIn(ws, server._audio_rx_profiles)
        self.assertNotIn(ws, server._audio_tx_profiles)

    async def test_listen_socket_registers_rx_only(self):
        server.audio = None                     # TX 不可用也不影响只听
        for profile in ("pcm48", "pcm16"):
            with self.subTest(profile=profile):
                ws = _fake_ws(token="listen-token")
                self._register(ws, listen=True)
                await server._terminal_handle_text(
                    ws, json.dumps({"type": "audioCaps", "profile": profile}))
                self.assertEqual(len(ws.texts), 1)
                self.assertTrue(json.loads(ws.texts[0])["accepted"])
                self.assertEqual(server._audio_rx_profiles.get(ws), profile)
                self.assertNotIn(ws, server._audio_tx_profiles)

    async def test_declaration_after_cleanup_registers_nothing(self):
        ws = _fake_ws(token="op-token")         # 不在任何注册表里
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"pcm48"}')
        self.assertEqual(ws.texts, [])
        self.assertNotIn(ws, server._audio_rx_profiles)
        self.assertNotIn(ws, server._audio_tx_profiles)

    async def test_redeclaration_switches_both_directions(self):
        self._tx_ok_audio()
        ws = _fake_ws(token="op-token")
        self._register(ws)
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"pcm48"}')
        await server._terminal_handle_text(
            ws, '{"type":"audioCaps","profile":"pcm16"}')
        self.assertEqual(len(ws.texts), 2)
        self.assertTrue(all(json.loads(t)["accepted"] for t in ws.texts))
        self.assertEqual(server._audio_rx_profiles.get(ws), "pcm16")
        self.assertEqual(server._audio_tx_profiles.get(ws), "pcm16")


class _LoopAudio:
    """够驱动真实 _audio_rx_loop 的最小音频替身（无声卡、无 Opus 库）。"""

    _rx_running = True
    _rx_last_peak = 100
    opus_enabled = True
    tx_audio_available = True
    device_rates = {"rx": 48000, "tx": 48000}

    def __init__(self, block):
        self.block = block
        self.encode_calls = 0

    def read_rx_chunk(self):
        return self.block

    def note_rx_chunk(self, pcm):
        pass

    def encode_rx_audio(self, pcm):
        self.encode_calls += 1
        return [b"\x01opus"]

    def rx_silent_seconds(self):
        return 0.0


class TerminalAudioFanoutTests(_TerminalTestBase):
    """RX 扇出按 socket 声明分三组：pcm16 / pcm48 / legacy。

    关键契约：声明了 pcm48 的终端**永远**收到 0x00 裸 PCM，与全局 libopus
    是否可用无关 —— 这正是 ESP32「没有 Opus 选项」的服务端保证。未声明的
    socket 保持 legacy（Opus 可用时发 Opus），参考页因此不用改。
    这里驱动的是真实 _audio_rx_loop，不是分组函数的替身。
    """

    BLOCK = b"\x01\x00" * 960                   # 20 ms @ 48 kHz

    def setUp(self):
        super().setUp()
        for name, value in (
            ("_ft8_runtime", None),
            ("_local_speaker", None),
            ("scheduler", None),
            ("_rec_session", mock.Mock(active=False)),
            ("_audio_levels", audio_levels.AudioLevels()),
            ("_audio_levels_clip", audio_levels.ClipMonitor()),
        ):
            patcher = mock.patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.audio = _LoopAudio(self.BLOCK)
        server.audio = self.audio

    async def _drive_loop(self, ready, timeout=3.0):
        task = asyncio.create_task(server._audio_rx_loop())
        try:
            deadline = time.monotonic() + timeout
            while not ready():
                if time.monotonic() > deadline:
                    self.fail("RX loop did not produce the expected frames")
                await asyncio.sleep(0.01)
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    def _terminal(self, profile=None):
        ws = _fake_ws(token="op-token")
        q: asyncio.Queue = asyncio.Queue(maxsize=64)
        server._terminal_out[ws] = q
        server.audio_rx_clients.add(ws)
        if profile is not None:
            server._audio_rx_profiles[ws] = profile
        return ws, q

    @staticmethod
    def _drain(q):
        out = []
        while not q.empty():
            out.append(_payload(q.get_nowait()))
        return out

    async def test_pcm48_terminal_gets_raw_pcm_even_with_opus_available(self):
        ws, q = self._terminal("pcm48")
        await self._drive_loop(lambda: not q.empty())
        frames = self._drain(q)
        self.assertTrue(frames)
        for frame in frames:
            self.assertEqual(frame[0], server.TERMINAL_CHAN_RX_AUDIO)
            self.assertEqual(frame[1], server.AUDIO_TAG_PCM)
            # PCM48 is variable length by design: the loop carries as many
            # whole blocks as its wall-clock budget allows, one at minimum and
            # RX_DRAIN_MAX_CHUNKS at most.  This used to assert exactly four,
            # because `_drain_rx_chunks` emptied the device buffer every tick —
            # which is what ran the stream 1.05-1.11x real time (2026-11-29).
            payload = len(frame) - 2
            self.assertGreaterEqual(payload, len(self.BLOCK))
            self.assertLessEqual(payload,
                                 len(self.BLOCK) * server.RX_DRAIN_MAX_CHUNKS)
            self.assertEqual(payload % len(self.BLOCK), 0,
                             "a PCM48 frame must be a whole number of blocks")
        self.assertEqual(self.audio.encode_calls, 0)   # Opus 一次都没跑

    async def test_pcm16_terminal_gets_640_byte_frames(self):
        ws, q = self._terminal("pcm16")
        frames = []

        def ready():
            frames.extend(self._drain(q))
            return any(f[1] == server.AUDIO_TAG_PCM16 for f in frames)
        await self._drive_loop(ready)
        for frame in frames:
            self.assertEqual(frame[0], server.TERMINAL_CHAN_RX_AUDIO)
            self.assertEqual(frame[1], server.AUDIO_TAG_PCM16)
            self.assertEqual(len(frame), 1 + 1 + 640)
        self.assertEqual(self.audio.encode_calls, 0)

    async def test_mixed_groups_each_get_their_own_wire_format(self):
        ws48, q48 = self._terminal("pcm48")
        ws16, q16 = self._terminal("pcm16")
        legacy = _fake_ws(token="op-token")
        server.audio_rx_clients.add(legacy)

        def ready():
            # priming 阶段 PCM16 组不产帧，所以非空即已有 0x02 帧
            return legacy.bytes and not q48.empty() and not q16.empty()
        await self._drive_loop(ready)
        self.assertTrue(all(b == b"\x01opus" for b in legacy.bytes))
        for frame in self._drain(q48):
            self.assertEqual(frame[1], server.AUDIO_TAG_PCM)
        for frame in self._drain(q16):
            self.assertEqual(frame[1], server.AUDIO_TAG_PCM16)
            self.assertEqual(len(frame), 642)
        # 每组每 tick 编码一次，不是每客户端一次
        self.assertGreaterEqual(self.audio.encode_calls, 1)

    async def test_undeclared_terminal_stays_on_legacy_opus(self):
        ws, q = self._terminal()                # 未声明 → legacy
        await self._drive_loop(lambda: not q.empty())
        frames = self._drain(q)
        self.assertTrue(frames)
        for frame in frames:
            self.assertEqual(frame, b"\x00\x01opus")
        self.assertGreaterEqual(self.audio.encode_calls, 1)


class TerminalAudioTxTests(_TerminalTestBase):
    """终端上行：0x00 = PCM48（默认 48 kHz），0x02 = PCM16（input_rate=16000）。

    解码与 owner 判定在共享 helper _feed_tx_uplink_frame 里（已有测试盯住），
    这里钉的是终端二进制分流把正确的 tag/速率交进去，以及 PCM16 转换失败
    时 force-RX 但不关 socket。
    """

    def setUp(self):
        super().setUp()
        server.audio = mock.Mock()
        self.ws = _fake_ws(token="op-token")
        server._tx_owner_ws = self.ws

    async def test_pcm48_uplink_feeds_at_the_default_rate(self):
        payload = b"\x00\x01" * 960
        with mock.patch.object(server, "_feed_tx_from_uplink",
                               new=mock.AsyncMock()) as feed:
            await server._terminal_handle_binary(
                self.ws, b"\x01\x00" + payload, listen_only=False)
        feed.assert_awaited_once_with(payload)

    async def test_pcm16_uplink_feeds_at_16k(self):
        payload = b"\x00\x01" * 320
        with mock.patch.object(server, "_feed_tx_from_uplink",
                               new=mock.AsyncMock()) as feed:
            await server._terminal_handle_binary(
                self.ws, b"\x01\x02" + payload, listen_only=False)
        feed.assert_awaited_once_with(payload, input_rate=16000)

    async def test_pcm16_uplink_failure_forces_rx_and_keeps_the_socket(self):
        forced = []

        class _Cat:
            connected = True

            async def set_ptt(self, on):
                forced.append(on)
                return True

        server.cat = _Cat()
        server._ptt_key_ws = self.ws
        server.radio.update(tx_status=1)
        payload = b"\x00\x01" * 320
        with mock.patch.object(server, "_feed_tx_from_uplink",
                               new=mock.AsyncMock(
                                   side_effect=RuntimeError("src gone"))):
            await server._terminal_handle_binary(
                self.ws, b"\x01\x02" + payload, listen_only=False)
        self.assertEqual(forced, [False])
        self.assertIsNone(server._ptt_key_ws)
        self.assertEqual(server.radio.tx_status, 0)
        self.assertIsNone(self.ws.closed)       # 不关 socket


class TerminalAudioEndToEndTests(_TerminalTestBase):
    async def test_declare_pcm48_then_stream_mic_over_the_same_socket(self):
        server.audio = mock.Mock()
        ws = _fake_ws(token="op-token", incoming=[
            {"type": "websocket.receive",
             "text": '{"type":"audioCaps","profile":"pcm48"}'},
            {"type": "websocket.receive",
             "bytes": b"\x01\x00" + b"\x00\x01" * 960},
        ])
        with mock.patch.object(server, "_feed_tx_from_uplink",
                               new=mock.AsyncMock()) as feed:
            await self.run_terminal(ws)
        caps = [json.loads(t) for t in ws.texts if '"audioCaps"' in t]
        self.assertEqual(len(caps), 1)          # 恰好一次应答
        self.assertTrue(caps[0]["accepted"])
        self.assertEqual(caps[0]["rate"], 48000)
        feed.assert_awaited_once()              # 0x00 上行真的进了共享 helper
        # 断连清理把两个方向都带走了
        self.assertNotIn(ws, server._audio_rx_profiles)
        self.assertNotIn(ws, server._audio_tx_profiles)


class TerminalAudioCleanupTests(_TerminalTestBase):
    async def test_profiles_and_encoder_die_with_the_socket(self):
        ws = _fake_ws(token="op-token")
        server.audio_rx_clients.add(ws)
        server.audio_tx_clients.add(ws)
        server._audio_rx_profiles[ws] = "pcm16"
        server._audio_tx_profiles[ws] = "pcm16"
        encoder = mock.Mock()
        server._pcm16_rx_encoder = encoder
        await server._terminal_disconnect(ws, "operator", "op-token")
        self.assertNotIn(ws, server._audio_rx_profiles)
        self.assertNotIn(ws, server._audio_tx_profiles)
        encoder.reset.assert_called_once_with()
        self.assertIsNone(server._pcm16_rx_encoder)

    async def test_profiles_dropped_even_when_a_later_await_raises(self):
        ws = _fake_ws(token="op-token")
        server.audio_tx_clients.add(ws)
        server._audio_rx_profiles[ws] = "pcm48"
        server._audio_tx_profiles[ws] = "pcm48"
        server._tx_owner_ws = ws
        server.audio = mock.Mock()
        server.audio.stop_tx.side_effect = RuntimeError("teardown cut short")
        with self.assertRaises(RuntimeError):
            await server._terminal_disconnect(ws, "operator", "op-token")
        self.assertNotIn(ws, server._audio_rx_profiles)
        self.assertNotIn(ws, server._audio_tx_profiles)

    async def test_two_terminals_keep_independent_profiles(self):
        ws1 = _fake_ws(token="op-token")
        ws2 = _fake_ws(token="op-token")
        for ws in (ws1, ws2):
            server.audio_rx_clients.add(ws)
            server.audio_tx_clients.add(ws)
        server._audio_rx_profiles[ws1] = "pcm48"
        server._audio_tx_profiles[ws1] = "pcm48"
        server._audio_rx_profiles[ws2] = "pcm16"
        server._audio_tx_profiles[ws2] = "pcm16"
        encoder = mock.Mock()
        server._pcm16_rx_encoder = encoder
        await server._terminal_disconnect(ws1, "operator", "op-token")
        self.assertNotIn(ws1, server._audio_rx_profiles)
        self.assertNotIn(ws1, server._audio_tx_profiles)
        self.assertEqual(server._audio_rx_profiles.get(ws2), "pcm16")
        self.assertEqual(server._audio_tx_profiles.get(ws2), "pcm16")
        encoder.reset.assert_not_called()       # pcm16 组还有人
        self.assertIs(server._pcm16_rx_encoder, encoder)


class TerminalMailboxTests(_TerminalTestBase):
    """「卡顿」要能被数出来：每个终端会话记 入队/丢弃/pump 最大阻塞。

    这条链上能丢帧的地方有四处（盒子队列、TCP、浏览器解码、worklet 抖动缓冲），
    服务端只对第一处负责，所以也只有第一处能被它数出来 —— 但少了这个数，支持
    包里对「从正常声音变成卡顿」一个字都说不出来。
    """

    async def test_an_evicted_frame_is_counted_per_session(self):
        """被挤掉的一帧仍是一次丢失：audio_drops+1，而新帧算送达。"""
        ws = _fake_ws(token="op-token")
        box = server._TerminalMailbox()
        server._terminal_mailboxes[ws] = box
        q = asyncio.Queue(maxsize=1)
        q.put_nowait((time.monotonic(), b"\x00" + b"\x00" * 640))    # 一帧 pcm48 长度
        server._terminal_out[ws] = q
        await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        self.assertEqual((box.audio_drops, box.audio_frames), (1, 1))
        self.assertGreater(box.audio_drop_ms, 0)      # 按被挤掉那帧自己的时长记

    async def test_delivered_frames_are_counted(self):
        ws = _fake_ws(token="op-token")
        box = server._TerminalMailbox()
        server._terminal_mailboxes[ws] = box
        server._terminal_out[ws] = asyncio.Queue(maxsize=8)
        server.spectrum_clients.add(ws)
        await server._send_audio_frames_to_clients([b"\x01opus"], {ws})
        await server._spectrum_fanout({"full": b"\x01" + b"\x00" * 850}, 0)
        self.assertEqual((box.audio_frames, box.spectrum_frames), (1, 1))
        self.assertEqual((box.audio_drops, box.spectrum_drops), (0, 0))

    def test_summary_names_every_number(self):
        box = server._TerminalMailbox()
        box.audio_frames, box.audio_drops = 400, 3
        box.spectrum_frames, box.spectrum_drops = 40, 1
        box.stalled_ms = 320
        text = box.summary()
        for piece in ("audio 400", "dropped 3", "spectrum 40", "dropped 1",
                      "max pump stall 320 ms"):
            self.assertIn(piece, text)

    async def test_delivered_frames_count_their_audio_duration(self):
        """每帧带自己的时长：20 ms 的 PCM16 与一拍 4 块的 PCM48 不可按帧数比。"""
        ws = _fake_ws(token="op-token")
        box = server._TerminalMailbox()
        server._terminal_mailboxes[ws] = box
        server._terminal_out[ws] = asyncio.Queue(maxsize=8)
        pcm16 = b"\x02" + b"\x00" * 640
        pcm48 = b"\x00" + b"\x00" * (4 * 1920)      # 追赶帧：80 ms 的音频
        await server._send_audio_frames_to_clients([pcm16, pcm48], {ws})
        self.assertEqual(box.audio_frames, 2)
        self.assertEqual(box.audio_ms, 20 + 80)

    async def test_an_evicted_frame_records_its_own_duration(self):
        """被挤掉的那一帧按**它自己**的时长记 —— 不是按新帧的。

        挤掉的是 640 B 的 pcm16（20 ms 一帧），新来的是 4 块 pcm48 追赶帧（80 ms）：
        两个数必须各自对得上，否则「丢了 3.7 % 的音频」会被算成另一个量。
        """
        ws = _fake_ws(token="op-token")
        box = server._TerminalMailbox()
        server._terminal_mailboxes[ws] = box
        q = asyncio.Queue(maxsize=1)
        # Wire shape is [channel][tag][body]: 0x00 = RX audio, 0x02 = PCM16,
        # then 640 B = one 20 ms frame.  The old fixture started at 0x02, which
        # is the *spectrum* channel, so the drop accountant correctly refused to
        # price it as audio (2026-11-30).
        q.put_nowait((time.monotonic(), bytes((0x00, 0x02)) + b"\x00" * 640))
        server._terminal_out[ws] = q
        await server._send_audio_frames_to_clients([b"\x00" + b"\x00" * 7680], {ws})
        self.assertEqual((box.audio_drops, box.audio_drop_ms), (1, 20))
        self.assertEqual(box.audio_ms, 80)            # 新帧按 80 ms 送达


class TerminalAudioRateTests(unittest.TestCase):
    """帧/秒 回答不了「盒子是不是超发」，时长比值才回答。

    2026-11-20：ESP32 终端在接收方向量到 68–84 帧/秒，而实时是 50，帧完整性
    200/200 正常。服务端必须能自己说出「我给了 1.58 倍实时」，否则支持包里只剩
    设备侧一面之词；反过来，把深队列吸收掉的超发当成健康会话，是同一个句子的
    另一种误读。
    """

    @staticmethod
    def _box(session_s: float, audio_s: float, dropped_s: float = 0.0):
        box = server._TerminalMailbox()
        box.started = time.monotonic() - session_s
        box.audio_ms = int(audio_s * 1000)
        box.audio_drop_ms = int(dropped_s * 1000)
        return box

    def test_a_correct_box_reads_one_x(self):
        box = self._box(10, 10)
        self.assertAlmostEqual(box.realtime_ratio(), 1.0, places=2)
        self.assertFalse(box.over_rate())

    def test_the_field_report_reads_as_over_rate(self):
        box = self._box(10, 15.8)                  # 68–84 fps ≈ 1.36–1.68x
        self.assertGreater(box.realtime_ratio(), 1.5)
        self.assertTrue(box.over_rate())
        self.assertIn("1.58x realtime", box.summary())

    def test_under_rate_is_never_a_finding(self):
        # 发射时盒子刻意不发 RX 音频，所以低比值有正当理由。
        box = self._box(10, 7.2)
        self.assertFalse(box.over_rate())

    def test_short_sessions_are_not_judged(self):
        # 全是 soxr 预热与开播前的积压排空。
        box = self._box(1.0, 1.58)
        self.assertFalse(box.over_rate())

    def test_audio_the_queue_dropped_still_counts_as_offered(self):
        box = self._box(10, 10.0, dropped_s=5.8)
        self.assertTrue(box.over_rate())

    def test_summary_states_the_ratio(self):
        box = self._box(10, 9.6)
        self.assertIn("0.96x realtime", box.summary())


class KeyedTerminalDownlinkTests(_TerminalTestBase):
    """按住 PTT 的那个 socket 不再收 RX 音频（半双工，2026-11-22 现场）。

    一条 TCP 同时承载 32 KB/s 的 PCM16 上行与下行音频，移动链路上赢的是上行：
    设备端 `esp_transport_write()` 阻塞 1 s，它的 websocket 库把连接拆掉，于是
    操作员看到「PTT 自己放开了」而按键还按着（16.5 s）。按住键的 socket 本来就
    听不到东西（电台在发射，RX 是静音）——那条下行是纯竞争源，而且不是“丢帧”：
    电台本来就没产出音频。
    """

    PCM16 = b"\x02" + b"\x00" * 640

    def _terminal(self):
        ws = _fake_ws(token="op-token")
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        box = server._TerminalMailbox()
        server._terminal_out[ws] = q
        server._terminal_mailboxes[ws] = box
        return ws, q, box

    async def test_the_keyed_socket_gets_no_downlink(self):
        ws, q, _ = self._terminal()
        server._ptt_key_ws = ws
        await server._send_audio_frames_to_clients([self.PCM16], {ws})
        self.assertTrue(q.empty())

    async def test_withheld_frames_are_not_counted_as_a_loss(self):
        ws, _, box = self._terminal()
        server._ptt_key_ws = ws
        await server._send_audio_frames_to_clients([self.PCM16], {ws})
        self.assertEqual((box.audio_frames, box.audio_drops), (0, 0))
        self.assertEqual(box.offered_ms(), 0)

    async def test_other_sockets_keep_receiving(self):
        keyer, keyer_q, _ = self._terminal()
        other, other_q, _ = self._terminal()
        server._ptt_key_ws = keyer
        await server._send_audio_frames_to_clients([self.PCM16], {keyer, other})
        self.assertTrue(keyer_q.empty())
        self.assertEqual(other_q.qsize(), 1)

    async def test_release_restores_the_downlink(self):
        ws, q, _ = self._terminal()
        server._ptt_key_ws = ws
        await server._send_audio_frames_to_clients([self.PCM16], {ws})
        self.assertTrue(q.empty())
        server._ptt_key_ws = None                      # 松手
        await server._send_audio_frames_to_clients([self.PCM16], {ws})
        self.assertEqual(q.qsize(), 1)

    async def test_a_browser_audio_socket_is_never_silenced_by_someone_else(self):
        """按键的是控制面 socket，听声的是另一条：浏览器/iOS/安卓一行不受影响。"""
        keyer = _fake_ws(token="op-token")
        listener = _fake_ws(token="op-token")          # 非终端：直接 send_bytes
        server._ptt_key_ws = keyer
        await server._send_audio_frames_to_clients([self.PCM16], {listener})
        self.assertEqual(len(listener.bytes), 1)


async def _never_returns(_data):
    """一次永不返回的写：对端不再读这条 TCP 时 pump 就卡在这里。"""
    await asyncio.Event().wait()


class TerminalPumpInstrumentationTests(_TerminalTestBase):
    """pump 的两个数必须分开：帧在队列里等了多久 vs 一次写卡了多久。

    2026-11-23 之前的 `max pump stall` 只统计**已完成**的写 —— 一次永远不返回的
    写根本不进账，于是一条被对端晾住的 socket 和一个健康 socket 在日志里长得一模
    一样：418 个会话里，丢 40–96% 的那些会话 stall 全是 0–2 ms，正好把调查引到
    「是不是队列/节奏有问题」上，而真相在另一端。
    """

    async def test_a_delivered_frame_records_its_queue_wait(self):
        ws = _fake_ws(token="op-token")
        box = server._TerminalMailbox()
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        q.put_nowait((time.monotonic() - 0.20, b"\x00frame"))   # 200 ms 前就排上了
        pump = asyncio.create_task(server._terminal_pump(ws, q, box))
        await asyncio.sleep(0.05)
        pump.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pump
        self.assertGreaterEqual(box.queue_wait_ms, 200)
        self.assertEqual(len(ws.bytes), 1)

    async def test_a_write_that_never_returns_is_recorded_when_the_pump_stops(self):
        ws = _fake_ws(token="op-token")
        ws.send_bytes = _never_returns                  # 写永不返回
        box = server._TerminalMailbox()
        q: asyncio.Queue = asyncio.Queue(maxsize=8)
        q.put_nowait((time.monotonic(), b"\x00frame"))
        pump = asyncio.create_task(server._terminal_pump(ws, q, box))
        await asyncio.sleep(0.15)                       # Windows timer granularity: 15.6 ms
        self.assertEqual(box.stalled_ms, 0)             # 还在写，尚未结算
        pump.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pump
        self.assertGreaterEqual(box.stalled_ms, 50)     # 结算发生在 finally 里

    def test_the_summary_names_both_numbers(self):
        box = server._TerminalMailbox()
        box.queue_wait_ms, box.stalled_ms = 1520, 87
        text = box.summary()
        self.assertIn("max queue wait 1520 ms", text)
        self.assertIn("max pump stall 87 ms", text)


class ClientRegistryRaceTests(_TerminalTestBase):
    """广播正在 await 迭代客户端集合时，另一端连/断不得把它炸掉（2026-11-17 现场）。

    七个广播函数都写成 ``for ws in <活集合>: await ws.send_text(...)``。``await``
    让出事件循环的那一刻，另一条协程的 ``add``/``discard`` 就让迭代器失效：
    ``RuntimeError: Set changed size during iteration``。它在两条路径上都不是噪音：

    * 从 ``_on_scope_frame -> _broadcast_state`` 冒出 → ``scope_producer`` 的读循环
      当作管道错误 → **子进程被 terminate**，瀑布冻结 1–2 s 再重启（现场 81 次）；
    * 从连接路径的 ``await _broadcast_client_count()`` 冒出 → 新 socket 的 handler
      直接抛出，而六处登记都已完成、``finally`` 一次没跑 → **幽灵 socket** 永久留在
      ``ctrl_clients`` / ``audio_rx_clients`` / ``_terminal_ws``，它的队列继续被 20 ms
      的音频扇出喂满，每帧计一次 drop（现场 50 次）。
    """

    def _two_sockets(self, fn) -> tuple[Any, Any]:
        other = _fake_ws(token="op-token")
        ws = _YieldingWS(fn)
        # 替身不是真的 WebSocket（它只在 send_text 时刻意让出一次事件循环），
        # 但服务端的注册表就是按这个接口被驱动的。
        server.ctrl_clients.update(cast("set[Any]", {ws, other}))
        return ws, other

    async def test_client_count_survives_a_disconnect_mid_iteration(self):
        ws, other = self._two_sockets(lambda: server.ctrl_clients.discard(other))
        await server._broadcast_client_count()            # 不得抛
        self.assertEqual(ws.sends, 1)

    async def test_audio_levels_survive_a_disconnect_mid_iteration(self):
        ws, other = self._two_sockets(lambda: server.ctrl_clients.discard(other))
        await server._broadcast_audio_levels()
        self.assertEqual(ws.sends, 1)

    async def test_mem_channels_survive_a_connect_mid_iteration(self):
        newcomer = _fake_ws(token="op-token")
        ws, _ = self._two_sockets(
            lambda: server.ctrl_clients.add(newcomer))
        await server._broadcast_mem_channels()
        self.assertEqual(ws.sends, 1)

    async def test_state_update_survives_a_connect_mid_iteration(self):
        """这一条就是杀死 scope_pipe 的那条路（帧回调 30 Hz 调它）。"""
        newcomer = _fake_ws(token="op-token")
        ws, _ = self._two_sockets(
            lambda: server.ctrl_clients.add(newcomer))
        server.radio.update(s_meter=37)
        await server._broadcast_state()
        self.assertEqual(ws.sends, 1)

    async def test_a_failing_push_does_not_kill_or_leak_the_new_socket(self):
        """一条广播失败不能连坐刚连上的 socket（它的 finally 还没生效）。"""
        async def boom():
            raise RuntimeError("Set changed size during iteration")

        ws = _fake_ws(token="op-token")
        with mock.patch.object(server, "_broadcast_client_count", boom):
            await server.ws_terminal(ws)                 # 不得抛
        self.assertTrue(ws.accepted)
        self.assertIn("fullState", _sent_types(ws))      # 握手照常走完
        for registry in ("ctrl_clients", "audio_rx_clients", "audio_tx_clients",
                         "_terminal_ws", "_terminal_out"):
            with self.subTest(registry=registry):
                self.assertFalse(hasattr(server, registry)
                                 and ws in getattr(server, registry))
        self.assertNotIn(ws, server._ws_tokens)


class ClientSetIterationGuardTests(unittest.TestCase):
    """结构性守卫：客户端集合上的循环只要有 ``await``，就必须迭代快照。

    这是同一条缺陷第 7 次出现的地方，靠人记得写 ``list()`` 不算防护。
    """

    LIVE = {
        "ctrl_clients", "atr_clients", "audio_rx_clients", "audio_tx_clients",
        "spectrum_clients", "_terminal_ws", "_listen_spectrum_clients",
    }

    def test_every_awaiting_loop_over_a_client_set_iterates_a_snapshot(self):
        root = Path(__file__).resolve().parent.parent
        tree = ast.parse((root / "server.py").read_text(encoding="utf-8"))
        offenders = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.For) or not isinstance(node.iter, ast.Name):
                continue
            if node.iter.id not in self.LIVE:
                continue
            awaits = [n for stmt in node.body for n in ast.walk(stmt)
                      if isinstance(n, ast.Await)]
            if awaits:
                offenders.append(f"server.py:{node.lineno} for ... in {node.iter.id}")
        self.assertEqual(offenders, [], (
            "客户端集合在循环体里 await，另一端的 add/discard 会让迭代器失效"
            "（RuntimeError: Set changed size during iteration）。改成 "
            "for x in list(<集合>):"))


class TerminalPageBufferedAudioTests(unittest.TestCase):
    """状态条要能看见**播放侧**的抖动缓冲水位。

    帧丢在这条链的哪一段，服务端只知道自己那段（队列），浏览器那两段
    （Opus 解码、worklet 抖动缓冲）只能由页面报出来。水位持续下降 = 进来的
    音频比播出去的少，这正是「正常声音变卡顿」的形态。
    """

    def setUp(self):
        self.js = Path("static/terminal.js").read_text(encoding="utf-8")

    def test_the_worklet_stats_are_consumed(self):
        self.assertIn("ev.data.type === 'stats'", self.js)
        self.assertIn("rxBufferMs = Math.round(ev.data.bufferMs || 0)", self.js)

    def test_the_buffer_level_is_rendered(self):
        self.assertIn("'  buf '", self.js)
        self.assertIn("rxBufferMs + 'ms'", self.js)
