"""Drive the serial modem-control lines low right after opening a CAT port.

Why this exists
---------------
pyserial starts every ``Serial`` with ``_dtr_state = True`` and
``_rts_state = True`` (``serial.serialutil.SerialBase.__init__``) and pushes
both lines to the port the moment it opens — POSIX
``serialposix.Serial.open()`` calls ``_update_dtr_state()`` /
``_update_rts_state()``, Windows sets ``fDtrControl`` / ``fRtsControl`` from
the same flags.  On an Icom transceiver whose menu [Connectors → CI-V] has
*USB SEND* = RTS (or *USB Keying (CW)/(RTTY)* = DTR/RTS), that line level
alone switches the radio to transmit — **no CI-V command is involved**, so a
wire trace of the connect sequence looks clean while the radio is in TX from
the instant the port opens (field report 2026-12-21 «IC-7610 接上就发射»).
wfview hit the same thing and drives both lines false immediately after
``port->open()`` (``commhandler.cpp::openPort``, commit *"Force DTR/RTS to
false to stop rigs going into TX if USB Send is enabled"*, 2021-05-06).

Every serial open in this tree calls :func:`release_modem_lines` so a new
backend cannot reintroduce a line-keyed carrier.  The helper is deliberately
best-effort: a serial lookalike (network tunnel, test double) or an ioctl
failure must never fail the connection.
"""
from __future__ import annotations

from typing import Any


def release_modem_lines(ser: Any, *, rts: bool = True) -> None:
    """Drive DTR — and RTS unless ``rts=False`` — low on ``ser``.

    ``rts=False`` leaves the RTS line alone for a profile that needs RTS/CTS
    hardware flow control (Kenwood TS-450S): the kernel owns that line then,
    and clearing it by hand would stall the handshake.
    """
    for name in (("dtr", "rts") if rts else ("dtr",)):
        try:
            setattr(ser, name, False)
        except Exception:                                             # noqa: BLE001
            pass
