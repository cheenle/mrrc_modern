package com.hamradio.ft710android.Data

import kotlin.math.min
import kotlin.math.roundToInt

/**
 * 车机版（MRRC 车机版）尺寸模型 —— 纯算术、JVM 可测。
 *
 * 车机屏是 mdpi 大屏（基准 1280×720dp）：手机版按手机 dp 写死的 9~13sp 文字在车机上
 * 只有几毫米高，开车时看不清也点不准（2026-12-21 现场视频）。车机版所有高度/字号/
 * 按钮都从本模型按屏缩放，Composable 里不再就地写死尺寸。
 *
 * 缩放基准：`scale = min(width / 1280, height / 720)`。
 *  - 1280×720（基准）→ 1.0
 *  - 1024×600 → 0.8（等比缩小）
 *  - 1920×720 → 1.0（高度不变 → 字号/高度不缩，多出来的宽度给右栏频谱）
 *  - 1920×1080 → 1.5
 *
 * 布局预算（必须精确填满，不滚动）：
 *  - 竖向：`pagePad*2 + topRowHeight + gap + contentHeight == heightDp`
 *  - 左栏（约 42%）：S 表 + 记忆 3×2（格）+ AF 行，间距 `gap`；记忆行间 `memoryGap`
 *  - 右栏（约 58%）：频谱/瀑布 `weight(1f)` + `gap` + PTT 行动行 `pttRowHeight`
 */
class CarMetrics(
    val widthDp: Int,
    val heightDp: Int,
) {
    /** 缩放系数：短边约束，最小 0.5 防极端小窗除零/退化。 */
    val scale: Float = min(widthDp / 1280f, heightDp / 720f).coerceAtLeast(0.5f)

    private fun s(base: Float): Int = (base * scale).roundToInt().coerceAtLeast(1)

    private fun f(base: Float): Float = base * scale

    // ── 页面骨架 ─────────────────────────────────────────────────
    val pagePad: Int = s(12f)
    val gap: Int = s(12f)
    val topRowHeight: Int = s(104f)

    /** 顶栏以下的可用高度（左右两栏共用）。 */
    val contentHeight: Int = heightDp - pagePad * 2 - topRowHeight - gap

    // ── 左右栏 ───────────────────────────────────────────────────

    /** 左右栏之间的内容宽（已扣左右页边距）：left + gap + right。 */
    private val columnsWidth: Int = widthDp - pagePad * 2
    val leftPaneWidth: Int = ((columnsWidth - gap) * 0.42f).roundToInt().coerceAtLeast(s(360f))
    val rightPaneWidth: Int = widthDp - pagePad * 2 - gap - leftPaneWidth

    // ── 顶栏 ─────────────────────────────────────────────────────

    /** 主频字号：按左栏宽度（10 个半角字符）与顶栏高度取小，自动适配 438.500 这类 10 字符频率。 */
    val freqFontSize: Float =
        min(leftPaneWidth / (10f * 0.62f), topRowHeight * 0.78f).coerceAtLeast(f(20f))
    val statusFontSize: Float = f(26f)
    val statusSmallFontSize: Float = f(20f)
    val gearButtonSize: Int = s(68f)
    val gearFontSize: Float = f(34f)

    // ── 左栏：S 表 / 记忆格 / AF 音量 ────────────────────────────
    val smeterHeight: Int = s(168f)
    val memoryGap: Int = s(10f)
    val memoryColumns: Int = 3
    val memoryRows: Int = 2
    val afRowHeight: Int = s(86f)
    val afButtonSize: Int = s(72f)
    val afValueFontSize: Float = f(26f)
    val afSignFontSize: Float = f(40f)
    val memoryCellWidth: Int = (leftPaneWidth - memoryGap * (memoryColumns - 1)) / memoryColumns
    val memoryCellHeight: Int =
        ((contentHeight - smeterHeight - afRowHeight - gap * 2 - memoryGap) / memoryRows).coerceAtLeast(s(84f))
    val memoryMaxFontSize: Float = f(40f)
    val memoryEmptyFontSize: Float = f(30f)

    /** 记忆格字号：按文本长度与格宽/格高自动适配（单行，不换行）。 */
    fun memoryFont(text: String): Float {
        val len = text.length.coerceAtLeast(1)
        val byWidth = memoryCellWidth * 0.86f / (len * 0.62f)
        val byHeight = memoryCellHeight * 0.42f
        return min(memoryMaxFontSize, min(byWidth, byHeight)).coerceAtLeast(f(12f))
    }

    // ── 右栏：频谱 + 行动行 ──────────────────────────────────────
    val pttRowHeight: Int = s(152f)
    val spectrumHeight: Int = (contentHeight - gap - pttRowHeight).coerceAtLeast(s(160f))
    val auxButtonSize: Int = (pttRowHeight - s(16f)).coerceAtLeast(s(64f))
    val pttFontSize: Float = f(42f)
    val auxFontSize: Float = f(24f)

    val scopeHeaderHeight: Int = s(30f)
    val scopeScaleHeight: Int = s(36f)
    val scopeHeaderFontSize: Float = f(22f)
    val scopeScaleFontSize: Float = f(22f)
    val scopeRowHeight: Int = s(4f)
    val scopeGap: Int = s(4f)
    val scopeSidePad: Int = s(10f)

    val txBigFontSize: Float = f(48f)
    val txSmallFontSize: Float = f(24f)

    // ── 菜单 / 对话框（大按钮页同样走这套）──────────────────────
    val listRowHeight: Int = s(72f)
    val listFontSize: Float = f(28f)
    val sectionFontSize: Float = f(24f)
    val smallFontSize: Float = f(20f)
    val sliderRowHeight: Int = s(76f)

    /** 频率数字键盘按钮尺寸（对话框内）。 */
    val keypadButtonSize: Int = s(96f)
    val keypadFontSize: Float = f(34f)
    val dialogTitleFontSize: Float = f(30f)
    val dialogButtonHeight: Int = s(76f)
    val dialogButtonFontSize: Float = f(28f)
    val dialogPad: Int = s(20f)
}
