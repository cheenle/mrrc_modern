"""Server-side CW decoder: 48 kHz RX audio → Morse text.

Pure NumPy + stdlib, no application imports (like ``audio_profile`` and
``spectrum_profile`` this can be unit-tested and hot-fixed on its own).
It is the remote counterpart of the SQ9PD FT-710 Mod V3.1 CW decoder: the
radio's own decoder draws on its LCD, which a remote operator cannot see,
so the server decodes the same RX audio the browser hears.

Pipeline per 20 ms block (960 samples @ 48 kHz):

1. mix down at the CW pitch (default 700 Hz; the caller may pass the
   radio's CW pitch: ``300 + 10 * KP``) and boxcar-decimate ×12 to 4 kHz
   (0.25 ms per sample — a 60 WPM dit is 20 ms);
2. envelope = |complex baseband| with a fast-attack / slow-release smoother;
3. adaptive threshold: the noise floor is a slow EMA of the envelope while
   the key is up; the threshold is ``max(floor * k(level), floor0)`` with
   hysteresis on release.  ``level`` 1..9 trades sensitivity for fewer
   random characters on noise;
4. keying state → mark durations.  A character is closed when the gap after
   it reaches 2.5 units, a word gap (6.5 units) appends a space.  The dit
   length is estimated from the shortest duration inside a character (its
   dits and its 1-unit element gaps), so it adapts to any speed between
   5 and 60 WPM without knowing WPM up front;
5. pattern → ITU Morse (A–Z, 0–9, punctuation); the end-of-contact prosign
   SK (``...-.-``) is rendered as ``*``; an unknown code is ``#`` but only
   once real text has started (no ``#`` on bare noise).
"""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np

IN_RATE = 48000
BASE_RATE = 4000
DECIM = IN_RATE // BASE_RATE          # 12
DEFAULT_PITCH_HZ = 700.0
DEFAULT_LEVEL = 5

SK_PROSIGN = "...-.-"

#: ITU Morse.  Keys are dot/dash patterns; ``*`` is the SK prosign (mod V3.1
#: renders it as ``*``), punctuation follows the ITU table the mod accepts.
MORSE: dict[str, str] = {
    ".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E",
    "..-.": "F", "--.": "G", "....": "H", "..": "I", ".---": "J",
    "-.-": "K", ".-..": "L", "--": "M", "-.": "N", "---": "O",
    ".--.": "P", "--.-": "Q", ".-.": "R", "...": "S", "-": "T",
    "..-": "U", "...-": "V", ".--": "W", "-..-": "X", "-.--": "Y",
    "--..": "Z",
    "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9",
    ".-.-.-": ".", "--..--": ",", "..--..": "?", "-..-.": "/", "-...-": "=",
    ".-.-.": "+", "-....-": "-", "-.--.": "(", "-.--.-": ")",
    ".--.-.": "@", "---...": ":", ".----.": "'", ".-..-.": '"',
    SK_PROSIGN: "*",
}

#: Mark/space glitch floor (seconds): a 4 ms blip is not a Morse element
#: even at 60 WPM (20 ms dit) and is how noise spikes get rejected.
GLITCH_S = 0.004
#: Dit-length clamp (seconds): 5 WPM = 240 ms, 60 WPM = 20 ms.
MIN_UNIT_S = 0.020
MAX_UNIT_S = 0.240
INITIAL_UNIT_S = 0.060


class CwDecoder:
    """Streaming CW decoder over 48 kHz int16 mono PCM blocks."""

    def __init__(self, pitch_hz: float = DEFAULT_PITCH_HZ, level: int = DEFAULT_LEVEL,
                 in_rate: int = IN_RATE):
        self.in_rate = int(in_rate)
        self.decim = max(1, self.in_rate // BASE_RATE)
        self.base_rate = self.in_rate / self.decim
        self.pitch_hz = float(pitch_hz)
        self.level = max(1, min(9, int(level)))
        self._t0 = 0
        self.reset()

    # -- public API ----------------------------------------------------
    def reset(self) -> None:
        """Forget all timing / envelope state (mode change, TX start)."""
        self._leftover = np.zeros(0, dtype=np.float32)
        self._t0 = 0
        self._env = 0.0
        self._floor = 0.0
        self._floor_seen = False
        self._key = False
        self._mark_n = 0
        self._gap_n = 0
        self._marks: list[float] = []
        self._gaps: list[float] = []
        self._unit_s = INITIAL_UNIT_S
        self._wpm = 20.0
        self._started = False
        self._last_emit = ""

    @property
    def wpm(self) -> float:
        return round(self._wpm, 1)

    @property
    def tone_hz(self) -> float:
        return self.pitch_hz

    def feed(self, pcm) -> str:
        """Consume one PCM block; return the characters decoded so far."""
        if isinstance(pcm, (bytes, bytearray, memoryview)):
            x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        else:
            x = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return ""
        if self._leftover.size:
            x = np.concatenate([self._leftover, x])
        n = x.size // self.decim
        if n == 0:
            self._leftover = x
            return ""
        self._leftover = x[n * self.decim:]
        used = x[:n * self.decim].reshape(n, self.decim)
        idx = self._t0 + np.arange(x.size, dtype=np.float64)
        self._t0 += x.size
        phase = 2.0 * math.pi * self.pitch_hz * idx[:n * self.decim] / self.in_rate
        mixed = x[:n * self.decim] * np.exp(-1j * phase).astype(np.complex64)
        z = mixed.reshape(n, self.decim).mean(axis=1)
        mags = np.abs(z)

        out: list[str] = []
        dt = 1.0 / self.base_rate
        mult = 2.5 * (4.8 ** ((self.level - 1) / 8.0))
        for m in mags.tolist():
            if not self._floor_seen:
                self._floor = m
                self._floor_seen = True
            attack = 0.45
            release = 0.40
            self._env += (attack if m > self._env else release) * (m - self._env)
            thr = max(self._floor * mult, 0.0025)
            low = thr * 0.80
            if self._key:
                if self._env < low:
                    self._key = False
                    dur = self._mark_n * dt
                    self._mark_n = 0
                    if dur >= GLITCH_S:
                        self._marks.append(dur)
                    self._gap_n = 1
                else:
                    self._mark_n += 1
            else:
                if self._env > thr:
                    if self._marks and self._gap_n:
                        gd = self._gap_n * dt
                        if gd >= GLITCH_S:
                            self._gaps.append(gd)
                    self._key = True
                    self._gap_n = 0
                    self._mark_n = 1
                else:
                    self._gap_n += 1
                    self._floor += 0.003 * (m - self._floor)
                    gap_s = self._gap_n * dt
                    unit = self._unit_s
                    if self._marks and gap_s >= 2.5 * unit:
                        ch = self._close_char()
                        if ch:
                            out.append(ch)
                        unit = self._unit_s
                    if (gap_s >= 6.5 * unit and self._started
                            and self._last_emit not in ("", " ")):
                        out.append(" ")
                        self._last_emit = " "
        return "".join(out)

    # -- internals -----------------------------------------------------
    def _close_char(self) -> str:
        marks, gaps = self._marks, self._gaps
        self._marks, self._gaps = [], []
        if not marks:
            return ""
        durations = [d for d in marks + gaps if d >= GLITCH_S * 1.5]
        if len(durations) >= 2:
            est = min(durations)
            if MIN_UNIT_S <= est <= MAX_UNIT_S:
                self._unit_s = est
        unit = self._unit_s
        self._wpm = 1.2 / unit
        pattern = "".join("." if d < 2.0 * unit else "-" for d in marks)
        ch = MORSE.get(pattern)
        if ch is None:
            if not self._started:
                return ""
            ch = "#"
        self._started = True
        self._last_emit = ch
        return ch

    def feed_all(self, blocks: Iterable) -> str:
        """Convenience for tests / callers holding a whole recording."""
        return "".join(self.feed(b) for b in blocks)
