"""MRRC Watch provisioning on top of the box's shared ESP flasher."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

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


def fill_server_defaults(values: dict, *, cert_path: str, web_password: str,
                         reader: Optional[Callable[[str], str]] = None) -> dict:
    """补齐页面**不发**、但 NVS 里必需的两项。

    ``static/watch.js`` 的 payload 只有 port/version/ssid/pass/host/srv_port/srv_pass 与
    三个数字，**没有 tls_cert**；而 ``_validated()`` 要求它是 PEM。于是从网页点「开始刷写」
    每一条都在 ``build_nvs_image()`` 里抛 NvsError，接口回 400——这个功能在网页上从来就
    不可能成功（2026-12-03 在 1.29.13 现场日志里对上：成功的那一条是手搓请求带上了
    tls_cert，页面点的全是 400）。

    服务端补而不是改页面：盒子自己就知道该钉哪张证书（它正在用的那一张），页面无从得知。
    """
    out = dict(values)
    if not out.get("srv_pass"):
        out["srv_pass"] = str(web_password or "")
    if not out.get("tls_cert"):
        load = reader or (lambda path: Path(path).read_text(encoding="utf-8"))
        out["tls_cert"] = load(cert_path)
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
