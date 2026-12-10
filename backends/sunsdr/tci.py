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
    for raw in text.splitlines():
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
