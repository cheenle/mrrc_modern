package com.hamradio.ft710android.Spectrum

import android.graphics.Bitmap
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import com.hamradio.ft710android.UI.MrrcColors
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * 频谱 panadapter（design 2026-12-25，替代 esp32-watch 布局的 scope 面板）：
 *
 *  - 一块画布：上 = 迹线区（高度比例 [traceRatio]，默认 0.46），下 = 瀑布区（**无间隙**）；
 *  - 背景近黑 [MrrcColors.ScopeInset]；迹线区每 10 dB 一条水平网格线（[ScopeAxis.GRID_DB]）；
 *    25% / 50% / 75% 竖向网格线贯通迹线 + 瀑布；中心 10dp 调谐光标带贯通两者；
 *  - 迹线：亮蓝折线 [MrrcColors.ScopeTrace] + 下方蓝色渐变填充（[MrrcColors.ScopeFill] 35% → 透明）；
 *  - 瀑布：**最新一行在最上**、固定 [rowHeight]（2dp）行高、Jet 64 级、环形位图增量绘制；
 *  - 频谱与瀑布共用 [ScopeLevels] 自适应 floor/peak（`ScopeLevels` 原样保留）；
 *  - 点击回调按 x 比例 QSY（横跨整个画布；调用方在 TX 时自行决定是否响应）。
 *
 * **性能 / 绘制失效（v1.1.37 真机事故）**：瀑布仍是环形位图增量绘制（[WaterfallRingBuffer]），
 * 迹线复用 [Path]（draw 阶段不分配）；`gap` 参数保留只是为了兼容车机版
 * （`CarScopeWidgets` 复用本组件），panadapter 不再使用迹线与瀑布之间的间隙。
 * Canvas 的 draw lambda 必须引用每帧变化的 `rows`/`fft` —— 若只捕获 `levels`/`ring`
 * 这种 `remember` 出来的同一实例，Compose 会复用上一帧 `onDraw`，真机画面冻住
 * （`UiLayoutSafetyTest` 源码守卫盯住这条）。
 */
@Composable
fun WaterfallCanvas(
    rows: List<IntArray>,
    fft: IntArray,
    traceRatio: Float,
    gap: Dp,
    rowHeight: Dp,
    floor: Int = ScopeLevels.AUTO_FLOOR,
    ceil: Int = ScopeLevels.AUTO_CEIL,
    modifier: Modifier = Modifier,
    onQsyFraction: ((Float) -> Unit)? = null,
) {
    val levels = remember { ScopeLevels() }
    val ring = remember { WaterfallRingBuffer() }
    val tracePath = remember { Path() }
    val fillPath = remember { Path() }
    // 组合阶段就把新行写进环里：draw 阶段只贴图，不做副作用
    remember(rows, fft) {
        val pushed = ring.push(rows, levels, floor, ceil)
        // 极端情况：只有 fft 流（没有瀑布列表）时也让迹线有数据；有 rows 时绝不能重复喂，
        // 否则同一帧会把 floor/peak/高度再 EMA 一次。
        if (rows.isEmpty() && pushed == 0 && fft.isNotEmpty()) levels.update(fft, floor, ceil)
        pushed
    }

    Canvas(
        modifier.pointerInput(onQsyFraction) {
            detectTapGestures { offset ->
                if (size.width > 0) {
                    onQsyFraction?.invoke((offset.x / size.width).coerceIn(0f, 1f))
                }
            }
        },
    ) {
        // ⚠️ 必须在这里引用 rows/fft：它们是每帧换实例的 Compose remember key，
        // 只有把本帧输入纳入 draw lambda 的捕获，lambda 才会每帧重建、Canvas 的
        // drawBehind 才会失效。只捕获 levels/ring 会让 Compose 复用旧 lambda，
        // 真机画面永远停在第一帧（见文件头注释）。
        if (rows.isEmpty() && fft.size == 0) return@Canvas

        val traceH = (size.height * traceRatio.coerceIn(0.2f, 0.8f)).coerceAtLeast(1f)
        val wfTop = traceH
        val wfH = (size.height - wfTop).coerceAtLeast(1f)

        // 背景（迹线区；瀑布位图会覆盖下半区）
        drawRect(MrrcColors.ScopeInset, Offset.Zero, Size(size.width, size.height))

        // 瀑布先画：竖向网格线和光标带要盖在瀑布之上
        drawWaterfall(ring, wfTop, wfH, rowHeight.toPx())

        // 水平 dB 网格线（每 10 dB，只覆盖迹线区）
        for (db in ScopeAxis.GRID_DB) {
            val y = ScopeAxis.yForDb(db, traceH)
            drawLine(MrrcColors.ScopeGrid, Offset(0f, y), Offset(size.width, y), strokeWidth = 1f)
        }

        // 竖向频率网格线（25% / 50% / 75%），贯通迹线 + 瀑布
        for (frac in VERTICAL_GRID) {
            val x = size.width * frac
            drawLine(MrrcColors.ScopeGridV, Offset(x, 0f), Offset(x, size.height), strokeWidth = 1f)
        }

        // 调谐光标带（中心 10dp），贯通迹线 + 瀑布
        val bandW = 10.dp.toPx()
        drawRect(
            MrrcColors.ScopeCursor,
            Offset((size.width - bandW) / 2f, 0f),
            Size(bandW, size.height),
        )

        drawTrace(levels, traceH, tracePath, fillPath)
    }
}

private val VERTICAL_GRID = floatArrayOf(0.25f, 0.5f, 0.75f)

/**
 * panadapter 迹线：亮蓝折线 + 下方渐变填充。
 *
 * 两条可复用 [Path]（折线 + 填充闭环），draw 阶段不分配；高度来自 [ScopeLevels.heights]。
 */
private fun DrawScope.drawTrace(
    levels: ScopeLevels,
    traceH: Float,
    linePath: Path,
    fillPath: Path,
) {
    val cols = levels.cols
    if (cols <= 0 || size.width <= 0f) return
    linePath.reset()
    fillPath.reset()
    val step = size.width / cols
    val travel = (traceH - 1.dp.toPx()).coerceAtLeast(1f)
    var first = true
    var lastX = 0f
    for (c in 0 until cols) {
        val h = levels.heights[c].coerceIn(0f, 1f)
        val x = (c + 0.5f) * step
        val y = (1f - h) * travel
        if (first) {
            linePath.moveTo(x, y)
            fillPath.moveTo(x, traceH)
            fillPath.lineTo(x, y)
            first = false
        } else {
            linePath.lineTo(x, y)
            fillPath.lineTo(x, y)
        }
        lastX = x
    }
    if (first) return
    fillPath.lineTo(lastX, traceH)
    fillPath.close()
    val fillBrush =
        Brush.verticalGradient(
            colors =
                listOf(
                    MrrcColors.ScopeFill.copy(alpha = 0.38f),
                    MrrcColors.ScopeFill.copy(alpha = 0f),
                ),
            startY = 0f,
            endY = traceH,
        )
    drawPath(fillPath, fillBrush)
    drawPath(
        linePath,
        MrrcColors.ScopeTrace,
        style = Stroke(width = 1.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round),
    )
}

/** 瀑布：最新一行在最上，每行固定 [rowHeight]（2dp）；两段 drawImage。 */
private fun DrawScope.drawWaterfall(
    ring: WaterfallRingBuffer,
    top: Float,
    height: Float,
    rowPx: Float,
) {
    if (ring.filled <= 0 || ring.width <= 0) return
    val row = rowPx.coerceAtLeast(1f)
    val maxRows = (height / row).toInt().coerceAtLeast(1)
    val (n1, n2) = WaterfallRing.visibleSegments(ring.head, ring.filled, ring.capacity, maxRows)
    if (n1 + n2 == 0) return
    val img = ring.image()
    val cw = size.width.roundToInt().coerceAtLeast(1)
    val dh = row.roundToInt().coerceAtLeast(1)
    val limit = size.height.toInt()
    var y = top.roundToInt()
    if (n1 > 0 && y < limit) {
        val hPx = minOf(n1 * dh, limit - y).coerceAtLeast(1)
        drawImage(
            img,
            srcOffset = IntOffset(0, ring.head),
            srcSize = IntSize(ring.width, n1),
            dstOffset = IntOffset(0, y),
            dstSize = IntSize(cw, hPx),
        )
        y += n1 * dh
    }
    if (n2 > 0 && y < limit) {
        val hPx = minOf(n2 * dh, limit - y).coerceAtLeast(1)
        drawImage(
            img,
            srcOffset = IntOffset(0, 0),
            srcSize = IntSize(ring.width, n2),
            dstOffset = IntOffset(0, y),
            dstSize = IntSize(cw, hPx),
        )
    }
}

/**
 * 瀑布环形位图：固定 [ScopeColumns.COLS]×[SpectrumProcessor.MAX_ROWS]，
 * 新行只写自己那一格（410 像素 + 一次单行 setPixels），**永不整幅重建**。
 *
 * "哪些行是新的"按对象身份判定（[WaterfallRing.newRowCount]）：处理器是
 * `addLast(newRow)` + `removeFirst()`，所以旧行对象会整体左移一格、新行在尾部。
 * 新行进来时先更新 [ScopeLevels]（迹线/共享 floor-peak），再把该行的列最大值按
 * 同一组 floor/peak 归到 Jet 64 级写进位图 —— 和 watch 一样保证"高"与"亮"同义。
 */
private class WaterfallRingBuffer(
    val width: Int = ScopeColumns.COLS,
    val capacity: Int = SpectrumProcessor.MAX_ROWS,
) {
    private val backing = IntArray(width * capacity)
    private val bmp: Bitmap = Bitmap.createBitmap(width, capacity, Bitmap.Config.ARGB_8888)
    private var cached: ImageBitmap? = null
    private var lastRows: List<IntArray>? = null

    /** 最新一行所在的环槽位；较旧的行在 head+1、head+2…回绕（见 [WaterfallRing.visibleSegments]）。 */
    var head = 0
        private set

    /** 已写入的有效行数（≤ capacity）。 */
    var filled = 0
        private set

    fun image(): ImageBitmap = cached ?: bmp.asImageBitmap().also { cached = it }

    /** 把相对上次新增的行写进环；返回写了几行（0 = 本帧无需触碰位图）。 */
    fun push(
        rows: List<IntArray>,
        levels: ScopeLevels,
        floor: Int = ScopeLevels.AUTO_FLOOR,
        ceil: Int = ScopeLevels.AUTO_CEIL,
    ): Int {
        val n = WaterfallRing.newRowCount(lastRows, rows)
        lastRows = rows
        if (n <= 0) return 0
        val start = rows.size - n
        for (k in 0 until n) {
            val row = rows[start + k]
            levels.update(row, floor, ceil)
            val cols = ScopeColumns.max(row, width)
            // 新行放在 head-1（第一行在 0）：较旧的行永远在 head+1、head+2…
            // 这样「最新在上」的可见行是位图里两段升序连续行，绘制只需 2 次 drawImage。
            if (filled > 0) head = (head - 1 + capacity) % capacity
            val base = head * width
            for (x in 0 until width) {
                backing[base + x] = JET64[levels.waterfallLevel(cols[x])]
            }
            bmp.setPixels(backing, base, width, 0, head, width, 1)
            if (filled < capacity) filled++
        }
        return n
    }
}

/** Jet 64 级表（与 watch `heat_init` 的 64 级、web `WF_PALETTES.jet` 同一分段公式）。 */
private val JET64 = IntArray(ScopeLevels.WATERFALL_LEVELS) { Palettes.argb("jet", it / 63f) }

/** 逐段对齐 `static/ft710_ui.js:WF_PALETTES.jet`（纯函数，JVM 可测）。 */
internal fun jetArgb(v0: Float): Int {
    val v = v0.coerceIn(0f, 1f)
    val r: Int
    val g: Int
    val b: Int
    when {
        v < 0.125f -> {
            val u = v / 0.125f
            r = 0
            g = 0
            b = (128 + u * 127).toInt()
        }

        v < 0.375f -> {
            val u = (v - 0.125f) / 0.25f
            r = 0
            g = (u * 255).toInt()
            b = 255
        }

        v < 0.625f -> {
            val u = (v - 0.375f) / 0.25f
            r = (u * 255).toInt()
            g = 255
            b = (255 * (1 - u)).toInt()
        }

        v < 0.875f -> {
            val u = (v - 0.625f) / 0.25f
            r = 255
            g = (255 * (1 - u)).toInt()
            b = 0
        }

        else -> {
            val u = (v - 0.875f) / 0.125f
            r = (255 * (1 - u * 0.5f)).toInt()
            g = 0
            b = 0
        }
    }
    return (0xFF shl 24) or (r shl 16) or (g shl 8) or b
}
