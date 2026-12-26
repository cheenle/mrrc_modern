"""usb transport：server / first_run / 连接设置对话框对 rtlsdr 的处理。"""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import server
from macos import first_run as fr

ROOT = Path(__file__).resolve().parents[1]


class _Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


class SerialProblemTests(unittest.TestCase):
    def test_usb_model_never_complains_about_a_missing_serial_port(self):
        with mock.patch.object(server, "RADIO_MODEL", "rtlsdr"), \
             mock.patch.object(server, "SERIAL_PORT", ""):
            self.assertEqual(server._serial_port_problem(), "")

    def test_serial_model_still_complains(self):
        with mock.patch.object(server, "RADIO_MODEL", "ft710"), \
             mock.patch.object(server, "SERIAL_PORT", ""):
            self.assertIn("MRRC_SERIAL_PORT", server._serial_port_problem())


class SetupSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env_path = Path(self.tmp.name) / "mrrc.env"
        self.env_path.write_text(
            "MRRC_SERIAL_PORT=/dev/ttyUSB0\n"
            "MRRC_AUDIO_RX_DEVICE=USB Audio CODEC\n"
            "MRRC_AUDIO_TX_DEVICE=USB Audio CODEC\n", encoding="utf-8")

    def _save(self, body):
        import env_store
        with mock.patch.object(server, "_verify_auth", return_value=True), \
             mock.patch.object(server, "_schedule_restart"), \
             mock.patch.object(server, "_config_file_path",
                              return_value=self.env_path):
            response = asyncio.run(server.api_setup_save(_Req(body)))
        return response, env_store.load(self.env_path)

    def test_rtlsdr_saves_without_serial_port_or_host(self):
        response, env = self._save({"radio_model": "rtlsdr"})
        self.assertEqual(response.status_code, 200, response.body)
        self.assertEqual(env["MRRC_RADIO_MODEL"], "rtlsdr")
        self.assertEqual(env["MRRC_SERIAL_PORT"], "/dev/ttyUSB0")
        self.assertEqual(env["MRRC_AUDIO_RX_DEVICE"], "USB Audio CODEC")


class DiagToolTests(unittest.TestCase):
    def test_diag_tool_points_at_the_rtlsdr_script(self):
        from backends.rtlsdr.backend import RTLSDRBackend
        caps = RTLSDRBackend().capabilities
        self.assertEqual(server.diag_tool_for(caps), "_diag_rtlsdr.py")


class FirstRunTests(unittest.TestCase):
    def test_usb_model_counts_as_configured_without_a_port(self):
        env = {"MRRC_WEB_PASSWORD": "S3cret!long", "MRRC_RADIO_MODEL": "rtlsdr",
               "MRRC_SERIAL_PORT": ""}
        self.assertFalse(fr.needs_first_run(env))

    def test_first_run_does_not_probe_serial_ports_for_usb_model(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "mrrc_modern.env"
        path.write_text("MRRC_WEB_PASSWORD=S3cret!long\nMRRC_RADIO_MODEL=rtlsdr\n"
                        "MRRC_SERIAL_PORT=/dev/ttyUSB0\n", encoding="utf-8")
        env = {"MRRC_WEB_PASSWORD": "S3cret!long", "MRRC_RADIO_MODEL": "rtlsdr",
               "MRRC_SERIAL_PORT": "/dev/ttyUSB0"}
        with mock.patch.object(fr, "detect_serial_ports",
                               side_effect=AssertionError("must not probe")):
            result = fr.apply_first_run(env, path, open_func=lambda **kw: None)
        self.assertEqual(result["MRRC_RADIO_MODEL"], "rtlsdr")
        self.assertEqual(result["MRRC_SERIAL_PORT"], "/dev/ttyUSB0")


class DialogTests(unittest.TestCase):
    def test_dialog_offers_the_rtlsdr_option(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="rtlsdr">', html)

    def test_connection_settings_treats_usb_as_field_less(self):
        js = (ROOT / "static" / "modules"
              / "connection_settings.js").read_text(encoding="utf-8")
        self.assertIn("'usb'", js)


if __name__ == "__main__":
    unittest.main()
