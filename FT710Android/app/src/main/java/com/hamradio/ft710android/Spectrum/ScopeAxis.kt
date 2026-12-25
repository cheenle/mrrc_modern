package com.hamradio.ft710android.Spectrum

/**
 * panadapter 左侧相对 dB 轴（design 2026-12-25 Instrument Blue）。
 *
 * ⚠️ 诚实声明：频谱 bins 是 0..255 的未标定值，这里画的是**相对 dB**
 * （归一化高度 0..1 线性映射到 0..-60 dB），不是 dBm、不做标定。
 * Floor/Ceil 设置（`ScopeLevels`）照旧决定归一化范围。
 */
object ScopeAxis {
    /** 轴标签（顶部 0 → 底部 -60）：4 个，紧凑档 ~51dp 迹线区里不会重叠。 */
    val LABELS_DB = listOf(0, -20, -40, -60)

    /** 水平网格线：每 10 dB 一条。 */
    val GRID_DB = listOf(0, -10, -20, -30, -40, -50, -60)

    /** dB → 迹线区 y（0 = 顶部，-60 = 底部 traceH）。 */
    fun yForDb(
        db: Int,
        traceH: Float,
    ): Float = traceH * (-db / 60f)
}
