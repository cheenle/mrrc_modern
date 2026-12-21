"""Tests for ``serial_lines.release_modem_lines`` — DTR/RTS after serial open (AD-046).

Why this exists: pyserial starts every ``Serial`` with ``_dtr_state = True``
and ``_rts_state = True`` (``serial.serialutil.SerialBase.__init__``) and
pushes both lines to the port the moment it opens — POSIX
``serialposix.Serial.open()`` calls ``_update_dtr_state()`` /
``_update_rts_state()``, Windows sets ``fDtrControl`` / ``fRtsControl`` from
the same flags.  On an Icom transceiver whose menu sets *USB SEND* = RTS (or
*USB Keying (CW)/(RTTY)* = DTR/RTS), the line level alone keys the
transmitter: no CI-V command is involved, so the wire trace looks clean
while the radio is in TX from the instant the port opens (field report
2026-12-21 «IC-7610 接上就发射»).  wfview hit the same thing and forces both
lines false right after ``port->open()`` (COMMIT "Force DTR/RTS to false to
stop rigs going into TX if USB Send is enabled", 2021-05-06).
"""
import unittest

from serial_lines import release_modem_lines

import serial


class _Lines:
    """A pyserial stand-in whose lines are asserted at open."""

    def __init__(self):
        # What serial.SerialBase.__init__ sets before any open().
        self.dtr = True
        self.rts = True


class ReleaseModemLinesTests(unittest.TestCase):
    def test_pyserial_starts_with_both_lines_asserted(self):
        # The premise of the whole module.  If a pyserial upgrade changes
        # these defaults, this test is the prompt to re-check the fix.
        ser = serial.Serial()
        self.assertTrue(ser.dtr)
        self.assertTrue(ser.rts)

    def test_drives_both_lines_low(self):
        ser = _Lines()
        release_modem_lines(ser)
        self.assertFalse(ser.dtr)
        self.assertFalse(ser.rts)

    def test_rts_false_leaves_the_flow_control_line_alone(self):
        # RTS/CTS hardware handshake profiles (Kenwood TS-450S): the kernel
        # owns RTS; clearing it manually would stall the handshake.
        ser = _Lines()
        release_modem_lines(ser, rts=False)
        self.assertFalse(ser.dtr)
        self.assertTrue(ser.rts)

    def test_serial_lookalike_without_settable_lines_does_not_raise(self):
        class _NoLines:
            def __setattr__(self, name, value):
                raise AttributeError(name)

        release_modem_lines(_NoLines())  # must not raise

    def test_raising_modem_property_does_not_abort_the_other_line(self):
        class _DtrRaises:
            dtr = True
            rts = True

            def __setattr__(self, name, value):
                if name == "dtr":
                    raise OSError("ioctl failed")
                super().__setattr__(name, value)

        ser = _DtrRaises()
        release_modem_lines(ser)
        self.assertFalse(ser.rts)


if __name__ == "__main__":
    unittest.main()
