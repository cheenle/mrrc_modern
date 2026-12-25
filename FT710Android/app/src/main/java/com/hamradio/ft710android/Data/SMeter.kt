package com.hamradio.ft710android.Data

/**
 * S 表标尺的纯数字部分，逐条对齐 web `static/ft710_ui.js:renderSMeter`：
 * 原始值 0..255，刻度位置是 Web 的 marks 数组（与 S1/S3/…/+60 标签对应）。
 */
object SMeter {
    const val RAW_MAX = 255

    /** Web renderSMeter 的 `marks` 数组（raw 值）。 */
    val MARKERS = intArrayOf(0, 12, 27, 40, 55, 65, 80, 95, 112, 130, 150, 172, 190, 220, 240, 255)

    /** Web 页面上的 8 个刻度标签。 */
    val LABELS = listOf("S1", "S3", "S5", "S7", "S9", "+20", "+40", "+60")

    /** 填充比例 = raw/255（不再是 app 早期的 raw/32）。 */
    fun fraction(raw: Int): Float = raw.coerceIn(0, RAW_MAX) / RAW_MAX.toFloat()

    // ── PO（功率）刻度：双刻度弧表的下弧（710 Console 重构）─────────────

    /** 发射时指针在 PO 刻度上的比例：watts / 额定最大功率，夹 0..1。 */
    fun powerFraction(
        watts: Double,
        maxW: Int,
    ): Float = (watts / maxW.coerceAtLeast(1)).toFloat().coerceIn(0f, 1f)

    /**
     * PO 刻度的标签值（瓦特）：取额定满度的 0 / 10% / 25% / 50% / 100%，
     * 四舍五入到整数并去重。
     * 例：100 W -> 0 10 25 50 100；20 W -> 0 2 5 10 20；200 W -> 0 20 50 100 200。
     * 刻度位置 = value / maxW（与 S 刻度共用弧参数 t）。
     */
    fun powerTicks(maxW: Int): List<Int> {
        val max = maxW.coerceAtLeast(1)
        return listOf(0.0, 0.10, 0.25, 0.50, 1.00)
            .map {
                kotlin.math
                    .round(max * it)
                    .toInt()
                    .coerceIn(0, max)
            }.distinct()
    }

    // ── 面板弧形 S 表的几何（FT-710 面板是弧，不是直条）────────────

    /** 弧的贝塞尔参数：P0=(0,base) P1=(w/2,ctrl) P2=(w,base)。 */
    fun arcX(
        t: Float,
        w: Float,
    ): Float {
        val mt = 1f - t
        return 2f * mt * t * (w / 2f) + t * t * w
    }

    fun arcY(
        t: Float,
        baseY: Float,
        ctrlY: Float,
    ): Float {
        val mt = 1f - t
        return mt * mt * baseY + 2f * mt * t * ctrlY + t * t * baseY
    }

    /** 8 个标签的锚点比例（偶数刻度：S1/S3/…/+60），与 Web 的 marks/labels 对应。 */
    fun labelTValues(): List<Float> = MARKERS.indices.filter { it % 2 == 0 }.map { MARKERS[it] / RAW_MAX.toFloat() }

    /** 8 个标签的水平中心位置。 */
    fun labelXPositions(w: Float): List<Float> = labelTValues().map { arcX(it, w) }
}
