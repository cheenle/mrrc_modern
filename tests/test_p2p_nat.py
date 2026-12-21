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


class GatewayParseTests(unittest.TestCase):
    def test_parse_default_gateway_from_proc_route(self):
        text = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
                "eth1\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\n"
                "eth1\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\n")
        self.assertEqual(p2p_nat.parse_default_gateway(text), "192.168.1.1")
        self.assertEqual(p2p_nat.parse_default_gateway(""), "")


class PublicIpTests(unittest.TestCase):
    def test_public_unicast_only(self):
        self.assertTrue(p2p_nat.is_public_ipv4("8.8.8.8"))
        for bad in ("192.168.1.5", "100.64.1.2", "10.0.0.1", "127.0.0.1",
                    "169.254.1.1", "0.0.0.0", "203.0.113.7", "nope"):
            self.assertFalse(p2p_nat.is_public_ipv4(bad), bad)


SOAP_OK = """<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
  <s:Body><u:AddPortMappingResponse xmlns:u="urn:schemas-upnp-org:service:WANIPConnection:1"/>
  </s:Body></s:Envelope>"""

SOAP_718 = """<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
  <s:Body><s:Fault><detail>
    <UPnPError xmlns="urn:schemas-upnp-org:control-1-0">
      <errorCode>718</errorCode>
      <errorDescription>ConflictInMappingEntry</errorDescription>
    </UPnPError>
  </detail></s:Fault></s:Body>
</s:Envelope>"""

SOAP_EXT_IP = """<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
  <s:Body><u:GetExternalIPAddressResponse xmlns:u="urn:schemas-upnp-org:service:WANIPConnection:1">
    <NewExternalIPAddress>8.8.8.8</NewExternalIPAddress>
  </u:GetExternalIPAddressResponse></s:Body>
</s:Envelope>"""

SOAP_SPECIFIC = """<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
  <s:Body><u:GetSpecificPortMappingEntryResponse xmlns:u="urn:schemas-upnp-org:service:WANIPConnection:1">
    <NewInternalPort>8888</NewInternalPort>
    <NewInternalClient>192.168.1.50</NewInternalClient>
    <NewEnabled>1</NewEnabled>
    <NewLeaseDuration>3600</NewLeaseDuration>
  </u:GetSpecificPortMappingEntryResponse></s:Body>
</s:Envelope>"""

SOAP_714 = SOAP_718.replace("718", "714").replace("ConflictInMappingEntry", "NoSuchEntryInArray")


class _Igd:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, body.decode("utf-8"), headers))
        return self.responses.pop(0)


INFO = {"service_type": "urn:schemas-upnp-org:service:WANIPConnection:1",
        "control_url": "http://192.168.1.1:5000/ctl/IPConn",
        "location": "http://192.168.1.1:5000/desc.xml"}


class SoapTests(unittest.TestCase):
    def test_get_external_ip_and_add_mapping_request_shape(self):
        post = _Igd([SOAP_EXT_IP, SOAP_OK])
        igd = p2p_nat.UpnpIgd(INFO, post=post, timeout=1.0)
        self.assertEqual(igd.get_external_ip(), "8.8.8.8")
        igd.add_mapping(8888, "192.168.1.50", 8888, lease=3600)
        url, body, headers = post.calls[1]
        self.assertEqual(url, "http://192.168.1.1:5000/ctl/IPConn")
        self.assertIn("AddPortMapping", headers["SOAPACTION"])
        for needle in ("<NewExternalPort>8888</NewExternalPort>",
                       "<NewInternalPort>8888</NewInternalPort>",
                       "<NewInternalClient>192.168.1.50</NewInternalClient>",
                       "<NewProtocol>TCP</NewProtocol>",
                       "<NewLeaseDuration>3600</NewLeaseDuration>",
                       "<NewEnabled>1</NewEnabled>"):
            self.assertIn(needle, body)

    def test_error_718_raises_upnp_error_with_code(self):
        igd = p2p_nat.UpnpIgd(INFO, post=_Igd([SOAP_718]), timeout=1.0)
        with self.assertRaises(p2p_nat.UpnpError) as cm:
            igd.add_mapping(8888, "192.168.1.50", 8888)
        self.assertEqual(cm.exception.code, 718)

    def test_verify_mapping_false_on_714_and_true_on_entry(self):
        igd = p2p_nat.UpnpIgd(INFO, post=_Igd([SOAP_714, SOAP_SPECIFIC]), timeout=1.0)
        self.assertFalse(igd.verify_mapping(8888))
        self.assertTrue(igd.verify_mapping(8888))

    def test_delete_mapping_sends_action(self):
        post = _Igd([SOAP_OK])
        igd = p2p_nat.UpnpIgd(INFO, post=post, timeout=1.0)
        igd.delete_mapping(8888)
        _, body, headers = post.calls[0]
        self.assertIn("DeletePortMapping", headers["SOAPACTION"])
        self.assertIn("<NewExternalPort>8888</NewExternalPort>", body)


IPV6_TEXT = """2: eth0    inet6 2409:8a00:1890:1b90::50bc/64 scope global
       valid_lft forever preferred_lft forever
3: eth0    inet6 2409:8a00:1890:1b90:1111:2222:3333:4444/64 scope global temporary
       valid_lft 86000sec preferred_lft 86000sec
4: eth0    inet6 fe80::1/64 scope link
       valid_lft forever preferred_lft forever
5: eth0    inet6 fd00::1/64 scope global
"""


class Ipv6Tests(unittest.TestCase):
    def test_parse_filters_temporary_link_and_ula(self):
        self.assertEqual(p2p_nat.parse_ipv6_global(IPV6_TEXT),
                         ["2409:8a00:1890:1b90::50bc"])

    def test_parse_limits_to_three_and_dedupes(self):
        text = "".join(f"inet6 2606:4700::{i}/64 scope global\n" for i in (1, 1, 2, 3, 4))
        self.assertEqual(p2p_nat.parse_ipv6_global(text, limit=3),
                         ["2606:4700::1", "2606:4700::2", "2606:4700::3"])

    def test_read_ipv6_returns_empty_on_command_failure(self):
        class Proc:
            returncode = 1
            stdout = ""
        self.assertEqual(
            p2p_nat.read_ipv6_addresses(runner=lambda *a, **k: Proc()), [])


if __name__ == "__main__":
    unittest.main()
