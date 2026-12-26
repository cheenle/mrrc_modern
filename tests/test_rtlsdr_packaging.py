"""打包契约：librtlsdr0 / udev / DVB 黑名单 / libsdr_dsp 移出 MRRC_SDR 门。"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGES = os.path.join(ROOT, "packaging", "common", "packages.txt")
LAYER = os.path.join(ROOT, "packaging", "common", "mrrc-service-layer.sh")
UPDATE = os.path.join(ROOT, "linux", "mrrc_update.sh")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class RtlsdrPackagingTests(unittest.TestCase):
    def setUp(self):
        self.packages = _read(PACKAGES)
        self.layer = _read(LAYER)
        self.update = _read(UPDATE)

    def test_librtlsdr0_is_an_image_package(self):
        names = [line.strip() for line in self.packages.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        self.assertIn("librtlsdr0", names)

    def test_service_layer_installs_udev_rule_and_blacklist(self):
        self.assertIn("66-rtlsdr.rules", self.layer)
        self.assertIn('idVendor}=="0bda"', self.layer)
        self.assertIn('idProduct}=="2832"', self.layer)
        self.assertIn("mrrc-rtlsdr.conf", self.layer)
        for mod in ("dvb_usb_rtl28xxu", "rtl2832_sdr"):
            self.assertIn(f"blacklist {mod}", self.layer)

    def test_dsp_library_is_built_outside_the_mrrc_sdr_gate(self):
        gate_at = self.layer.index('if [ "${MRRC_SDR:-on}" = "off" ]')
        before = self.layer[:gate_at]
        self.assertIn("libsdr_dsp.so", before)
        after = self.layer[gate_at:]
        self.assertIn("libsdrplay_api.so.3.15", after)
        self.assertIn("sdrplay.service", after)

    def test_update_script_always_rebuilds_dsp_and_adds_rtlsdr_access(self):
        guards = [line for line in self.update.splitlines()
                  if "sdr_dsp.c" in line and line.strip().startswith("if ")]
        self.assertTrue(guards, "the update script has no sdr_dsp.c rebuild block")
        for line in guards:
            self.assertNotIn("MRRC_SDR", line)
        self.assertIn("66-rtlsdr.rules", self.update)
        self.assertIn("mrrc-rtlsdr.conf", self.update)
        for forbidden in ("66-sdrplay.rules", "systemctl enable sdrplay"):
            self.assertNotIn(forbidden, self.update)


if __name__ == "__main__":
    unittest.main()
