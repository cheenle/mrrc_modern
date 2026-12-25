package com.hamradio.ft710android.Spectrum

import org.junit.Assert.assertEquals
import org.junit.Test

class ScopeAxisTest {
    @Test
    fun `axis labels span top to bottom in four steps`() {
        assertEquals(listOf(0, -20, -40, -60), ScopeAxis.LABELS_DB)
        assertEquals(4, ScopeAxis.LABELS_DB.size)
    }

    @Test
    fun `db maps linearly onto the trace height`() {
        assertEquals(0f, ScopeAxis.yForDb(0, 100f), 0.001f)
        assertEquals(50f, ScopeAxis.yForDb(-30, 100f), 0.001f)
        assertEquals(100f, ScopeAxis.yForDb(-60, 100f), 0.001f)
        assertEquals(ScopeAxis.yForDb(-20, 120f), ScopeAxis.yForDb(-20, 100f) * 1.2f, 0.001f)
    }

    @Test
    fun `grid lines are every ten db`() {
        assertEquals(listOf(0, -10, -20, -30, -40, -50, -60), ScopeAxis.GRID_DB)
    }
}
