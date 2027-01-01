#!/usr/bin/env python3
"""SunSDR2 DX DSP worker: demodulation + spectrum in its own process.

Why a process and not a thread: the DSP chain (24-bit unpack → decimation →
channel filter → demodulator → resampler → spectrum FFT) is numpy/scipy on
small arrays interleaved with Python glue.  Measured on the jz02v10
(Cortex-A53 @ 1 GHz): two threads running AudioDemodulator each scored only
1.26× — GIL-bound — while the whole chain on the engine's event loop was
~55 % of a core at 384k span (profile 2027-01-01) and starved the loop.  A
separate process gives the chain a second core.

Protocol (both directions, little-endian) over the worker's stdin/stdout:

    [u8 type][u32 length][payload]

Control messages share the pipe with IQ payloads, so "set mode, then IQ"
ordering is the pipe's own ordering.  The engine sends raw 24-bit IQ payload
bytes (batched per demod block), the worker unpacks, demodulates and answers
spectrum requests.
"""
from __future__ import annotations

import asyncio
import struct
import sys

import numpy as np

from .dsp import (
    AudioDemodulator,
    SPECTRUM_FFT_SIZE,
    iq_to_spectrum,
)
from .protocol import IQ_SAMPLES_PER_PACKET, unpack_iq_24bit

# main -> worker
W_QUIT = 0
W_IQ = 1
W_MODE = 2
W_FILTER = 3
W_AGC = 4
W_NB = 5
W_NB_LEVEL = 6
W_NR = 7
W_NR_LEVEL = 8
W_ANF = 9
W_RATE = 10
W_IF_OFFSET = 11
W_BLOCK = 12
W_SPEC_REQ = 13

# worker -> main
S_AUDIO = 20
S_SPECTRUM = 21
S_ERROR = 22
S_READY = 23

_HDR = struct.Struct("<BI")


# ── worker side ──────────────────────────────────────────────────────


def _read_exact(stream, n: int):
    """Read exactly n bytes from a (possibly buffered) binary stream."""
    buf = bytearray(n)
    view = memoryview(buf)
    got = 0
    while got < n:
        chunk = stream.read(n - got)
        if not chunk:
            return None
        view[got:got + len(chunk)] = chunk
        got += len(chunk)
    return bytes(buf)


class _RxCore:
    """The engine's RX bookkeeping, moved to the worker.

    Mirrors SunSDREngine._handle_iq: spectrum ring (:class:`SPECTRUM_FFT_SIZE`
    newest samples), demod-block assembly with carry, peak normalization,
    AudioDemodulator call.  The engine keeps its own in-process copy for the
    worker-less path (tests, diagnostics).
    """

    def __init__(self, demod_block: int = 3125):
        # if_offset_hz=0.0: the engine always sends W_IF_OFFSET at startup;
        # a neutral default keeps a bare worker (tests) unshifted.
        self.demod = AudioDemodulator(sample_rate=96000, if_offset_hz=0.0)
        self.demod_block = max(200, int(demod_block))
        self.rx_buf = np.empty(self.demod_block + IQ_SAMPLES_PER_PACKET,
                               dtype=np.complex64)
        self.rx_len = 0
        self.spec_iq = np.zeros(SPECTRUM_FFT_SIZE, dtype=np.complex64)
        self.spec_head = 0
        self.spec_count = 0

    def reset_stream(self) -> None:
        self.rx_len = 0
        self.spec_head = 0
        self.spec_count = 0
        self.spec_iq[:] = 0

    def _feed_spec_ring(self, samples: np.ndarray) -> None:
        n = int(samples.size)
        if n >= SPECTRUM_FFT_SIZE:
            self.spec_iq[:] = samples[-SPECTRUM_FFT_SIZE:]
            self.spec_head = 0
            self.spec_count = SPECTRUM_FFT_SIZE
            return
        if self.spec_head + n <= SPECTRUM_FFT_SIZE:
            self.spec_iq[self.spec_head:self.spec_head + n] = samples
        else:
            first = SPECTRUM_FFT_SIZE - self.spec_head
            self.spec_iq[self.spec_head:] = samples[:first]
            self.spec_iq[:n - first] = samples[first:]
        self.spec_head = (self.spec_head + n) % SPECTRUM_FFT_SIZE
        self.spec_count = min(SPECTRUM_FFT_SIZE, self.spec_count + n)

    def spec_ordered(self) -> np.ndarray:
        if self.spec_count < SPECTRUM_FFT_SIZE:
            return self.spec_iq[:self.spec_count]
        if self.spec_head == 0:
            return self.spec_iq
        return np.concatenate(
            [self.spec_iq[self.spec_head:], self.spec_iq[:self.spec_head]])

    def feed_raw(self, raw: bytes):
        """Decode one batch of raw 24-bit IQ; return PCM bytes (or b'')."""
        samples = unpack_iq_24bit(raw)
        n = int(samples.size)
        if n:
            self._feed_spec_ring(samples)
            if self.rx_len + n > self.rx_buf.size:
                new_cap = max(self.rx_buf.size * 2, self.rx_len + n)
                grown = np.empty(new_cap, dtype=np.complex64)
                grown[:self.rx_len] = self.rx_buf[:self.rx_len]
                self.rx_buf = grown
            self.rx_buf[self.rx_len:self.rx_len + n] = samples
            self.rx_len += n
        # Consume EVERY complete demod block, not just one.  The batch is a
        # lower bound (_iq_batch_bytes = 18750 → arrives as 16 packets =
        # 19200 B = 3200 samples against a 3125-sample block); taking one
        # block per call leaked 75 samples per batch, so the audio ran at
        # 0.977x real time and the client's jitter buffer slid further
        # behind every second.  Each block stays exactly demod_block
        # samples (the filter FFT size is unaffected).
        parts = []
        while self.rx_len >= self.demod_block:
            n_take = self.demod_block
            block = self.rx_buf[:n_take].copy()
            remain = self.rx_len - n_take
            if remain:
                self.rx_buf[:remain] = self.rx_buf[n_take:n_take + remain]
            self.rx_len = remain
            peak = float(np.abs(block).max()) if block.size else 0.0
            if peak > 1e-12:
                block *= 0.25 / peak
            parts.append(self.demod.demodulate(block))
        if not parts:
            return b""
        return parts[0] if len(parts) == 1 else b"".join(parts)


def worker_main() -> int:
    """Worker process main loop (reads frames from stdin, writes to stdout)."""
    inp = sys.stdin.buffer
    out = sys.stdout.buffer
    core = _RxCore()

    def send(typ: int, payload: bytes) -> None:
        out.write(_HDR.pack(typ, len(payload)))
        out.write(payload)
        out.flush()

    # The numpy/scipy import above takes ~5 s on the box; tell the client we
    # are actually consuming IQ now.
    send(S_READY, b"")

    while True:
        hdr = _read_exact(inp, _HDR.size)
        if hdr is None:
            break
        typ, length = _HDR.unpack(hdr)
        payload = _read_exact(inp, length) if length else b""
        if payload is None:
            break
        if typ == W_QUIT:
            break
        try:
            if typ == W_IQ:
                pcm = core.feed_raw(payload)
                sm = core.demod.get_s_meter()
                db = float(sm) if sm is not None else float("nan")
                send(S_AUDIO, struct.pack("<f", db) + (pcm or b""))
            elif typ == W_MODE:
                core.demod.set_mode(payload.decode("utf-8"))
            elif typ == W_FILTER:
                lo, hi = struct.unpack("<dd", payload)
                core.demod.reconfigure_filter(lo, hi)
            elif typ == W_AGC:
                (mode,) = struct.unpack("<i", payload)
                core.demod.set_agc_mode(mode)
            elif typ == W_NB:
                core.demod.set_noise_blanker(bool(payload[0]))
            elif typ == W_NB_LEVEL:
                (lvl,) = struct.unpack("<i", payload)
                core.demod.set_nb_level(lvl)
            elif typ == W_NR:
                core.demod.set_noise_reduction(bool(payload[0]))
            elif typ == W_NR_LEVEL:
                (lvl,) = struct.unpack("<i", payload)
                core.demod.set_nr_level(lvl)
            elif typ == W_ANF:
                core.demod.set_auto_notch(bool(payload[0]))
            elif typ == W_RATE:
                (hz,) = struct.unpack("<d", payload)
                core.demod.set_sample_rate(hz)
                core.reset_stream()
            elif typ == W_IF_OFFSET:
                (off,) = struct.unpack("<d", payload)
                core.demod.if_offset_hz = off
            elif typ == W_BLOCK:
                (blk,) = struct.unpack("<i", payload)
                core.demod_block = max(200, int(blk))
                core.rx_buf = np.empty(core.demod_block + IQ_SAMPLES_PER_PACKET,
                                       dtype=np.complex64)
                core.rx_len = 0
            elif typ == W_SPEC_REQ:
                seq, bins = struct.unpack("<II", payload)
                spec = iq_to_spectrum(
                    core.spec_ordered(), core.demod.sample_rate,
                    bins=int(bins), if_shift_hz=0.0)
                send(S_SPECTRUM, struct.pack("<I", seq)
                     + bytes(int(v) & 0xFF for v in spec))
            else:
                send(S_ERROR, f"unknown message type {typ}".encode())
        except Exception as exc:                       # noqa: BLE001
            import traceback
            traceback.print_exc(file=sys.stderr)
            try:
                send(S_ERROR, repr(exc).encode("utf-8", "replace"))
            except Exception:                          # noqa: BLE001
                pass
    return 0


# ── main-process client ──────────────────────────────────────────────


class DspWorkerClient:
    """Async client for the DSP worker process (used by SunSDREngine).

    Owns the subprocess, its stdout reader task, and the request/response
    bookkeeping for spectrum requests.  Audio replies are delivered through
    the ``on_audio`` callback (called from the reader task, i.e. on the
    event loop thread — the engine appends to rx_audio there).
    """

    #: If the worker falls this many demod blocks behind, drop new IQ instead
    #: of growing the pipe buffer without bound (the audio is late anyway).
    MAX_BACKLOG_BLOCKS = 64

    def __init__(self, on_audio, on_smeter=None, log=None):
        self._on_audio = on_audio
        self._on_smeter = on_smeter
        self._log = log
        self._proc = None
        self._reader_task = None
        self._pending: dict = {}
        self._spec_seq = 0
        self._backlog = 0
        self._ready = False
        self._spawn_t = 0.0
        self.drops = 0
        self.smeter = None

    # ── lifecycle ────────────────────────────────────────────────

    async def start(self) -> bool:
        import pathlib
        pkg_root = str(pathlib.Path(__file__).resolve().parents[2])
        try:
            self._proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "backends.sunsdr.dsp_worker",
                cwd=pkg_root,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return False
        import time
        self._spawn_t = time.monotonic()
        self._reader_task = asyncio.create_task(self._read_loop(),
                                                name="sunsdr-dsp-reader")
        return True

    @property
    def pid(self):
        return getattr(self._proc, "pid", None)

    def alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def close(self) -> None:
        proc, self._proc = self._proc, None
        task, self._reader_task = self._reader_task, None
        if proc is not None and proc.returncode is None:
            try:
                self._write_frame(W_QUIT, b"")
            except Exception:                          # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    proc.kill()
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        for fut in self._pending.values():
            if not fut.done():
                fut.cancel()
        self._pending.clear()

    # ── frames ───────────────────────────────────────────────────

    def _write_frame(self, typ: int, payload: bytes) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.returncode is not None:
            return
        proc.stdin.write(_HDR.pack(typ, len(payload)))
        if payload:
            proc.stdin.write(payload)

    async def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        stream = proc.stdout
        try:
            while True:
                hdr = await stream.readexactly(_HDR.size)
                typ, length = _HDR.unpack(hdr)
                payload = (await stream.readexactly(length)) if length else b""
                self._dispatch(typ, payload)
        except (asyncio.IncompleteReadError, asyncio.CancelledError):
            return

    def _dispatch(self, typ: int, payload: bytes) -> None:
        if typ == S_READY:
            self._ready = True
            if self._log is not None:
                import time
                self._log("SunSDR DSP worker ready (import %.1f s)",
                          time.monotonic() - self._spawn_t)
        elif typ == S_AUDIO:
            self._backlog = max(0, self._backlog - 1)
            self._ready = True
            if len(payload) >= 4:
                (db,) = struct.unpack_from("<f", payload, 0)
                self.smeter = (None if db != db       # NaN = "no reading yet"
                               else db)
                if self._on_smeter is not None:
                    self._on_smeter(self.smeter)
                pcm = payload[4:]
                if pcm and self._on_audio is not None:
                    self._on_audio(pcm)
        elif typ == S_SPECTRUM and len(payload) >= 4:
            (seq,) = struct.unpack_from("<I", payload, 0)
            fut = self._pending.pop(seq, None)
            if fut is not None and not fut.done():
                fut.set_result(list(payload[4:]))
        elif typ == S_ERROR:
            if self._log is not None:
                self._log("SunSDR DSP worker error: %s",
                          payload.decode("utf-8", "replace"))

    # ── commands ─────────────────────────────────────────────────

    def send_iq(self, raw: bytes) -> bool:
        """Queue one raw 24-bit IQ batch.  Returns False when dropped."""
        if not self._ready:
            # Warm-up: the worker takes ~5 s to import numpy/scipy on the box
            # (Cortex-A53) and announces itself with S_READY.  IQ queued
            # before that sits in the pipe and is replayed seconds late once
            # the worker starts consuming — the latency probe measured 5.5 s
            # of late audio on the first blocks after a restart (2027-01-01).
            # Drop instead; audio starts fresh on the first post-ready batch.
            self.drops += 1
            return False
        if self._backlog >= self.MAX_BACKLOG_BLOCKS:
            self.drops += 1
            return False
        self._backlog += 1
        self._write_frame(W_IQ, raw)
        return True

    def send_mode(self, mode: str) -> None:
        self._write_frame(W_MODE, mode.encode("utf-8"))

    def send_filter(self, lo: float, hi: float) -> None:
        self._write_frame(W_FILTER, struct.pack("<dd", float(lo), float(hi)))

    def send_agc(self, mode: int) -> None:
        self._write_frame(W_AGC, struct.pack("<i", int(mode)))

    def send_nb(self, on: bool) -> None:
        self._write_frame(W_NB, bytes((1 if on else 0,)))

    def send_nb_level(self, level: int) -> None:
        self._write_frame(W_NB_LEVEL, struct.pack("<i", int(level)))

    def send_rate(self, hz: float) -> None:
        self._write_frame(W_RATE, struct.pack("<d", float(hz)))

    def send_if_offset(self, hz: float) -> None:
        self._write_frame(W_IF_OFFSET, struct.pack("<d", float(hz)))

    def send_block(self, samples: int) -> None:
        self._write_frame(W_BLOCK, struct.pack("<i", int(samples)))

    async def request_spectrum(self, bins: int) -> list:
        if not self.alive():
            return [0] * int(bins)
        self._spec_seq = (self._spec_seq + 1) & 0xFFFFFFFF
        seq = self._spec_seq
        fut = asyncio.get_running_loop().create_future()
        self._pending[seq] = fut
        self._write_frame(W_SPEC_REQ, struct.pack("<II", seq, int(bins)))
        try:
            return await asyncio.wait_for(fut, timeout=0.5)
        except asyncio.TimeoutError:
            self._pending.pop(seq, None)
            return [0] * int(bins)


if __name__ == "__main__":
    raise SystemExit(worker_main())
