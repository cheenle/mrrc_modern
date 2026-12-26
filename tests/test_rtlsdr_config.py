"""MRRC_RTLSDR_* 的环境解析（与 FLEX_*/SUNSDR_* 同一套 _env* 约定）。"""
import os
import unittest
from unittest import mock

import config


class RtlsdrConfigTests(unittest.TestCase):
    def test_defaults(self):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("MRRC_RTLSDR_") and not k.startswith("FT710_RTLSDR_")}
        with mock.patch.dict(os.environ, env, clear=True):
            import importlib
            importlib.reload(config)
            self.assertEqual(config.RTLSDR_DEVICE, "")
            self.assertEqual(config.RTLSDR_SAMPLE_RATE, 2_400_000)
            self.assertIsNone(config.RTLSDR_GAIN_DB)
            self.assertEqual(config.RTLSDR_PPM, 0)
            self.assertEqual(config.RTLSDR_DIRECT_SAMPLING, "auto")
        importlib.reload(config)

    def test_bad_sample_rate_falls_back_to_default(self):
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_SAMPLE_RATE": "512000"}):
            import importlib
            importlib.reload(config)
            self.assertEqual(config.RTLSDR_SAMPLE_RATE, 2_400_000)
        importlib.reload(config)

    def test_gain_parses_float_and_bad_value_is_none(self):
        import importlib
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_GAIN_DB": "12.5"}):
            importlib.reload(config)
            self.assertEqual(config.RTLSDR_GAIN_DB, 12.5)
        with mock.patch.dict(os.environ, {"MRRC_RTLSDR_GAIN_DB": "abc"}):
            importlib.reload(config)
            self.assertIsNone(config.RTLSDR_GAIN_DB)
        importlib.reload(config)

    def test_baud_table_has_rtlsdr(self):
        self.assertEqual(config._DEFAULT_BAUD_BY_MODEL["rtlsdr"], 115200)
        self.assertEqual(config.default_baud_for("rtlsdr"), 115200)


if __name__ == "__main__":
    unittest.main()
