"""Server-side CW decoder (cw_decoder.py) — synthetic audio, no hardware.

The decoder turns 48 kHz RX PCM into letters: mix down at the CW pitch,
decimate, envelope-detect with an adaptive threshold, then time the marks
and spaces against an adaptive dit length (WPM).  These tests generate
real Morse tones so the timing, the character set and the noise behaviour
are pinned before the module exists in the server.
"""
import unittest

import numpy as np

from cw_decoder import CwDecoder, MORSE, SK_PROSIGN


_SYMBOL = {v: k for k, v in MORSE.items()}


def _tone(seconds, freq, sr, amp, ramp=0.004):
    n = int(round(seconds * sr))
    t = np.arange(n) / sr
    x = amp * np.sin(2 * np.pi * freq * t)
    r = min(n // 2, int(ramp * sr))
    if r > 0:
        x[:r] *= np.linspace(0, 1, r)
        x[-r:] *= np.linspace(1, 0, r)
    return x


def morse_audio(text, wpm=20.0, pitch=700.0, amp=0.3, sr=48000,
                noise=0.0, seed=1, tail_s=0.35):
    """Build PCM16 mono audio for *text* (uppercase + punctuation + '*' = SK)."""
    unit = 1.2 / wpm
    out = []

    def sil(sec):
        out.append(np.zeros(int(round(sec * sr)), dtype=np.float32))

    for ch in text:
        if ch == " ":
            sil(7 * unit)
            continue
        pattern = SK_PROSIGN if ch == "*" else _SYMBOL[ch]
        for i, el in enumerate(pattern):
            out.append(_tone(unit if el == "." else 3 * unit, pitch, sr, amp))
            if i < len(pattern) - 1:
                sil(unit)
        sil(3 * unit)
    sil(tail_s)
    x = np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
    if noise:
        rng = np.random.default_rng(seed)
        x = x + rng.normal(0.0, noise, size=x.shape).astype(np.float32)
    pcm = np.clip(np.rint(x * 32767), -32768, 32767).astype(np.int16)
    return pcm.tobytes()


def decode(pcm, pitch=700.0, level=5, block=1920):
    d = CwDecoder(pitch_hz=pitch, level=level)
    out = []
    for i in range(0, len(pcm), block):
        out.append(d.feed(pcm[i:i + block]))
    return "".join(out), d


class CwDecoderTextTests(unittest.TestCase):
    def test_decodes_a_call(self):
        pcm = morse_audio("CQ DE BG1SB", wpm=20, pitch=700)
        text, d = decode(pcm, pitch=700)
        self.assertIn("CQ DE BG1SB", text.replace("  ", " "), text)
        self.assertAlmostEqual(d.wpm, 20.0, delta=2.0)
        self.assertEqual(d.tone_hz, 700.0)

    def test_decodes_digits_and_punctuation(self):
        pcm = morse_audio("73? / = +", wpm=18, pitch=650)
        text, _ = decode(pcm, pitch=650)
        self.assertIn("73?", text, text)
        self.assertIn("/", text, text)
        self.assertIn("=", text, text)
        self.assertIn("+", text, text)

    def test_sk_prosign_is_star(self):
        pcm = morse_audio("DE BG1SB *", wpm=20, pitch=700)
        text, _ = decode(pcm, pitch=700)
        self.assertIn("*", text, text)

    def test_a_different_speed_is_measured(self):
        pcm = morse_audio("TEST DE 12", wpm=12, pitch=700)
        text, d = decode(pcm, pitch=700)
        self.assertIn("TEST", text, text)
        self.assertAlmostEqual(d.wpm, 12.0, delta=2.5)

    def test_an_unknown_code_is_a_hash_only_inside_text(self):
        # "E" then a seven-element run "." * 7 → unknown → '#', then "T".
        unit = 1.2 / 20.0
        parts = [_tone(unit, 700, 48000, 0.3), np.zeros(int(3 * unit * 48000))]
        for i in range(7):
            parts.append(_tone(unit, 700, 48000, 0.3))
            if i < 6:
                parts.append(np.zeros(int(unit * 48000)))
        parts.append(np.zeros(int(3 * unit * 48000)))
        parts.append(_tone(3 * unit, 700, 48000, 0.3))
        parts.append(np.zeros(int(0.4 * 48000)))
        x = np.concatenate(parts)
        pcm = np.clip(np.rint(x * 32767), -32768, 32767).astype(np.int16).tobytes()
        text, _ = decode(pcm, pitch=700)
        self.assertIn("E", text)
        self.assertIn("#", text, text)
        self.assertTrue(text.endswith("ET") or "T" in text[text.index("#"):], text)

    def test_noise_alone_decodes_nothing(self):
        rng = np.random.default_rng(7)
        pcm = np.clip(rng.normal(0, 0.02, size=48000 * 3) * 32767,
                      -32768, 32767).astype(np.int16).tobytes()
        text, d = decode(pcm, pitch=700, level=5)
        self.assertEqual(text, "")
        self.assertEqual(CwDecoder(level=99).level, 9)
        self.assertEqual(CwDecoder(level=0).level, 1)

    def test_noisy_signal_still_decodes(self):
        pcm = morse_audio("CQ", wpm=20, pitch=700, amp=0.25, noise=0.02)
        text, _ = decode(pcm, pitch=700)
        self.assertIn("CQ", text, text)

    def test_block_size_does_not_change_the_result(self):
        pcm = morse_audio("PARIS", wpm=20, pitch=700)
        a, _ = decode(pcm, pitch=700, block=1920)
        b, _ = decode(pcm, pitch=700, block=334)
        self.assertEqual(a, b)
        self.assertIn("PARIS", a, a)

    def test_feed_accepts_numpy_and_bytes(self):
        d = CwDecoder(pitch_hz=700)
        arr = np.zeros(960, dtype=np.int16)
        self.assertEqual(d.feed(arr), "")
        self.assertEqual(d.feed(arr.tobytes()), "")

    def test_reset_clears_the_timing_state(self):
        d = CwDecoder(pitch_hz=700)
        pcm = morse_audio("CQ", wpm=20, pitch=700)
        first = "".join(d.feed(pcm[i:i + 1920]) for i in range(0, len(pcm), 1920))
        self.assertIn("CQ", first)
        d.reset()
        pcm2 = morse_audio("DE", wpm=20, pitch=700)
        second = "".join(d.feed(pcm2[i:i + 1920]) for i in range(0, len(pcm2), 1920))
        self.assertIn("DE", second)
        self.assertNotIn("CQDE", second.replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
