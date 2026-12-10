"""Yaesu FT-710 backend package.

``FT710Backend`` is resolved on first attribute access (PEP 562), not when the
package is imported.  Reason: the FT-4222 scope pipe is started as a *package
module* (``python -m backends.ft710.scope_pipe``), so a package-level
``from backends.ft710.backend import FT710Backend`` dragged pyserial, numpy and
``config`` into a subprocess whose **stdout is the binary spectrum frame
channel** — ~0.4 s of imports on the box, and any ``print()`` among them lands
in the frame stream (2026-12-10: one config warning cost a whole waterfall,
bundle ``20261210-081114-7799``).  ``backends.create_backend()`` imports
``backends.ft710.backend`` by path, so nothing depends on this being eager.
"""
from typing import TYPE_CHECKING

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from backends.ft710.backend import FT710Backend

__all__ = ["FT710Backend"]


def __getattr__(name: str):
    """Import the backend only when someone actually asks for it."""
    if name == "FT710Backend":
        from backends.ft710.backend import FT710Backend
        return FT710Backend
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
