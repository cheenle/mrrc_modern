"""
Xiegu G7250 backend
===================
``RadioBackend`` for the Xiegu G7250 — the first non-Icom, non-Yaesu, non-Kenwood
family in this server.  Its CAT *is* the Icom CI-V command set, so this backend
is the shared CI-V core (``backends/ic7300/``) plus the two things that are
actually different on this radio:

1. **Address discovery.** Xiegu publishes no G7250 CI-V address, so
   ``connect()`` walks ``CANDIDATE_CIV_ADDRESSES`` and keeps the first one that
   answers a frequency read (0xA4 is what the USB port answers on hardware;
   0xA0 is the address the radio reports over its network side).
2. **Capability corrections the vendor table proves.** The G7250 has an
   auto-notch (`16 41`) and Vd/Id meters (`15 15` / `15 16`), which the shared
   IC-7300 capability defaults leave off.

Everything else — spectrum, meters, filters, ATU — comes from the profile in
``xiegu_profiles.py``.

The network link
----------------
Earlier revisions of this file carried a raw-IQ scope producer and an IQ audio
demodulator for the radio's LAN port.  **That model was wrong for this
firmware.**  A third-party reverse-engineering note described a 14-byte tune
frame on 50002 and 768-byte IQ payloads from 50001; on a live unit (2026-11-12)
sixteen frame variants, ten-second listens on 50000/50003/50004 and
CH9121-style probes all drew **zero** responses, while wfview on the same PC
worked.  Its log names the real protocol: Icom's network-radio (RS-BA1) —
50001 control (``I am here`` → login → token → capabilities, the radio calling
itself an *IC-7300*), 50002 CI-V tunnel, 50003 audio at 16 kHz.

That matters for us in one happy way: the radio **does** answer CI-V `0x27`
(the vendor rig file says ``HasSpectrum=true``, 475 bins / 11 segments / amp
160 — the IC-7300 shape), so the waterfall comes from CAT on the USB port, with
no LAN involvement at all.  See ``docs/g7250-wfview-analysis.md``.

That conclusion was still wrong in one respect: the **USB side has no scope at
all** (measured on the field unit, 2026-11-12: `27 00` answers, the waveform
never comes; the network tunnel answers `27 14` with a full 475-bin frame at
~20 fps).  So ``MRRC_G7250_NET=1`` moves the **whole CAT link** onto the network
tunnel (`backends/icom_net/`, address ``0xA0``) *and* takes RX audio from the
50003 stream — the field unit's sound card captured −70 dBFS for days while
wfview heard the radio fine.  Without it the serial port is used, which is
correct for every other model in this repo and merely loses the waterfall here.
TX audio still goes to the sound card: Icom's protocol does carry transmit
audio, but that path has never been exercised on this radio.

Not hardware-verified as a whole: ``verified=False`` gates PTT/TUNE behind
``MRRC_ALLOW_UNVERIFIED_TX=1`` (AD-019/NFR-067).  ``_diag_civ.py --model g7250``
is the field tool.
"""
from __future__ import annotations

import dataclasses
import logging
from typing import Optional

import config
from backends.base import RadioCapabilities
from backends.ic7300.backend import IC7300Backend
from backends.ic7300.civ_codec import MODE_DATA_FLAG
from backends.ic7300.civ_controller import CivController
from backends.xiegu.base import AddressDiscoveryMixin
from backends.xiegu.xiegu_profiles import (
    CANDIDATE_CIV_ADDRESSES,
    DEFAULT_BAUD_RATE,
    G90_BAUD_RATE,
    PROFILES,
)

logger = logging.getLogger("xiegu.backend")


class _CatProxy:
    """``backend.cat`` as the server sees it: one stable object, two paths.

    ``connect()`` is the only call that has to make a decision; every other
    attribute (``get_frequency``, ``send_priority_set_command``,
    ``scope_queue``, …) belongs to whichever ``CivController`` is live at that
    moment.  Delegating per call — rather than copying references — is what
    lets a failed LAN attempt fall back to the serial port after the server has
    already grabbed ``cat``.
    """

    def __init__(self, backend: "G7250Backend") -> None:
        self._backend = backend

    async def connect(self) -> bool:
        backend = self._backend
        # Model-specific one-shot notes (the G7250's retired LAN address) belong
        # on the connect path the server actually uses.
        hook = getattr(backend, "_before_connect", None)
        if hook is not None:
            hook()
        if backend._civ.connected:
            return True
        return await backend._connect_for_server()

    @property
    def connected(self) -> bool:
        return bool(self._backend._civ.connected)

    def __getattr__(self, name):
        return getattr(self._backend._civ, name)


class G7250Backend(AddressDiscoveryMixin, IC7300Backend):
    """RadioBackend for the Xiegu G7250 (100 W HF/6 m direct-sampling SDR)."""

    _profile = PROFILES["g7250"]
    _display_name = "Xiegu G7250"

    def __init__(self, port: str, baud_rate: int = DEFAULT_BAUD_RATE):
        super().__init__(port, baud_rate)
        self._port = port
        try:
            self._baud = int(baud_rate)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"bad baud rate: {baud_rate!r}") from exc
        # CI-V address that actually answered (None until connect succeeds).
        self.resolved_civ_addr: Optional[int] = None
        self._lan_hint_logged = False
        #: The LAN session (control + CAT + audio) when MRRC_G7250_NET is on.
        self._net_client = None
        self._audio = None
        self._net_civ = False

    # ── Connection (address discovery) ─────────────────────────────

    def _pinned_civ_addr(self) -> str:
        return str(getattr(config, "G7250_CIV_ADDR", "") or "")

    def _before_connect(self) -> None:
        self._warn_about_the_lan_hint_once()

    async def _connect_for_server(self) -> bool:
        """The path ``cat.connect()`` takes (server never calls connect())."""
        return await self._connect_preferred()

    def _cat_port_hint(self) -> str:
        return (" Check MRRC_SERIAL_PORT (the CAT port is the radio's USB COMM "
                "port, not its console port) and MRRC_BAUD_RATE (default "
                f"{DEFAULT_BAUD_RATE}).")

    def _make_controller(self, civ_addr: int, *, network: bool = True) -> CivController:
        p = self._profile
        transport = None
        if (network and self._net_client is not None
                and bool(getattr(config, "G7250_NET_CIV", False))):
            from backends.icom_net.transport import NetworkCivTransport
            transport = NetworkCivTransport(self._net_client)
            self._net_civ = True
        return CivController(
            self._port if transport is None else transport.port,
            self._baud,
            civ_addr=civ_addr,
            transceive_cmd=p.transceive_cmd,
            profile=p,
            att_steps=p.att_steps,
            transport=transport,
        )

    # ── LAN session ────────────────────────────────────────────────

    def _net_params(self):
        """(host, user, password) or None — shared by CAT and audio."""
        if not (bool(getattr(config, "G7250_NET", False))
                or bool(getattr(config, "G7250_NET_AUDIO", False))
                or bool(getattr(config, "G7250_NET_CIV", False))):
            return None
        host = (str(getattr(config, "G7250_NET_HOST", "") or "").strip()
                or str(getattr(config, "G7250_LAN_IP", "") or "").strip())
        user = str(getattr(config, "G7250_NET_USER", "") or "").strip()
        password = str(getattr(config, "G7250_NET_PASS", "") or "").strip()
        missing = [name for name, value in (
            ("MRRC_G7250_NET_HOST", host),
            ("MRRC_G7250_NET_USER", user),
            ("MRRC_G7250_NET_PASS", password),
        ) if not value]
        if missing:
            logger.warning(
                "the G7250 LAN path is enabled but %s is not set — using the "
                "serial port and the USB sound card instead", ", ".join(missing))
            return None
        return host, user, password

    def network_client(self):
        """The LAN client, created on first use (one per backend)."""
        if self._net_client is not None:
            return self._net_client
        params = self._net_params()
        if params is None:
            return None
        from backends.icom_net.client import IcomNetworkClient
        host, user, password = params
        self._net_client = IcomNetworkClient(
            host, user, password, client_name="mrrc",
            on_audio=None, on_civ=None)
        logger.info("G7250: LAN session to %s (CI-V 0x%02X expected)",
                    host, CANDIDATE_CIV_ADDRESSES[-1])
        return self._net_client

    async def _connect_network(self) -> bool:
        """Start the LAN session and wait until the radio is streaming."""
        client = self.network_client()
        if client is None:
            return False
        import asyncio as _asyncio
        try:
            await client.start()
        except Exception as e:                                     # noqa: BLE001
            logger.error("G7250 LAN session failed to start: %s", e)
            return False
        deadline = _asyncio.get_running_loop().time() + 10.0
        while _asyncio.get_running_loop().time() < deadline:
            if client.connected and client.civ_port:
                break
            await _asyncio.sleep(0.1)
        if not client.connected:
            logger.error(
                "G7250 LAN session did not open a stream within 10 s "
                "(radio busy? wrong MRRC_G7250_NET_USER/_PASS?) — "
                "falling back to the serial port")
            return False
        # The radio announces its CI-V address in the capabilities reply
        # (0xA0 on the LAN side); the profile's own default is the fallback.
        addr = client.stats.radio_civ_address or self._profile.civ_addr
        self.resolved_civ_addr = addr
        self._net_civ = bool(getattr(config, "G7250_NET_CIV", False))
        controller = self._make_controller(addr)
        self._civ = controller
        if not await controller.connect():
            logger.error("G7250 LAN session is up but the CI-V tunnel did not open")
            return False
        try:
            freq = await controller.get_frequency(timeout=1.0)
        except Exception as e:                                     # noqa: BLE001
            logger.debug("G7250 LAN CI-V probe: no answer (%s)", e)
            freq = None
        if not freq:
            logger.error("G7250 LAN CI-V tunnel is silent — falling back")
            return False
        logger.info(
            "Xiegu G7250 running over its LAN port: CI-V 0x%02X, %d Hz, "
            "CAT + audio + spectrum all from the network", addr, freq)
        return True

    async def connect(self) -> bool:
        """Connect the radio (LAN first when enabled, then the serial port).

        Kept for callers that use the backend directly; ``server.py`` reaches
        the same decision through ``cat`` (see the property below).
        """
        return await self._connect_preferred()

    @property
    def cat(self):
        """The CI-V controller the server drives.

        ``server.py`` does ``cat = backend.cat; await cat.connect()`` — it never
        calls ``connect()`` on the backend — so the LAN-vs-serial decision has
        to happen here.  The returned object is a thin proxy: ``connect()``
        picks the path, everything else delegates to whichever controller is
        live afterwards, so the poll scheduler and ``init_scope`` keep working
        without knowing anything changed.
        """
        if not self._net_civ and bool(getattr(config, "G7250_NET", False)):
            client = self.network_client()
            if client is not None:
                self._civ = self._make_controller(
                    client.stats.radio_civ_address or self._profile.civ_addr)
                self._net_civ = True
        return _CatProxy(self)

    async def _connect_preferred(self) -> bool:
        """LAN first (when enabled), then the serial port."""
        if bool(getattr(config, "G7250_NET", False)):
            if await self._connect_network():
                return True
            logger.warning(
                "G7250: the LAN session did not come up — falling back to the "
                "serial port; the waterfall will stay on the S-meter curve")
            # Rebuild a plain serial controller: the failed attempt left a
            # network-transport one in self._civ.
            self._net_civ = False
            # network=False: the fallback is a *serial* controller, or the loop
            # below would probe four addresses through a tunnel that just
            # failed to open (measured: 40 s of "Opening CI-V over the network
            # transport" for 0xA4/0x88/0x70/0xA0).
            self._civ = self._make_controller(self._profile.civ_addr, network=False)
        return await self._connect_serial()

    async def disconnect(self) -> None:
        await super().disconnect()
        # The LAN session outlives individual CAT reconnects (it carries the
        # audio stream too), so it is only torn down here, on a real disconnect.
        if self._net_client is not None:
            try:
                await self._net_client.stop()
            except Exception as e:                                 # noqa: BLE001
                logger.debug("G7250 LAN session stop: %s", e)

    def _warn_about_the_lan_hint_once(self) -> None:
        """``MRRC_G7250_LAN_IP`` no longer does anything — say so once.

        Operators who set it (the field case that produced it spent three days
        on it) deserve to learn *why* from the log rather than from an empty
        waterfall.
        """
        if self._lan_hint_logged:
            return
        self._lan_hint_logged = True
        if str(getattr(config, "G7250_LAN_IP", "") or "").strip():
            logger.warning(
                "MRRC_G7250_LAN_IP is set but is not used: this radio's LAN port "
                "speaks Icom's network protocol (50001 control / 50002 CI-V / "
                "50003 audio), not the raw IQ stream once assumed here. "
                "Spectrum now comes from CI-V 0x27 on the CAT port — you can "
                "clear the address (see docs/g7250-wfview-analysis.md)")

    # ── Capabilities / tables ──────────────────────────────────────

    @property
    def capabilities(self) -> RadioCapabilities:
        caps = super().capabilities
        return dataclasses.replace(
            caps,
            default_baud=DEFAULT_BAUD_RATE,
            # Both proven by the vendor rig file (docs/wfview-g7250.rig):
            # `16 41` auto notch, `15 15` / `15 16` Vd / Id meters.
            has_auto_notch=True,
            has_vd_id_meters=True,
        )

    def create_audio_handler(self):
        """RX audio over the network when asked, else the sound-card path.

        ``None`` — the default — keeps every existing behaviour: ``server.py``
        then builds the PyAudio handler from ``capabilities``.
        """
        if not bool(getattr(config, "G7250_NET_AUDIO", False)):
            return None
        client = self.network_client()
        if client is None:
            return None
        from audio_handler import AudioHandler
        from backends.icom_net.audio import IcomNetAudioHandler

        caps = self.capabilities
        tx_handler = AudioHandler(rx_rate=caps.audio_rx_rate,
                                  tx_rate=caps.audio_tx_rate,
                                  name_hints=tuple(caps.audio_name_hints))
        self._audio = IcomNetAudioHandler(client, tx_handler=tx_handler)
        logger.info("G7250 RX audio from the radio's network link (%s); "
                    "TX audio still goes to the built-in USB sound card",
                    client.host)
        return self._audio

    @property
    def ui_modes(self) -> list:
        """Mode cycle button: the G7250 has no RTTY (its list is SSB/CW/AM/FM/DIG).

        CW-L stays reachable by name (the radio can be put in CW-R on its own
        panel and that broadcast is decodable) — it is just not in the cycle,
        the same convention the Icom family uses for DV/WFM/PSK.
        """
        return [m for m in super().ui_modes if m != "RTTY-L"]


class G90Backend(AddressDiscoveryMixin, IC7300Backend):
    """RadioBackend for the Xiegu G90 (20 W HF SDR with a built-in ATU).

    Three things are this radio's own, and all three are data rather than code
    branches in the shared CI-V core:

    * the **attenuator is a switch** (``11 01`` / ``11 00``) — sending a dB
      value is not rejected, it means something else;
    * **mode sets go through 0x26** (``26 00 <mode> <data> <filter>``) because
      USB-D/LSB-D is a flag, not a register, and only a data mode makes the
      radio take ACC LINE IN as transmit audio (the hand mic is muted);
    * there is **no CI-V 0x27**, so the waterfall is the S-meter synthesiser
      and ``scope_on`` must not be polled.

    The USB socket carries CAT only — no sound card — so audio arrives through a
    separate interface (Digirig / CE-19 + a USB dongle) and the audio name hints
    are the generic USB-audio ones.

    Not hardware-verified: ``verified=False`` gates PTT/TUNE behind
    ``MRRC_ALLOW_UNVERIFIED_TX=1`` (AD-019/NFR-067).  ``_diag_civ.py --model
    g90`` is the field tool that fills the ``TODO(hw-verify)`` notes in
    ``xiegu_profiles.py``.
    """

    _profile = PROFILES["g90"]
    _display_name = "Xiegu G90"

    #: Poll items this radio has no command for.  The shared controller logs a
    #: refused exchange as ``logger.error``, so leaving them in is one ERROR
    #: line every two seconds — a log flood that buries the real failure.
    _UNSUPPORTED_POLLS = frozenset({"noise_reduction", "scope_on"})

    def __init__(self, port: str, baud_rate: int = G90_BAUD_RATE):
        super().__init__(port, baud_rate)
        self._port = port
        try:
            self._baud = int(baud_rate)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"bad baud rate: {baud_rate!r}") from exc
        #: CI-V address that actually answered (None until connect succeeds).
        self.resolved_civ_addr = None
        #: One warning per process for "plain SSB does not carry our audio".
        self._plain_ssb_warned = False
        # The base class built a controller without the profile's reply
        # timeout; this radio needs the 1 s one (see the profile).
        self._civ = self._make_controller(self._profile.civ_addr)

    # ── Connection ─────────────────────────────────────────────────

    def _make_controller(self, civ_addr: int) -> CivController:
        p = self._profile
        kwargs = {}
        if p.query_timeout_s is not None:
            kwargs["query_timeout"] = p.query_timeout_s
        return CivController(
            self._port,
            self._baud,
            civ_addr=civ_addr,
            transceive_cmd=p.transceive_cmd,
            profile=p,
            att_steps=p.att_steps,
            **kwargs,
        )

    def _pinned_civ_addr(self) -> str:
        return str(getattr(config, "G90_CIV_ADDR", "") or "")

    async def connect(self) -> bool:
        return await self._connect_serial()

    async def _connect_for_server(self) -> bool:
        """The path ``cat.connect()`` takes (server never calls connect()).

        ``server.py`` does ``cat = backend.cat; await cat.connect()``, so the
        address probe has to be reachable through the proxy — a controller
        built in ``__init__`` for one guessed address would be exactly the
        "connected, silent" failure the probe exists to kill.
        """
        return await self._connect_serial()

    @property
    def cat(self):
        """The controller the server drives (address discovery behind it)."""
        return _CatProxy(self)

    def _cat_port_hint(self) -> str:
        return (" The G90's CAT link is the 3.5 mm IO jack on the **display "
                "unit**; the jack on the rear panel does not carry CAT. Also "
                "check MRRC_SERIAL_PORT and MRRC_BAUD_RATE (default "
                f"{G90_BAUD_RATE}).")

    # ── Capabilities / tables ──────────────────────────────────────

    @property
    def capabilities(self) -> RadioCapabilities:
        caps = super().capabilities
        return dataclasses.replace(
            caps,
            default_baud=G90_BAUD_RATE,
            # What this radio demonstrably lacks (Hamlib G90_FUNCS lists them as
            # deliberately absent): NR, auto notch, a CAT power command, mic
            # gain, and A/B + split — the latter two ride on 0x25/0x0F, which
            # only v1.8+ firmware has and nothing here has verified.  Reporting
            # them would put buttons in the UI that cannot work.
            has_noise_reduction=False,
            has_nr_level=False,
            has_nb_level=False,
            has_auto_notch=False,
            has_radio_power=False,
            has_mic_gain=False,
            has_vfo_b=False,
            has_split=False,
            # No CI-V 0x27 waveform on this radio: the waterfall is the S-meter
            # synthesiser, exactly like the Yaesu ASCII-CAT family without a
            # scope (`set_scope_*` must not send anything).  The span table goes
            # with it — advertising the IC-7300's eight spans on a radio that
            # has no scope is data the UI would be right to trust and wrong to
            # draw (the FT-891's capabilities ship `{}` for the same reason).
            scope_type="none",
            scope_spans={},
            scope_speeds=(),
        )

    def settings_poll_items(self) -> list:
        return [(field, getter) for field, getter in super().settings_poll_items()
                if field not in self._UNSUPPORTED_POLLS]

    def tx_meter_items(self) -> list:
        """Only SWR is readable on this radio.

        The vendor extended manual's command table (v1.0.0) says the output
        power meter ``15 11`` "Always returns 255 or 000 in BCD format" — 255
        through the 20 W curve would pin the PWR meter at **20.0 W** for as
        long as the key is down, which is a fabricated reading, not an
        uncalibrated one.  ALC (``15 13``) and COMP (``15 14``) are not in the
        manual's list at all, and Hamlib's ``G90_LEVELS`` lists neither.  SWR
        (``15 12``) *is* in Hamlib's G90 levels and is read back with the
        2-byte BCD form ``g90_get_swr`` expects.
        """
        civ = self._civ
        return [("SWR", "swr_meter", lambda t: civ.get_meter("swr", timeout=t))]

    def slow_poll_items(self) -> list:
        """Squelch yes, mic gain no.

        ``14 0B`` (mic gain) falls under the manual's "anything else returns
        255" row for command 0x14 — polled, it would report 100 % forever on a
        radio that has no CAT mic gain (``capabilities.has_mic_gain`` is
        False for the same reason).
        """
        return [(key, getter) for key, getter in super().slow_poll_items()
                if key != "mic_gain"]

    #: UI mode cycle.  LSB/USB and LSB-D/USB-D are separate choices: the
    #: vendor manual lists all eight combinations, and the operator who wants
    #: the hand mic (plain SSB) or the ACC line input (data mode) has to be
    #: able to pick.  The data variants sit right after their plain sibling.
    _UI_MODE_ORDER = ("LSB", "LSB-D", "USB", "USB-D", "CW-U", "CW-L", "AM", "FM")

    @property
    def ui_modes(self) -> list:
        """Mode cycle: no RTTY on this radio, plus the two data modes."""
        names = self._profile.mode_name_to_num
        return [m for m in self._UI_MODE_ORDER if m in names]

    async def set_mode(self, mode_num: int) -> bool:
        """Set the mode, and say once what plain SSB decides about audio.

        The G90 has an **Input** setting of its own (FUNC → POW on the panel):
        ``Mic`` or ``Line`` (the ACC socket).  Selecting a data mode
        (USB-D/LSB-D) makes the radio pick ``Line`` and mute the hand mic by
        itself on firmware 1.80+ (extended manual p.116); *plain* USB/LSB never
        touches the setting, so whether the browser's audio goes out depends on
        what the panel says.  Choosing plain SSB is the operator's call — one
        warning names the switch instead of a silent carrier.
        """
        register = mode_num & 0xFF
        plain_ssb = not (mode_num & MODE_DATA_FLAG) and register in (0x00, 0x01)
        if plain_ssb and not self._plain_ssb_warned:
            self._plain_ssb_warned = True
            logger.warning(
                "Xiegu G90: selected plain %s. The radio feeds transmit audio "
                "from the ACC socket only while its Input setting is 'Line' "
                "(FUNC → POW on the panel); data modes switch to Line by "
                "themselves on firmware 1.80+, plain SSB never does. Pick "
                "%s-D for computer audio, or set Input=Line on the radio and "
                "either mode works.",
                "LSB" if register == 0x00 else "USB",
                "LSB" if register == 0x00 else "USB")
        return await super().set_mode(mode_num)
