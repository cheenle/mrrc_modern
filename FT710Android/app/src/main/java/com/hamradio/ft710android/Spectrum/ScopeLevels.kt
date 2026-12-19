package com.hamradio.ft710android.Spectrum

/**
 * 850 bins → 410 列聚合 —— 逐行对齐 esp32-watch 的 `bins_to_cols_mean/max`
 * （`mrrc-esp32/mrrc-watch/main/ui.c`）：
 *  - 频谱迹线用**列均值**（噪声尖峰会抬高高度、让迹线悬浮在上面）；
 *  - 瀑布用**列最大值**（瀑布是历史，均值会吞掉短促信号）。
 */
object ScopeColumns {
    const val BINS = 850
    const val COLS = 410

    fun mean(
        bins: IntArray,
        cols: Int = COLS,
    ): IntArray = aggregate(bins, cols, takeMax = false)

    fun max(
        bins: IntArray,
        cols: Int = COLS,
    ): IntArray = aggregate(bins, cols, takeMax = true)

    private fun aggregate(
        bins: IntArray,
        cols: Int,
        takeMax: Boolean,
    ): IntArray {
        val out = IntArray(cols)
        val n = bins.size
        for (x in 0 until cols) {
            var a = x * n / cols
            var b = (x + 1) * n / cols
            if (b <= a) b = a + 1
            var sum = 0
            var cnt = 0
            var mx = 0
            var i = a
            while (i < b && i < n) {
                val v = bins[i].coerceIn(0, 255)
                sum += v
                cnt++
                if (v > mx) mx = v
                i++
            }
            out[x] =
                when {
                    takeMax -> mx
                    cnt > 0 -> sum / cnt
                    else -> 0
                }
        }
        return out
    }
}

/**
 * 逐帧自适应归一化 —— 对齐 esp32-watch 的 `spec_frame`（源自 mrrc-touch）：
 *  - 本底 floor = 当前帧列值的 20 百分位，EMA `(old*3 + p20)/4`；
 *  - 峰值 peak = 当前帧列值的最大值，EMA `(old*7 + max)/8`；
 *  - `peak - floor` 至少 [MIN_SPAN]（防止底噪平稳时把噪声放大成满屏）；
 *  - 迹线高度按 3/4 旧值平滑（[TRACE_KEEP]）；瀑布行用**未平滑**的列最大值、
 *    共用同一组 floor/peak 归一到 0..63。
 *
 * 与 watch 的差异只在存储精度：watch 把迹线高度存成像素整数（0..H_PLOT-1），
 * 这里存 0..1 的归一化高度，渲染时再乘画布高度（屏幕高度/密度无关）。
 */
class ScopeLevels(
    val cols: Int = ScopeColumns.COLS,
) {
    var floor: Int = 140
        private set
    var peak: Int = 200
        private set
    var primed: Boolean = false
        private set

    /** 平滑后的迹线高度（0..1），索引 = 逻辑列。 */
    val heights: FloatArray = FloatArray(cols)

    private val hist = IntArray(256)

    /** 喂一帧原始 bins（850 点，0..255）。 */
    fun update(bins: IntArray) {
        if (bins.isEmpty()) return
        val mean = ScopeColumns.mean(bins, cols)
        hist.fill(0)
        var mx = 0
        for (v in mean) {
            val c = v.coerceIn(0, 255)
            hist[c]++
            if (c > mx) mx = c
        }
        val want = (cols / 5).coerceAtLeast(1)
        var acc = 0
        var p20 = 0
        for (v in 0..255) {
            acc += hist[v]
            if (acc >= want) {
                p20 = v
                break
            }
        }
        if (!primed) {
            floor = p20
            peak = mx
            primed = true
        } else {
            floor = (floor * 3 + p20) / 4
            peak = (peak * 7 + mx) / 8
        }
        if (peak - floor < MIN_SPAN) peak = floor + MIN_SPAN
        val span = (peak - floor).coerceAtLeast(1)
        for (x in 0 until cols) {
            val h = ((mean[x].coerceIn(0, 255) - floor).toFloat() / span).coerceIn(0f, 1f)
            heights[x] = (heights[x] * TRACE_KEEP + h) / (TRACE_KEEP + 1)
        }
    }

    /** 瀑布列值（0..255，通常来自 [ScopeColumns.max]）→ Jet 表索引 0..63（与 watch 一致）。 */
    fun waterfallLevel(raw: Int): Int {
        val span = (peak - floor).coerceAtLeast(1)
        return ((raw - floor) * (WATERFALL_LEVELS - 1) / span).coerceIn(0, WATERFALL_LEVELS - 1)
    }

    companion object {
        const val MIN_SPAN = 24
        const val TRACE_KEEP = 3
        const val WATERFALL_LEVELS = 64
    }
}
