"""
Shared Xiegu behaviour that is neither a profile field nor a wire fact
=====================================================================
Two things are the same for every Xiegu model in this repo and are worth
writing once:

1. **Address discovery.**  Xiegu publishes no stable CI-V address — a G90
   answers on ``0x70`` or ``0x88`` depending on the unit, a G7250 on ``0xA4``
   or ``0xA0``.  ``connect()`` walks the profile's evidence-backed candidates
   and keeps the first one that answers a *frequency read*; a controller that
   merely opened the port proves nothing about which address the radio is on.
2. **The failure message.**  "Connected, silent, no explanation" is the exact
   shape of a wrong address, a wrong baud rate and a wrong cable at the same
   time.  Each model knows the most likely one (the G90's CAT link lives on the
   display unit's 3.5 mm jack, not the rear panel), so the probe prints it.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("xiegu.backend")


class AddressDiscoveryMixin:
    """``_address_candidates()`` + ``_connect_serial()`` for a Xiegu backend.

    Host requirements: ``_profile``, ``_display_name``, ``_port``, ``_baud``,
    ``_civ``, ``_make_controller(addr)``, ``_pinned_civ_addr()`` and
    ``_cat_port_hint()``.  ``resolved_civ_addr`` is filled in on success.
    """

    #: The CI-V address that actually answered (None until connect succeeds).
    resolved_civ_addr: Optional[int] = None

    # ── Overridable per model ──────────────────────────────────────

    def _pinned_civ_addr(self) -> str:
        """Operator-pinned address from the env file, or ``""``.

        Overridden per model so the log can name the variable that pins it
        (``MRRC_G90_CIV_ADDR`` vs ``MRRC_G7250_CIV_ADDR``): a pin that silently
        does not apply is how an operator spends an evening on a cable.
        """
        return ""

    def _cat_port_hint(self) -> str:
        """One sentence appended to the 'no address answered' error."""
        return ""

    # ── Shared behaviour ───────────────────────────────────────────

    def _address_candidates(self) -> tuple:
        """Addresses to try: an operator pin wins, else the profile's list.

        When pinned we do not second-guess the operator — one attempt and a
        clear log line, not four.
        """
        pinned = str(self._pinned_civ_addr() or "").strip()
        if pinned:
            try:
                return (int(pinned, 0),)
            except ValueError:
                logger.warning("%r is not a CI-V address — ignoring the pin",
                               pinned)
        candidates = tuple(getattr(self._profile, "civ_addr_candidates", ()) or ())
        return candidates or (self._profile.civ_addr,)

    async def _connect_serial(self) -> bool:
        """Open the port and find the radio's CI-V address.

        Unlike the Icom models we cannot assume an address, and unlike the
        FT-710 there is no second port to fall back on — so a radio that
        answers on 0x88 instead of 0x70 must still connect, or the operator
        sees "connected to nothing" with a healthy cable.
        """
        for addr in self._address_candidates():
            controller = self._make_controller(addr)
            self._civ = controller
            if not await controller.connect():
                await controller.disconnect()
                continue
            try:
                freq = await controller.get_frequency(timeout=0.6)
            except Exception as e:                                 # noqa: BLE001
                logger.debug("%s probe 0x%02X: no frequency answer (%s)",
                             self._display_name, addr, e)
                freq = None
            if freq:
                self.resolved_civ_addr = addr
                logger.info(
                    "%s answered on CI-V 0x%02X at %s (%d baud), %d Hz",
                    self._display_name, addr, self._port, self._baud, freq)
                return True
            logger.debug("%s probe 0x%02X: connected but silent",
                         self._display_name, addr)
            await controller.disconnect()
        logger.error(
            "%s did not answer on any CI-V address %s on %s at %d baud.%s",
            self._display_name,
            ", ".join(f"0x{a:02X}" for a in self._address_candidates()),
            self._port, self._baud, self._cat_port_hint())
        return False
