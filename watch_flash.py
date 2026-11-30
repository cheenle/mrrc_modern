"""MRRC Watch provisioning on top of the box's shared ESP flasher."""
from __future__ import annotations

import passport_flash as shared

NAMESPACE = "mrrc"
NVS_SIZE = 0x4000
STRING_KEYS = ("ssid", "pass", "host", "srv_pass", "tls_cert")
INT_RANGES = {
    "port": (1, 65535),
    "mic_gain": (0, 36),
    "volume": (0, 100),
    "backlight": (5, 100),
}


def _validated(values: dict) -> dict:
    known = set(STRING_KEYS) | set(INT_RANGES)
    unknown = sorted(set(values) - known)
    if unknown:
        raise shared.NvsError(f"unknown Watch config key(s): {', '.join(unknown)}")
    missing = [key for key in STRING_KEYS + tuple(INT_RANGES) if key not in values]
    if missing:
        raise shared.NvsError(f"missing Watch config key(s): {', '.join(missing)}")

    out = {}
    for key in STRING_KEYS:
        if not isinstance(values[key], str):
            raise shared.NvsError(f"{key} must be a string")
        out[key] = values[key]
    if not values["ssid"] or not values["host"] or not values["srv_pass"]:
        raise shared.NvsError("SSID, server host and server password are required")
    if ("-----BEGIN CERTIFICATE-----" not in values["tls_cert"] or
            "-----END CERTIFICATE-----" not in values["tls_cert"]):
        raise shared.NvsError("tls_cert must be a PEM certificate")

    for key, (low, high) in INT_RANGES.items():
        try:
            value = int(values[key])
        except (TypeError, ValueError):
            raise shared.NvsError(f"{key} must be a number") from None
        if not low <= value <= high:
            raise shared.NvsError(f"{key} out of range: {value}")
        out[key] = value
    if out["mic_gain"] % 3:
        raise shared.NvsError("mic_gain must use 3 dB steps")
    return out


def build_nvs_image(values: dict) -> bytes:
    values = _validated(values)
    entries = [shared._namespace_entry(1, NAMESPACE)]
    entries += [shared._string_entry(1, key, values[key]) for key in STRING_KEYS]
    entries += [shared._i32_entry(1, key, values[key]) for key in INT_RANGES]
    return shared._page(entries, seq=0) + b"\xff" * (NVS_SIZE - shared.NVS_PAGE_SIZE)


def run_flash(*, port: str, merged: str, values: dict, build: shared.Build,
              runner: shared.Runner, workspace: str) -> shared.FlashResult:
    values = _validated(values)
    return shared.run_flash(
        port=port, merged=merged, values=values, build=build,
        runner=runner, workspace=workspace, namespace=NAMESPACE,
        image=build_nvs_image(values), expected=values)


def redact(line: str, values: dict) -> str:
    for key in ("pass", "srv_pass"):
        line = shared.redact(line, str(values.get(key) or ""))
    return line
