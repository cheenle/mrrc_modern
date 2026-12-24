"""MRRC Watch provisioning on top of the box's shared ESP flasher."""
from __future__ import annotations

import passport_flash as shared

NAMESPACE = "mrrc"
NVS_SIZE = 0x4000
STRING_KEYS = ("ssid", "pass", "host", "srv_pass")
INT_RANGES = {
    "port": (1, 65535),
    "mic_gain": (0, 36),
    "volume": (0, 100),
    "backlight": (5, 100),
}


def fill_server_defaults(values: dict, *, web_password: str,
                         cert_path: str = "", reader=None) -> dict:
    """补齐页面**不发**、但 NVS 里必需的服务器口令。

    Watch 1.0.0 removed the server-certificate NVS key (commit "net: no server
    certificate in the configuration"; the firmware keeps TLS encrypted without
    pinning and no longer reads ``tls_cert``).  watch_flash.py still carried the
    old ``tls_cert`` string key, so a box whose fullchain had grown past NVS's
    4000-byte string limit (BG2HCO's Let's Encrypt fullchain is 6207 B) failed
    every Watch flash with ``NVS string value for 'tls_cert' is 6208 bytes``.
    Only the web password is filled now.  ``cert_path`` / ``reader`` are kept
    as ignored keyword arguments so an older server.py's call shape still works
    when only this module is hot-patched onto a box.
    """
    out = dict(values)
    if not out.get("srv_pass"):
        out["srv_pass"] = str(web_password or "")
    return out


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
