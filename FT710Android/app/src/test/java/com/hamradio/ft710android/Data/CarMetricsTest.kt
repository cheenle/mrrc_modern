package com.hamradio.ft710android.Data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 车机版尺寸模型（1280×720 基准 → 按 min(w/1280, h/720) 缩放）。
 *
 * 车机屏是 mdpi 大屏（1280×720dp），手机版按手机 dp 写死的字号在车机上小得看不清；
 * 这个模型是车机 UI 的唯一尺寸来源（Composable 里不另写死 dp）。
 */
class CarMetricsTest {
    @Test
    fun `reference 1280x720 dimensions are large and touchable`() {
        val m = CarMetrics(1280, 720)
        assertEquals(1f, m.scale, 0.0001f)
        assertTrue("频率字号应 ≥ 60sp（车机可读）", m.freqFontSize >= 60f)
        assertTrue("状态行字号应 ≥ 20sp", m.statusFontSize >= 20f)
        assertTrue("PTT 行高应 ≥ 140dp（超大 PTT）", m.pttRowHeight >= 140)
        assertTrue("辅助键（CQ/TUNE）≥ 100dp", m.auxButtonSize >= 100)
        assertTrue("AF 按钮 ≥ 64dp 触控下限", m.afButtonSize >= 64)
        assertTrue("记忆格宽 ≥ 140dp", m.memoryCellWidth >= 140)
        assertTrue("记忆格高 ≥ 110dp", m.memoryCellHeight >= 110)
        assertTrue("记忆字号 ≥ 24sp", m.memoryFont("14.270") >= 24f)
        assertTrue("频谱行高应放大到 ≥ 3dp", m.scopeRowHeight >= 3)
        assertTrue("频率 + 状态：左栏应明显窄于右栏", m.leftPaneWidth in 450..580)
        assertTrue("右栏宽度合理", m.rightPaneWidth > 600)
    }

    @Test
    fun `height budget never exceeds the screen`() {
        for ((w, h) in listOf(1280 to 720, 1024 to 600, 1920 to 720, 1920 to 1080)) {
            val m = CarMetrics(w, h)
            // 竖向：上下页边 + 顶栏 + 间隙 + 主内容 = 屏高
            val used = m.pagePad * 2 + m.topRowHeight + m.gap + m.contentHeight
            assertEquals("${w}x$h 竖向预算必须正好填满且不溢出", h, used)
            // 左栏：S 表 + 2 行记忆 + AF 行 + 行间 memoryGap + 两个 gap
            val leftUsed =
                m.smeterHeight + m.memoryCellHeight * 2 + m.memoryGap +
                    m.afRowHeight + m.gap * 2
            assertTrue("${w}x$h 左栏内容(=$leftUsed) 不能超过 contentHeight(=${m.contentHeight})", leftUsed <= m.contentHeight)
            // 左右栏 + 间隙 + 页边 = 屏宽
            assertEquals(w, m.pagePad * 2 + m.leftPaneWidth + m.gap + m.rightPaneWidth)
            // 右栏：频谱 + 间隙 + PTT 行
            val rightUsed = m.spectrumHeight + m.gap + m.pttRowHeight
            assertEquals("${w}x$h 右栏必须正好填满 contentHeight", m.contentHeight, rightUsed)
            // 记忆 3 列 + 2 间隙 ≤ 左栏宽（余数 < 3dp 由 weight 均分）
            val gridUsed = m.memoryCellWidth * 3 + m.memoryGap * 2
            assertTrue("${w}x$h 记忆格宽不能超出左栏", gridUsed <= m.leftPaneWidth && gridUsed >= m.leftPaneWidth - 2)
            // 行动行：2 个辅助键 + 2 间隙 + PTT
            val pttWidth = m.rightPaneWidth - m.auxButtonSize * 2 - m.gap * 2
            assertTrue("${w}x$h PTT 宽度必须充足 ($pttWidth)", pttWidth >= 300)
        }
    }

    @Test
    fun `smaller screen scales proportionally`() {
        val big = CarMetrics(1280, 720)
        val small = CarMetrics(1024, 600)
        assertEquals(0.8f, small.scale, 0.0001f)
        assertTrue(small.freqFontSize < big.freqFontSize)
        assertTrue(small.pttRowHeight < big.pttRowHeight)
        assertTrue(small.memoryCellWidth < big.memoryCellWidth)
        // 依然按可用高度精确填满
        assertEquals(600, small.pagePad * 2 + small.topRowHeight + small.gap + small.contentHeight)
    }

    @Test
    fun `memory font auto-fits long frequencies inside the cell`() {
        val m = CarMetrics(1280, 720)
        val short = m.memoryFont("7.050")
        val long = m.memoryFont("438.500")
        assertTrue("更长的文本字号不能更大", long <= short)
        // 按 0.62em/半角字符估算，任何文本都必须能放进格宽
        for (t in listOf("7.050", "14.270", "438.500", "M1")) {
            val est = m.memoryFont(t) * 0.62f * t.length
            assertTrue("$t 估算宽 $est 不该超过格宽 ${m.memoryCellWidth}", est <= m.memoryCellWidth)
        }
    }

    @Test
    fun `wide screens keep height-limited scale and widen the right pane`() {
        val m = CarMetrics(1920, 720)
        assertEquals(1f, m.scale, 0.0001f)
        val base = CarMetrics(1280, 720)
        assertEquals(base.topRowHeight, m.topRowHeight)
        assertTrue("多出来的宽度更多给右栏", (m.rightPaneWidth - base.rightPaneWidth) > (m.leftPaneWidth - base.leftPaneWidth))
    }
}
