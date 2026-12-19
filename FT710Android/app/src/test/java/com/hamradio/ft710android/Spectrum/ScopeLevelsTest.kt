package com.hamradio.ft710android.Spectrum

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ScopeLevelsTest {
    private fun bins(value: Int) = IntArray(ScopeColumns.BINS) { value }

    @Test fun `column aggregation keeps mean and max over the same bucket`() {
        // 第 0 列覆盖 bins [0,2)（x*850/410）；前 2 个点 10/20 → 均值 15、最大 20
        val b = IntArray(ScopeColumns.BINS) { 7 }
        b[0] = 10
        b[1] = 20
        val mean = ScopeColumns.mean(b)
        val max = ScopeColumns.max(b)
        assertEquals(ScopeColumns.COLS, mean.size)
        assertEquals(ScopeColumns.COLS, max.size)
        assertEquals(15, mean[0])
        assertEquals(20, max[0])
        // 其余列是 7
        assertEquals(7, mean[1])
        assertEquals(7, max[1])
    }

    @Test fun `first frame primes floor and peak from p20 and max, min span 24`() {
        val lv = ScopeLevels()
        assertFalse(lv.primed)
        lv.update(bins(100))
        assertTrue(lv.primed)
        // 所有列 = 100：p20=100、max=100 → peak 被抬到 floor+24
        assertEquals(100, lv.floor)
        assertEquals(124, lv.peak)
        // 恒定帧相对本底没有高度；高度平滑从 0 起步
        assertTrue(lv.heights.all { it == 0f })
    }

    @Test fun `floor and peak follow 3-4 and 7-8 EMA, trace height smooths 3-4`() {
        val lv = ScopeLevels()
        lv.update(bins(10))
        assertEquals(10, lv.floor)
        assertEquals(34, lv.peak) // 10 + 24

        lv.update(bins(20))
        // floor = (10*3 + 20)/4 = 12；peak = (34*7 + 20)/8 = 32 → span<24 → 36
        assertEquals(12, lv.floor)
        assertEquals(36, lv.peak)
        // h = (20-12)/24 = 1/3；高度 = (0*3 + 1/3)/4 = 1/12
        assertEquals(1f / 12f, lv.heights[0], 0.001f)
    }

    @Test fun `waterfall level maps raw columns through shared floor and peak to 0-63`() {
        val lv = ScopeLevels()
        lv.update(bins(10)) // floor=10, peak=34, span=24
        assertEquals(0, lv.waterfallLevel(10))
        assertEquals(0, lv.waterfallLevel(0))
        assertEquals(63, lv.waterfallLevel(34))
        assertEquals(63, lv.waterfallLevel(200))
        // 中间值按整数截断： (22-10)*63/24 = 31
        assertEquals(31, lv.waterfallLevel(22))
    }

    @Test fun `manual floor and ceil override the adaptive range, defaults keep adaptive`() {
        val lv = ScopeLevels()
        // 默认 5/220 → 自适应
        lv.update(bins(100))
        assertEquals(100, lv.floor)
        assertEquals(124, lv.peak) // min span 24
        // 拖动 Floor/Ceil（非默认值）→ 固定范围（旧版语义）
        lv.update(bins(100), manualFloor = 50, manualCeil = 150)
        assertEquals(50, lv.floor)
        assertEquals(150, lv.peak)
        // 非法范围（ceil <= floor）回退自适应，不会除零
        lv.update(bins(100), manualFloor = 180, manualCeil = 100)
        assertTrue(lv.peak > lv.floor)
        // 回到默认值 → 恢复自适应（EMA 状态一直在跟随）
        lv.update(bins(100))
        assertEquals(100, lv.floor)
        assertEquals(124, lv.peak)
    }

    @Test fun `peak tracks a strong signal while floor stays at the noise mass`() {
        val lv = ScopeLevels()
        val noise = bins(60)
        lv.update(noise)
        // 往前 10% 的列放一个强信号
        val sig = IntArray(ScopeColumns.BINS) { 60 }
        for (i in 0 until 85) sig[i] = 200
        lv.update(sig)
        assertTrue("peak should rise toward the signal", lv.peak > 60)
        assertTrue("floor should stay near the noise", lv.floor in 50..70)
        // 强信号所在的列高度应高于底噪列
        assertTrue(lv.heights[0] > lv.heights[ScopeColumns.COLS - 1])
    }
}
