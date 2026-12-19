"""ExpertSDR3 TCI 客户端（SunSDR2 DX 的第二条接入路径）。

为什么需要它：SunSDR2 DX 的**完整功能**由厂商客户端在连接期通过加密的控制帧下发，
我们自己的 UDP 协议实现能起流、能收听、能点亮 TX 灯，但没有那段会话状态就**不出功率**
（见 `docs/sunsdr2dx-sec-decrypt-plan.md`）。让 ExpertSDR3 去连电台、我们通过它的
TCI 服务端接入，是等价且立刻可用的路线。

本模块只做三件事，全部可离线单测：

* `parse_hello()`   —— 把 `命令:参数;` 的 hello 解析成 dict；
* `Cmd`             —— 命令拼装（频率/模式/PTT/驱动/监听/音频流开关）；
* `FrameParser`     —— 二进制帧（IQ / RX 音频 / TX 音频）拆包。

协议事实来自实抓的 hello（`docs/tci-hello-expertsdr3-2.0.2.txt`，151 行）与
TCI 公开规范；二进制头的字节序按小端处理，**首次接真机时要按实际帧长校验**。
"""

from __future__ import annotations

import re
import struct
from typing import Iterator

#: hello 的结束标志
START_LINE = "start"

#: 二进制帧的类型字段
STREAM_IQ = 1
STREAM_RX_AUDIO = 2
STREAM_TX_AUDIO = 3

#: 实抓的 hello 文本带行号（`  0 protocol:…;`），解析前剥掉
_LINE_NO = re.compile(r"^\d+\s+")

_HEADER = struct.Struct("<QII")   # receiver/sample_rate 打包在 u64 里，后跟 type + length


def parse_hello(text: str) -> dict[str, list[list[str]]]:
    """把 hello 解析成 ``{命令: [[参数...], ...]}``。

    同一命令可以出现多次（`vfo:0,0,…` / `vfo:0,1,…`），所以值是列表。
    空行与 `start` 会被跳过；无法解析的行**不抛异常** —— hello 里多一行不认识的东西
    不该让整条链路连不上。
    """
    out: dict[str, list[list[str]]] = {}
    # 现场的 WebSocket 流里**没有换行**：命令之间只有 `;`。统一补成 `;\n` 再逐行解析，
    # 否则 143 条 hello 会被当成一行，`parse_hello` 只返回 1 个键（这是真踩到的 bug）。
    for raw in text.replace(";", ";\n").splitlines():
        line = _LINE_NO.sub("", raw.strip())
        if not line or line == START_LINE:
            continue
        if not line.endswith(";"):
            continue
        body = line[:-1]
        key, _, args = body.partition(":")
        if not key:
            continue
        out.setdefault(key, []).append([a for a in args.split(",")] if args else [])
    return out


def first_int(hello: dict[str, list[list[str]]], key: str, index: int, default: int = 0) -> int:
    """取 hello 里某条命令的第 ``index`` 个整数参数（取不到就返回默认值）。"""
    for args in hello.get(key, []):
        try:
            return int(float(args[index]))
        except (IndexError, ValueError):
            continue
    return default


def _as_int(value, default: int = 0) -> int:
    """把可能来自配置文件/HTTP 的任意值转成 int，转不了就用默认值。

    这些值最终会进一条发给电台的文本命令；让它抛异常等于让 PTT 路径抛异常。
    """
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


class Cmd:
    """TCI 命令拼装。全部返回以 ``;`` 结尾的单行文本。"""

    @staticmethod
    def vfo(freq_hz: int, trx: int = 0, channel: int = 0) -> str:
        return f"vfo:{trx},{channel},{_as_int(freq_hz)};"

    @staticmethod
    def modulation(mode: str, trx: int = 0) -> str:
        return f"modulation:{trx},{mode.upper()};"

    @staticmethod
    def trx(on: bool, trx: int = 0) -> str:
        return f"trx:{trx},{'true' if on else 'false'};"

    @staticmethod
    def tune(on: bool, trx: int = 0) -> str:
        return f"tune:{trx},{'true' if on else 'false'};"

    @staticmethod
    def drive(percent: int, trx: int = 0) -> str:
        return f"drive:{trx},{max(0, min(100, _as_int(percent)))};"

    @staticmethod
    def monitor(on: bool, trx: int = 0) -> str:
        return f"mon_enable:{trx},{'true' if on else 'false'};"

    @staticmethod
    def monitor_volume(dbm: int, trx: int = 0) -> str:
        return f"mon_volume:{trx},{_as_int(dbm)};"

    @staticmethod
    def audio_start(trx: int = 0) -> str:
        return f"audio_start:{trx};"

    @staticmethod
    def audio_stop(trx: int = 0) -> str:
        return f"audio_stop:{trx};"

    @staticmethod
    def iq_start(trx: int = 0) -> str:
        return f"iq_start:{trx};"

    @staticmethod
    def iq_stop(trx: int = 0) -> str:
        return f"iq_stop:{trx};"

    @staticmethod
    def tx_stream(on: bool, trx: int = 0) -> str:
        return f"tx_stream:{trx},{'true' if on else 'false'};"


class FrameParser:
    """TCI 二进制帧拆包（小端 16 字节头 + float32 样本）。

    头 = ``u64(接收机/采样率) + u32(类型) + u32(样本数)``。feed() 接受任意切分的字节流，
    完整的帧以 ``(receiver, sample_rate, stream_type, samples)`` 产出；不完整的尾巴留在
    缓冲里等下一次 —— TCI 走 TCP，帧被拆开是常态。
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> Iterator[tuple[int, int, int, tuple[float, ...]]]:
        self._buf.extend(data)
        while True:
            if len(self._buf) < _HEADER.size:
                return
            packed, stype, count = _HEADER.unpack_from(self._buf, 0)
            payload = count * 4
            if len(self._buf) < _HEADER.size + payload:
                return
            raw = bytes(self._buf[_HEADER.size:_HEADER.size + payload])
            del self._buf[:_HEADER.size + payload]
            samples = struct.unpack(f"<{count}f", raw) if count else ()
            yield (packed >> 32, packed & 0xFFFFFFFF, stype, samples)

    def feed_text(self, text: str) -> list[str]:
        """把 ``命令:参数;`` 的文本行拆出来（TCI 的文本与二进制共用一条 TCP 流）。"""
        return [line + ";" for line in text.split(";") if line.strip()]


class TciClient:
    """TCI 客户端 —— **传输层是 WebSocket，不是裸 TCP**。

    这是 2026-12-10 现场最贵的一课：50001 端口能 TCP 连上、能握手、然后一个字节都不回，
    因为它等的是 HTTP Upgrade。裸 TCP 上无论发 `protocol:…;`、`ready;` 还是什么都不发，
    都是 0 字节；换成 `ws://host:50001` 立刻收到 `protocol:ExpertSDR3,2.3;` 的 143 行 hello。

    用法（``websockets`` 已在 requirements 里）：::

        async with TciClient("127.0.0.1", 50001) as tci:
            await tci.send(tci.Cmd.modulation("LSB"))
            async for kind, payload in tci.frames():
                ...
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 50001, *,
                 timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.hello: dict[str, list[list[str]]] = {}
        self._ws = None
        self.parser = FrameParser()

    @property
    def url(self) -> str:
        return f"ws://{self.host}:{self.port}"

    async def __aenter__(self) -> "TciClient":
        import websockets

        self._ws = await websockets.connect(self.url, open_timeout=self.timeout,
                                            max_size=None)
        import asyncio

        # 旧抓包以 ``start;`` 结束；当前 2.0.2 现场以 ``ready;`` 结束。
        # 收到结束符之前不要发命令，否则早期的服务器会丢。
        pending = ""
        while True:
            msg = await asyncio.wait_for(self._ws.recv(), self.timeout)
            if isinstance(msg, bytes):
                continue
            # 各条命令可能分属不同的 WebSocket 文本帧；不加分隔符会把
            # 「…mon_enable:false;」「audio_stream_codec:none;」粘成一行。
            pending += msg if msg.endswith(";") else msg + ";"
            if "start;" in pending or "ready;" in pending:
                break
        self.hello = parse_hello(pending)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    async def send(self, command: str) -> None:
        assert self._ws is not None, "TciClient 必须在 async with 里使用"
        await self._ws.send(command if command.endswith(";") else command + ";")

    async def recv(self, timeout: float | None = None):
        """收一条：文本返回 ``("text", 字符串)``，二进制返回 ``("audio", 样本列表)``。"""
        import asyncio

        assert self._ws is not None
        msg = await asyncio.wait_for(self._ws.recv(),
                                     timeout or self.timeout)
        if isinstance(msg, str):
            return "text", msg
        frames = list(self.parser.feed(msg))
        return "audio", frames

    # —— hello 里的常用值，省得每次自己翻字典 ——
    @property
    def device(self) -> str:
        return (self.hello.get("device") or [[""]])[0][0]

    @property
    def samplerate(self) -> int:
        return first_int(self.hello, "iq_samplerate", 0)
