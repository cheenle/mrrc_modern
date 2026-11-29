"""The PortAudio lifecycle lock must cover the *open* path, not only reads.

Field 2026-11-29 08:13:35, box 192.168.1.217: the radio's whole USB hub dropped
— `dmesg` shows `cp210x ttyUSB0: failed set request 0x12 status: -19` and the
CP2105, FT4222 and USB-audio devices all disconnecting inside 20 ms.  The RX
capture-stall watchdog called `restart_rx()` on a worker thread while the RX
open-failure path ran `_reinit_pyaudio()` in the same handler.

`read_rx_chunk()` was already guarded (non-blocking acquire: while a rebuild
holds the lock it returns None instead of touching a stream being closed).  The
**open** side was not: `start_rx()` reads `self._pa` and ends in
`self._pa.open(...)` with no lock, so it could call `Pa_OpenStream` on a context
that `_reinit_pyaudio()` had just terminated.  That is a native access
violation — systemd recorded `status=11/SEGV`, there is no Python traceback,
and a service that dies mid-transmission leaves a keyed radio with nobody left
to send TX0 (the 2026-10-16 lesson, same class).

The test below makes the race deterministic: `Pa_OpenStream` blocks on an event
so the other thread's `Pa_Terminate` either has to wait (correct) or slips
through while the stream is halfway open (the bug).
"""
from __future__ import annotations

import threading
import time
import types
import unittest
from unittest import mock

import audio_handler
from audio_handler import AudioHandler


def _dev(name, inputs=1, outputs=0, rate=44100, host_api=0):
    return {
        "name": name,
        "maxInputChannels": inputs,
        "maxOutputChannels": outputs,
        "defaultSampleRate": rate,
        "hostApi": host_api,
    }


class _ContendedPa:
    """A PyAudio stand-in that records whether terminate() beat open()."""

    def __init__(self, opened: threading.Event, release: threading.Event):
        self._opened = opened
        self._release = release
        self.terminated_while_open = []
        self.opens = 0
        self.terminates = 0

    # ── device listing (what _find_rx_device walks) ──
    def get_device_count(self):
        return 1

    def get_device_info_by_index(self, i):
        return _dev("USB Audio Device")

    def get_host_api_info_by_index(self, i):
        return {"name": "ALSA"}

    def get_default_input_device_info(self):
        return {**_dev("USB Audio Device"), "index": 0}

    # ── the two calls that must not interleave ──
    def open(self, **kwargs):
        self.opens += 1
        self._opened.set()
        self._release.wait(5)          # "the device is being opened"
        return object()

    def terminate(self):
        self.terminates += 1
        if self._opened.is_set() and not self._release.is_set():
            self.terminated_while_open.append(self.opens)


class StreamOpenIsSerialisedWithReinitTests(unittest.TestCase):
    def test_a_reinit_cannot_tear_down_the_context_under_an_open(self):
        opened = threading.Event()
        release = threading.Event()
        pa = _ContendedPa(opened, release)

        handler = AudioHandler()
        handler._pa = pa

        # _reinit_pyaudio() creates a fresh context; give it the same stand-in
        # so the test never touches real hardware.
        fake_module = types.SimpleNamespace(PyAudio=lambda: pa)

        open_thread = threading.Thread(target=handler.start_rx, daemon=True)
        open_thread.start()
        self.assertTrue(opened.wait(5),
                        "start_rx never reached Pa_OpenStream — test setup is wrong")

        with mock.patch.object(audio_handler, "pyaudio", fake_module):
            reinit_thread = threading.Thread(target=handler._reinit_pyaudio,
                                             daemon=True)
            reinit_thread.start()
            # The buggy version terminates here, while open() is blocked.
            time.sleep(0.15)
            release.set()
            open_thread.join(5)
            reinit_thread.join(5)

        self.assertEqual(
            [], pa.terminated_while_open,
            "PortAudio was terminated while a stream was still opening — this is "
            "the 2026-11-29 SEGV (status=11) on the box")

    def test_start_rx_holds_the_lock_while_it_drives_portaudio(self):
        """A structural guard: the lock must be held across the open call.

        The contention test above proves the ordering for one interleaving; this
        one fails if someone later moves the open back outside the lock, even if
        the timing-based test happens not to trip.
        """
        observed = {}

        opened = threading.Event()
        release = threading.Event()

        class Pa(_ContendedPa):
            def open(self, **kwargs):
                # Probe from a *different* thread: an RLock is re-entrant for its
                # owner, so this thread acquiring it again proves nothing.
                lock = handler._stream_lock()
                probe = {}

                def ask():
                    got = lock.acquire(blocking=False)
                    probe["free"] = got
                    if got:
                        lock.release()

                t = threading.Thread(target=ask, daemon=True)
                t.start()
                t.join(2)
                observed["free_for_others"] = probe.get("free")
                opened.set()
                release.set()
                return object()

        pa = Pa(opened, release)
        handler = AudioHandler()
        handler._pa = pa
        handler.start_rx()

        self.assertIs(False, observed.get("free_for_others"),
                      "start_rx drove PortAudio without holding _stream_lock() — "
                      "another thread could terminate the context underneath it")


if __name__ == "__main__":
    unittest.main()
