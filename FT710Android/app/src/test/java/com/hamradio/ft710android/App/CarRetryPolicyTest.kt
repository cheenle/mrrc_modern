package com.hamradio.ft710android.App

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 车机版自动登录/重连的退避策略（纯逻辑）。 */
class CarRetryPolicyTest {
    @Test
    fun `backoff walks 1 2 4 8 15 30 seconds and caps at 30s`() {
        val p = CarRetryPolicy()
        assertEquals(1_000L, p.nextDelayMs())
        assertEquals(2_000L, p.nextDelayMs())
        assertEquals(4_000L, p.nextDelayMs())
        assertEquals(8_000L, p.nextDelayMs())
        assertEquals(15_000L, p.nextDelayMs())
        assertEquals(30_000L, p.nextDelayMs())
        assertEquals(30_000L, p.nextDelayMs())
        assertEquals(30_000L, p.nextDelayMs())
        assertEquals(8, p.attempts)
    }

    @Test
    fun `reset starts from the beginning again`() {
        val p = CarRetryPolicy()
        p.nextDelayMs()
        p.nextDelayMs()
        p.nextDelayMs()
        assertEquals(3, p.attempts)
        p.reset()
        assertEquals(0, p.attempts)
        assertEquals(1_000L, p.nextDelayMs())
    }

    @Test
    fun `auth failures do not auto retry but network failures do`() {
        assertFalse(CarRetryPolicy.shouldAutoRetry(401))
        assertFalse(CarRetryPolicy.shouldAutoRetry(429))
        assertTrue(CarRetryPolicy.shouldAutoRetry(0))
        assertTrue(CarRetryPolicy.shouldAutoRetry(500))
        assertTrue(CarRetryPolicy.shouldAutoRetry(408))
    }
}
