package com.hamradio.ft710android.UI

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.FreqScale
import com.hamradio.ft710android.Data.SMeter
import com.hamradio.ft710android.Spectrum.WaterfallCanvas
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.delay
import java.util.Locale

/**
 * 车机版大号 S 表（复用 `SMeter` 的纯几何/刻度数学，只把尺寸按 CarMetrics 放大）。
 *
 * 与手机版 `SmeterArc` 同一套语义：两段两色弧（S 区近白、+dB 区红）、刻度向外辐射、
 * 读数在左上（橘）/右上（相对 S9 的 dB）/指针从弧上垂到面板底。
 */
@Composable
fun CarSmeterBlock(
    raw: Int,
    sUnit: String,
    levelDb: Double,
    m: CarMetrics,
    modifier: Modifier = Modifier,
) {
    val shape = RoundedCornerShape(m.gap.dp)
    Box(
        modifier
            .background(MrrcSurfaces.Inset, shape)
            .border(1.dp, MrrcSurfaces.Stroke, shape)
            .padding(horizontal = m.scopeSidePad.dp, vertical = (m.scopeSidePad * 0.7f).toInt().dp),
    ) {
        val measurer = rememberTextMeasurer(cacheSize = 24)
        val labelFs = m.statusSmallFontSize * 1.05f
        val readFs = m.afSignFontSize * 0.85f
        val dbFs = m.statusSmallFontSize
        val labelStyle =
            remember(labelFs) {
                TextStyle(color = Color.White.copy(alpha = 0.90f), fontSize = labelFs.sp, fontFamily = MonoFont)
            }
        val labels = SMeter.LABELS.map { if (it.startsWith("S")) it.drop(1) else it }
        val anchors = SMeter.MARKERS.indices.filter { it % 2 == 0 }
        val layouts = remember(labelFs) { labels.map { measurer.measure(AnnotatedString(it), labelStyle) } }
        val valueStyle =
            remember(readFs) {
                TextStyle(
                    color = MrrcColors.Accent,
                    fontSize = readFs.sp,
                    fontFamily = MonoFont,
                    fontWeight = FontWeight.Bold,
                )
            }
        val dbStyle = remember(dbFs) { TextStyle(color = MrrcColors.TextSecondary, fontSize = dbFs.sp, fontFamily = MonoFont) }
        val valueLayout =
            remember(readFs, sUnit) {
                measurer.measure(AnnotatedString(if (sUnit.isEmpty()) "S0" else sUnit), valueStyle)
            }
        val dbLayout =
            remember(dbFs, levelDb) {
                measurer.measure(AnnotatedString("%.0f dB".format(Locale.US, levelDb)), dbStyle)
            }

        Canvas(Modifier.fillMaxSize()) {
            val w = size.width
            val h = size.height
            val readH = maxOf(valueLayout.size.height, dbLayout.size.height).toFloat()
            val labelH = layouts[0].size.height.toFloat()
            val tickH = (h * 0.085f).coerceAtLeast(3f)
            val gap = labelFs * 0.25f
            val arcPeakY = readH + gap + labelH + tickH
            val needleRoom = h * 0.16f
            val rise = minOf(w * 0.10f, (h - needleRoom - arcPeakY).coerceAtLeast(2f))
            val baseY = arcPeakY + rise
            val ctrlY = 2f * arcPeakY - baseY

            fun pt(t: Float) = Offset(SMeter.arcX(t, w), SMeter.arcY(t, baseY, ctrlY))

            val strokeW = (h * 0.035f).coerceIn(2.5f, 8f)
            val splitT = SMeter.MARKERS[9] / SMeter.RAW_MAX.toFloat()

            fun arc(
                from: Float,
                to: Float,
            ): Path =
                Path().apply {
                    val n = 36
                    for (k in 0..n) {
                        val q = pt(from + (to - from) * k / n)
                        if (k == 0) moveTo(q.x, q.y) else lineTo(q.x, q.y)
                    }
                }
            drawPath(arc(0f, splitT), Color.White.copy(alpha = 0.85f), style = Stroke(strokeW, cap = StrokeCap.Round))
            drawPath(arc(splitT, 1f), MrrcColors.Danger, style = Stroke(strokeW, cap = StrokeCap.Round))

            SMeter.MARKERS.forEachIndexed { i, marker ->
                val t = marker / SMeter.RAW_MAX.toFloat()
                val q = pt(t)
                val major = i % 2 == 0
                val len = tickH * (if (major) 1f else 0.55f)
                val tilt = (t - 0.5f) * len * 0.4f
                drawLine(
                    if (i <= 8) {
                        Color.White.copy(alpha = if (major) 0.72f else 0.34f)
                    } else {
                        MrrcColors.Danger.copy(alpha = if (major) 0.95f else 0.5f)
                    },
                    q,
                    Offset(q.x + tilt, q.y - len),
                    strokeWidth = if (major) 2f else 1.4f,
                    cap = StrokeCap.Round,
                )
            }

            anchors.forEachIndexed { i, markIdx ->
                val t = SMeter.MARKERS[markIdx] / SMeter.RAW_MAX.toFloat()
                val q = pt(t)
                val lay = layouts[i]
                drawText(
                    lay,
                    topLeft =
                        Offset(
                            (q.x - lay.size.width / 2f).coerceIn(0f, (w - lay.size.width).coerceAtLeast(0f)),
                            q.y - tickH - lay.size.height - 2f,
                        ),
                )
            }

            val frac = SMeter.fraction(raw)
            val np = pt(frac)
            drawLine(
                MrrcColors.Accent,
                np,
                Offset(np.x + (frac - 0.5f) * h * 0.10f, h),
                strokeWidth = (strokeW * 0.42f).coerceIn(1.6f, 3f),
                cap = StrokeCap.Round,
            )

            drawText(valueLayout, topLeft = Offset(0f, 0f))
            drawText(dbLayout, topLeft = Offset((w - dbLayout.size.width).coerceAtLeast(0f), 0f))
        }
    }
}

/** 车机版频谱标尺：左/中/右三点频率（大字号）。范围恒 VFO ± span/2。 */
@Composable
fun CarScopeScaleCanvas(
    vfoFreq: Long,
    spanHz: Long,
    m: CarMetrics,
    modifier: Modifier = Modifier,
) {
    val measurer = rememberTextMeasurer()
    val leftText = remember(vfoFreq, spanHz) { FreqScale.fmtMhz(FreqScale.leftHz(vfoFreq, spanHz)) }
    val centerText = remember(vfoFreq) { FreqScale.fmtMhz(vfoFreq) }
    val rightText = remember(vfoFreq, spanHz) { FreqScale.fmtMhz(FreqScale.rightHz(vfoFreq, spanHz)) }
    val fs = m.scopeScaleFontSize
    val dimStyle = remember(fs) { TextStyle(color = MrrcColors.TextSecondary, fontSize = fs.sp, fontFamily = MonoFont) }
    val centerStyle = remember(fs) { TextStyle(color = MrrcColors.TextPrimary, fontSize = fs.sp, fontFamily = MonoFont) }
    Canvas(modifier.fillMaxWidth()) {
        val w = size.width
        val l = measurer.measure(AnnotatedString(leftText), dimStyle)
        val c = measurer.measure(AnnotatedString(centerText), centerStyle)
        val r = measurer.measure(AnnotatedString(rightText), dimStyle)
        val y = ((size.height - l.size.height) / 2f).coerceAtLeast(0f)
        drawText(l, topLeft = Offset(0f, y))
        drawText(c, topLeft = Offset(((w - c.size.width) / 2f).coerceAtLeast(0f), y))
        drawText(r, topLeft = Offset((w - r.size.width).coerceAtLeast(0f), y))
    }
}

/**
 * 车机版频谱/瀑布面板：与手机版共用同一 `WaterfallCanvas` / `ScopeLevels` 管线
 * （增量环、draw lambda 捕获 rows/fft、后台暂停、带宽档全部不变），只放大 chrome 与字号。
 */
@Composable
fun CarScopePanel(
    vm: MainViewModel,
    spanHz: Long,
    vfoFreq: Long,
    txStatus: Int,
    powerWatts: Double,
    swrRatio: Double,
    alcPct: Double,
    idAmps: Double,
    vdVolts: Double,
    hasVdId: Boolean,
    traceRatio: Float,
    floor: Int,
    ceil: Int,
    m: CarMetrics,
    modifier: Modifier = Modifier,
) {
    val waterfall by vm.waterfall.collectAsState()
    val fft by vm.fft.collectAsState()
    // 订阅点只在子组件内（不能提到主屏：30Hz 重组会把整块仪表盘一起拖下水）
    DisplayBezel(modifier = modifier.testTag("carScope")) {
        Column(Modifier.fillMaxSize()) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .height(m.scopeHeaderHeight.dp)
                    .padding(horizontal = m.scopeSidePad.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "SPECTRUM SCOPE",
                    color = MrrcColors.TextSecondary,
                    fontSize = m.scopeHeaderFontSize.sp,
                    fontFamily = MonoFont,
                    letterSpacing = 0.5.sp,
                    maxLines = 1,
                )
                Text(
                    FreqScale.spanLabel(spanHz),
                    color = MrrcColors.TextSecondary,
                    fontSize = m.scopeHeaderFontSize.sp,
                    fontFamily = MonoFont,
                    maxLines = 1,
                )
            }
            Box(Modifier.weight(1f).fillMaxWidth()) {
                if (txStatus > 0) {
                    CarScopeTxPanel(
                        vm = vm,
                        txStatus = txStatus,
                        powerWatts = powerWatts,
                        swrRatio = swrRatio,
                        alcPct = alcPct,
                        idAmps = idAmps,
                        vdVolts = vdVolts,
                        hasVdId = hasVdId,
                        m = m,
                    )
                } else {
                    WaterfallCanvas(
                        rows = waterfall,
                        fft = fft,
                        traceRatio = traceRatio,
                        gap = m.scopeGap.dp,
                        rowHeight = m.scopeRowHeight.dp,
                        floor = floor,
                        ceil = ceil,
                        modifier = Modifier.fillMaxSize(),
                        onQsyFraction = { vm.qsy(it) },
                    )
                }
            }
            CarScopeScaleCanvas(
                vfoFreq = vfoFreq,
                spanHz = spanHz,
                m = m,
                modifier =
                    Modifier
                        .fillMaxWidth()
                        .height(m.scopeScaleHeight.dp)
                        .padding(horizontal = m.scopeSidePad.dp),
            )
        }
    }
}

/** 发射中的大号 TX 面板（POWER / SWR 大数字 + ID / VD / ALC + 秒数）。 */
@Composable
private fun CarScopeTxPanel(
    vm: MainViewModel,
    txStatus: Int,
    powerWatts: Double,
    swrRatio: Double,
    alcPct: Double,
    idAmps: Double,
    vdVolts: Double,
    hasVdId: Boolean,
    m: CarMetrics,
) {
    var secs by remember(txStatus) { mutableIntStateOf(0) }
    var pk by remember(txStatus) { mutableIntStateOf(0) }
    var micOk by remember(txStatus) { mutableStateOf(true) }
    var sawAudio by remember(txStatus) { mutableStateOf(false) }
    var ticks by remember(txStatus) { mutableIntStateOf(0) }
    LaunchedEffect(txStatus) {
        if (txStatus > 0) {
            secs = 0
            while (true) {
                delay(1000)
                secs++
            }
        }
    }
    // TX 话音体检：无麦克风权限 / 键控 1.5s 后仍无任何非零采样 → 无功率的可见原因
    LaunchedEffect(txStatus) {
        if (txStatus > 0) {
            while (true) {
                val p = vm.txPeak()
                pk = p
                if (p > 0) sawAudio = true
                micOk = vm.canTransmitAudio()
                ticks++
                delay(250)
            }
        }
    }
    Column(
        Modifier
            .fillMaxSize()
            .padding(horizontal = m.scopeSidePad.dp, vertical = m.scopeGap.dp),
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(
                if (txStatus == 2) "TUNE" else "TRANSMIT",
                color = MrrcColors.Danger,
                fontSize = m.txSmallFontSize.sp,
                fontFamily = MonoFont,
                fontWeight = FontWeight.Bold,
            )
            Text(
                "TX $secs s",
                color = MrrcColors.Danger,
                fontSize = m.txSmallFontSize.sp,
                fontFamily = MonoFont,
            )
        }
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text("POWER", color = MrrcColors.TextSecondary, fontSize = m.txSmallFontSize.sp, fontFamily = MonoFont)
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(
                        "%.1f".format(Locale.US, powerWatts),
                        color = MrrcColors.Accent,
                        fontSize = m.txBigFontSize.sp,
                        fontFamily = MonoFont,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.width(m.scopeGap.dp))
                    Text("W", color = MrrcColors.Accent, fontSize = m.txSmallFontSize.sp, fontFamily = MonoFont)
                }
            }
            Column {
                Text("SWR", color = MrrcColors.TextSecondary, fontSize = m.txSmallFontSize.sp, fontFamily = MonoFont)
                Text(
                    "%.2f".format(Locale.US, swrRatio),
                    color = if (swrRatio > 2.0) MrrcColors.Danger else MrrcColors.Success,
                    fontSize = m.txBigFontSize.sp,
                    fontFamily = MonoFont,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
        Column {
            if (hasVdId) {
                Text(
                    "ID %.2f A   VD %.1f V".format(Locale.US, idAmps, vdVolts),
                    color = MrrcColors.TextPrimary,
                    fontSize = m.txSmallFontSize.sp,
                    fontFamily = MonoFont,
                )
            }
            Text(
                "ALC %.0f".format(Locale.US, alcPct),
                color = MrrcColors.TextSecondary,
                fontSize = m.txSmallFontSize.sp,
                fontFamily = MonoFont,
            )
            val warn = !micOk || (ticks >= 6 && !sawAudio)
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "MIC pk $pk",
                    color =
                        when {
                            !micOk -> MrrcColors.Danger
                            sawAudio -> MrrcColors.TextPrimary
                            warn -> MrrcColors.Warning
                            else -> MrrcColors.TextSecondary
                        },
                    fontSize = m.txSmallFontSize.sp,
                    fontFamily = MonoFont,
                    fontWeight = if (warn) FontWeight.Bold else FontWeight.Normal,
                )
                if (warn) {
                    Text(
                        if (!micOk) "无麦克风权限 · 无话音" else "MIC 无输入 · 无功率",
                        color = MrrcColors.Danger,
                        fontSize = m.txSmallFontSize.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
        }
    }
}
