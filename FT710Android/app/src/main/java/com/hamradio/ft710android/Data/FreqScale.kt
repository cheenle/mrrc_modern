package com.hamradio.ft710android.Data

import java.util.Locale

/**
 * 频谱面板标尺 —— 对齐 esp32-watch（`mrrc-esp32/mrrc-watch/main/ui.c`）：
 *  左 / 中 / 右 三个频率点（VFO − span/2、VFO、VFO + span/2），
 *  格式 `MHz.kHz`（如 `7.029`，按 kHz 整数截断，不进位）。
 * 范围恒为 **VFO ± span/2**（服务端恒 CENTER 模式，`scope_start_freq` 调谐后滞后，不可用）。
 */
object FreqScale {
    fun leftHz(
        vfoFreq: Long,
        spanHz: Long,
    ): Long = vfoFreq - spanHz / 2

    fun rightHz(
        vfoFreq: Long,
        spanHz: Long,
    ): Long = vfoFreq + spanHz / 2

    /** panadapter 底部五点频率轴：左 / 25% / 50%(VFO) / 75% / 右。 */
    fun fiveHz(
        vfoFreq: Long,
        spanHz: Long,
    ): List<Long> = (0..4).map { k -> vfoFreq + (k - 2) * (spanHz / 4) }

    /** watch `fmt_mhz`：`%ld.%03ld`；负值按 0 处理（左边缘可能越过 0，避免显示负数）。 */
    fun fmtMhz(hz: Long): String {
        val v = hz.coerceAtLeast(0)
        return "%d.%03d".format(Locale.US, v / 1_000_000, (v / 1_000) % 1_000)
    }

    /** watch `draw_scope_label` 右侧：`1M` / `100K`（整除，向下截断）。 */
    fun spanLabel(spanHz: Long): String = if (spanHz >= 1_000_000) "${spanHz / 1_000_000}M" else "${spanHz / 1_000}K"
}
