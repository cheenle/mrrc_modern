"""RTLSDR 音频适配器 —— AudioHandler 同形的 RX-only 表面。

RX 从引擎的 PCM 队列取块（48 kHz int16、20 ms）；TX 一侧永久拒绝
（``tx_audio_available = False``），不碰声卡。设计 D6。
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import numpy as np

from backends.rtlsdr.engine import RX_RATE
from opus_rx import (
    AUDIO_TAG_OPUS,
    AUDIO_TAG_PCM,
    DEFAULT_BITRATE,
    RxOpusEncoder,
)

logger = logging.getLogger(__name__)

RX_CHUNK_MS = 20
RX_CHUNK_SAMPLES = RX_RATE * RX_CHUNK_MS // 1000       # 960
RX_CHUNK_BYTES = RX_CHUNK_SAMPLES * 2


class RTLSRDAudioHandler:
    """AudioHandler-compatible surface over the shared RTLSDRService."""

    #: server._pcm16_tx_supported() / audio caps 协商读它 —— 恒 False。
    tx_audio_available = False

    def __init__(self, engine, *, bitrate: int = DEFAULT_BITRATE):
        self._engine = engine
        self._rx_dev_rate = RX_RATE
        self._tx_dev_rate = RX_RATE
        self._rx_running = False
        self._rx_zero_since: Optional[float] = None
        self._rx_last_peak = 0
        self._tx_written = 0
        self._tx_write_err = 0
        self._tx_peak = 0
        self._tx_lock = threading.Lock()
        self._closed = False
        self.opus_enabled = True
        self.opus_encoder: Optional[RxOpusEncoder] = None
        try:
            self.opus_encoder = RxOpusEncoder(bitrate=bitrate)
        except Exception as exc:                 # noqa: BLE001
            logger.warning("RTLSDR Opus encoder unavailable: %s", exc)
            self.opus_enabled = False

    # ── RX ───────────────────────────────────────────────────────
    def start_rx(self) -> bool:
        if self._closed:
            return False
        self._rx_running = True
        return True

    def stop_rx(self) -> None:
        self._rx_running = False

    def restart_rx(self) -> None:
        self._engine.clear_pcm()

    def read_rx_chunk(self) -> Optional[bytes]:
        if not self._rx_running:
            return None
        return self._engine.read_pcm()

    def note_rx_chunk(self, pcm: Optional[bytes]) -> None:
        peak = 0
        if pcm:
            arr = np.frombuffer(pcm, dtype=np.int16)
            if arr.size:
                peak = int(np.abs(arr.astype(np.int32)).max())
        self._rx_last_peak = peak
        if peak > 0:
            self._rx_zero_since = None
        elif self._rx_zero_since is None:
            self._rx_zero_since = time.monotonic()

    def rx_silent_seconds(self) -> float:
        if self._rx_zero_since is None:
            return 0.0
        return time.monotonic() - self._rx_zero_since

    def encode_rx_audio(self, pcm: bytes) -> list[bytes]:
        if len(pcm) < 64:
            return []
        if self.opus_enabled and self.opus_encoder is not None:
            try:
                return [bytes([AUDIO_TAG_OPUS]) + pkt
                        for pkt in self.opus_encoder.push(pcm)]
            except Exception as exc:              # noqa: BLE001
                logger.warning("Opus encode failed, sending PCM: %s", exc)
                return [bytes([AUDIO_TAG_PCM]) + pcm]
        return [bytes([AUDIO_TAG_PCM]) + pcm]

    # ── TX（永久拒绝：RX-only） ─────────────────────────────────
    def start_tx(self) -> bool:
        return False

    def stop_tx(self, graceful: bool = False) -> None:
        return None

    def feed_tx_audio(self, pcm: bytes, input_rate: int = RX_RATE) -> None:
        with self._tx_lock:
            self._tx_write_err += 1

    def write_tx_chunk(self) -> None:
        return None

    @property
    def device_rates(self) -> dict:
        return {"rx": self._rx_dev_rate, "tx": self._tx_dev_rate}

    def tx_stats(self) -> dict:
        with self._tx_lock:
            err = self._tx_write_err
        return {
            "written": 0,
            "write_err": err,
            "peak": 0,
            "queued": 0,
            "queue_drops": 0,
        }

    def tx_queue_frames(self) -> int:
        return 0

    def has_pending_tx_audio(self) -> bool:
        return False

    # ── 清理 ────────────────────────────────────────────────────
    def close(self) -> None:
        self._closed = True
        self.stop_rx()
        enc = self.opus_encoder
        self.opus_encoder = None
        if enc is not None:
            try:
                enc.close()
            except Exception:                    # noqa: BLE001
                pass
