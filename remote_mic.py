#!/usr/bin/env python3
"""On-box microphone: Xiaomi Bluetooth voice remote (ATVV) → TX PCM.

The remote's microphone is not a sound card.  It is Google's ATVV GATT
service (``AB5E0001-…``): the host subscribes to the audio characteristic,
answers the voice key with ``MIC_OPEN`` (``0C 00``), and receives IMA ADPCM
frames (16 kHz mono, 120 bytes / 15 ms) until ``MIC_CLOSE`` (``0D``).

This daemon decodes those frames, upsamples to the 48 kHz the server's TX
path expects, and writes raw int16 PCM to ``/run/mrrc/mic.pcm`` (0600, same
user as the server).  ``server.py`` applies the box TX-mic gain and feeds it
into the same queue the browser microphone uses.  PTT itself stays with
``local_ctl.py``: the voice key already keys the radio through the local
control socket.

Protocol references:
  goodtiger/mi-remote-linux        (atvv.py, adpcm.py, ble_client.py)
  vlln/xiaomi-remote-voice-coding-adapter (core/atvv.rs — the 0x04-without-0x08 case)
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import signal

try:
    import fcntl
except ImportError:  # Windows has no flock; the daemon only runs on Linux
    fcntl = None
import struct
import sys
import time
from pathlib import Path

import numpy as np
from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from dbus_fast.aio import MessageBus
from dbus_fast.constants import BusType, MessageType
from dbus_fast.message import Message

log = logging.getLogger("mrrc.remotemic")

SERVICE = "ab5e0001-5a21-4f05-bc7d-af01f617b664"
TX_CHAR = "ab5e0002-5a21-4f05-bc7d-af01f617b664"
AUDIO_CHAR = "ab5e0003-5a21-4f05-bc7d-af01f617b664"
CTRL_CHAR = "ab5e0004-5a21-4f05-bc7d-af01f617b664"

GET_CAPS = bytes([0x0A, 0x01, 0x00, 0x00, 0x03, 0x03])
OP_CAPS, OP_MIC_REQUEST, OP_AUDIO_START = 0x0B, 0x08, 0x04
OP_SYNC, OP_AUDIO_STOP = 0x0A, 0x00
CODEC_16KHZ = 0x02

MIC_SOCKET = os.environ.get("MRRC_MIC_SOCKET", "/run/mrrc/mic.pcm")
#: 遥控器自己**发起**会话时（物理按下语音键）由本进程去键控发射：谷歌那支的
#: 语音键常常不发 HID 按键、只发 ATVV 会话（2026-12-11 实测），让会话充当 PTT
#: 才可靠。``MRRC_REMOTE_MIC_PTT=0`` 关掉，交回 local_ctl 的按键映射。
#: `local_ctl` 的**盒内**输入 socket。本进程不直接写服务器那条 localctl socket：
#: 那会让服务器看到第二个客户端，它的「持键客户端才能释放」仲裁立刻把两路语音搅在
#: 一起（2026-12-12 现场：小米与谷歌互相锁）。改为把「某支遥控器的语音会话开/关」
#: 报给 local_ctl，由它一个引用计数统一决定发不发 ptt。
LOCALCTL_SOCKET = os.environ.get("MRRC_LOCALCTL_IN", "/run/mrrc/localctl.in")
PTT_ON_SESSION = os.environ.get("MRRC_REMOTE_MIC_PTT", "1").strip().lower() not in (
    "0", "off", "false", "no")

#: 多久没有音频帧就认为语音流已经停了，**强制松开** PTT。
#: 释放事件（``00``）可能丢，链路也可能静默断掉——发射不能等一个永远不来的停止包。
#: 0.6 s 是实测出来的：正常流是 47–64 帧/秒（16 ms 一帧），停流后 0.6 s 内必然无帧。
AUDIO_IDLE_TIMEOUT_S = float(os.environ.get("MRRC_MIC_IDLE_TIMEOUT", "0.5"))

#: 会话刚开始、还**没有过任何一帧**时给多久宽限。开麦握手 + 首帧实测 45–300 ms，
#: 但 capture 模式兜底（1.2 s）必须在宽限之内完成，否则宽限一到就把会话掐掉，
#: 兜底永远没机会跑——2026-12-11 真机上就是这么转成「开会话→关→再开」死循环的。
AUDIO_START_GRACE_S = float(os.environ.get("MRRC_MIC_START_GRACE", "2.0"))

#: 每支遥控器每秒最多接受几次「语音会话开始」。正常是「按一次 = 一次会话」；
#: 谷歌那支在坏状态下会**一分钟开 4096 次**（全是 0 帧），限流让这种风暴只在
#: 它自己身上表现为「没声音」，而不是把盒子拖到听不见（2026-12-12 现场）。
MAX_SESSIONS_PER_S = float(os.environ.get("MRRC_MIC_MAX_SESSIONS_PER_S", "5"))

#: 连续几帧才算「真的有人在说话」。一帧 16 ms；**单帧不能键控发射**——谷歌那支
#: 在坏状态下每秒只漏一两个孤立的帧，旧逻辑一帧就 PTT on，于是电台每两秒被键一下
#: （2026-12-12 现场：8061 次会话里 8060 次 0 帧，剩下一两次就把发射点着了）。
PTT_KEY_FRAMES = int(float(os.environ.get("MRRC_MIC_KEY_FRAMES", "3")))
#: One ATVV client per box.  The image's mrrc-remote-mic.service and the
#: server's fallback supervisor can both exist; the flock decides who streams
#: and lets the other take over when the owner exits (no root, no duplicate).
#: 单实例锁**不能**放在 /run/mrrc 里：那个目录是 mrrc-modern 的 `RuntimeDirectory=`，
#: systemd 在它每次重启时会把整个目录删掉重建，于是锁文件变成「已删除的 inode」——
#: 持有者还以为自己锁着，新进程却会另建一个文件、单实例保证直接失效（2026-12-12
#: 现场：`lsof` 显示 `remote-mic.lock (deleted)`）。放在 /run 根下，只随开机清空。
LOCK_PATH = os.environ.get("MRRC_REMOTE_MIC_LOCK") or os.path.join(
    os.path.expanduser("~"), ".local", "share", "MRRC-Modern", "remote-mic.lock")
REMOTE_MAC = (os.environ.get("MRRC_REMOTE_MAC") or "").strip() or None
GAIN_DB = float(os.environ.get("MRRC_REMOTE_MIC_GAIN_DB", "12") or 12.0)
GAIN = math.pow(10.0, GAIN_DB / 20.0)
#: Decoder warm-up frames discarded after AUDIO_START (120 bytes = 15 ms).
SKIP_FRAMES = int(os.environ.get("MRRC_REMOTE_MIC_SKIP", "8") or 8)

STEP_TABLE = np.array([
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41,
    45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190,
    209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724,
    796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272,
    2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132,
    7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350,
    22385, 24623, 27086, 29794, 32767,
], dtype=np.int32)
INDEX_TABLE = np.array([-1, -1, -1, -1, 2, 4, 6, 8], dtype=np.int32)


class Decoder:
    """IMA/DVI ADPCM (high nibble first) — identical to audioop.adpcm2lin."""

    def __init__(self) -> None:
        self.predictor = 0
        self.step_index = 0

    def reset(self, predictor: int, step_index: int) -> None:
        self.predictor = max(-32768, min(32767, int(predictor)))
        self.step_index = max(0, min(88, int(step_index)))

    def decode(self, data: bytes) -> np.ndarray:
        out = np.empty(len(data) * 2, dtype=np.int16)
        p, si = self.predictor, self.step_index
        for k, byte in enumerate(data):
            for j, nib in enumerate((byte >> 4, byte & 0x0F)):
                step = int(STEP_TABLE[si])
                diff = step >> 3
                if nib & 4:
                    diff += step
                if nib & 2:
                    diff += step >> 1
                if nib & 1:
                    diff += step >> 2
                p += -diff if nib & 8 else diff
                p = max(-32768, min(32767, p))
                si = max(0, min(88, si + int(INDEX_TABLE[nib & 7])))
                out[2 * k + j] = p
        self.predictor, self.step_index = p, si
        return out


class Upsampler:
    """Continuous linear up-sampling (16 kHz → 48 kHz) across frame borders."""

    def __init__(self, ratio: int = 3) -> None:
        self.ratio = max(1, ratio)
        self.prev = 0.0

    def process(self, samples: np.ndarray) -> np.ndarray:
        n = len(samples)
        if n == 0:
            return np.empty(0, dtype=np.int16)   # 保持 ndarray 契约（调用方 .tobytes()）
        r = self.ratio
        x = samples.astype(np.float32)
        a = np.empty(n, dtype=np.float32)
        a[0] = self.prev
        a[1:] = x[:-1]
        out = np.empty((n, r), dtype=np.float32)
        for t in range(1, r):
            out[:, t - 1] = a + (x - a) * (t / r)
        out[:, r - 1] = x
        self.prev = float(x[-1])
        return np.clip(np.rint(out.reshape(-1)), -32768, 32767).astype(np.int16)


def _probe_remote(mac: str | None):
    """`find_known_device` for a caller that must not block the event loop.

    A fresh D-Bus connection per call is why this runs on its own short-lived
    loop in a worker thread: nothing here is shared with the server's loop, so
    a slow (or hung) system bus can delay only this probe.
    """
    return asyncio.run(find_known_device(mac))


async def find_known_device(mac: str | None) -> BLEDevice | None:
    """Resolve the paired remote through BlueZ, without scanning.

    A paired BLE HID remote is connected (or bonded) and does not advertise,
    so ``BleakScanner`` cannot find it.  The ObjectManager sees it either way;
    identify by the Xiaomi USB product id, the ATVV service UUID, or a name
    marker, never by a hard-coded MAC.
    """
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        reply = await bus.call(Message(
            destination="org.bluez", path="/",
            interface="org.freedesktop.DBus.ObjectManager",
            member="GetManagedObjects"))
        if reply.message_type == MessageType.ERROR or not reply.body:
            return None
        for path, interfaces in reply.body[0].items():
            raw = interfaces.get("org.bluez.Device1")
            if not raw:
                continue
            props = {k: (v.value if hasattr(v, "value") else v) for k, v in raw.items()}
            address = str(props.get("Address") or "")
            if not address:
                continue
            alias = str(props.get("Alias") or props.get("Name") or "")
            modalias = str(props.get("Modalias") or "").lower()
            uuids = {str(u).lower() for u in props.get("UUIDs") or []}
            if mac:
                match = address.lower() == mac.lower()
            else:
                match = ("v2717p32b8" in modalias or SERVICE in uuids
                         or "遥控" in alias or "mi rc" in alias.lower())
            if match:
                return BLEDevice(address, alias, {"path": path, "props": props})
        return None
    finally:
        try:
            bus.disconnect()
        except Exception:                               # noqa: BLE001
            pass


def _link_is_up(device: BLEDevice) -> bool:
    """True when BlueZ already has a live link to this device (HID included)."""
    details = getattr(device, "details", None)
    props = details.get("props") if isinstance(details, dict) else None
    return bool(isinstance(props, dict) and props.get("Connected"))


async def restore_hid(path: str | None) -> None:
    """Bring the BlueZ link back after bleak disconnects it.

    bleak's BlueZ backend calls Device1.Disconnect on the shared LE link on
    exit; that also takes the HID input node away.  Reconnecting here keeps
    the remote's keys (PTT, tuning) alive for the next press.
    """
    if not path:
        return
    try:
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        try:
            reply = await asyncio.wait_for(bus.call(Message(
                destination="org.bluez", path=path,
                interface="org.bluez.Device1", member="Connect")), timeout=8.0)
            if reply.message_type != MessageType.ERROR:
                log.info("restored BlueZ/HID link")
        finally:
            bus.disconnect()
    except Exception as exc:                            # noqa: BLE001
        log.debug("HID restore skipped: %s", exc)


class RemoteMic:
    def __init__(self) -> None:
        self.stop = False
        self.client: BleakClient | None = None
        self.tx_char = None
        self.device_path: str | None = None
        #: 当前连着的遥控器地址 —— PTT 的**来源标识**必须与 HID 键那一路一致
        #: （同样是蓝牙地址），否则同一支遥控器的「按键」和「会话」会被算成两票。
        self.address = ""
        self.version = 0x0100
        self.sample_rate = 16000
        self.frame_size = 120
        self.caps_ready = False
        self.session_active = False
        self.mic_open_sent = False
        self.capture_fallback_done = False
        self.session_id = 0
        self.skip = 0
        self.pending = bytearray()
        self.decoder = Decoder()
        self.upsampler = Upsampler()
        self.sink: asyncio.StreamWriter | None = None
        self.disconnected = asyncio.Event()
        self.frames = 0
        self.last_audio_at = 0.0
        self._session_starts: list[float] = []
        self.stream_seen = False
        self.ptt_latched = False
        #: PTT 必须**按序**送达。以前每条 on/off 各起一个 task，on 和 off 会抢跑：
        #: 会话结束得比 "PTT on" 任务跑起来还快时，off 先写、on 后写，电台就被留
        #: 在发射状态（2026-12-11 现场：「PTT 释放不了」）。现在只有一个 pump 顺序
        #: 消费，on→off 一定按发生的顺序落地。
        self._ptt_queue: list[bool] = []
        self._ptt_task: asyncio.Task | None = None
        #: 到 localctl 的**长连接**。服务器的 PTT 仲裁按客户端连接认主（SDD §15：
        #: 只有持键的那个客户端能释放），所以 on 和 off 必须走**同一条**连接；
        #: 以前每次新开一条，off 就被当成别的客户端、直接忽略 → 电台一直发射
        #: （2026-12-11 现场，靠重启服务才收掉）。
        self._ptt_writer: asyncio.StreamWriter | None = None
        self._ptt_reader_task: asyncio.Task | None = None

    # -- PCM sink -----------------------------------------------------
    def _latch_ptt(self, on: bool) -> None:
        if self.ptt_latched == on:
            return
        self.ptt_latched = on
        self._key_ptt(on)

    async def _audio_watchdog(self) -> None:
        """没有音频流就松开 PTT。

        语音流是**唯一**的判据：session 建起来 → 发射；``AUDIO_IDLE_TIMEOUT_S``
        内一帧都没有 → 认为流已停（释放包丢了、或链路静默断了），松开并收掉会话。
        这条兜底让「误开的会话」最多占用发射 0.6 秒，也让拔电池/走远这类
        「没有再见包」的结束不会把电台留在发射状态。
        """
        while not self.stop:
            await asyncio.sleep(0.1)
            if not self.session_active:
                return
            idle = time.monotonic() - self.last_audio_at
            limit = AUDIO_IDLE_TIMEOUT_S if self.stream_seen else AUDIO_START_GRACE_S
            if idle <= limit:
                continue
            log.info("voice stream idle for %.2f s (limit %.1f, %s); unkeying",
                     idle, limit, "streaming" if self.stream_seen else "no first frame")
            streamed = self.stream_seen
            self.session_active = False
            self.mic_open_sent = False
            self.capture_fallback_done = False
            self._latch_ptt(False)
            if streamed:
                await self._end_session()   # 只关真的流过音频的会话
            return

    def _key_ptt(self, on: bool) -> None:
        """Queue a key/unkey for the ordered pump (never a bare create_task).

        发到 ``localctl`` 的那条 Unix socket（0600、同一用户）——和遥控器按键走
        同一条命令路径，权限模型不变。失败只记 debug：链路断了也不该把这里的
        音频循环拖住；真正的释放兜底在 ``run()`` 的 finally 里。
        """
        if not PTT_ON_SESSION:
            return
        self._ptt_queue.append(on)
        if self._ptt_task is None or self._ptt_task.done():
            self._ptt_task = asyncio.create_task(self._ptt_pump())

    async def _ptt_pump(self) -> None:
        while self._ptt_queue:
            await self._send_ptt(self._ptt_queue.pop(0))

    async def _ptt_connection(self) -> asyncio.StreamWriter | None:
        writer = self._ptt_writer
        if writer is not None and not writer.is_closing():
            return writer
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(LOCALCTL_SOCKET), timeout=2.0)
        except OSError as exc:
            log.debug("PTT: control socket unavailable (%s)", exc)
            return None
        self._ptt_writer = writer
        self._ptt_reader_task = asyncio.create_task(self._discard_replies(reader))
        return writer

    @staticmethod
    async def _discard_replies(reader: asyncio.StreamReader) -> None:
        """Drain the server's ``state``/``ok`` lines so the socket never fills."""
        try:
            while await reader.readline():
                pass
        except Exception:                               # noqa: BLE001
            pass

    def _drop_ptt_connection(self) -> None:
        task, self._ptt_reader_task = self._ptt_reader_task, None
        if task is not None:
            task.cancel()
        writer, self._ptt_writer = self._ptt_writer, None
        if writer is not None:
            try:
                writer.close()
            except Exception:                           # noqa: BLE001
                pass

    async def _send_ptt(self, on: bool) -> None:
        for _attempt in (0, 1):
            writer = await self._ptt_connection()
            if writer is None:
                return
            try:
                payload = {"source": self.address or "remote-mic", "ptt": bool(on)}
                writer.write((json.dumps(payload) + "\n").encode())
                await asyncio.wait_for(writer.drain(), timeout=2.0)
                log.info("PTT %s (voice session)", "on" if on else "off")
                return
            except Exception as exc:                    # noqa: BLE001
                log.debug("PTT %s write failed: %s", on, exc)
                self._drop_ptt_connection()

    async def _open_sink(self) -> None:
        if self.sink is not None:
            return
        try:
            _reader, writer = await asyncio.open_unix_connection(MIC_SOCKET)
            self.sink = writer
            log.info("PCM socket connected: %s", MIC_SOCKET)
        except OSError as exc:
            log.debug("PCM socket unavailable: %s", exc)

    async def _close_sink(self) -> None:
        writer, self.sink = self.sink, None
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:                           # noqa: BLE001
                pass

    # -- ATVV ---------------------------------------------------------
    def _handle_control(self, _sender, data: bytearray) -> None:
        raw = bytes(data)
        if not raw:
            return
        op = raw[0]
        log.debug("control op=0x%02X %s", op, raw.hex())
        if op == OP_CAPS:
            self._parse_caps(raw)
        elif op == OP_MIC_REQUEST:
            if not self.mic_open_sent:
                self.mic_open_sent = True
                asyncio.create_task(self._send_mic_open())
        elif op == OP_AUDIO_START:
            now = time.monotonic()
            self._session_starts = [t for t in self._session_starts if now - t < 1.0]
            if len(self._session_starts) >= MAX_SESSIONS_PER_S:
                if len(self._session_starts) == int(MAX_SESSIONS_PER_S):
                    log.warning("session storm: %d starts within 1 s; ignoring the rest",
                                len(self._session_starts))
                return
            self._session_starts.append(now)
            if len(raw) > 3:
                self.session_id = raw[3]
            # 会话开始**不**键控：这支遥控器会在没人应答时反复开会话（0 帧空转），
            # 按「会话」键控会被那串空转点着，而且最后一次写往往是 on → 卡住发射。
            # 判据是**音频帧**：第一帧到了才发射（`_handle_audio`）。
            if not self.mic_open_sent:
                # Firmware can start a session with 0x04 and no 0x08 press.
                self.mic_open_sent = True
                asyncio.create_task(self._send_mic_open())
            if not self.session_active:
                self.session_active = True
                self.decoder.reset(0, 0)
                self.pending.clear()
                self.skip = SKIP_FRAMES
                self.frames = 0
                self.last_audio_at = time.monotonic()
                self.stream_seen = False
                # 不在这里开 PCM socket：空会话（遥控器反复开会话却一帧不发）
                # 会让服务器一秒几十次 `Microphone PCM client connected/closed`，
                # 2026-12-12 实测一分钟 4096 次、整台盒子被拖到「听不见」。
                # 真正的 sink 在第一帧音频到达时才打开（见 `_handle_audio`）。
                asyncio.create_task(self._audio_watchdog())
                log.info("voice session started (session=0x%02X)", self.session_id)
        elif op == OP_SYNC and len(raw) >= 7:
            predictor, step = struct.unpack(">h", raw[4:6])[0], raw[6]
            self.decoder.reset(predictor, step)
        elif op == OP_AUDIO_STOP:
            if self.session_active:
                self.session_active = False
                self.mic_open_sent = False
                self.capture_fallback_done = False
                log.info("voice session ended (%d frames)", self.frames)
                self._latch_ptt(False)
                asyncio.create_task(self._end_session())

    def _parse_caps(self, raw: bytes) -> None:
        if len(raw) < 7:
            return
        version = (raw[1] << 8) | raw[2]
        codecs = raw[3]
        if not codecs & CODEC_16KHZ and len(raw) > 4 and raw[4] & CODEC_16KHZ:
            codecs = raw[4]
        self.version = version
        self.sample_rate = 16000 if codecs & CODEC_16KHZ else 8000
        self.frame_size = ((raw[5] << 8) | raw[6]) or 120
        self.upsampler = Upsampler(48000 // self.sample_rate)
        self.caps_ready = True
        log.info("ATVV caps: version=0x%04X codec=0x%02X frame=%d rate=%d",
                 version, codecs, self.frame_size, self.sample_rate)

    async def _send_mic_open(self) -> None:
        payload = bytes([0x0C, 0x00]) if self.version >= 0x0100 else bytes([0x0C, 0x00, 0x02])
        await self._write(payload, "MIC_OPEN")
        asyncio.create_task(self._capture_mode_fallback())

    async def _capture_mode_fallback(self) -> None:
        """新版固件会忽略播放模式的 ``0C 00``，只认 capture 模式的 ``0C 01``。

        remote-buddy #409（G9N9N A3 / fw 26.5）实测：``0C 00`` 78 秒无回应，
        ``0C 01`` 40–70 ms 内回 AUDIO_START。这里不预先发——先按规范发 ``0C 00``，
        1.2 秒没有半个音频通知才补一次 ``0C 01``，对已经工作的固件一个字节都不变。
        """
        if not self.session_active:
            return
        seen, session = self.frames, self.session_id
        # 0.3 s：实测这支遥控器没被应答时 1.3 s 就自己发 STOP，晚了就来不及。
        await asyncio.sleep(0.3)
        # 判据是「帧数够不够撑起一次说话」，**不是**「来过帧没有」：谷歌那支每秒
        # 会漏一两个孤立的帧，旧的 `frames != seen` 于是永远认为「已经在出音频」，
        # 0C 01 一次都发不出去（2026-12-12 探针：capture 模式下立刻 62 帧/秒，
        # playback 模式下一帧都没有）。
        if (not self.client or not self.session_active
                or self.session_id != session
                or self.frames - seen >= PTT_KEY_FRAMES):
            return
        if not self.capture_fallback_done:
            self.capture_fallback_done = True
            await self._write(bytes([0x0C, 0x01]), "MIC_OPEN(capture)")

    async def _end_session(self) -> None:
        payload = bytes([0x0D])
        if self.version >= 0x0100:
            payload += bytes([self.session_id & 0xFF])
        await self._write(payload, "MIC_CLOSE")
        await self._close_sink()

    async def _write(self, payload: bytes, label: str) -> None:
        if not self.client or not self.tx_char:
            return
        try:
            await self.client.write_gatt_char(self.tx_char, payload, response=False)
            log.debug("%s sent: %s", label, payload.hex())
        except Exception as exc:                        # noqa: BLE001
            log.warning("%s failed: %s", label, exc)

    def _handle_audio(self, _sender, data: bytearray) -> None:
        """Decode one notification as it arrives.

        不再按 caps 里的 ``frame_size`` 切帧：谷歌这支报 ``frame=0xF7``（247），
        实际每条通知是 **128 字节**，按 247 攒永远攒不满 → 一帧音频都出不来
        （2026-12-11 现场，盒子 217）。ADPCM 的预测器状态跨帧连续，按整条通知
        解码与按固定帧长解码结果一致，所以这里直接解。
        """
        if not self.session_active or not self.caps_ready or not data:
            return
        self.last_audio_at = time.monotonic()
        if not self.stream_seen:
            self.stream_seen = True
            asyncio.create_task(self._open_sink())   # 第一帧才连 PCM
        self.frames += 1
        if self.frames >= PTT_KEY_FRAMES:
            self._latch_ptt(True)    # 连续几帧 = 真的在说话 → 发射
        if self.skip > 0:
            self.skip -= 1
            return
        self._emit(self.decoder.decode(bytes(data)))

    def _emit(self, pcm: np.ndarray) -> None:
        writer = self.sink
        if writer is None or not pcm.size:
            return
        boosted = pcm.astype(np.float32) * GAIN
        up = self.upsampler.process(np.clip(boosted, -32768, 32767).astype(np.int16))
        try:
            writer.write(up.tobytes())
        except Exception as exc:                        # noqa: BLE001
            log.warning("PCM write failed: %s", exc)
            self.sink = None

    # -- connection ---------------------------------------------------
    async def _connect(self, device: BLEDevice) -> None:
        self.address = device.address
        self.device_path = device.details.get("path") if isinstance(device.details, dict) else None
        self.disconnected.clear()
        self.caps_ready = False
        self.session_active = False
        self.mic_open_sent = False
        # 3 s：遥控器睡着时 connect 会一直挂着。超时越长，人按下语音键后要等得越久
        # ——链路刚醒的那几百毫秒才是音频能不能收到首帧的关键（2026-12-11 现场）。
        client = BleakClient(device, timeout=3.0,
                             disconnected_callback=lambda _c: self.disconnected.set())
        self.client = client
        await client.connect()
        characters = {}
        for service in client.services:
            if service.uuid.lower() == SERVICE:
                characters = {c.uuid.lower(): c for c in service.characteristics}
                break
        tx = characters.get(TX_CHAR)
        audio = characters.get(AUDIO_CHAR)
        control = characters.get(CTRL_CHAR)
        if tx is None or audio is None or control is None:
            raise RuntimeError("ATVV characteristics missing")
        self.tx_char = tx
        await client.start_notify(audio, self._handle_audio)
        await client.start_notify(control, self._handle_control)
        await self._write(GET_CAPS, "GET_CAPS")
        log.info("connected to %s (%s)", device.address, device.name or "?")

    async def run(self) -> None:
        failures = 0
        while not self.stop:
            # The probe opens a **system D-Bus connection** and does a
            # GetManagedObjects walk.  Run on the event loop it cost measured
            # 100-400 ms stalls (2026-11-16: `Event loop stall` lines clustered
            # around this 5 s cadence, and every stall is a hole in the RX audio
            # the operator hears).  A thread of its own, and a slower retry: a
            # remote that is not there does not appear any faster for being
            # asked every 5 seconds.
            device = await asyncio.to_thread(_probe_remote, REMOTE_MAC)
            if device is None:
                log.info("remote not found; waiting for it (press a key)")
                await asyncio.sleep(15)
                continue
            # **只在这个设备的 HID 链路活着时**才去连 ATVV。遥控器睡着时反复连它，
            # 会让 BlueZ 把它留在 "connecting"，反而挡掉它自己按唤醒键建 HID 链路
            # （2026-12-11：两支遥控器同时变成 Connected: no、按键全无反应）。
            if not _link_is_up(device):
                await asyncio.sleep(0.3)
                continue
            try:
                await self._connect(device)
                failures = 0
                await self.disconnected.wait()
                log.info("remote disconnected")
            except Exception as exc:                    # noqa: BLE001
                # 遥控器空闲 20 s 就断 GATT，而它醒来后愿意接 GATT 的窗口只有几百
                # 毫秒；重试间隔必须比这个窗口短，否则每次都要等下一轮（实测：15 s
                # 超时 + 2 s 间隔 = 第一句话必丢）。这里 0.4 s 快重试。
                # 链路刚醒的几百毫秒要抢（0.4 s），但遥控器睡着时它会一直
                # TimeoutError —— 每 6 秒吼一次既没意义又刷屏（实测 1 小时 104 条
                # dbus BrokenPipe 噪声）。前 3 次快重试，之后退到 1.5/3/6/10 秒。
                failures += 1
                delay = 0.4 if failures <= 3 else min(10.0, 1.5 * (failures - 2))
                log.warning("connection failed: %r (retry in %.1f s)", exc, delay)
                await asyncio.sleep(delay)
                continue
            finally:
                if self.session_active:
                    self._latch_ptt(False)    # 链路断了也必须松开
                self.session_active = False
                self.mic_open_sent = False
                await self._close_sink()
                client, self.client = self.client, None
                self.tx_char = None
                if client is not None:
                    try:
                        await client.disconnect()
                    except Exception:                   # noqa: BLE001
                        pass
            await restore_hid(self.device_path)
            if not self.stop:
                await asyncio.sleep(0.2)          # 断开后立刻再连（下一次按键就在眼前）

    def request_stop(self) -> None:
        self.stop = True
        self.disconnected.set()


def acquire_instance_lock(path: str = LOCK_PATH) -> int:
    """Take the single-instance lock, waiting for a systemd-unit instance.

    ``flock`` is per open file description: the unit's process and the
    server's supervised child can both start, but only one gets past here.
    The loser **waits** instead of exiting — that is what makes handover
    work without root: stop the unit (or restart the server) and the other
    side acquires the lock and starts streaming immediately.  Exiting would
    turn the unit's ``Restart=always`` into a five-second restart loop.
    """
    if fcntl is None:
        return -1
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        log.warning("cannot open instance lock %s (%s); continuing unlocked", path, exc)
        return -1
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.info("another remote-mic instance owns %s; waiting for it", path)
        fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("MRRC_REMOTE_MIC_LOGLEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    lock_fd = acquire_instance_lock()
    mic = RemoteMic()

    async def runner() -> None:
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(_quiet_dbus_noise)
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, mic.request_stop)
            except NotImplementedError:
                pass
        await mic.run()

    def _quiet_dbus_noise(_loop, context):
        """bleak/dbus-fast 在连接失败时会甩 BrokenPipe traceback，对操作员没有意义。"""
        exc = context.get("exception")
        if isinstance(exc, BrokenPipeError) or "Broken pipe" in str(context.get("message", "")):
            log.debug("dbus pipe closed during a failed connect")
            return
        _loop.default_exception_handler(context)

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        return 0
    finally:
        if lock_fd is not None and lock_fd >= 0:
            try:
                os.close(lock_fd)
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
