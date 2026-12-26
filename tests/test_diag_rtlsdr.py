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


class RmsReadTests(unittest.TestCase):
    def test_read_length_is_a_multiple_of_512_bytes(self):
        class _Dev:
            nbytes = None

            def read_sync(self, buf, nbytes):
                self.nbytes = int(nbytes)
                return int(nbytes)

        dev = _Dev()
        diag._rms_and_peak(dev, 72_000)
        self.assertEqual(dev.nbytes % 512, 0)
        self.assertGreater(dev.nbytes, 0)

    def test_rms_decodes_unsigned_8bit_iq_not_int16(self):
        import ctypes
        class _Dev:
            def __init__(self, fill):
                self.fill = fill
            def read_sync(self, buf, nbytes):
                ctypes.memset(buf, self.fill, int(nbytes))
                return int(nbytes)
        # 128 = zero level in librtlsdr's uint8 I/Q stream -> silence, not a
        # full-scale tone (the old int16 reading reported -4 dBFS here).
        rms0, peak0 = diag._rms_and_peak(_Dev(128), 4800)
        self.assertLess(rms0, 0.01)
        self.assertLess(peak0, 1000)
        # 255 = +full scale -> rms ~1.0, peak ~32768
        rms1, peak1 = diag._rms_and_peak(_Dev(255), 4800)
        self.assertGreater(rms1, 0.99)
        self.assertGreater(peak1, 32000)


class ProbeWithFakeLibTests(unittest.TestCase):
    def test_probe_binds_the_library_before_listing_devices(self):
        from tests.test_rtlsdr_rtl import _FakeLib
        report = diag.probe("", (14_270_000,), fs=2_400_000, samples=4800,
                            lib=_FakeLib())
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["devices"], ["RTL2832U FC0013"])
        self.assertEqual(report["tuner"], "FC0013")
        self.assertTrue(report["sample_rate_ok"])
        self.assertEqual(report["rows"][0]["hz"], 14_270_000)
        self.assertTrue(report["rows"][0]["ok"])


if __name__ == "__main__":
    unittest.main()
