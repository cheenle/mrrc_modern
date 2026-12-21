"""p2p_nat.py 的测试：XML/SSDP/SOAP/IPv6 全部注入，不开端口不碰路由器。"""
from __future__ import annotations

import unittest

import p2p_nat


IGD_XML = """<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <device>
    <deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:1</deviceType>
    <serviceList>
      <service>
        <serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
        <controlURL>/ctl/IPConn</controlURL>
      </service>
      <service>
        <serviceType>urn:schemas-upnp-org:service:Layer3Forwarding:1</serviceType>
        <controlURL>/ctl/L3F</controlURL>
      </service>
    </serviceList>
  </device>
</root>
"""


class DiscoveryTests(unittest.TestCase):
    def test_parse_description_finds_wan_service_and_resolves_relative_control_url(self):
        info = p2p_nat.parse_igd_description(IGD_XML, "http://192.168.1.1:5000/desc.xml")
        self.assertEqual(info["service_type"], "urn:schemas-upnp-org:service:WANIPConnection:1")
        self.assertEqual(info["control_url"], "http://192.168.1.1:5000/ctl/IPConn")

    def test_parse_description_rejects_xml_without_wan_service(self):
        self.assertIsNone(p2p_nat.parse_igd_description(
            "<root xmlns='urn:schemas-upnp-org:device-1-0'><device/></root>",
            "http://192.168.1.1/desc.xml"))

    def test_discover_tries_next_location_after_fetch_error(self):
        fetched = []

        def fetch(url):
            fetched.append(url)
            if url.endswith("/bad.xml"):
                raise OSError("timeout")
            return IGD_XML

        info = p2p_nat.discover_igd(
            search=lambda timeout: ["http://192.168.1.1/bad.xml",
                                    "http://192.168.1.1/desc.xml"],
            fetch=fetch, timeout=0.1)
        self.assertEqual(len(fetched), 2)
        self.assertEqual(info["location"], "http://192.168.1.1/desc.xml")

    def test_discover_returns_none_when_no_location(self):
        self.assertIsNone(p2p_nat.discover_igd(search=lambda timeout: [],
                                               fetch=lambda url: IGD_XML))


class PublicIpTests(unittest.TestCase):
    def test_public_unicast_only(self):
        self.assertTrue(p2p_nat.is_public_ipv4("8.8.8.8"))
        for bad in ("192.168.1.5", "100.64.1.2", "10.0.0.1", "127.0.0.1",
                    "169.254.1.1", "0.0.0.0", "203.0.113.7", "nope"):
            self.assertFalse(p2p_nat.is_public_ipv4(bad), bad)


if __name__ == "__main__":
    unittest.main()
