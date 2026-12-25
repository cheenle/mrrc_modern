package com.hamradio.ft710android.Data

import org.junit.Assert.assertEquals
import org.junit.Test

class FreqScaleTest {
    @Test fun `scope scale edges are vfo plus or minus half span`() {
        assertEquals(14_220_000L, FreqScale.leftHz(14_270_000, 100_000))
        assertEquals(14_320_000L, FreqScale.rightHz(14_270_000, 100_000))
        assertEquals(13_770_000L, FreqScale.leftHz(14_270_000, 1_000_000))
        assertEquals(14_770_000L, FreqScale.rightHz(14_270_000, 1_000_000))
    }

    @Test fun `fmtMhz follows watch integer kHz truncation`() {
        assertEquals("7.029", FreqScale.fmtMhz(7_029_000))
        // watch 格式按 kHz 截断，不四舍五入
        assertEquals("7.116", FreqScale.fmtMhz(7_116_950))
        assertEquals("14.270", FreqScale.fmtMhz(14_270_000))
        assertEquals("438.500", FreqScale.fmtMhz(438_500_000))
        // 左边缘越过 0 时按 0 显示（watch `if (hz < 0) hz = 0`）
        assertEquals("0.000", FreqScale.fmtMhz(-5))
    }

    @Test fun `five-point frequency axis spans vfo plus or minus half span`() {
        assertEquals(
            listOf(14_220_000L, 14_245_000L, 14_270_000L, 14_295_000L, 14_320_000L),
            FreqScale.fiveHz(14_270_000, 100_000),
        )
        assertEquals("14.220", FreqScale.fmtMhz(FreqScale.fiveHz(14_270_000, 100_000).first()))
        assertEquals("14.270", FreqScale.fmtMhz(FreqScale.fiveHz(14_270_000, 100_000)[2]))
        assertEquals("14.320", FreqScale.fmtMhz(FreqScale.fiveHz(14_270_000, 100_000).last()))
    }

    @Test fun `span label matches watch suffix rules`() {
        assertEquals("1K", FreqScale.spanLabel(1_000))
        assertEquals("100K", FreqScale.spanLabel(100_000))
        assertEquals("500K", FreqScale.spanLabel(500_000))
        assertEquals("1M", FreqScale.spanLabel(1_000_000))
        assertEquals("2M", FreqScale.spanLabel(2_000_000))
    }
}
