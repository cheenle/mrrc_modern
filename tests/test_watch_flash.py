import json
import sys
import tempfile
import unittest
from pathlib import Path

import passport_flash as shared
import watch_flash as wf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dev_tools"))
import make_watch_firmware as make_watch  # noqa: E402


CERT = "-----BEGIN CERTIFICATE-----\nabc123\n-----END CERTIFICATE-----\n"
VALUES = {
    "ssid": "home", "pass": "wifi-secret", "host": "192.168.1.217",
    "srv_pass": "server-secret", "tls_cert": CERT, "port": 8888,
    "mic_gain": 18, "volume": 60, "backlight": 80,
}


class WatchNvsTests(unittest.TestCase):
    def test_round_trip_uses_the_watch_namespace_size_and_types(self):
        image = wf.build_nvs_image(VALUES)
        self.assertEqual(len(image), wf.NVS_SIZE)
        self.assertEqual(shared.parse_nvs_image(image), {wf.NAMESPACE: VALUES})

    def test_certificate_must_be_pem(self):
        with self.assertRaises(shared.NvsError):
            wf.build_nvs_image({**VALUES, "tls_cert": "not a certificate"})

    def test_device_values_are_range_checked(self):
        for key, value in (("mic_gain", 17), ("volume", 101), ("backlight", 0), ("port", 0)):
            with self.subTest(key=key), self.assertRaises(shared.NvsError):
                wf.build_nvs_image({**VALUES, key: value})

    def test_both_passwords_are_redacted(self):
        line = "wifi-secret and server-secret"
        self.assertEqual(wf.redact(line, VALUES), "*** and ***")


class WatchCatalogTests(unittest.TestCase):
    def test_nvs_size_and_s3_chip_are_read_from_the_catalog(self):
        doc = {"builds": [{
            "version": "1.0.0", "url": "https://x/watch.bin", "size": 123,
            "sha256": "a" * 64, "chip": "esp32s3", "flashMode": "dout",
            "flashSize": "16MB", "nvsSize": wf.NVS_SIZE,
        }]}
        build = shared.parse_catalog(doc)[0]
        self.assertEqual(build.chip, "esp32s3")
        self.assertEqual(build.flash_mode, "dout")
        self.assertEqual(build.flash_size, "16MB")
        self.assertEqual(build.nvs_size, wf.NVS_SIZE)
        steps = shared.plan_flash("/dev/ttyACM0", "merged.bin", "nvs.bin", build)
        self.assertIn("0x4000", steps[3].argv)


class WatchPublisherTests(unittest.TestCase):
    def test_publisher_writes_a_flashable_s3_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = root / "build"
            (build / "bootloader").mkdir(parents=True)
            (build / "partition_table").mkdir()
            (build / "bootloader/bootloader.bin").write_bytes(b"\xe9" + b"B" * 31)
            (build / "partition_table/partition-table.bin").write_bytes(b"\xaa\x50" + b"P" * 30)
            (build / "mrrc_watch.bin").write_bytes(b"\xe9" + b"A" * 63)
            (build / "flash_args").write_text(
                "--flash_mode dout --flash_freq 80m --flash_size 16MB\n"
                "0x0 bootloader/bootloader.bin\n"
                "0x8000 partition_table/partition-table.bin\n"
                "0x10000 mrrc_watch.bin\n", encoding="utf-8")
            out = root / "watch"
            self.assertEqual(make_watch.main([
                "--build", str(build), "--version", "1.0.0", "--out", str(out),
            ]), 0)
            doc = json.loads((out / "firmware.json").read_text())
            self.assertEqual(doc["product"], "MRRC-Watch")
            row = doc["builds"][0]
            self.assertEqual(row["chip"], "esp32s3")
            self.assertEqual(row["flashMode"], "dout")
            self.assertEqual(row["flashSize"], "16MB")
            self.assertEqual(row["nvsSize"], wf.NVS_SIZE)
            self.assertTrue((out / "mrrc-watch-1.0.0-merged.bin").is_file())
            self.assertEqual(len(shared.parse_catalog(doc)), 1)


if __name__ == "__main__":
    unittest.main()


class ServerDefaultsTests(unittest.TestCase):
    """页面不发的两项必须由服务端补上（2026-12-03：补不上时网页刷机永远 400）。"""

    def test_cert_and_password_are_filled_in(self):
        values = {k: "" for k in wf.STRING_KEYS}
        values.update({"ssid": "AP", "host": "box.example", "port": 8888,
                       "mic_gain": 18, "volume": 60, "backlight": 80})
        out = wf.fill_server_defaults(values, cert_path="/tmp/whatever.pem",
                                      web_password="web-secret",
                                      reader=lambda path: CERT)
        self.assertEqual(out["tls_cert"], CERT)
        self.assertEqual(out["srv_pass"], "web-secret")
        # 补完之后必须能真的生成镜像——这才是「网页点得动」的判据
        self.assertGreater(len(wf.build_nvs_image(out)), 0)

    def test_explicit_values_are_not_overwritten(self):
        values = {k: "x" for k in wf.STRING_KEYS}
        out = wf.fill_server_defaults(values, cert_path="/tmp/whatever.pem",
                                      web_password="web-secret",
                                      reader=lambda path: "SHOULD-NOT-BE-READ")
        self.assertEqual(out["tls_cert"], "x")
        self.assertEqual(out["srv_pass"], "x")

    def test_unreadable_certificate_raises_oserror(self):
        values = {k: "" for k in wf.STRING_KEYS}

        def boom(path):
            raise OSError("no such file")

        with self.assertRaises(OSError):
            wf.fill_server_defaults(values, cert_path="/nope.pem",
                                    web_password="pw", reader=boom)
