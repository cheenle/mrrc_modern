package com.hamradio.ft710android.Data

/**
 * 屏幕适配的**单一数据源**：尺寸档位 + 竖向空间预算（纯算术，JVM 可测）。
 *
 * 目标机型：大陆主流直板机（小米 / 红米 / 华为 / 荣耀 / vivo / OPPO）——
 * 宽 360~440dp、高 720~960dp，挖孔屏 + 手势导航（安全区上下约 24~40dp）。
 * **支持下限 = 360×728**（5.5" 直板机 + 三键导航）；5" 及以下（360×584）不在适配范围，
 * 靠滚动兜底即可（用户 2026-10-06 明确"这个不用考虑"）。
 * 这些机器上走**紧凑档**：每段高度收紧，让主屏尽量不滚动就看全；
 * 平板 / 折叠屏展开态（屏高 > [COMPACT_MAX_HEIGHT_DP]）走标准档。
 *
 * UI 侧通过 `UI/ScreenMetrics.kt`（CompositionLocal）取这里的值，
 * 不要在 Composable 里就地写死 dp —— 否则这里的预算测试就和真实布局脱节了。
 */
object ScreenFit {
    /** 屏高 ≤ 此值走紧凑档（覆盖 360×780、412×892 等主流手机）。 */
    const val COMPACT_MAX_HEIGHT_DP = 900

    /** 适配下限：5.5" 直板机 + 三键导航。更小的屏（5" 及以下）不做保证，滚动兜底。 */
    const val SUPPORTED_MIN_HEIGHT_DP = 728

    /** S 表占屏宽比例与上下限。 */
    const val METER_WIDTH_RATIO = 0.44f
    const val METER_MIN_W = 132
    const val METER_MAX_W = 240

    /** 主屏左右内边距（每侧）。 */
    const val PAGE_PAD_H = 8

    /** 滚动区上下内边距（每侧）。 */
    const val PAGE_PAD_V = 6

    // ── 频谱面板（对齐 esp32-watch 的 scope 布局）─────────────────────────
    // 顶部标题行（SPECTRUM SCOPE + span）→ 迹线 → 间隙 → 瀑布（最新在上、2dp 行）
    // → 底部三点频率标尺（左/中/右）。

    /** 顶部标题行高度。 */
    const val SCOPE_HEADER_DP = 12

    /** 迹线与瀑布之间的间隙（watch 4px，按手机密度取 3dp）。 */
    const val SCOPE_GAP_DP = 3

    /** 底部三点频率标尺高度。 */
    const val SCOPE_SCALE_DP = 14

    /** 面板侧边留白（标题/标尺文字不贴边）。 */
    const val SCOPE_SIDE_PAD_DP = 6

    /** 瀑布每一行的固定高度（watch 2px，手机按 2dp）。 */
    const val SCOPE_ROW_HEIGHT_DP = 2

    /** 迹线占「迹线+瀑布」区的默认比例（watch 82:96 ≈ 0.46；69/150）。 */
    const val SCOPE_TRACE_RATIO = 0.46f

    /** 默认「Spec H / WF H」（合计 150dp 基准；69/81 = 默认 46%:54%，接近 watch）。 */
    const val DEFAULT_SPEC_H = 69
    const val DEFAULT_WF_H = 81

    /** panadapter 左侧（每个 draw 通道）相对 dB 轴宽度。 */
    const val SCOPE_DB_AXIS_DP = 18

    /** 频谱面板除「迹线+瀑布」外的固定开销：标题 12 + 间隙 3 + 频率轴 14。 */
    const val SPECTRUM_CHROME_DP = SCOPE_HEADER_DP + SCOPE_GAP_DP + SCOPE_SCALE_DP

    /** 显示屏内边距（每侧）与显示屏/S 表之间的间隙。 */
    const val BEZEL_PAD_H = 10
    const val BEZEL_GAP = 6

    /**
     * 显示屏内容宽（主频真正可用的宽度）。
     * 页宽 344dp 减去 S 表与间隙后只剩 ~167dp —— 算主频字号、判断工具行能不能
     * 放进显示屏时都必须用**这个**，用页宽会严重高估。
     */
    fun bezelContentWidth(screenWidthDp: Int): Int = contentWidth(screenWidthDp) - meterWidth(screenWidthDp) - BEZEL_GAP - BEZEL_PAD_H * 2

    /** 只读/无声等条件芯片的追加宽度（含间距）。 */
    const val STATUS_EXTRA_CHIP_W = 30

    /** 顶栏图标的点击区（不小于 22dp，保证拇指可按）；它也是顶栏那一行的高度。 */
    fun headerIconTap(compact: Boolean): Int = if (compact) 22 else 26

    /** 顶栏图标的图形尺寸（与同行 9sp 文字视觉齐平）。 */
    fun headerIconGlyph(compact: Boolean): Int = if (compact) 11 else 13

    fun isCompact(screenHeightDp: Int): Boolean = screenHeightDp <= COMPACT_MAX_HEIGHT_DP

    // ── 横屏（2026-10-22）───────────────────────────────────────────────
    //
    // 横屏不是"多了一块屏幕"，而是**换了个形状**：竖屏 344×620 ≈ 横屏 728×300（面积几乎一样）。
    // 所以横屏版只能靠**二维排布**（两行双列）把同样的内容摆进去，而不是把竖屏压扁。
    //
    // 下面这批 API 只在 `isWide()` 为真时被用到；**竖屏分支的常量与公式一行都没改**，
    // `ScreenFitTest` 的七个竖屏档位是这条红线唯一的守卫。

    /**
     * 横屏判定：只看宽高关系。手机横屏（728×360）与平板横屏（1200×800）走**同一套**双列
     * 布局（用户 2026-10-22 定案："一套双列，尺寸按屏宽放大"），不维护第二套结构。
     */
    fun isWide(
        screenWidthDp: Int,
        screenHeightDp: Int,
    ): Boolean = screenWidthDp > screenHeightDp

    /**
     * 横屏的紧凑上限。竖屏那条 900dp 的规则在横屏上会把**平板横屏**（高 800dp）误判成紧凑，
     * 把平板压成手机尺寸；手机横屏可用高只有 300~450dp，平板横屏 ≥ 600dp，所以横屏另给一档。
     */
    const val LANDSCAPE_COMPACT_MAX_HEIGHT_DP = 560

    /** 档位判定：竖屏与横屏分头走各自的规则。 */
    fun isCompactFor(
        screenWidthDp: Int,
        screenHeightDp: Int,
    ): Boolean =
        if (isWide(screenWidthDp, screenHeightDp)) {
            screenHeightDp <= LANDSCAPE_COMPACT_MAX_HEIGHT_DP
        } else {
            isCompact(screenHeightDp)
        }

    /**
     * 横屏主频显示屏宽度：占屏宽 25%，夹在 150~260dp。
     * 手机上拿到 ~182dp（字号仍比竖屏大），平板上停在 260dp —— 再宽就把瀑布挤没了。
     */
    fun landscapeFreqWidth(screenWidthDp: Int): Int = (screenWidthDp * 0.25f).toInt().coerceIn(150, 260)

    /**
     * 横屏 S 表宽度。竖屏那套（屏宽 44%，夹 132~240）在**分屏/多窗口**的窄横屏
     * （例如 480×360）里会和主频显示屏一起把瀑布挤成 0 宽，所以再夹一次：
     * 不超过"扣掉主频与两个间隙后剩余宽度的一半"，保证瀑布永远还有一半空间。
     */
    fun landscapeMeterWidth(screenWidthDp: Int): Int {
        val remaining = contentWidth(screenWidthDp) - landscapeFreqWidth(screenWidthDp) - BEZEL_GAP * 2
        // 这里不能沿用 METER_MIN_W（132dp，那是竖屏的下限）：在 400dp 宽的分屏里
        // 132 + 150 + 12 已经把 384dp 吃光，瀑布还是只剩 90dp。
        return meterWidth(screenWidthDp).coerceAtMost((remaining * 0.5f).toInt().coerceAtLeast(0))
    }

    /** 横屏下半那一排卡片（仪表 / 控制 / 调谐 / 记忆）的相对宽度。 */
    val LANDSCAPE_CARD_WEIGHTS = listOf(1.0f, 1.35f, 1.45f, 1.0f)

    /** 横屏一排卡片之间的间隙。 */
    const val LANDSCAPE_CARD_GAP = 5

    /** 横屏四张卡片各自的宽度（dp，已扣掉卡片之间的间隙）。 */
    fun landscapeCardWidths(screenWidthDp: Int): List<Float> {
        val avail = contentWidth(screenWidthDp) - LANDSCAPE_CARD_GAP * (LANDSCAPE_CARD_WEIGHTS.size - 1)
        val total = LANDSCAPE_CARD_WEIGHTS.sum()
        return LANDSCAPE_CARD_WEIGHTS.map { avail * it / total }
    }

    /** 横屏记忆卡宽度 = 最后一列的宽度（格宽必须按**卡片**算，不能按整屏宽算）。 */
    fun landscapeMemoryCardWidth(screenWidthDp: Int): Float = landscapeCardWidths(screenWidthDp).last()

    /**
     * 横屏记忆格排 3×2。**不能沿用 1×6**：记忆卡只占屏宽的一列（728dp 屏上约 147dp），
     * 6 格并排每格只剩 ~14dp，"438.500" 会被省略号吃掉。
     */
    const val WIDE_MEMORY_COLUMNS = 3
    const val WIDE_MEMORY_ROWS = 2

    /**
     * 横屏下半那一排卡片的高度 = **最高**那张卡（通常是有音量滑块的调谐卡）。
     * 必须给显式高度：① 一排卡片等高才不难看；② 卡片里可能有 `BoxWithConstraints`
     * （SubcomposeLayout），问 intrinsic 会直接崩（v1.1.16 事故）。
     */
    fun landscapeCardsHeight(
        compact: Boolean,
        hasAtr: Boolean,
    ): Int {
        val padV2 = panelPadV(compact) * 2
        val ig = innerGap(compact)

        fun card(items: List<Int>): Int = padV2 + items.sum() + (items.size - 1) * ig
        val meterRows = 2 + (if (hasAtr) 1 else 0)
        return maxOf(
            card(List(meterRows) { meterCellHeight(compact) }),
            card(listOf(padBtnHeight(compact), chipHeight(compact))),
            card(listOf(sliderRowHeight(compact), padBtnHeight(compact), padBtnHeight(compact))),
            card(List(WIDE_MEMORY_ROWS) { memoryCellHeight(compact) }),
        )
    }

    /**
     * 横屏竖向预算：工具行 +（主频/S 表/瀑布）一行 + 四卡一行 + 底栏。
     * 与竖屏 [budget] 一样只是**设计期算术**；真实布局由 `OneScreenFitTest` 量。
     */
    data class WideBudget(
        val toolRow: Int,
        val instrument: Int,
        val cards: Int,
        val gaps: Int,
        val pagePad: Int,
        val bottomBar: Int,
    ) {
        val scrollArea: Int get() = toolRow + instrument + cards + gaps + pagePad
        val total: Int get() = scrollArea + bottomBar
    }

    fun wideBudget(
        screenWidthDp: Int,
        screenHeightDp: Int,
        hasAtr: Boolean,
        bottomBarVisible: Boolean,
        fftH: Int = DEFAULT_SPEC_H,
        wfH: Int = DEFAULT_WF_H,
    ): WideBudget {
        val c = isCompactFor(screenWidthDp, screenHeightDp)
        return WideBudget(
            toolRow = headerRowHeight(c),
            // 三者等高：主频显示屏 / S 表 / 瀑布都吃这个高度
            instrument = spectrumHeight(c, fftH, wfH),
            cards = landscapeCardsHeight(c, hasAtr),
            // 工具行→仪表行→四卡行 之间两个间隔（`Arrangement.spacedBy`）
            gaps = gap(c) * 2,
            pagePad = PAGE_PAD_V * 2,
            bottomBar = bottomBarHeight(c, bottomBarVisible),
        )
    }

    /** 主屏可用内容宽度（去掉左右内边距）。 */
    fun contentWidth(screenWidthDp: Int): Int = screenWidthDp - PAGE_PAD_H * 2

    fun meterWidth(screenWidthDp: Int): Int = (contentWidth(screenWidthDp) * METER_WIDTH_RATIO).toInt().coerceIn(METER_MIN_W, METER_MAX_W)

    /**
     * 顶栏那一行（工具 + 全部状态）的高度：由图标点击区决定。
     * v1.1.28 起它是**全宽独立一行**，位于主频显示屏上方。
     */
    fun headerRowHeight(compact: Boolean): Int = headerIconTap(compact)

    /**
     * 主频显示屏（= S 表）高度。显示屏里只有主频一行，所以回到 0.50 比例
     * （v1.1.27 曾为容纳工具行+状态行提到 0.58，v1.1.28 那两行搬出去了）。
     */
    fun headerHeight(
        compact: Boolean,
        screenWidthDp: Int,
    ): Int {
        val w = meterWidth(screenWidthDp)
        return if (compact) {
            (w * 0.50f).toInt().coerceIn(74, 116)
        } else {
            (w * 0.64f).toInt().coerceIn(96, 168)
        }
    }

    /**
     * 顶栏一行的内容估宽（dp）：☰22 + 波段·模式~44 + RX/TX22 + 速率41 + 状态点7
     * + ⏺⛶⏻66 + VFO-A28 + 8×间距2 ≈ **246**。
     * 这一行是**定高 Row、不折行**，所以必须断言它装得下；真挤不下时由
     * "波段·模式"（组内唯一 `weight(fill=false)` 项）出省略号让路，其余项不被裁。
     */
    const val TOOL_ROW_CONTENT_W = 246

    /**
     * 频谱区内容（迹线+瀑布）高度比例：紧凑档压低一档。
     *
     * 0.74 是接入 esp32-watch 布局后的取值：面板多了 12dp 标题行 + 3dp 间隙，
     * 紧凑档总高仍是 **140dp**（原 133dp + 7dp），守住 360×728 一屏与横屏 32dp 滚动上限。
     */
    fun spectrumScale(compact: Boolean): Float = if (compact) 0.74f else 1f

    /**
     * 频谱显示屏高度 = (Spec H + WF H) × 档位比例 + 固定开销（标题/间隙/标尺）。
     * 默认 69 + 81 = 150dp：紧凑档 140dp、标准档 179dp（与 v1.1.37 固定布局相同）；
     * 用户在设置页拖 Spec H / WF H 直接改变这个高度与迹线/瀑布比例。
     * 这就是它在页面里的**实际占位**（UI 用 `.height(X).padding(top=6)`，padding 在 X 内部）。
     */
    fun spectrumHeight(
        compact: Boolean,
        fftH: Int = DEFAULT_SPEC_H,
        wfH: Int = DEFAULT_WF_H,
    ): Int = kotlin.math.round((fftH + wfH) * spectrumScale(compact)).toInt() + SPECTRUM_CHROME_DP

    fun meterCellHeight(compact: Boolean): Int = if (compact) 26 else 30

    fun padBtnHeight(compact: Boolean): Int = if (compact) 32 else 34

    fun chipHeight(compact: Boolean): Int = if (compact) 26 else 28

    fun sliderRowHeight(compact: Boolean): Int = if (compact) 34 else 40

    /** 记忆格：紧凑档 6 格排一行，标准档 3×2。 */
    fun memoryColumns(compact: Boolean): Int = if (compact) 6 else 3

    fun memoryRows(compact: Boolean): Int = 6 / memoryColumns(compact)

    /**
     * 记忆格高度。2026-10-07 起格内**只显示一行频率**，40dp 显得空 → 压到 34dp
     * （仍高于 PadBtn 的 32dp 点击下限，拇指好按）；标准档 46 → 40。
     */
    fun memoryCellHeight(compact: Boolean): Int = if (compact) 34 else 40

    /** 记忆格行末的管理入口（`⋯`）宽度。 */
    const val MEMORY_MANAGE_W = 22

    /**
     * 单个记忆格的可用宽度（dp）。
     * 紧凑档一行 6 格 + 一个 `⋯`，360dp 屏上只有约 47dp —— 标签字号必须按它反推，
     * 否则长标签（`40m SSB` / 中文 / 呼号）会被裁成半个字，看着就是"变形"。
     */
    fun memoryCellWidth(
        screenWidthDp: Int,
        compact: Boolean,
    ): Float = memoryCellWidthInCard(contentWidth(screenWidthDp).toFloat(), memoryColumns(compact), compact)

    /**
     * 卡片**内**的记忆格宽度 —— 横屏用它，因为记忆卡只占屏宽的一列，
     * 按整屏宽反推会把字号估得大一倍（于是真的溢出）。
     */
    fun memoryCellWidthInCard(
        cardWidthDp: Float,
        cols: Int,
        compact: Boolean,
    ): Float {
        val inner = cardWidthDp - panelPadH(compact) * 2
        val gaps = cols * innerGap(compact) // cells + ⋯ 之间共 cols 个间隙
        return (inner - MEMORY_MANAGE_W - gaps) / cols
    }

    /** 记忆格字号下限：到下限还放不下就由 UI 的 `TextOverflow.Ellipsis` 收尾。 */
    const val MEMORY_LABEL_MIN_SP = 5.5f

    /**
     * 记忆格字号（**只显示频率**，2026-10-07 起）：`%.3f` 恒为 5~7 个半角字符，
     * 按格宽反推后夹在 [MEMORY_LABEL_MIN_SP] 与档位上限之间。
     * 单行之后空间宽松，上限给到 11sp（紧凑）/13sp（标准），比原来两行时的 7.5sp 好读得多。
     */
    fun memoryFreqFontSize(
        text: String,
        cellWidthDp: Float,
        compact: Boolean,
    ): Float {
        val max = if (compact) 11f else 13f
        if (text.isEmpty()) return max
        val fit = cellWidthDp / (text.length * 0.62f) // 等宽数字，恒半角
        return fit.coerceIn(MEMORY_LABEL_MIN_SP, max)
    }

    fun pttHeight(compact: Boolean): Int = if (compact) 74 else 96

    fun auxButtonSize(compact: Boolean): Int = if (compact) 58 else 66

    fun panelPadH(compact: Boolean): Int = if (compact) 8 else 10

    fun panelPadV(compact: Boolean): Int = if (compact) 7 else 9

    /**
     * 分区标题：**全档位都不显示**（用户 2026-10-06 明确要求：各区域功能用户都知道，
     * 标题白占一行）。卡片分组 + 控件本身的文字已经足够说明用途。
     * 保留这个函数是为了预算公式可读，以及将来若要恢复标题只需改这里。
     */
    fun showSectionLabels(compact: Boolean): Boolean = false

    /** 卡片之间的竖向节奏。 */
    fun gap(compact: Boolean): Int = if (compact) 4 else 8

    /** 卡片**内部**子项间距（Panel 的 verticalArrangement）。 */
    fun innerGap(compact: Boolean): Int = if (compact) 4 else 5

    /** 分区标题占用高度（含字号行高）；紧凑档不显示标题。 */
    fun sectionLabelH(compact: Boolean): Int = if (showSectionLabels(compact)) 13 else 0

    /** 底部固定栏的竖直内边距（每侧）。 */
    fun bottomBarPadV(compact: Boolean): Int = if (compact) 7 else 8

    // 曾经有过"屏幕余量自动灌给频谱"的机制（bonus，封顶 80dp），2026-10-07 移除：
    // 它会让"把瀑布调矮"这个需求失效——省下来的空间立刻被填回去。
    // 现在频谱高度是确定值，剩余高度就是留白（滚动列内容顶对齐，视觉上是有余量而非被裁切）。

    /** 底部固定栏（PTT/CQ/TUNE）高度：竖直内边距 + 主按钮。 */
    fun bottomBarHeight(
        compact: Boolean,
        visible: Boolean,
    ): Int = if (!visible) 0 else pttHeight(compact) + bottomBarPadV(compact) * 2

    /**
     * 竖向预算（dp）。`scrollArea` 是滚动列内容总高，`total` 含底部固定栏。
     * 用于测试"某机型一屏放得下"，也是给 UI 取尺寸的同一套常量。
     */
    data class Budget(
        val toolRow: Int,
        val header: Int,
        val spectrum: Int,
        val meters: Int,
        val controls: Int,
        val tuning: Int,
        val memory: Int,
        val gaps: Int,
        val pagePad: Int,
        val bottomBar: Int,
    ) {
        // 7 个分区：顶栏工具行、显示屏(主频+S表)、频谱、仪表、控制、调谐、记忆
        val scrollArea: Int get() =
            toolRow + header + spectrum + meters + controls + tuning + memory + gaps + pagePad
        val total: Int get() = scrollArea + bottomBar
    }

    fun budget(
        screenWidthDp: Int,
        screenHeightDp: Int,
        hasAtr: Boolean,
        hasVdId: Boolean,
        bottomBarVisible: Boolean,
        extraStatusChips: Int = 0,
        fftH: Int = DEFAULT_SPEC_H,
        wfH: Int = DEFAULT_WF_H,
    ): Budget {
        val c = isCompact(screenHeightDp)
        val padV2 = panelPadV(c) * 2
        val ig = innerGap(c)
        val meterRows = 2 + (if (hasAtr) 1 else 0)
        val cell = meterCellHeight(c)

        // 卡片 = 上下内边距 + N 个子项 + (N-1) × 内间距（无标题）
        fun card(
            items: Int,
            heightOf: (Int) -> Int,
        ): Int = padV2 + (1..items).sumOf { heightOf(it) } + (items - 1) * ig
        return Budget(
            toolRow = headerRowHeight(c),
            header = headerHeight(c, screenWidthDp),
            // 注意：UI 是 .height(X).padding(top=6)，footprint 就是 X（padding 在里面吃掉），
            // 所以这里**不加** PAGE_PAD_V，否则模型会比真实布局多算 6dp
            spectrum = spectrumHeight(c, fftH, wfH),
            // 仪表卡：PWR/ALC + SWR/Id/Vd (+ATR) 行
            meters = card(meterRows) { cell },
            // 控制卡：五键行 + 芯片行
            controls = card(2) { if (it == 1) padBtnHeight(c) else chipHeight(c) },
            // 调谐卡：音量 + 步进 + VFO 行
            tuning = card(3) { if (it == 1) sliderRowHeight(c) else padBtnHeight(c) },
            // 记忆卡：N 行记忆格（紧凑档 1×6，标准档 2×3）
            memory = card(memoryRows(c)) { memoryCellHeight(c) },
            // 7 个子项之间 6 个间隔（顶栏工具行 / 显示屏 / 频谱 / 仪表 / 控制 / 调谐 / 记忆）
            gaps = gap(c) * 6,
            pagePad = PAGE_PAD_V * 2,
            bottomBar = bottomBarHeight(c, bottomBarVisible),
        )
    }
}
