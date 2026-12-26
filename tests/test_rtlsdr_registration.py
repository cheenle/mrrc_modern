"""rtlsdr 进注册表：known_models / model_connection / model_verification / create_backend。"""
import unittest

from backends import (
    create_backend, known_models, model_connection, model_verification,
)


class RegistrationTests(unittest.TestCase):
    def test_registered_key(self):
        self.assertIn("rtlsdr", known_models())

    def test_transport_is_usb_and_needs_no_host_or_port(self):
        self.assertEqual(model_connection("rtlsdr"),
                         {"transport": "usb", "host_required": False})

    def test_verification_entry(self):
        entry = model_verification()["rtlsdr"]
        self.assertEqual(entry["name"], "RTL-SDR (RTL2832U)")
        self.assertFalse(entry["verified"])

    def test_create_backend_accepts_serial_style_arguments(self):
        from backends.rtlsdr.backend import RTLSDRBackend
        backend = create_backend("rtlsdr", "/dev/null")
        self.assertIsInstance(backend, RTLSDRBackend)
        self.assertEqual(backend.model, "rtlsdr")


if __name__ == "__main__":
    unittest.main()
