"""Shared Kenwood ASCII-CAT transport and command layer (design 2026-12-16).

Transport shape is ported from the field-proven `backends/yaesu/cat_core.py`
(one lock, ``asyncio.to_thread``, priority preemption for PTT/TUNE,
ENXIO/ENODEV classification, reconnect); the wire forms are Kenwood's
(``FA`` 11 digits, ``MD<digit>``, ``TX;``/``RX;``, ``?;`` = rejected) and all
per-model differences come from the ``KenwoodModelProfile``.
"""
from __future__ import annotations

import asyncio
import errno
import logging
import os
import time
from typing import Optional

import serial

from backends.kenwood.kenwood_profiles import KenwoodModelProfile
from serial_lines import release_modem_lines

logger = logging.getLogger(__name__)

COMMAND_SETTLE_SECONDS = 0.02
DEFAULT_TIMEOUT = 1.0

#: Repo AGC index (RadioState.agc: 0=OFF/1=FAST/2=MED/3=SLOW) -> TS-590 GT code
#: (Hamlib ts590.c:600-626).
_AGC_TO_GT = {0: 0, 1: 5, 2: 10, 3: 20}


class KenwoodCatController:
    """Serial CAT transport for the Kenwood ASCII protocol (``CMD;``)."""

    def __init__(self, port: str, baudrate: Optional[int] = None,
                 profile: Optional[KenwoodModelProfile] = None):
        if profile is None:
            raise ValueError("KenwoodCatController requires a model profile")
        self._profile = profile
        self.port = port
        self.baudrate = baudrate or profile.default_baud
        self._ser = None
        self._lock = asyncio.Lock()
        self._connected = False
        self._timeout = float(profile.query_timeout_s)
        self._cancel_polls = asyncio.Event()
        self._rtscts = bool(profile.rtscts)
        if profile.rtscts_override_env:
            raw = os.environ.get(profile.rtscts_override_env)
            if raw is not None and raw.strip().lower() in ("0", "false", "no", "off"):
                self._rtscts = False
                logger.info("%s: hardware flow control disabled by %s",
                            profile.display_name, profile.rtscts_override_env)
        self._mode: Optional[int] = None
        self._ag_format: int = -1
        self._rejections_logged: set = set()

    # ── Error classification ────────────────────────────────────────

    @staticmethod
    def _is_device_gone(exc: Exception) -> bool:
        errno_value = getattr(exc, "errno", None)
        if errno_value in (errno.ENXIO, errno.ENODEV, errno.ENOENT):
            return True
        text = str(exc).lower()
        return ("device not configured" in text
                or "no such file or directory" in text)

    @staticmethod
    def _is_device_fatal(exc: Exception) -> bool:
        if isinstance(exc, serial.SerialTimeoutException):
            return False
        if isinstance(exc, serial.SerialException):
            return True
        if isinstance(exc, OSError):
            return exc.errno in (6, 19)
        return True

    # ── Low-level I/O ───────────────────────────────────────────────

    async def _write(self, data: bytes):
        _serial = self._ser
        if _serial is None or not _serial.is_open:
            raise serial.SerialException("Port not open")

        def _w():
            _serial.reset_input_buffer()
            _serial.write(data)
            _serial.flush()

        await asyncio.to_thread(_w)
        await asyncio.sleep(COMMAND_SETTLE_SECONDS)

    async def _read_until(self, terminator: bytes = b";",
                          expected_prefix: str = "",
                          timeout: Optional[float] = None) -> Optional[bytes]:
        _serial = self._ser
        if _serial is None or not _serial.is_open:
            raise serial.SerialException("Port not open")

        def _r():
            buf = bytearray()
            deadline = time.monotonic() + (timeout if timeout is not None
                                           else self._timeout)
            while time.monotonic() < deadline:
                if self._cancel_polls.is_set():
                    return None
                waiting = _serial.in_waiting
                if waiting > 0:
                    buf.extend(_serial.read(waiting))
                    if terminator in buf:
                        idx = buf.find(terminator)
                        msg = bytes(buf[:idx + len(terminator)])
                        if expected_prefix:
                            text = msg.decode("ascii", errors="replace").rstrip(";")
                            # `?;` is the radio's rejection answer to ANY
                            # command: it must reach send_command's rejection
                            # path instead of being discarded as a stale frame.
                            if (not text.startswith(expected_prefix)
                                    and not text.startswith("?")):
                                logger.debug(
                                    "Skipping unexpected response %r "
                                    "(expected prefix %r)", text[:40], expected_prefix)
                                buf = bytearray(buf[idx + len(terminator):])
                                continue
                        return msg
                time.sleep(0.01)
            return bytes(buf) if buf else None

        return await asyncio.to_thread(_r)

    # ── Command interface ───────────────────────────────────────────

    def _note_rejection(self, cmd: str, text: str) -> None:
        key = cmd[:3]
        if key in self._rejections_logged:
            logger.debug("%s: the radio rejected '%s' (%r)",
                         self._profile.display_name, cmd, text[:20])
            return
        self._rejections_logged.add(key)
        logger.warning(
            "%s: the radio rejected '%s' (answered %r) — this model/firmware "
            "does not accept that command form or parameter",
            self._profile.display_name, cmd, text[:20])

    async def send_command(self, cmd: str,
                           timeout: Optional[float] = None) -> Optional[str]:
        if self._cancel_polls.is_set():
            return None
        await self._lock.acquire()
        try:
            if self._cancel_polls.is_set():
                return None
            if not self._connected or self._ser is None:
                return None
            try:
                await self._write((cmd + ";").encode("ascii"))
            except Exception as exc:
                logger.error("Serial write error for '%s': %s", cmd, exc)
                if self._is_device_fatal(exc):
                    self._connected = False
                return None
            try:
                raw = await self._read_until(b";", expected_prefix=cmd,
                                             timeout=timeout)
            except Exception as exc:
                logger.error("Serial read error for '%s': %s", cmd, exc)
                if self._is_device_fatal(exc):
                    self._connected = False
                return None
            if raw is None:
                logger.debug("Command timeout (no data): %s", cmd)
                return None
            text = raw.decode("ascii", errors="replace").rstrip(";")
            if text.startswith("?"):
                self._note_rejection(cmd, text)
                return None
            return text or None
        finally:
            self._lock.release()

    async def send_set_command(self, cmd: str) -> bool:
        async with self._lock:
            if not self._connected or self._ser is None:
                return False
            try:
                await self._write((cmd + ";").encode("ascii"))
                self._report_rejection(cmd)
                return True
            except Exception as exc:
                logger.error("Serial write error for '%s': %s", cmd, exc)
                if self._is_device_fatal(exc):
                    self._connected = False
                return False

    def _report_rejection(self, cmd: str) -> None:
        ser = self._ser
        if ser is None:
            return
        try:
            waiting = ser.in_waiting
            if not waiting:
                return
            raw = ser.read(waiting)
        except Exception as exc:
            logger.debug("Could not inspect the answer to '%s': %s", cmd, exc)
            return
        text = raw.decode("ascii", errors="replace").strip()
        if text.startswith("?"):
            self._note_rejection(cmd, text)

    async def send_priority_set_command(self, cmd: str) -> bool:
        self._cancel_polls.set()
        try:
            await asyncio.sleep(0.005)
            async with self._lock:
                self._cancel_polls.clear()
                if not self._connected or self._ser is None:
                    return False
                try:
                    await self._write((cmd + ";").encode("ascii"))
                    return True
                except Exception as exc:
                    logger.error("Serial write error for '%s': %s", cmd, exc)
                    if self._is_device_fatal(exc):
                        self._connected = False
                    return False
        finally:
            self._cancel_polls.clear()

    async def query(self, cmd: str,
                    timeout: Optional[float] = None) -> Optional[str]:
        return await self.send_command(cmd, timeout=timeout)

    async def set(self, cmd: str) -> bool:
        return await self.send_set_command(cmd)

    # ── Connection management ───────────────────────────────────────

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def model(self) -> str:
        return self._profile.model_key

    def _stopbits_for(self, baud: int) -> int:
        return self._profile.stopbits_for(baud)

    async def connect(self) -> bool:
        if self._connected and self._ser is not None and self._ser.is_open:
            return True
        if not await self._open_port(self.baudrate):
            return False
        await self._adopt_cat_rate()
        return True

    async def _open_port(self, baudrate: int) -> bool:
        stopbits = (serial.STOPBITS_TWO if self._stopbits_for(baudrate) == 2
                    else serial.STOPBITS_ONE)
        try:
            def _open():
                ser = serial.Serial(
                    self.port, baudrate,
                    bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                    stopbits=stopbits, rtscts=self._rtscts, timeout=0.1)
                # pyserial asserts DTR/RTS at open.  RTS/CTS handshake profiles
                # (TS-450S) leave RTS to the kernel; DTR is always cleared.
                release_modem_lines(ser, rts=not self._rtscts)
                return ser

            self._ser = await asyncio.to_thread(_open)
            self._connected = True
            logger.info("%s: CAT port %s open at %d baud 8%s rtscts=%s",
                        self._profile.display_name, self.port, baudrate,
                        "N2" if stopbits == serial.STOPBITS_TWO else "N1",
                        "on" if self._rtscts else "off")
            return True
        except Exception as exc:
            self._connected = False
            self._ser = None
            if self._is_device_gone(exc):
                logger.warning("%s: CAT port %s is gone (%s) — check the USB "
                               "cable/hub or the port name",
                               self._profile.display_name, self.port, exc)
            else:
                logger.error("%s: cannot open CAT port %s: %s",
                             self._profile.display_name, self.port, exc)
            return False

    async def _radio_answers(self, timeout: Optional[float] = None) -> bool:
        wait = timeout if timeout is not None else min(0.4, self._timeout)
        try:
            return bool(await self.send_command("ID", timeout=wait))
        except Exception:
            return False

    async def _adopt_cat_rate(self) -> None:
        if await self._radio_answers():
            return
        if self._profile.retries_first_id:
            # TS-450S is flaky on the first ID call (Hamlib kenwood.c:1545).
            await asyncio.sleep(0.2)
            if await self._radio_answers():
                return
        configured = self.baudrate
        tried = [configured] + [r for r in self._profile.cat_rate_ladder
                                if r != configured]
        for candidate in tried[1:]:
            await self.disconnect()
            if not await self._open_port(candidate):
                continue
            if await self._radio_answers():
                self.baudrate = candidate
                logger.warning(
                    "%s: no answer at %d baud, but the radio answers at %d — "
                    "using %d for this session. Set the radio's own CAT rate "
                    "menu and MRRC_BAUD_RATE=%d to make it stick.",
                    self._profile.display_name, configured, candidate,
                    candidate, candidate)
                return
        await self.disconnect()
        logger.error(
            "%s: no answer to 'ID;' at any of %s — check the radio's CAT rate "
            "menu, the CAT cable/flow control and the port name.",
            self._profile.display_name, "/".join(str(r) for r in tried))
        await self._open_port(configured)

    async def disconnect(self) -> None:
        self._connected = False
        if self._ser is not None:
            try:
                await asyncio.to_thread(self._ser.close)
            except Exception:
                pass
            self._ser = None

    async def reconnect_loop(self) -> bool:
        delay = 1.0
        while True:
            if await self.connect():
                logger.info("%s: CAT link restored on %s",
                            self._profile.display_name, self.port)
                return True
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10.0)
            logger.debug("%s: CAT reconnect retry in %.0fs",
                         self._profile.display_name, delay)

    # ── Identity ────────────────────────────────────────────────────

    async def get_model_id(self, timeout: Optional[float] = None) -> Optional[str]:
        resp = await self.query("ID", timeout=timeout)
        if resp and len(resp) > 2:
            return resp[2:]
        return None

    # ── Frequency / VFO ─────────────────────────────────────────────

    async def set_frequency(self, freq_hz: int, vfo: str = "A") -> bool:
        prefix = "FA" if vfo.upper() == "A" else "FB"
        return await self.set(f"{prefix}{int(freq_hz):011d}")

    async def get_frequency(self, vfo: str = "A",
                            timeout: Optional[float] = None) -> Optional[int]:
        prefix = "FA" if vfo.upper() == "A" else "FB"
        resp = await self.query(prefix, timeout=timeout)
        if resp and len(resp) >= len(prefix) + 1:
            try:
                return int(resp[len(prefix):])
            except ValueError:
                return None
        return None

    async def get_active_vfo(self, timeout: Optional[float] = None) -> Optional[str]:
        resp = await self.query("IF", timeout=timeout)
        if resp and len(resp) > 30:
            return "B" if resp[30] == "1" else "A"
        return None

    async def set_vfo(self, vfo: str) -> bool:
        return await self.set("FR0" if vfo.upper() == "A" else "FR1")

    # ── Mode ────────────────────────────────────────────────────────

    def _mode_num_from_char(self, ch: str) -> Optional[int]:
        ch = (ch or "").strip()
        for num, code in self._profile.mode_codes.items():
            if code == ch:
                return num
        return None

    async def set_mode(self, mode_num: int) -> bool:
        code = self._profile.mode_codes.get(int(mode_num))
        if code is None:
            logger.warning("%s: mode register %s is not in the profile — "
                           "no MD sent", self._profile.display_name, mode_num)
            return False
        ok = await self.set(f"MD{code}")
        if ok:
            self._mode = int(mode_num)
        return ok

    async def get_mode(self, timeout: Optional[float] = None) -> Optional[int]:
        p = self._profile
        if p.mode_read_via == "sf":
            resp = await self.query("SF0", timeout=timeout)
            if resp and len(resp) >= 15:
                num = self._mode_num_from_char(resp[14])
                if num is not None:
                    self._mode = num
                    return num
        elif p.mode_read_via == "if":
            resp = await self.query("IF", timeout=timeout)
            if resp and len(resp) > 29:
                num = self._mode_num_from_char(resp[29])
                if num is not None:
                    self._mode = num
                    return num
            return None
        resp = await self.query("MD", timeout=timeout)
        if resp and len(resp) >= 3:
            num = self._mode_num_from_char(resp[2])
            if num is not None:
                self._mode = num
                return num
        return None

    # ── Filter width ────────────────────────────────────────────────

    def _fw_mode(self) -> bool:
        # CW / CW-R / FSK / FSK-R carry width on FW; others on SH.
        return self._mode in (3, 6, 7, 9)

    async def set_filter_width(self, index: int) -> bool:
        p = self._profile
        if p.filter_mechanism == "fl":
            code = p.fl_codes.get(int(index))
            if code is None:
                return False
            return await self.set(f"FL{code}")
        if self._fw_mode():
            return await self.set(f"FW{int(index):04d}")
        return await self.set(f"SH{int(index):02d}")

    async def get_filter_width(self, timeout: Optional[float] = None) -> Optional[int]:
        p = self._profile
        if p.filter_mechanism == "fl":
            resp = await self.query("FL", timeout=timeout)
            if not resp or len(resp) < 8:
                return None
            try:
                code = max(int(resp[2:5]), int(resp[5:8]))
            except ValueError:
                return None
            width = p.fl_code_width.get(code)
            if width is None:
                return None
            for _mode, widths in p.filter_widths.items():
                for idx, hz in widths:
                    if hz == width:
                        return idx
            return None
        if self._fw_mode():
            resp = await self.query("FW", timeout=timeout)
            if resp and len(resp) >= 3:
                try:
                    return int(resp[2:])
                except ValueError:
                    return None
            return None
        resp = await self.query("SH", timeout=timeout)
        if resp and len(resp) >= 3:
            try:
                return int(resp[2:])
            except ValueError:
                return None
        return None

    # ── Spectrum controls (no scope stream on this family) ──────────

    async def set_scope_span(self, span: int) -> bool:
        logger.debug("%s: scope span %s is UI-only (no scope stream)",
                     self._profile.display_name, span)
        return True

    async def set_scope_speed(self, speed: int) -> bool:
        logger.debug("%s: scope speed %s is UI-only (no scope stream)",
                     self._profile.display_name, speed)
        return True

    async def set_scope_mode(self, mode: int) -> bool:
        logger.debug("%s: scope mode %s is UI-only (no scope stream)",
                     self._profile.display_name, mode)
        return True

    # ── Transmit ────────────────────────────────────────────────────

    async def set_ptt(self, tx: bool) -> bool:
        return await self.send_priority_set_command("TX" if tx else "RX")

    async def set_tune(self, tune: bool) -> bool:
        p = self._profile
        if p.tune_via == "atu" and p.tuner_tune_cmd:
            if tune:
                return await self.send_priority_set_command(p.tuner_tune_cmd)
            # 电台自己跑完调谐就停；松键不能发 AC100（那会关掉天调）。
            return True
        return False

    async def get_ptt(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("IF", timeout=timeout)
        if resp and len(resp) > 28:
            return 1 if resp[28] == "1" else 0
        return None

    # ── Meters ──────────────────────────────────────────────────────

    async def get_s_meter(self, timeout: Optional[float] = None) -> Optional[int]:
        cmd = self._profile.sm_query
        resp = await self.query(cmd, timeout=timeout)
        if not resp or len(resp) < len(cmd) + 1:
            return None
        digits = "".join(ch for ch in resp[len(cmd):] if ch.isdigit())
        if not digits:
            return None
        try:
            return int(digits)
        except ValueError:
            return None

    async def get_meter(self, meter: str,
                        timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query(meter, timeout=timeout)
        if resp and len(resp) > len(meter):
            digits = "".join(ch for ch in resp[len(meter):] if ch.isdigit())
            if digits:
                try:
                    return int(digits)
                except ValueError:
                    return None
        return None

    # ── Gains / DSP / RF controls ───────────────────────────────────

    async def _get_int(self, cmd: str, offset: int,
                       timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query(cmd, timeout=timeout)
        if resp and len(resp) > offset:
            try:
                return int(resp[offset:].strip())
            except ValueError:
                return None
        return None

    async def _probe_ag(self, timeout: Optional[float] = None):
        """Probe the AG answer shape (Hamlib kenwood.c:4665): 1=AG, 2=AG0, 3=AG0/1.

        Returns ``(format, value_or_None)`` — the first AG read doubles as the
        format probe so a polled get_af_gain costs one query, not two.
        """
        for candidate, fmt in (("AG", 1), ("AG1", 3), ("AG0", 2)):
            resp = await self.query(candidate, timeout=timeout)
            if resp and resp.startswith(candidate):
                tail = "".join(ch for ch in resp[len(candidate):] if ch.isdigit())
                if tail:
                    self._ag_format = fmt
                    return fmt, int(tail)
        self._ag_format = 0
        return 0, None

    async def get_af_gain(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_af_gain:
            return None
        if self._ag_format <= 0:
            fmt, value = await self._probe_ag(timeout=timeout)
            return value if fmt else None
        cmd = {1: "AG", 2: "AG0", 3: "AG0"}.get(self._ag_format)
        if cmd is None:
            return None
        return await self._get_int(cmd, len(cmd), timeout)

    async def set_af_gain(self, value: int) -> bool:
        if not self._profile.has_af_gain:
            return False
        if self._ag_format <= 0:
            await self._probe_ag()
        if self._ag_format == 1:
            return await self.set(f"AG{int(value):03d}")
        return await self.set(f"AG0{int(value):03d}")

    async def get_rf_gain(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_rf_gain:
            return None
        return await self._get_int("RG", 2, timeout)

    async def set_rf_gain(self, value: int) -> bool:
        if not self._profile.has_rf_gain:
            return False
        return await self.set(f"RG{int(value):03d}")

    async def get_squelch(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_squelch:
            return None
        return await self._get_int("SQ0", 3, timeout)

    async def set_squelch(self, value: int) -> bool:
        if not self._profile.has_squelch:
            return False
        return await self.set(f"SQ0{int(value):03d}")

    async def get_mic_gain(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_mic_gain:
            return None
        return await self._get_int("MG", 2, timeout)

    async def set_mic_gain(self, value: int) -> bool:
        if not self._profile.has_mic_gain:
            return False
        return await self.set(f"MG{int(value):03d}")

    async def get_rf_power(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("PC", timeout=timeout)
        if not resp or len(resp) < 5:
            return None
        try:
            return int(resp[2:].strip())
        except ValueError:
            return None

    async def set_rf_power(self, watts: int) -> bool:
        if not self._profile.has_power_set:
            return False
        value = max(5, min(int(watts), self._profile.power_max_w))
        return await self.set(f"PC{value:03d}")

    async def get_agc(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_agc:
            return None
        resp = await self.query("GT", timeout=timeout)
        if not resp or len(resp) < 4:
            return None
        try:
            code = int(resp[2:4])
        except ValueError:
            return None
        if code == 0:
            return 0
        if code <= 5:
            return 1
        if code <= 10:
            return 2
        return 3

    async def set_agc(self, value: int) -> bool:
        if not self._profile.has_agc:
            return False
        code = _AGC_TO_GT.get(int(value), 5)
        return await self.set(f"GT{code:02d}")

    async def set_noise_blanker(self, on: bool) -> bool:
        if not self._profile.has_noise_blanker:
            return False
        return await self.set("NB1" if on else "NB0")

    async def set_nb_level(self, level: int) -> bool:
        if not self._profile.has_nb_level:
            return False
        level = max(0, min(int(level), 10))
        return await self.set(f"NL{level:03d}")

    async def get_nb_level(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_nb_level:
            return None
        resp = await self.query("NL", timeout=timeout)
        if not resp or len(resp) < 3:
            return None
        digits = "".join(ch for ch in resp[2:] if ch.isdigit())
        return int(digits) if digits else None

    async def set_noise_reduction(self, on: bool) -> bool:
        if not self._profile.has_noise_reduction:
            return False
        return await self.set("NR1" if on else "NR0")

    async def set_nr_level(self, level: int) -> bool:
        if not self._profile.has_nr_level:
            return False
        level = max(0, min(int(level), 9))
        return await self.set(f"RL{level:02d}")

    async def get_nr_level(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.has_nr_level:
            return None
        resp = await self.query("RL", timeout=timeout)
        if not resp or len(resp) < 3:
            return None
        digits = "".join(ch for ch in resp[2:] if ch.isdigit())
        return int(digits) if digits else None

    async def set_compressor(self, on: bool) -> bool:
        if not self._profile.has_compressor:
            return False
        return await self.set("PR1" if on else "PR0")

    async def set_auto_notch(self, on: bool) -> bool:
        if not self._profile.has_auto_notch:
            return False
        return await self.set("NT1" if on else "NT0")

    async def set_vox(self, on: bool) -> bool:
        return await self.set("VX1" if on else "VX0")

    async def set_key_speed(self, speed: int) -> bool:
        if not self._profile.has_key_speed:
            return False
        return await self.set(f"KS{max(0, int(speed)):03d}")

    async def set_cw_pitch(self, pitch: int) -> bool:
        if not self._profile.has_cw_pitch:
            return False
        step = max(0, min((int(pitch) - 300) // 50, 14))
        if self._profile.cw_pitch_via == "ex040":
            return await self.set(f"EX0400000{step:02d}")
        return await self.set(f"PT{step:02d}")

    async def set_rit(self, on: bool) -> bool:
        return await self.set("RT1" if on else "RT0")

    async def set_xit(self, on: bool) -> bool:
        return await self.set("XT1" if on else "XT0")

    async def set_split(self, on: bool) -> bool:
        if not self._profile.has_split:
            return False
        return await self.set("FR0;FT1" if on else "FR0;FT0")

    async def set_power(self, on: bool) -> bool:
        if not self._profile.has_ps:
            return False
        return await self.set("PS1" if on else "PS0")

    async def get_antenna(self, timeout: Optional[float] = None) -> Optional[int]:
        resp = await self.query("AN", timeout=timeout)
        if resp and len(resp) >= 3 and resp[2].isdigit():
            return int(resp[2])
        return None

    async def set_antenna(self, ant: int) -> bool:
        return await self.set(f"AN{int(ant)}")

    def _tuner_cmd(self, value: int) -> str:
        p = self._profile
        if value == 0:
            return p.tuner_off_cmd
        if value == 1:
            return p.tuner_on_cmd
        if value == 2:
            return p.tuner_tune_cmd
        return ""

    async def set_tuner(self, value: int) -> bool:
        if not self._profile.has_atu:
            return False
        cmd = self._tuner_cmd(int(value))
        if not cmd:
            return False
        return await self.set(cmd)

    async def set_monitor(self, on: bool) -> bool:
        if not self._profile.has_monitor:
            return False
        return await self.set("ML001" if on else "ML000")

    async def set_monitor_gain(self, value: int) -> bool:
        if not self._profile.has_monitor:
            return False
        return await self.set(f"ML{max(0, min(int(value), 9)):03d}")

    async def set_preamp(self, value: int) -> bool:
        if not self._profile.preamp_labels:
            return False
        return await self.set("PA1" if int(value) else "PA0")

    async def get_preamp(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.preamp_labels:
            return None
        resp = await self.query("PA", timeout=timeout)
        if resp and len(resp) >= 3:
            return 1 if resp[2] == "1" else 0
        return None

    async def set_attenuator(self, value: int) -> bool:
        if not self._profile.att_steps:
            return False
        return await self.set(f"RA{1 if int(value) else 0:02d}")

    async def get_attenuator(self, timeout: Optional[float] = None) -> Optional[int]:
        if not self._profile.att_steps:
            return None
        resp = await self.query("RA", timeout=timeout)
        if resp and len(resp) >= 4:
            return 1 if resp[3] == "1" else 0
        return None

    # ── Bulk state ──────────────────────────────────────────────────

    async def initial_state_sync(self) -> dict:
        p = self._profile
        state: dict = {}
        pairs = [
            ("vfo_a_freq", lambda: self.get_frequency("A")),
            ("vfo_b_freq", lambda: self.get_frequency("B")),
            ("active_vfo", self.get_active_vfo),
            ("mode", self.get_mode),
            ("filter_width", self.get_filter_width),
            ("tx_status", self.get_ptt),
            ("s_meter", self.get_s_meter),
        ]
        if p.has_af_gain:
            pairs.append(("af_gain", self.get_af_gain))
        if p.has_rf_gain:
            pairs.append(("rf_gain", self.get_rf_gain))
        if p.has_power_set:
            pairs.append(("rf_power", self.get_rf_power))
        if p.has_agc:
            pairs.append(("agc", self.get_agc))
        if p.has_squelch:
            pairs.append(("squelch", self.get_squelch))
        if p.preamp_labels:
            pairs.append(("preamp", self.get_preamp))
        if p.att_steps:
            pairs.append(("attenuator", self.get_attenuator))
        for field, getter in pairs:
            value = await getter()
            if value is not None:
                state[field] = value
        return state
