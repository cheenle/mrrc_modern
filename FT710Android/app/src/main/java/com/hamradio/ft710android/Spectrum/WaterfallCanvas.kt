package com.hamradio.ft710android.Spectrum

import android.graphics.Bitmap
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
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
 * 频谱迹线 + 瀑布（对齐 esp32-watch 的 scope 面板，`mrrc-esp32/mrrc-watch/main/ui.c`）：
 *
 *  - 上半区（[traceRatio]，watch 82:96 ≈ 0.46）画频谱迹线：蓝色连续阶梯线，
 *    每列与前一列纵向连起来（不断线），下沿压一行暗蓝像素；中心只留虚线标记；
 *  - 间隙 [gap]（watch 4px）；
 *  - 下半区瀑布：**最新一行在最上**，每行固定 [rowHeight]（watch 2px），Jet 色表；
 *  - 频谱和瀑布**共用** [ScopeLevels] 的自适应 floor/peak（每帧 p20 + 跑动峰值 EMA），
 *    迹线高度按列均值算、瀑布按列最大值写 —— 这是 watch/mrrc-touch 的 `spec_frame`。
 *  - 点击回调按 x 比例 QSY（横跨整个画布）。
 *
 * **性能**：瀑布仍是环形位图增量绘制（[WaterfallRingBuffer]）——每帧只把新到的行
 * （410 列，列最大值聚合）写进固定位图，draw 阶段按 2dp 行高逐行贴图；永不整幅重建。
 */
@Composable
fun WaterfallCanvas(
    rows: List<IntArray>,
    fft: IntArray,
    traceRatio: Float,
    gap: Dp,
    rowHeight: Dp,
    modifier: Modifier = Modifier,
    onQsyFraction: ((Float) -> Unit)? = null,
) {
    val levels = remember { ScopeLevels() }
    val ring = remember { WaterfallRingBuffer() }
    // 组合阶段就把新行写进环里：draw 阶段只贴图，不做副作用
    remember(rows, fft) {
        val pushed = ring.push(rows, levels)
        // 极端情况：只有 fft 流（没有瀑布列表）时也让迹线有数据；有 rows 时绝不能重复喂，
        // 否则同一帧会把 floor/peak/高度再 EMA 一次。
        if (rows.isEmpty() && pushed == 0 && fft.isNotEmpty()) levels.update(fft)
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
        val gapPx = gap.toPx()
        val usable = (size.height - gapPx).coerceAtLeast(1f)
        val traceH = usable * traceRatio.coerceIn(0.2f, 0.8f)
        val wfTop = traceH + gapPx
        val wfH = (size.height - wfTop).coerceAtLeast(1f)

        drawCenterMarker(traceH)
        drawTrace(levels, traceH)
        drawWaterfall(ring, wfTop, wfH, rowHeight.toPx())
    }
}

/** watch `draw_plot` 的中心虚线标记（画在迹线后面，只占频谱区）。 */
private fun DrawScope.drawCenterMarker(traceH: Float) {
    val cx = size.width / 2f
    val dash = max(1f, 1.dp.toPx())
    val step = max(3f, 4.dp.toPx())
    var y = 0f
    while (y < traceH) {
        drawRect(MrrcColors.ScopeMarker, Offset(cx - dash / 2f, y), Size(dash, min(dash, traceH - y)))
        y += step
    }
}

/**
 * watch `draw_plot`：每列从上一列的高度纵向连到本列高度（连续不断线），
 * 下沿再压一行暗蓝像素（2 px 视觉厚度）。列数固定 [ScopeLevels.cols]，
 * 宽度按画布拉伸，所以任意屏宽/密度下形状一致。
 */
private fun DrawScope.drawTrace(
    levels: ScopeLevels,
    traceH: Float,
) {
    val cols = levels.cols
    if (cols <= 0 || size.width <= 0f) return
    val step = size.width / cols
    val lineH = max(1f, step)
    val travel = (traceH - lineH).coerceAtLeast(1f)
    var prevY = Float.NaN
    for (c in 0 until cols) {
        val h = levels.heights[c].coerceIn(0f, 1f)
        val y = (1f - h) * travel
        val left = c * step
        val w = step + 0.5f // 相邻列轻微重叠，避免物理像素间漏缝
        if (prevY.isNaN()) {
            drawRect(MrrcColors.ScopeTrace, Offset(left, y), Size(w, lineH))
        } else {
            val top = min(prevY, y)
            val bottom = max(prevY, y)
            drawRect(MrrcColors.ScopeTrace, Offset(left, top), Size(w, bottom - top + lineH))
        }
        val edge = (if (prevY.isNaN()) y else max(prevY, y)) + lineH
        if (edge < traceH) {
            drawRect(MrrcColors.ScopeTraceDim, Offset(left, edge), Size(w, min(lineH, traceH - edge)))
        }
        prevY = y
    }
}

/** watch `draw_waterfall`：最新一行在最上，每行固定 [rowHeight]（2dp）。 */
private fun DrawScope.drawWaterfall(
    ring: WaterfallRingBuffer,
    top: Float,
    height: Float,
    rowPx: Float,
) {
    if (ring.filled <= 0 || ring.width <= 0) return
    val row = rowPx.coerceAtLeast(1f)
    val maxRows = (height / row).toInt().coerceAtLeast(1)
    val slots = WaterfallRing.visibleSlots(ring.head, ring.filled, ring.capacity, maxRows)
    if (slots.isEmpty()) return
    val img = ring.image()
    val cw = size.width.roundToInt().coerceAtLeast(1)
    val dh = row.roundToInt().coerceAtLeast(1)
    val topPx = top.roundToInt()
    slots.forEachIndexed { r, slot ->
        val y = topPx + r * dh
        if (y >= size.height.toInt()) return@forEachIndexed
        drawImage(
            img,
            srcOffset = IntOffset(0, slot),
            srcSize = IntSize(ring.width, 1),
            dstOffset = IntOffset(0, y),
            dstSize = IntSize(cw, dh),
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

    /** 下一个要写入的环槽位；最新一行在 head - 1（见 [WaterfallRing.visibleSlots]）。 */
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
    ): Int {
        val n = WaterfallRing.newRowCount(lastRows, rows)
        lastRows = rows
        if (n <= 0) return 0
        val start = rows.size - n
        for (k in 0 until n) {
            val row = rows[start + k]
            levels.update(row)
            val cols = ScopeColumns.max(row, width)
            val base = head * width
            for (x in 0 until width) {
                backing[base + x] = JET64[levels.waterfallLevel(cols[x])]
            }
            bmp.setPixels(backing, base, width, 0, head, width, 1)
            head = (head + 1) % capacity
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
