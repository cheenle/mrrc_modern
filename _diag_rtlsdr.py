#!/usr/bin/env python3
"""RTL-SDR 只读体检（design 2026-12-26 §9）。

在盒子上跑：
    /opt/mrrc_modern/venv/bin/python _diag_rtlsdr.py
    ... --probe 14270000,7074000,106040000,145500000

做的事（只读、不发射——RTL-SDR 也没有发射通路）：
  1. 列出设备（名称）、librtlsdr 是否可加载
  2. 调谐器、增益表、写采样率再读回
  3. 各频点调谐（direct sampling auto）与一段 IQ 的 RMS / 峰值
  4. 输出可粘贴的 Markdown 报告
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time

import numpy as np

from backends.rtlsdr import rtl


def _rms_and_peak(dev, samples: int) -> tuple[float, int]:
    # librtlsdr 输出的是 **uint8** I/Q 对（每个复样本 2 字节），并且 read_sync
    # 要求字节数是 512 的倍数（否则当场返回 -1）——所以把复样本数对齐到 256
    # 的倍数。2026-12-26 曾按 int16（4 字节/样本）读，把 8bit 流误解成 int16，
    # 报告里的 RMS/峰值全是假数（满幅噪声），据此写的"增益不响应"结论作废。
    samples = max(256, int(samples) - (int(samples) % 256))
    buf = (ctypes.c_ubyte * (samples * 2))()
    got = dev.read_sync(buf, samples * 2)
    if got <= 0:
        return 0.0, 0
    n = min(samples, got // 2) * 2
    u8 = np.frombuffer(buf, dtype=np.uint8, count=n).astype(np.float64)
    if u8.size == 0:
        return 0.0, 0
    v = (u8 - 127.5) / 127.5
    rms = float(np.sqrt(np.mean(v * v)))
    peak = int(round(float(np.max(np.abs(v))) * 32768.0))
    return rms, peak


def probe(device: str = "",
          probes=(14_270_000, 7_074_000, 106_040_000, 145_500_000),
          fs: int = 2_400_000, samples: int = 72_000, lib=None) -> dict:
    report = {"ok": False, "error": "", "devices": [], "tuner": "",
              "gains": [], "sample_rate": 0, "sample_rate_ok": False,
              "rows": []}
    if lib is None:
        try:
            lib = rtl.RTLDevice.load_library()
        except Exception as exc:                 # noqa: BLE001
            report["error"] = str(exc)
            return report
    # ctypes 的原型必须先绑：否则 rtlsdr_get_device_name 的默认 restype 是
    # c_int，返回值没有 .decode()（2026-12-26 真机第一次跑就撞上）。
    rtl.RTLDevice._bind(lib)
    try:
        count = int(lib.rtlsdr_get_device_count())
    except Exception as exc:                     # noqa: BLE001
        report["error"] = f"rtlsdr_get_device_count: {exc}"
        return report
    for i in range(count):
        raw = lib.rtlsdr_get_device_name(ctypes.c_uint32(i))
        report["devices"].append(raw.decode(errors="replace") if raw else "?")
    try:
        dev = rtl.RTLDevice.open(device, lib=lib)
    except Exception as exc:                     # noqa: BLE001
        report["error"] = str(exc)
        return report
    try:
        report["tuner"] = dev.tuner_name()
        report["gains"] = list(dev.gains())
        rc = dev.set_sample_rate(fs)
        got = int(dev.get_sample_rate())
        report["sample_rate"] = got
        report["sample_rate_ok"] = bool(rc == 0 and abs(got - fs) <= fs // 1000)
        dev.set_gain_mode(False)
        in_direct = False
        for hz in probes:
            ok, in_direct = rtl.tune_center(dev, int(hz), "auto", in_direct)
            if not ok:
                report["rows"].append({
                    "hz": int(hz), "ok": False, "rms_dbfs": None, "peak": 0,
                    "direct_sampling": bool(in_direct)})
                continue
            dev.reset_buffer()
            time.sleep(0.05)
            rms, peak = _rms_and_peak(dev, samples)
            db = 20.0 * float(np.log10(rms)) if rms > 0 else -120.0
            report["rows"].append({
                "hz": int(hz), "ok": True, "rms_dbfs": round(db, 1),
                "peak": peak, "direct_sampling": bool(in_direct)})
        report["ok"] = True
    except Exception as exc:                     # noqa: BLE001
        report["error"] = str(exc)
    finally:
        try:
            dev.close()
        except Exception:                        # noqa: BLE001
            pass
    return report


def render(report: dict) -> str:
    lines = ["## RTL-SDR 体检", ""]
    if report.get("error"):
        lines.append(f"- **错误**：{report['error']}")
    lines.append(f"- 设备：{', '.join(report.get('devices') or []) or 'none'}")
    lines.append(f"- 调谐器：{report.get('tuner') or '?'}")
    lines.append(f"- 增益表 (0.1 dB)：{report.get('gains') or []}")
    lines.append(f"- 采样率：{report.get('sample_rate')} "
                 f"(ok={report.get('sample_rate_ok')})")
    lines.append("")
    lines.append("| 频率 Hz | 调谐 | direct sampling | RMS dBFS | peak |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in report.get("rows", []):
        lines.append("| {hz} | {ok} | {ds} | {rms} | {peak} |".format(
            hz=row["hz"], ok="✓" if row["ok"] else "✗",
            ds="on" if row["direct_sampling"] else "off",
            rms=row["rms_dbfs"], peak=row["peak"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RTL-SDR read-only field check")
    ap.add_argument("--device", default="")
    ap.add_argument("--probe", default="14270000,7074000,106040000,145500000")
    ap.add_argument("--fs", type=int, default=2_400_000)
    ap.add_argument("--samples", type=int, default=72_000)
    args = ap.parse_args(argv)
    probes = [int(x) for x in args.probe.split(",") if x.strip()]
    report = probe(args.device, probes, args.fs, args.samples)
    print(render(report))
    return 0 if report.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
