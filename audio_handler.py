"""
Radio Audio Handler
===================
Captures RX audio from the radio's USB audio device and streams it
via Opus to the browser. Receives TX audio from the browser and plays
it to the radio's USB audio device.

Uses PyAudio for sound card I/O and libopus for compression.

Device sample rate and auto-detect name hints are per-radio parameters
(backend capabilities → AudioHandler(rx_rate=..., tx_rate=...,
name_hints=...)); defaults reproduce the FT-710 behavior exactly
(44.1 kHz device rate with 960↔882 resampling against the 48 kHz Opus
wire rate, FT-710/YAESU name matching).
"""

import asyncio
import logging
import threading
import time
import types
from collections import deque
from typing import Any, Optional, Tuple

import numpy as np

from opus_rx import RxOpusEncoder, AUDIO_TAG_PCM, AUDIO_TAG_OPUS, DEFAULT_BITRATE, RX_RATE
from audio_resample import resample_pcm, StreamingPcmResampler

logger = logging.getLogger("mrrc.audio")

# ── PyAudio ────────────────────────────────────────────────────────────
try:
    import pyaudio
    HAS_PYAUDIO = True
except ImportError:
    HAS_PYAUDIO = False
    # Empty module stub instead of None: keeps ``pyaudio.X`` attribute
    # references valid at import time (the stream-open sites below never
    # touch it unless a real PyAudio context exists — guarded by HAS_PYAUDIO
    # and the per-instance ``self._pa is None`` checks, with try/except in
    # _init_pyaudio as the final net).
    pyaudio = types.ModuleType("pyaudio")
    logger.warning("PyAudio not available — audio disabled. Install: pip install pyaudio")

# Sample-format constant resolved once at import (pyaudio.paInt16 == 8).
PA_FORMAT = getattr(pyaudio, "paInt16", 8)

# ── Audio Config ───────────────────────────────────────────────────────
# Module-level values are the FT-710 defaults; AudioHandler instances may
# override them per radio backend (capabilities.audio_rx_rate/tx_rate —
# e.g. the IC-7300's USB codec runs at 48 kHz end-to-end, needing no
# resampling against the 48 kHz Opus wire rate).
RX_SAMPLE_RATE = 44100       # FT-710 native USB audio rate
RX_CHUNK_MS = 20             # one Opus frame worth of device samples
RX_CHUNK_SIZE = 882          # 20 ms @ 44.1 kHz (= 960 samples after resampling to 48k)
RX_CHANNELS = 1
TX_SAMPLE_RATE = 44100       # FT-710 native USB audio rate
TX_CHANNELS = 1

# Radio-specific USB-audio enumeration names used by the auto-detect name
# tier (FT-710 defaults; backends pass capabilities.audio_name_hints).
# Case-insensitive substring matching.
RADIO_NAME_HINTS = ('ft-710', 'ft710', 'yaesu')

# Generic enumeration names of the FT-710's built-in USB sound card on
# Windows — the exact string varies by driver/OS build ("USB Audio CODEC"
# or "USB Audio Device") and may be localized ("麦克风 (USB Audio Device)")
# or prefixed ("2- USB Audio CODEC"), so match case-insensitive substrings.
# "USB Audio" is the common prefix of both forms.
USB_AUDIO_NAME_HINTS = ('usb audio codec', 'usb audio device')

# Capture/playback endpoints that can never carry the radio's audio: Windows'
# virtual "primary" endpoints (DirectSound's 主声音捕获驱动程序 / 主声音驱动程序)
# and the Realtek loopback ("What U Hear" / 立体声混音).  They look like normal
# entries in the device picker and open fine, so a saved choice among them is
# silent with no error anywhere — the 2026-11-11 field report (bundle
# 20261111-212640-e397, Xiegu G7250) had exactly that: "Configured audio device
# '主声音捕获驱动程序' not found" plus a -9999 open failure, and the operator
# reported "电脑没有接收到电台的声音".
#
# Auto-detection therefore skips them; an explicit choice is honoured but
# warned about, because the operator may be capturing the radio's audio from a
# speaker (a supported-ish workaround we do not want to break silently).
LOOPBACK_NAME_HINTS = (
    '主声音捕获驱动程序', '主声音驱动程序',
    '立体声混音', 'stereo mix', 'what u hear', 'primary sound',
)


def is_loopback_device_name(name) -> bool:
    """True when a PortAudio device is a computer loopback, not a radio codec."""
    low = str(name or '').lower()
    return any(hint in low for hint in LOOPBACK_NAME_HINTS)

# ── TX jitter-buffer config ────────────────────────────────────────────
# The browser delivers one 20 ms Opus frame per ~20 ms over WebSocket, but
# network jitter (especially mobile/Wi-Fi power-save) makes arrivals bursty.
# Pre-buffering cushions the DAC before the first write (prevents underrun
# clicks at PTT key-up); the hard cap bounds accumulated latency by dropping
# the oldest queued frame.  Linear-interp resampling at the exact 160:147
# ratio keeps 960→882 frame boundaries phase-continuous, so no per-frame
# state is needed in the resampler itself.
TX_FRAME_MS = 20
TX_PREBUFFER_MS = 60          # ~3 frames cushion before playback starts
TX_MAX_BUFFER_MS = 400        # drop oldest beyond this (~20 frames)
TX_DRAIN_MS = 50              # bounded drain on PTT release (word-tail flush)
RX_REOPEN_SETTLE_S = 0.02     # RX capture close→reopen settle; stop_tx already
                              # sleeps 20 ms, so 50 ms here doubled the dead air
#: Minimum gap between two automatic PortAudio re-inits triggered by the
#: missing-device recovery path (``start_tx`` / ``maybe_recover_audio``).
#: A radio whose USB is unplugged must not turn into a Pa_Initialize storm.
RECOVER_REINIT_MIN_GAP_S = 5.0
TX_PREBUFFER_BYTES = TX_SAMPLE_RATE * TX_CHANNELS * 2 * TX_PREBUFFER_MS // 1000
TX_MAX_BUFFER_BYTES = TX_SAMPLE_RATE * TX_CHANNELS * 2 * TX_MAX_BUFFER_MS // 1000


class AudioHandler:
    """Captures RX audio from sound card and encodes via Opus.
    Receives TX audio (decoded PCM) and plays to sound card."""

    # Class-level defaults: test-built instances skip __init__ but the TX
    # diagnostics counters must still exist for feed/write/tx_stats.
    _tx_written = 0
    _tx_write_err = 0
    _tx_peak = 0
    _tx_queue_drops = 0

    # Class-level FT-710 audio defaults: instances built via __new__
    # (tests) without __init__ must behave exactly like a default FT-710
    # handler. __init__ overwrites these per instance from the backend
    # capabilities.
    _rx_dev_rate = RX_SAMPLE_RATE    # device-side RX sample rate
    _tx_dev_rate = TX_SAMPLE_RATE    # device-side TX sample rate
    _rx_chunk = RX_CHUNK_SIZE        # 20 ms of device samples (RX)
    _tx_chunk = RX_CHUNK_SIZE        # 20 ms of device samples (TX buffer)
    _radio_hints = RADIO_NAME_HINTS  # tier-2 device-name substrings
    # (index, name) of the last RX device that opened successfully. The
    # TX→RX reopen reuses it instead of re-scanning the whole PortAudio
    # device list; start_rx falls back to _find_rx_device when the hint is
    # stale (USB re-enumeration renamed or re-indexed the codec).
    _rx_dev_hint: Optional[Tuple[int, str]] = None

    # Streaming SRC for a non-48 kHz TX input (the negotiated PCM16 profile) is
    # created lazily in feed_tx_audio and keyed by (input_rate, device_rate);
    # start_tx/stop_tx drop it so filter tails never leak across keyings.  No
    # class-level default on purpose: an instance that skipped __init__ must
    # fail loudly rather than share one bridge between handlers.

    def __init__(self,
                 rx_device_index: Optional[int] = None,
                 tx_device_index: Optional[int] = None,
                 rx_rate: int = RX_SAMPLE_RATE,
                 tx_rate: int = TX_SAMPLE_RATE,
                 name_hints=RADIO_NAME_HINTS):
        self.rx_device = rx_device_index
        self.tx_device = tx_device_index
        # Per-radio audio parameters (from backend capabilities). When the
        # device rate equals the 48 kHz Opus wire rate (RX_RATE), the
        # resample step is skipped entirely (e.g. IC-7300: 48k end-to-end).
        self._rx_dev_rate = rx_rate
        self._tx_dev_rate = tx_rate
        self._rx_chunk = rx_rate * RX_CHUNK_MS // 1000
        self._tx_chunk = tx_rate * RX_CHUNK_MS // 1000
        # Radio-specific name hints form the tier-2 name match; the generic
        # USB_AUDIO_NAME_HINTS stay a separate tier (with full-duplex
        # preference), so strip them here if a backend included them.
        self._radio_hints = tuple(
            h.lower() for h in name_hints
            if h.lower() not in USB_AUDIO_NAME_HINTS
        )
        # Typed as Any: the real types (pyaudio.PyAudio / pyaudio.Stream)
        # come from an optional dependency that may be absent at analysis
        # time (pyaudio falls back to an empty module stub above).
        self._pa: Optional[Any] = None        # pyaudio.PyAudio when audio available
        self._rx_stream: Optional[Any] = None  # pyaudio.Stream while RX capturing
        self._tx_stream: Optional[Any] = None  # pyaudio.Stream while TX playing
        self._rx_running = False
        self._tx_queue: deque = deque()  # Queue of int16 PCM bytes to play
        # TX playback state — guarded by _tx_lock so the drain loop (worker
        # thread), feed_tx_audio (event-loop thread) and stop_tx (worker
        # thread) never race on the stream handle or queue. _tx_write_lock
        # serializes actual stream.write() calls so the drain loop and a
        # graceful stop_tx never write the same PortAudio stream concurrently
        # (PortAudio blocking I/O is not thread-safe per stream).
        self._tx_lock = threading.Lock()
        self._tx_write_lock = threading.Lock()
        self._tx_queued_bytes = 0
        self._tx_primed = False
        # TX session diagnostics — reset in start_tx, read via tx_stats()
        # after stop_tx. Lets the server log exactly which link of the TX
        # chain carried audio (fed → queued → written → peak).
        self._tx_written = 0
        self._tx_write_err = 0
        self._tx_peak = 0
        self._tx_queue_drops = 0
        # When the last frame actually reached the device (monotonic).  A drop
        # is either a *burst* (frames arrive faster than they are written while
        # the drain is healthy) or a *stall* (the drain loop has not run for
        # hundreds of ms); this timestamp is what tells the two apart.
        self._tx_last_write_at = 0.0

        # RX silence watchdog state: bit-exact zero chunks mean the radio's
        # USB audio is muted/wedged — a quiet band is never this silent.
        self._rx_zero_since: Optional[float] = None
        self._rx_last_peak = 0

        # Opus encoder for RX audio
        self.opus_enabled = True
        self.opus_encoder: Optional[RxOpusEncoder] = None
        try:
            self.opus_encoder = RxOpusEncoder(bitrate=DEFAULT_BITRATE)
        except Exception as e:
            logger.warning("Opus encoder unavailable, RX stays on Int16 PCM: %s", e)
            self.opus_enabled = False

        if HAS_PYAUDIO:
            self._init_pyaudio()

    def _device_summary(
        self,
        device_index: int,
        actual_rate: int,
        channels: int,
    ) -> str:
        """Describe the selected PortAudio device and its actual stream format."""
        pa = self._pa
        if pa is None:
            return (
                f"[{device_index}] unknown (host=unknown, default=0Hz, "
                f"actual={actual_rate}Hz, channels={channels})"
            )
        info = pa.get_device_info_by_index(device_index)
        host_name = "unknown"
        try:
            host_index = int(info["hostApi"])
            host_info = pa.get_host_api_info_by_index(host_index)
            host_name = str(host_info.get("name") or "unknown")
        except Exception:
            pass
        default_rate = int(float(info.get("defaultSampleRate", 0)))
        return (
            f"[{device_index}] {info.get('name', '')} "
            f"(host={host_name}, default={default_rate}Hz, "
            f"actual={actual_rate}Hz, channels={channels})"
        )

    def _init_pyaudio(self):
        """Initialize PyAudio and list available devices."""
        try:
            pa = pyaudio.PyAudio()
            self._pa = pa
            logger.info("PyAudio initialized. Available devices:")
            for i in range(pa.get_device_count()):
                info = pa.get_device_info_by_index(i)
                host_name = "unknown"
                try:
                    host_index = int(info["hostApi"])
                    host_info = pa.get_host_api_info_by_index(host_index)
                    host_name = str(host_info.get("name") or "unknown")
                except Exception:
                    pass
                logger.info(
                    "  [%d] %s (host=%s, in=%d, out=%d, default=%dHz)",
                    i, info['name'], host_name,
                    info.get('maxInputChannels', 0),
                    info.get('maxOutputChannels', 0),
                    int(info.get('defaultSampleRate', 0)),
                )
        except Exception as e:
            logger.error("PyAudio init failed: %s", e)
            self._pa = None

    def _stream_lock(self):
        """Lifecycle lock guarding ``_pa`` / ``_rx_stream`` / ``_tx_stream``.

        Created lazily: tests and subclasses build the handler with
        ``__new__`` and only set the attributes they exercise, so this lock
        cannot be assumed to exist yet.
        """
        lock = getattr(self, "_pa_stream_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._pa_stream_lock = lock
        return lock

    def _close_streams_locked(self) -> None:
        """Close both PortAudio streams (caller holds ``_stream_lock()``)."""
        for attr in ("_rx_stream", "_tx_stream"):
            stream = getattr(self, attr, None)
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
                setattr(self, attr, None)

    def _reinit_pyaudio(self):
        """Tear down and re-create the PortAudio context.

        A USB re-enumeration — e.g. every radio power-off/on, where the
        FT-710's whole USB hub (sound card included) drops and re-enumerates
        — invalidates the CoreAudio device IDs cached inside PortAudio at
        Pa_Initialize time.  Every subsequent stream open then fails with
        -9999 (paUnanticipatedHostError) until PortAudio is re-initialized.
        Device indices are NOT stable across re-enumeration, so callers
        must re-run _find_*_device afterwards.

        PortAudio must never be terminated while one of its streams is still
        open: the RX reader runs on the event-loop thread and would read from
        a stream whose backing context has been freed — a native access
        violation, which kills the process with no Python traceback and
        leaves a keyed radio with nobody left to send TX0 (field report
        2026-10-16, bundle 20261016-230940-40c1).  Both streams are closed
        first, under the lifecycle lock; ``_rx_running`` deliberately stays
        True so the capture-stall watchdog in ``_audio_rx_loop`` rebuilds RX
        on the fresh context.
        """
        with self._stream_lock():
            self._close_streams_locked()
            try:
                if self._pa is not None:
                    self._pa.terminate()
            except Exception:
                pass
            self._pa = None
            # Building the replacement context stays inside the lock as well:
            # the open path now holds it, so nobody can observe a half-built
            # handler (``_pa is None`` with a fresh stream index) and drive
            # PortAudio through it.
            self._init_pyaudio()

    def _has_audio_device(self) -> bool:
        """True when the current PortAudio context enumerates any device."""
        pa = self._pa
        if pa is None:
            return False
        try:
            return pa.get_device_count() > 0
        except Exception:
            return False

    def _device_index_valid(self, index, need_input: bool = False,
                            need_output: bool = False) -> bool:
        """True when ``index`` still exists (and suits the direction) after a
        PortAudio re-init.  A vanished USB sound card must never be opened by
        its stale index — ``pa.open(input_device_index=0)`` on a context with
        zero devices SEGV'd the box on 2026-12-14 19:21:35 (status=11)."""
        pa = self._pa
        if pa is None or index is None:
            return False
        try:
            if not (0 <= int(index) < pa.get_device_count()):
                return False
            info = pa.get_device_info_by_index(int(index))
        except Exception:
            return False
        if need_input and info.get("maxInputChannels", 0) <= 0:
            return False
        if need_output and info.get("maxOutputChannels", 0) <= 0:
            return False
        return True

    def _reinit_pyaudio_throttled(self,
                                  min_gap: float = RECOVER_REINIT_MIN_GAP_S) -> bool:
        """``_reinit_pyaudio`` at most once per ``min_gap`` seconds.

        The missing-device retry runs from ``start_tx`` (every PTT while the
        sound card is gone) and from the RX loop's recovery tick — both must
        be cheap when the device stays absent.
        """
        now = time.monotonic()
        last = getattr(self, "_recover_reinit_at", 0.0)
        if last and now - last < min_gap:
            return False
        self._recover_reinit_at = now
        self._reinit_pyaudio()
        return True

    def maybe_recover_audio(self) -> bool:
        """Recovery entry point for a downed RX (device missing / re-enum).

        Called off the event loop from the RX loop while ``_rx_running`` is
        False.  PortAudio enumerates devices only at Pa_Initialize time: a
        server that came up while the FT-710's USB hub was down had an empty
        device table forever and unkeyed every PTT ("No audio output device
        found for TX", 2026-12-14, bundle 20261214-201622-835d) until a
        manual restart.  Re-initialise (throttled) when no device is present,
        then start RX if one is.

        Returns True when RX is (now) running.
        """
        if self._rx_running:
            return True
        if not self._has_audio_device():
            self._reinit_pyaudio_throttled()
        if not self._has_audio_device():
            return False
        ok = self.start_rx()
        if ok:
            logger.info("Audio device recovered after USB re-enumeration — RX capture restarted")
        return ok

    # ── RX: Capture from sound card → Opus frames ──────────────────

    def _host_api_name(self, info: dict) -> str:
        """Host-API name for a device info dict ('' when unavailable)."""
        pa = self._pa
        if pa is None:
            return ''
        try:
            api = pa.get_host_api_info_by_index(info.get('hostApi'))
            return str(api.get('name', ''))
        except Exception:
            return ''

    @staticmethod
    def _prefer_non_wdmks(matches, api_index: int = 2):
        """Stable-sort host-API duplicates so non-WDM-KS entries come first.

        ``matches`` tuples carry the host-API name at ``api_index``
        (2 for the configured-name tier, 3 for the codec tier, which also
        carries a duplex flag).

        WDM-KS is an exclusive-mode kernel stream; on several Windows rigs
        opening the radio codec through it fails with -9999 while the MME/
        DirectSound/WASAPI duplicates of the same hardware open fine
        (field log 2026-09-10: 6× identical TX-open failures on the WDM-KS
        entry, every PTT). Same physical hardware, so the swap is safe.
        """
        return sorted(
            matches, key=lambda m: "wdm-ks" in str(m[api_index]).lower())

    def _find_rx_device(self, exclude: Optional[set] = None) -> Optional[int]:
        """Find a suitable input device.

        ``exclude`` lists device indices that just failed to open; every
        tier skips them so the PortAudio re-init retry resolves a
        different host-API duplicate instead of the same broken entry.

        Priority:
        1. Explicit device index/name from config (env MRRC_AUDIO_RX_DEVICE)
        2. Name match: radio-specific hints (self._radio_hints, from the
           backend capabilities — FT-710 default: "FT-710"/"FT710"/"YAESU")
        3. Name match: USB_AUDIO_NAME_HINTS — the radio's built-in USB
           sound card enumerates under a generic name on Windows ("USB
           Audio CODEC" or "USB Audio Device", no "FT-710" in it);
           localized Windows wraps it ("麦克风 (USB Audio Device)") and
           PortAudio may prefix it ("2- USB Audio CODEC")
        4. FT-710 heuristics: single input channel (in=1) — FT-710 USB audio
           has one mono RX input, unlike stereo USB mics (in=2)
        5. Fallback: first device with any input channels

        Tiers 2-5 never return a loopback endpoint (LOOPBACK_NAME_HINTS):
        Windows' virtual "primary" inputs and Realtek's 立体声混音 open fine
        but carry no radio audio, so choosing one is a silently silent RX
        (2026-11-11 field report).  Tier 1 honours an explicit choice and
        warns instead — the operator may be capturing from a speaker.
        """
        if self.rx_device is not None:
            return self.rx_device
        if self._pa is None:
            return None

        from config import AUDIO_RX_DEVICE
        if AUDIO_RX_DEVICE and is_loopback_device_name(AUDIO_RX_DEVICE):
            logger.warning(
                "MRRC_AUDIO_RX_DEVICE='%s' is a computer loopback/virtual input, "
                "not the radio's sound card — RX will carry no radio audio. "
                "Pick the radio's USB audio input (e.g. '麦克风 (USB Audio Device)') "
                "or leave the field empty for auto-detect.", AUDIO_RX_DEVICE)
        if AUDIO_RX_DEVICE:
            # Try as integer index first
            try:
                idx = int(AUDIO_RX_DEVICE)
                if exclude and idx in exclude:
                    pass  # this exact index just failed — fall to the name tier
                elif 0 <= idx < self._pa.get_device_count():
                    info = self._pa.get_device_info_by_index(idx)
                    if info.get('maxInputChannels', 0) > 0:
                        logger.info("Using configured audio input: [%d] %s", idx, info.get('name', ''))
                        return idx
                    logger.warning("Configured device [%d] has no input channels", idx)
            except ValueError:
                pass
            # Try as name substring. The connection dialog can save a name
            # that only matches ONE host-API duplicate of the codec (the
            # MME entry carries an invisible trailing space: "USB Audio
            # CODEC )"), so collect ALL matches: when several host APIs
            # enumerate the same hardware, prefer a non-WDM-KS entry — its
            # open() fails with -9999 on affected Windows rigs while the
            # duplicates of the same device work (V2.33 field log).
            all_matches = []  # (index, name, host_api) — before exclude
            for i in range(self._pa.get_device_count()):
                info = self._pa.get_device_info_by_index(i)
                if info.get('maxInputChannels', 0) > 0 \
                        and AUDIO_RX_DEVICE.lower() in info.get('name', '').lower():
                    all_matches.append((i, info.get('name', ''), self._host_api_name(info)))
            matches = [m for m in all_matches if not exclude or m[0] not in exclude]
            if matches:
                matches = self._prefer_non_wdmks(matches)
                idx, name, api = matches[0]
                logger.info("Found configured audio input: [%d] %s (host=%s)", idx, name, api)
                if len(matches) > 1:
                    logger.info(
                        "  Other matches for '%s': %s", AUDIO_RX_DEVICE,
                        ', '.join(f"[{i}] {n} ({a})" for i, n, a in matches[1:]))
                return idx
            # Two different failures used to share one message.  A name that
            # exists but whose only entries just failed to open (the -9999
            # retry path, V2.33) is NOT a missing device: saying "not found"
            # sent the 2026-11-11 bundle's operator looking for a device that
            # was in the list all along.
            if all_matches:
                logger.warning(
                    "Configured audio device '%s' matched %s, which just failed to "
                    "open — trying another host-API duplicate, then auto-detect",
                    AUDIO_RX_DEVICE,
                    ', '.join(f"[{i}] {n} ({a})" for i, n, a in all_matches))
            else:
                logger.warning(
                    "Configured audio device '%s' not found on this computer — "
                    "falling back to auto-detect", AUDIO_RX_DEVICE)

        # Try to find a device by radio-specific name hints
        # (case-insensitive substring; FT-710 default: FT-710/FT710/YAESU)
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            if info.get('maxInputChannels', 0) > 0:
                name = info.get('name', '')
                if is_loopback_device_name(name):
                    continue
                if any(h in name.lower() for h in self._radio_hints):
                    logger.info("Found radio audio input: [%d] %s", i, name)
                    return i

        # The FT-710's built-in USB sound card enumerates on Windows under a
        # generic name (USB_AUDIO_NAME_HINTS). The same physical device
        # usually appears once per host API (MME/DirectSound/WASAPI); every
        # entry opens the same hardware, so the first match is safe. When
        # several *distinct* codec devices exist (e.g. an external digimode
        # interface), warn and let the operator lock the choice via
        # MRRC_AUDIO_RX_DEVICE.
        codec_matches = []  # (index, name, has_output, host_api)
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            if info.get('maxInputChannels', 0) > 0:
                name = info.get('name', '')
                if is_loopback_device_name(name):
                    continue
                if any(h in name.lower() for h in USB_AUDIO_NAME_HINTS):
                    codec_matches.append(
                        (i, name, info.get('maxOutputChannels', 0) > 0,
                         self._host_api_name(info)))
        if codec_matches:
            # When several distinct codec devices exist, prefer the
            # full-duplex one: the FT-710 USB sound card exposes both input
            # and output, while a codec-named interloper (headset/interface)
            # is often input-only. First-index ordering would otherwise route
            # RX to the wrong device. Same-hardware duplicates across host
            # APIs share duplex-ness; among equals, non-WDM-KS entries win
            # (the WDM-KS twin can fail to open with -9999, V2.33).
            full_duplex = [m for m in codec_matches if m[2]]
            idx, name, _, api = self._prefer_non_wdmks(
                full_duplex or codec_matches, api_index=3)[0]
            logger.info("Using radio USB audio input: [%d] %s (host=%s)", idx, name, api)
            if len(codec_matches) > 1:
                logger.warning(
                    "Multiple USB audio inputs: %s — using [%d]. If RX "
                    "picks the wrong one, set MRRC_AUDIO_RX_DEVICE to the index "
                    "from the startup device list.",
                    ', '.join(f"[{i}] {n}" for i, n, _, _ in codec_matches), idx)
            return idx

        # Heuristic: FT-710 USB audio has exactly 1 input channel (mono RX)
        # Most other "USB Audio CODEC" devices have 2 (stereo). Prefer mono.
        mono_candidates = []
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            channels = info.get('maxInputChannels', 0)
            if channels == 1 and not is_loopback_device_name(info.get('name', '')):
                mono_candidates.append((i, info.get('name', '')))
        if mono_candidates:
            idx, name = mono_candidates[0]
            logger.info("Using mono audio input (likely radio): [%d] %s", idx, name)
            if len(mono_candidates) > 1:
                logger.info("  Other mono candidates: %s",
                            ', '.join(f"[{i}] {n}" for i, n in mono_candidates[1:]))
            return idx

        # Fallback: first device with input channels
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            if info.get('maxInputChannels', 0) > 0:
                name = info.get('name', '')
                if is_loopback_device_name(name):
                    continue
                logger.info("Using default audio input: [%d] %s", i, name)
                return i
        return None

    def _rx_buffer_frames(self) -> int:
        """``frames_per_buffer`` for the capture stream.

        Never smaller than one read chunk (``read_rx_chunk``'s gate) and never
        smaller than the device's own period.  ``config.RX_HOST_BUFFER_MS``
        explains why the Linux images ask for a deeper host buffer than the
        desktops: with one 20 ms period of slack an overflowing capture goes
        silent *and stays silent* on the box's ALSA/xhci path (W103D,
        2026-10-11), while CoreAudio/WASAPI absorb the same jitter.
        """
        from config import RX_HOST_BUFFER_MS
        return max(self._rx_chunk,
                   self._rx_dev_rate * int(RX_HOST_BUFFER_MS) // 1000)

    def start_rx(self) -> bool:
        """Start capturing RX audio from the sound card.

        Runs end to end under the lifecycle lock: every branch below reads
        ``self._pa`` and the last one calls ``Pa_OpenStream``.  ``_reinit_pyaudio()``
        runs on a worker thread and terminates that context — opening a stream on
        a terminated context is a native access violation, not a Python exception
        (field 2026-11-29, box 192.168.1.217: the radio's USB hub dropped, the RX
        stall watchdog's ``restart_rx()`` and the open-failure path met, and
        systemd recorded ``status=11/SEGV`` with no traceback).

        ``read_rx_chunk()`` takes the same lock non-blockingly, so a read tick
        during a rebuild returns None instead of touching a stream being closed
        underneath it.
        """
        with self._stream_lock():
            return self._start_rx_locked()

    def _start_rx_locked(self) -> bool:
        """Body of :meth:`start_rx`; the caller holds ``_stream_lock()``."""
        if self._rx_running:
            return True
        if self._pa is None:
            logger.warning("PyAudio not available — cannot start RX")
            return False

        dev: Optional[int] = None
        hint = self._rx_dev_hint
        if hint is not None:
            # Fast path: reuse the device proven by the last successful
            # open.  _find_rx_device re-scans the whole device list (up to
            # 4 name/heuristic tiers) and is a large slice of the measured
            # ~270 ms TX→RX reopen.  Name + input-channel check rejects a
            # stale hint (USB re-enumeration) → full scan fallback.
            try:
                info = self._pa.get_device_info_by_index(hint[0])
                if (info.get('maxInputChannels', 0) > 0
                        and info.get('name') == hint[1]):
                    dev = hint[0]
            except Exception:
                dev = None
        if dev is None:
            dev = self._find_rx_device()
        if dev is None:
            logger.warning("No audio input device found")
            return False

        excluded: set = set()
        for reinit_round in range(2):
            try:
                self._rx_stream = self._pa.open(
                    format=PA_FORMAT,
                    channels=RX_CHANNELS,
                    rate=self._rx_dev_rate,
                    input=True,
                    input_device_index=dev,
                    frames_per_buffer=self._rx_buffer_frames(),
                    stream_callback=None,  # We'll read in the asyncio loop
                )
                self._rx_running = True
                # Remember where the codec lives so the next TX→RX reopen
                # skips the device-list rescan.
                self._rx_dev_hint = (
                    dev, self._pa.get_device_info_by_index(dev).get('name', ''))
                summary = self._device_summary(
                    dev, actual_rate=self._rx_dev_rate, channels=RX_CHANNELS
                )
                logger.info(
                    "RX audio started: %s (%s)",
                    summary,
                    "native 48k Opus rate" if self._rx_dev_rate == RX_RATE
                    else "resampled to 48k for Opus",
                )
                return True
            except Exception as e:
                if reinit_round == 0:
                    # A USB re-enumeration (radio power cycle) invalidates
                    # the device IDs PortAudio cached at Pa_Initialize time;
                    # every open then fails (macOS: -9999) until re-init.
                    logger.warning("RX open failed (%s) — re-initializing PortAudio", e)
                    excluded.add(dev)
                    self._reinit_pyaudio()
                    if self._pa is None:
                        break
                    # Prefer a different host-API duplicate of the codec
                    # (V2.33: the WDM-KS twin of a working MME entry fails
                    # with -9999 on some Windows rigs); if none exists, keep
                    # the original index only when it is STILL IN the fresh
                    # device table.
                    found = self._find_rx_device(exclude=excluded)
                    if found is not None:
                        dev = found
                    elif self._device_index_valid(dev, need_input=True):
                        logger.info("RX retry keeps device [%d] (no other candidate)", dev)
                    else:
                        # The device that failed to open is gone from the
                        # fresh enumeration — typically the FT-710's whole
                        # USB hub dropped (audio + CAT + FT4222) and PortAudio
                        # came back with zero devices.  Opening the stale
                        # index is what SEGV'd the box on 2026-12-14 19:21:35
                        # (status=11).  Stay down; the RX loop's recovery
                        # tick restarts RX once a device is enumerated.
                        logger.warning(
                            "Audio device [%d] is gone after PortAudio re-init "
                            "(no audio device present?) — RX stays down until "
                            "a device appears", dev)
                        return False
                else:
                    logger.error("Failed to start RX audio: %s", e)
        return False

    def stop_rx(self):
        """Stop RX audio capture.

        Closing the stream under the lifecycle lock is what keeps a
        concurrent ``read_rx_chunk()`` (event-loop thread) from reading a
        handle this call is closing underneath it.
        """
        self._rx_running = False
        with self._stream_lock():
            stream = self._rx_stream
            self._rx_stream = None
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass

    def restart_rx(self):
        """Close and reopen the RX capture stream after TX→RX.

        Some USB audio stacks do not recover a long-lived capture stream
        cleanly after a playback stream was opened on the same radio codec:
        the stream remains open and error-free but can deliver silence or
        low-bandwidth/attenuated frames.  Reopening the capture stream after
        every TX→RX transition gives PortAudio/CoreAudio/MME a fresh input
        path.  Blocks on PyAudio calls — run via asyncio.to_thread.
        """
        if self._pa is None or not self._rx_running:
            return
        logger.info("RX audio: reopening capture stream after TX")
        try:
            self.stop_rx()
        except Exception:
            pass
        time.sleep(RX_REOPEN_SETTLE_S)
        if not self.start_rx():
            logger.warning("RX audio restart failed — capture stays down")

    def read_rx_chunk(self) -> Optional[bytes]:
        """Read one chunk of int16 PCM audio from the RX stream.
        Non-blocking — uses get_read_available() to check before read.
        Returns None if not enough data is available.

        The lifecycle lock is taken with a NON-blocking acquire: while a
        PortAudio re-init / stream rebuild holds it, this tick simply has no
        stream to read and returns None, instead of blocking the event loop
        or touching a stream that is being closed underneath it.
        """
        if not self._rx_running:
            return None
        lock = self._stream_lock()
        if not lock.acquire(blocking=False):
            return None
        try:
            stream = self._rx_stream
            if stream is None:
                return None
            try:
                # Use get_read_available to check, then read what's there
                count = stream.get_read_available()
                if count >= self._rx_chunk:
                    # Read one chunk's worth, or at most 4 chunks to prevent lag
                    # One block per call.  Handing over up to four blocks
                    # (80 ms) made the *frame* granularity whatever the device
                    # buffer happened to hold, even after the loop's pacing was
                    # fixed: measured 2026-11-29, a 90 s PCM48 session arrived
                    # as 898 frames of 100 ms instead of 4500 of 20 ms.  The
                    # catch-up a late tick needs is expressed in blocks by
                    # server._drain_rx_chunks(budget_s=...), which calls this
                    # repeatedly — so the caller decides, not the device.
                    to_read = min(count, self._rx_chunk)
                    data = stream.read(to_read, exception_on_overflow=False)
                    if data and len(data) >= 2:
                        # Device already at the 48 kHz Opus wire rate (IC-7300):
                        # passthrough, no resampling needed.
                        if self._rx_dev_rate == RX_RATE:
                            return data
                        return resample_pcm(data, self._rx_dev_rate, RX_RATE)
            except OSError as e:
                if "Stream not open" in str(e) or "No such device" in str(e):
                    logger.warning("RX stream lost — attempting restart")
                    self._rx_running = False
                    try: self.stop_rx()
                    except Exception: pass
                    time.sleep(0.5)
                    self.start_rx()
                else:
                    logger.debug("RX read error: %s", e)
            except Exception as e:
                logger.debug("RX read error: %s", e)
            return None
        finally:
            lock.release()

    def note_rx_chunk(self, pcm: Optional[bytes]):
        """Feed the RX-silence watchdog: record the chunk peak and the start
        of any continuous all-zero run. Called by _audio_rx_loop in server.py.
        Bit-exact zeros mean the radio's USB audio is muted/wedged — even a
        quiet band produces converter noise, never a perfect zero stream."""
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
        """Seconds of continuous bit-exact-zero RX audio (0.0 = not silent)."""
        if self._rx_zero_since is None:
            return 0.0
        return time.monotonic() - self._rx_zero_since

    def encode_rx_audio(self, pcm: bytes) -> list[bytes]:
        """Encode RX PCM audio into tagged WebSocket frames.
        Returns list of bytes, each prefixed with codec tag byte."""
        if len(pcm) < 64:
            return []

        frames: list[bytes] = []
        if self.opus_enabled and self.opus_encoder is not None:
            try:
                for pkt in self.opus_encoder.push(pcm):
                    frames.append(bytes([AUDIO_TAG_OPUS]) + pkt)
            except Exception as e:
                logger.warning("Opus encode failed, sending PCM: %s", e)
                frames = [bytes([AUDIO_TAG_PCM]) + pcm]
        else:
            frames = [bytes([AUDIO_TAG_PCM]) + pcm]
        return frames

    # ── TX: Receive from browser → play to sound card ───────────────

    def _find_tx_device(self, exclude: Optional[set] = None) -> Optional[int]:
        """Find a suitable output device.

        ``exclude`` lists device indices that just failed to open; every
        tier skips them (see _find_rx_device, V2.33).

        Priority:
        1. Explicit device from config (env MRRC_AUDIO_TX_DEVICE)
        2. Name match: radio-specific hints (self._radio_hints, from the
           backend capabilities — FT-710 default: "FT-710"/"FT710"/"YAESU")
        3. Name match: USB_AUDIO_NAME_HINTS — the radio's built-in USB
           sound card enumerates under a generic name on Windows ("USB
           Audio CODEC" or "USB Audio Device")
        4. Heuristic: device with both input AND output (full-duplex USB audio)
        5. Fallback: system default output

        Tiers 2-5 never return a loopback endpoint (LOOPBACK_NAME_HINTS):
        Windows' "主声音驱动程序" and Realtek's 立体声混音 open fine but
        carry no TX audio, so the radio would be keyed with silence.
        """
        if self.tx_device is not None:
            return self.tx_device
        if self._pa is None:
            return None

        from config import AUDIO_TX_DEVICE
        if AUDIO_TX_DEVICE and is_loopback_device_name(AUDIO_TX_DEVICE):
            logger.warning(
                "MRRC_AUDIO_TX_DEVICE='%s' is a computer loopback/virtual output, "
                "not the radio's sound card — TX would be silent. Pick the radio's "
                "USB audio output (e.g. '扬声器 (USB Audio Device)') or leave the "
                "field empty for auto-detect.", AUDIO_TX_DEVICE)
        if AUDIO_TX_DEVICE:
            # An integer means "that exact PortAudio index"; anything else is
            # a name substring handled below.  Kept as one explicit parse so
            # the name branch is not reached by catching ValueError from a
            # multi-statement block.
            configured_index = None
            try:
                configured_index = int(AUDIO_TX_DEVICE)
            except ValueError:
                configured_index = None
            if configured_index is not None:
                idx = configured_index
                if exclude and idx in exclude:
                    pass  # this exact index just failed — fall to the name tier
                elif 0 <= idx < self._pa.get_device_count():
                    info = self._pa.get_device_info_by_index(idx)
                    if info.get('maxOutputChannels', 0) > 0:
                        logger.info("Using configured audio output: [%d] %s", idx, info.get('name', ''))
                        return idx
            else:
                # Collect ALL name matches and prefer a non-WDM-KS host-API
                # duplicate (see _find_rx_device, V2.33 field log).
                matches = []  # (index, name, host_api)
                for i in range(self._pa.get_device_count()):
                    info = self._pa.get_device_info_by_index(i)
                    if info.get('maxOutputChannels', 0) > 0 \
                            and AUDIO_TX_DEVICE.lower() in info.get('name', '').lower():
                        matches.append((i, info.get('name', ''), self._host_api_name(info)))
                matches = [m for m in matches if not exclude or m[0] not in exclude]
                if matches:
                    matches = self._prefer_non_wdmks(matches)
                    idx, name, api = matches[0]
                    logger.info("Found configured audio output: [%d] %s (host=%s)", idx, name, api)
                    if len(matches) > 1:
                        logger.info(
                            "  Other matches for '%s': %s", AUDIO_TX_DEVICE,
                            ', '.join(f"[{i}] {n} ({a})" for i, n, a in matches[1:]))
                    return idx

        # Try radio USB audio output by radio-specific name hints
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            if info.get('maxOutputChannels', 0) > 0:
                name = info.get('name', '')
                if is_loopback_device_name(name):
                    continue
                if any(h in name.lower() for h in self._radio_hints):
                    logger.info("Found radio audio output: [%d] %s", i, name)
                    return i

        # The FT-710's built-in USB sound card enumerates on Windows under a
        # generic name (USB_AUDIO_NAME_HINTS; see _find_rx_device). Prefer
        # it over the full-duplex heuristic, which can grab a random sound
        # card and pipe TX modulation to the PC speakers instead of the radio.
        codec_matches = []  # (index, name, has_input, host_api)
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            if info.get('maxOutputChannels', 0) > 0:
                name = info.get('name', '')
                if is_loopback_device_name(name):
                    continue
                if any(h in name.lower() for h in USB_AUDIO_NAME_HINTS):
                    codec_matches.append(
                        (i, name, info.get('maxInputChannels', 0) > 0,
                         self._host_api_name(info)))
        if codec_matches:
            # When several distinct codec devices exist, prefer the
            # full-duplex one: the FT-710 USB sound card exposes both input
            # and output, while a codec-named interloper (headset/interface)
            # is often output-only. First-index ordering would otherwise send
            # TX modulation to the wrong device. Same-hardware duplicates
            # across host APIs share duplex-ness; among equals, non-WDM-KS
            # entries win (the WDM-KS twin can fail with -9999, V2.33).
            full_duplex = [m for m in codec_matches if m[2]]
            idx, name, _, api = self._prefer_non_wdmks(
                full_duplex or codec_matches, api_index=3)[0]
            logger.info("Using radio USB audio output: [%d] %s (host=%s)", idx, name, api)
            if len(codec_matches) > 1:
                logger.warning(
                    "Multiple USB audio outputs: %s — using [%d]. If TX "
                    "plays through the wrong device, set MRRC_AUDIO_TX_DEVICE "
                    "to the index from the startup device list.",
                    ', '.join(f"[{i}] {n}" for i, n, _, _ in codec_matches), idx)
            return idx

        # Heuristic: prefer a device that has BOTH input and output
        # (full-duplex USB audio like FT-710)
        for i in range(self._pa.get_device_count()):
            if exclude and i in exclude:
                continue
            info = self._pa.get_device_info_by_index(i)
            if info.get('maxOutputChannels', 0) > 0 and info.get('maxInputChannels', 0) > 0 \
                    and not is_loopback_device_name(info.get('name', '')):
                logger.info("Using full-duplex audio output: [%d] %s", i, info.get('name', ''))
                return i

        # Fallback: system default output
        try:
            default = self._pa.get_default_output_device_info()
            if default and not (exclude and default.get('index') in exclude) \
                    and not is_loopback_device_name(default.get('name', '')):
                logger.info("Using default audio output: [%d] %s",
                           default.get('index'), default.get('name', ''))
                return default.get('index')
        except Exception:
            pass
        return None

    def start_tx(self) -> bool:
        """Start TX audio playback stream.

        On macOS CoreAudio, opening a second half-duplex stream on the same
        USB Audio Device that already has an RX input stream can fail with
        kAudioUnitErr_InvalidPropertyValue (-10851).  We retry up to
        START_TX_RETRIES times with a staggered back-off between attempts.

        Idempotent: if a TX stream is already active, returns True
        immediately without clearing the queue or re-opening the device,
        so duplicate PTT commands never discard in-flight voice audio.
        """
        if self._pa is None:
            return False

        # Already transmitting — don't tear down a working stream.
        with self._tx_lock:
            if self._tx_stream is not None:
                try:
                    if self._tx_stream.is_active():
                        return True
                except Exception:
                    pass  # stream handle is stale; proceed to open a new one

        dev = self._find_tx_device()
        if dev is None:
            # PortAudio enumerates devices only at Pa_Initialize time.  A
            # device that was absent then (server started with the radio
            # unplugged) or returned after a USB re-enumeration is invisible
            # until the context is rebuilt — one throttled re-init + rescan
            # picks it up without a restart (field 2026-12-14: 33 minutes of
            # "No audio output device found for TX" on every PTT).
            if self._reinit_pyaudio_throttled():
                dev = self._find_tx_device()
        if dev is None:
            logger.warning("No audio output device found for TX")
            return False

        excluded: set = set()
        # The browser/Opus codec domain is 48 kHz; the radio's USB audio
        # device domain is backend-specific (FT-710: always 44.1 kHz,
        # IC-7300: 48 kHz).  A Windows WASAPI shared-mode defaultSampleRate
        # is not the radio's hardware clock and must not promote the output
        # stream away from the configured device rate.
        self._tx_rate = self._tx_dev_rate
        self._tx_prebuffer_bytes = self._tx_rate * TX_CHANNELS * 2 * TX_PREBUFFER_MS // 1000
        self._tx_max_buffer_bytes = self._tx_rate * TX_CHANNELS * 2 * TX_MAX_BUFFER_MS // 1000

        # If a TX stream is already active, close it now so CoreAudio can
        # release the device before we try to open a new one.  This also
        # serializes rapid PTT toggles that otherwise race at the AUHAL level.
        with self._tx_lock:
            stale = self._tx_stream
            self._tx_stream = None
            self._tx_queue.clear()
            self._tx_queued_bytes = 0
            self._tx_primed = False
            # A new TX session starts a clean streaming bridge (see feed_tx_audio).
            self._tx_input_resampler = None
            self._tx_input_resampler_rates = None
        if stale is not None:
            with self._tx_write_lock:
                try:
                    stale.stop_stream()
                    stale.close()
                except Exception:
                    pass
            # macOS CoreAudio may need a tick to fully release the device.
            time.sleep(0.05)

        # Retry loop: PortAudio on macOS sometimes fails to open a second
        # half-duplex stream on a full-duplex device when the RX stream is
        # already running.  Staggered back-off (100/200/350 ms) gives the
        # AUHAL time to settle between attempts.  If all attempts fail, the
        # likely cause is a USB re-enumeration (radio power cycle) that
        # invalidated the device IDs cached at Pa_Initialize time — every
        # open then fails with -9999.  Re-initialize PortAudio once and
        # retry with a freshly resolved device index.
        START_TX_RETRIES = 3
        _RETRY_DELAYS = (0.100, 0.200, 0.350)
        last_error = None
        for reinit_round in range(2):
            for attempt in range(START_TX_RETRIES):
                try:
                    stream = self._pa.open(
                        format=PA_FORMAT,
                        channels=TX_CHANNELS,
                        rate=self._tx_rate,
                        output=True,
                        output_device_index=dev,
                        frames_per_buffer=self._tx_chunk,
                    )
                except Exception as e:
                    last_error = e
                    if attempt < START_TX_RETRIES - 1:
                        time.sleep(_RETRY_DELAYS[attempt])
                    continue

                # Success — atomically install the new stream.
                with self._tx_lock:
                    old = self._tx_stream
                    self._tx_stream = stream
                    self._tx_queue.clear()
                    self._tx_queued_bytes = 0
                    self._tx_primed = False
                    self._tx_written = 0
                    self._tx_write_err = 0
                    self._tx_peak = 0
                    self._tx_queue_drops = 0
                # Reset diagnostic one-shot flags for this TX session.
                for _k in ('_dbg_no_pcm', '_dbg_no_resample', '_dbg_no_stream',
                            '_dbg_no_stream_w', '_dbg_not_primed',
                            '_dbg_first_feed', '_dbg_first_write', '_dbg_write_err',
                            '_dbg_queue_drop'):
                    setattr(self, _k, False)

                if old is not None:
                    with self._tx_write_lock:
                        try:
                            old.stop_stream()
                            old.close()
                        except Exception:
                            pass

                summary = self._device_summary(
                    dev, actual_rate=self._tx_rate, channels=TX_CHANNELS
                )
                logger.info(
                    "TX audio started: %s (pre-buffer %dms, cap %dms)%s",
                    summary, TX_PREBUFFER_MS, TX_MAX_BUFFER_MS,
                    f" (attempt {attempt + 1})" if attempt > 0 else "",
                )
                return True

            if reinit_round == 0:
                logger.warning("TX open failed x%d (%s) — re-initializing PortAudio "
                               "(USB re-enumeration?)", START_TX_RETRIES, last_error)
                excluded.add(dev)
                self._reinit_pyaudio()
                if self._pa is None:
                    break
                # Prefer a different host-API duplicate of the codec (V2.33:
                # the WDM-KS twin of a working MME entry fails with -9999 on
                # some Windows rigs); if none exists, keep the original
                # index only when it is still in the fresh device table.
                found = self._find_tx_device(exclude=excluded)
                if found is not None:
                    dev = found
                elif self._device_index_valid(dev, need_output=True):
                    logger.info("TX retry keeps device [%d] (no other candidate)", dev)
                else:
                    logger.warning(
                        "Audio device [%d] is gone after PortAudio re-init "
                        "(no audio device present?) — TX unavailable until a "
                        "device appears", dev)
                    break

        logger.error("Failed to start TX audio after %d attempts: %s",
                     START_TX_RETRIES * 2, last_error)
        return False

    def stop_tx(self, graceful: bool = False, drain_ms: int = TX_DRAIN_MS):
        """Stop TX audio playback.

        graceful=False (default — disconnect / teardown / safety):
            Drop all queued audio and close immediately. PortAudio's
            stop_stream() still drains whatever is already in the device
            buffer (≤ ~60 ms) before close, avoiding a click.

        graceful=True (normal PTT release):
            Write remaining queued frames to the device (bounded by
            drain_ms), then call stop_stream() — which BLOCKS until the
            device buffer finishes playing to the DAC (Pa_StopStream
            semantics) — so in-flight word-endings actually go out over RF
            before the caller drops PTT. The caller MUST invoke this before
            set_ptt(False), and MUST run it off the event loop (to_thread),
            since the blocking drain can take up to drain_ms.

        Both paths take _tx_write_lock so the drain loop can't write the
        stream mid-close.
        """
        # Take ownership of the stream + queue atomically. After this, the
        # drain loop's write_tx_chunk sees _tx_stream=None and stops.
        with self._tx_lock:
            stream = self._tx_stream
            queue = self._tx_queue
            self._tx_stream = None
            self._tx_queue = deque()
            self._tx_queued_bytes = 0
            self._tx_primed = False
            # Release the streaming bridge with the session it belongs to, so a
            # later PCM16 uplink cannot inherit this one's filter state.
            self._tx_input_resampler = None
            self._tx_input_resampler_rates = None

        if stream is None:
            return

        with self._tx_write_lock:  # wait for any in-flight drain-loop write
            if graceful and stream.is_active():
                rate = getattr(self, '_tx_rate', TX_SAMPLE_RATE)
                budget = rate * TX_CHANNELS * 2 * drain_ms // 1000
                flushed = 0
                while queue and flushed < budget:
                    data = queue.popleft()
                    try:
                        stream.write(data)  # blocks when device buffer full
                        flushed += len(data)
                    except Exception as e:
                        logger.debug("TX graceful drain write error: %s", e)
                        break
            # Pa_StopStream blocks until pending device-buffer audio has
            # played; this is what guarantees the tail reaches the DAC.
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
            # Give macOS CoreAudio a tick to fully release the device before
            # the next start_tx call can open a new stream on it (avoids
            # kAudioUnitErr_InvalidPropertyValue on rapid PTT toggles).
            time.sleep(0.02)

    def feed_tx_audio(self, pcm: bytes, input_rate: int = RX_RATE):
        """Queue TX audio for playback.

        ``input_rate`` states the rate of ``pcm``. The legacy default is the
        48 kHz Opus/browser domain, and that branch is byte-for-byte what it
        always was: passthrough when the device already runs at 48 kHz, else
        the stateless 960→882 linear-interp bridge to the radio's rate (FT-710
        native USB audio). A negotiated PCM16 socket passes its own rate
        instead — there the 48 kHz bridge would be wrong by 3×, so a streaming
        SRC takes the input straight to the device rate and carries its filter
        state across frames. Anything already at the device rate is queued
        as-is.

        Enforces a hard queue-depth cap (drops oldest) to bound latency under
        network jitter bursts — the cap is measured in device bytes and is the
        same on every input rate.
        """
        if not pcm or len(pcm) < 2:
            return
        if input_rate == RX_RATE:
            data = pcm if self._tx_dev_rate == RX_RATE else resample_pcm(
                pcm, RX_RATE, self._tx_dev_rate)
        elif input_rate == self._tx_dev_rate:
            data = pcm
        else:
            rates = (input_rate, self._tx_dev_rate)
            if getattr(self, "_tx_input_resampler_rates", None) != rates:
                self._tx_input_resampler = StreamingPcmResampler(*rates)
                self._tx_input_resampler_rates = rates
            data = self._tx_input_resampler.process(pcm)
        if not data:
            return
        with self._tx_lock:
            if self._tx_stream is None:
                return
            # Session peak (for the TX-session diagnostic log) — one cheap
            # numpy pass over the resampled frame.  A peak readout must never
            # be the thing that kills a transmission, so a malformed buffer
            # (odd length / empty) just reports 0.
            peak = 0
            try:
                peak = int(np.abs(np.frombuffer(data, dtype=np.int16)).max())
            except (ValueError, TypeError):
                peak = 0
            if peak > self._tx_peak:
                self._tx_peak = peak
            self._tx_queue.append(data)
            self._tx_queued_bytes += len(data)
            # Cap: drop oldest frames until under the limit (keep at least one
            # so a single oversized frame still plays).
            max_bytes = getattr(self, '_tx_max_buffer_bytes', TX_MAX_BUFFER_BYTES)
            if self._tx_queued_bytes > max_bytes and not getattr(
                    self, '_dbg_queue_drop', False):
                # One line per TX session, at the first overflow.  `since write`
                # is the discriminator: a large value means the drain loop
                # stalled (something blocked the event loop); a small value with
                # a big `just fed` means the browser delivered a burst the cap
                # was never sized for.  Without this the two look identical from
                # the session summary (field, 2026-11-01: 4-20 frames dropped per
                # transmission and no way to say which).
                self._dbg_queue_drop = True
                bytes_per_ms = max(1, self._tx_dev_rate * TX_CHANNELS * 2 // 1000)
                last_write = getattr(self, "_tx_last_write_at", 0.0)
                since = (time.monotonic() - last_write
                         if last_write else -1.0)
                logger.warning(
                    "TX queue overflow: queued=%d ms (%d frames, cap %d ms), "
                    "just fed %d ms in one call, last write %.0f ms ago%s",
                    self._tx_queued_bytes // bytes_per_ms, len(self._tx_queue),
                    max_bytes // bytes_per_ms, len(data) // bytes_per_ms,
                    since * 1000 if since >= 0 else -1,
                    "" if since >= 0 else " (no write yet this session)")
            while (self._tx_queued_bytes > max_bytes
                   and len(self._tx_queue) > 1):
                self._tx_queued_bytes -= len(self._tx_queue.popleft())
                self._tx_queue_drops += 1

    def write_tx_chunk(self):
        """Write queued TX audio to the output stream.

        Pre-buffers TX_PREBUFFER_MS before the first write to cushion
        WebSocket jitter, then drains the queue one frame at a time.
        PyAudio's blocking write() self-rate-limits to the DAC clock, so
        this never outruns the device. Called from the asyncio event loop
        via a worker thread (see _audio_tx_drain_loop in server.py).

        The queue pop is under _tx_lock (brief); the blocking write is under
        _tx_write_lock so feed_tx_audio (event loop) is never blocked by a
        slow write, while a concurrent graceful stop_tx stays serialized.
        """
        while True:
            with self._tx_lock:
                stream = self._tx_stream
                if stream is None or not stream.is_active():
                    return
                if not self._tx_primed:
                    prebuffer = getattr(self, '_tx_prebuffer_bytes', TX_PREBUFFER_BYTES)
                    if self._tx_queued_bytes < prebuffer:
                        return  # build cushion before first write
                    self._tx_primed = True
                if not self._tx_queue:
                    return
                data = self._tx_queue.popleft()
                self._tx_queued_bytes -= len(data)
            # stop_tx / start_tx may have swapped out this stream while we
            # waited for the write lock; if so, don't write to a stale/
            # closed stream. (Visibility is fine under the GIL; the swap
            # happens under _tx_lock with a release before contending here.)
            with self._tx_write_lock:
                if self._tx_stream is not stream:
                    return
                try:
                    stream.write(data)
                    with self._tx_lock:
                        self._tx_written += 1
                        self._tx_last_write_at = time.monotonic()
                except Exception as e:
                    with self._tx_lock:
                        self._tx_write_err += 1
                    if not getattr(self, '_dbg_write_err', False):
                        self._dbg_write_err = True
                        logger.warning(
                            "[TX-AUDIO] write error (counted, logged once per "
                            "TX session): %s", e)
                    return

    @property
    def device_rates(self) -> dict:
        """Device-domain rates actually opened (diagnostics).

        The FT-710 codec runs at 44.1 kHz and the Icoms at 48 kHz, so a rate
        mismatch is a plausible cause of pitch/click symptoms in a report — it
        belongs in the bundle next to the configured device names.
        """
        return {"rx": self._rx_dev_rate, "tx": self._tx_dev_rate}

    def tx_stats(self) -> dict:
        """TX-session diagnostics for the server to log on PTT release."""
        with self._tx_lock:
            return {
                "written": self._tx_written,
                "write_err": self._tx_write_err,
                "peak": self._tx_peak,
                "queued": len(self._tx_queue),
                "queue_drops": self._tx_queue_drops,
            }

    def tx_queue_frames(self) -> int:
        """Number of chunks waiting for the DAC (backpressure signal).

        Server-side audio producers (the CQ player) feed one 20 ms frame per
        tick while this stays shallow, so a slow sound card makes the producer
        wait instead of overflowing the queue and hitting the drop cap.
        """
        with self._tx_lock:
            if self._tx_stream is None:
                return 0
            return len(self._tx_queue)

    def has_pending_tx_audio(self) -> bool:
        """Return True when the TX drain loop has useful work to do."""
        with self._tx_lock:
            stream = self._tx_stream
            if stream is None:
                return False
            try:
                return bool(stream.is_active())
            except Exception:
                return False

    # ── Cleanup ─────────────────────────────────────────────────────

    def close(self):
        """Stop all streams and release PyAudio."""
        self.stop_rx()
        self.stop_tx()
        if self.opus_encoder:
            try:
                self.opus_encoder.close()
            except Exception:
                pass
            self.opus_encoder = None
        if self._pa:
            try:
                self._pa.terminate()
            except Exception:
                pass
            self._pa = None
        logger.info("Audio handler closed")
