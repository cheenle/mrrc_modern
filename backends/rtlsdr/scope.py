"""RTLSDR 频谱生产者 —— 引擎快照 → ScopeHandler.850 bin。

* ``keeps_running()`` 返回 True：RX 音频与频谱同源，最后一个 /WSspectrum
  断开不能停引擎（D5；照 backends/yaesu/scu_lan/scope.py 的先例）。
* ``scope.s_meter`` 保持 -1（scope 源不带 S 表字节）：S 表由 PollScheduler 的
  ``get_s_meter`` 提供，避免 scope 帧在 10 fps 上抢写（_on_scope_frame 的
  >=0 门槛跳过 -1）。
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable, Optional

from backends.ft710.scope_frame import WF_SIZE
from backends.rtlsdr import rtl
from backends.rtlsdr.engine import RTLSDRService

logger = logging.getLogger(__name__)

OnFrameCallback = Callable[[object], Awaitable[None]]
DEFAULT_FPS = 10.0


class RTLSDRScopeProducer:
    """ScopeProducer over the engine's latest FFT snapshot."""

    def __init__(self, engine: RTLSDRService, scope=None,
                 on_frame: Optional[OnFrameCallback] = None,
                 *, fps: float = DEFAULT_FPS):
        self._engine = engine
        self._scope = scope
        self._on_frame = on_frame
        self._period = 1.0 / max(1.0, float(fps))
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self.span_index = rtl.span_ladder_index(engine.sample_rate)
        self.frames_emitted = 0

    # ── ScopeProducer protocol ───────────────────────────────────
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._emit_loop(), name="rtlsdr-scope")

    async def stop(self) -> None:
        self._running = False
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):   # noqa: BLE001
                pass

    def notify_tx(self, tx: bool) -> None:
        return None

    def set_on_frame(self, cb: Optional[OnFrameCallback]) -> None:
        self._on_frame = cb

    def keeps_running(self) -> bool:
        """RX 音频与频谱同源：关最后一个瀑布不能让引擎停下（D5）。"""
        return True

    # ── span ─────────────────────────────────────────────────────
    @property
    def span_hz(self) -> int:
        fs = rtl.span_ladder_fs(self.span_index)
        return int(fs if fs is not None else self._engine.sample_rate)

    async def set_span(self, index: int) -> bool:
        fs = rtl.span_ladder_fs(index)
        if fs is None:
            return False
        ok = await asyncio.to_thread(self._engine.set_sample_rate, int(fs))
        if ok:
            self.span_index = int(index)
        return bool(ok)

    # ── emit loop ────────────────────────────────────────────────
    async def _emit_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self._period)
            try:
                await self._emit_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:             # noqa: BLE001
                logger.warning("RTLSDR scope emit error: %s", exc)

    async def _emit_once(self) -> bool:
        scope = self._scope
        snap = self._engine.snapshot()
        if scope is None:
            return False
        scope._connected = bool(snap.connected)
        if not snap.spectrum or len(snap.spectrum) < WF_SIZE:
            return False
        scope.spectrum_rx1 = snap.spectrum[:WF_SIZE]
        scope.spectrum_rx2 = [0] * WF_SIZE
        scope.scope_mode = 0
        scope.scope_span = int(self.span_index)
        scope.scope_start_freq = max(0, int(snap.center_hz - snap.span_hz // 2))
        scope.last_update = time.time()
        scope._frame_count += 1
        self.frames_emitted += 1
        if self._on_frame is not None:
            await self._on_frame(scope)
        return True
