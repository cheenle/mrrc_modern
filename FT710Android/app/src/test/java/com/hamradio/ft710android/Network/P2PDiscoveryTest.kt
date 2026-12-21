package com.hamradio.ft710android.Network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class P2PDiscoveryTest {
    @Test fun `parseDirectUrls keeps https only and dedupes`() {
        val json = """{"enabled":true,"state":"direct","urls":["https://bg1sb-p2p.mrrc.vlsc.net:8888","http://bad","https://bg1sb-p2p.mrrc.vlsc.net:8888"],"reason":""}"""
        assertEquals(listOf("https://bg1sb-p2p.mrrc.vlsc.net:8888"), P2PDiscovery.parseDirectUrls(json))
        assertEquals(emptyList<String>(), P2PDiscovery.parseDirectUrls("not json"))
    }

    @Test fun `chooseBase prefers direct when not cooling down`() {
        val entry = "https://bg1sb.mrrc.vlsc.net"
        val direct = listOf("https://bg1sb-p2p.mrrc.vlsc.net:8888")
        assertEquals(direct[0], P2PDiscovery.chooseBase(entry, direct, nowMs = 1000, cooldownUntilMs = 0))
        assertEquals(entry, P2PDiscovery.chooseBase(entry, direct, nowMs = 1000, cooldownUntilMs = 5000))
        assertEquals(entry, P2PDiscovery.chooseBase(entry, emptyList(), nowMs = 1000, cooldownUntilMs = 0))
    }

    @Test fun `request builds bearer header and entry path`() {
        val req = P2PDiscovery.p2pRequest("https://bg1sb.mrrc.vlsc.net/", "tok")
        assertEquals("https://bg1sb.mrrc.vlsc.net/api/p2p", req.first)
        assertEquals("Bearer tok", req.second)
    }

    @Test fun `fallback delay constant is short`() {
        assertTrue(P2PDiscovery.FALLBACK_DELAY_MS <= 5000)
        assertTrue(P2PDiscovery.COOLDOWN_MS == 60_000L)
    }
}
