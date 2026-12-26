"""_diag_rtlsdr 的报告渲染（不需要硬件）。"""
import unittest

import _diag_rtlsdr as diag


class RenderTests(unittest.TestCase):
    def test_render_lists_the_probe_rows(self):
        report = {
            "ok": True, "error": "", "devices": ["RTL2832U FC0013"],
            "tuner": "FC0013", "gains": [0, 197], "sample_rate": 2400000,
            "sample_rate_ok": True,
            "rows": [
                {"hz": 14_270_000, "ok": True, "rms_dbfs": -32.1, "peak": 900,
                 "direct_sampling": False},
                {"hz": 7_074_000, "ok": True, "rms_dbfs": -60.0, "peak": 40,
                 "direct_sampling": True},
            ],
        }
        text = diag.render(report)
        self.assertIn("FC0013", text)
        self.assertIn("14270000", text)
        self.assertIn("14270000 | ✓ | off | -32.1 | 900", text)
        self.assertIn("7074000 | ✓ | on | -60.0 | 40", text)

    def test_render_surfaces_the_error(self):
        text = diag.render({"ok": False, "error": "no RTL-SDR device found",
                            "devices": [], "tuner": "", "gains": [],
                            "sample_rate": 0, "sample_rate_ok": False, "rows": []})
        self.assertIn("no RTL-SDR device found", text)


class ProbeWithoutHardwareTests(unittest.TestCase):
    def test_probe_reports_library_missing_instead_of_raising(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_LIB": "/nonexistent/librtlsdr.so.0"}):
            report = diag.probe("", (14_270_000,), fs=2_400_000, samples=4800)
        self.assertFalse(report["ok"])
        self.assertIn("librtlsdr", report["error"])


if __name__ == "__main__":
    unittest.main()
