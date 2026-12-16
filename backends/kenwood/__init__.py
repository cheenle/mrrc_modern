"""Kenwood ASCII-CAT family (design 2026-12-16).

Lazy exports (PEP 562, same shape as ``backends/ft710``): importing the
profiles never drags in pyserial.
"""
from __future__ import annotations

__all__ = ["KenwoodModelProfile", "PROFILES", "known_models", "get_profile"]


def __getattr__(name: str):
    if name in __all__:
        from backends.kenwood import kenwood_profiles
        return getattr(kenwood_profiles, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
