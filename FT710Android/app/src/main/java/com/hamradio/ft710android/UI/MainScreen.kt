package com.hamradio.ft710android.UI

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hamradio.ft710android.Data.BandCycle
import com.hamradio.ft710android.Data.FreqScale
import com.hamradio.ft710android.Data.MemoryChannel
import com.hamradio.ft710android.Data.RadioCaps
import com.hamradio.ft710android.Data.RadioState
import com.hamradio.ft710android.Data.SMeter
import com.hamradio.ft710android.Data.ScreenFit
import com.hamradio.ft710android.Network.AtrStateDto
import com.hamradio.ft710android.Spectrum.ScopeAxis
import com.hamradio.ft710android.Spectrum.WaterfallCanvas
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.delay
import java.util.Locale

/**
 * 主屏 —— 布局/交互对齐**手机端 Web**（static/index.html + ft710_ui.js）：
 * 顶栏(频率/VFO/全屏/连接) → 状态行(波段·模式·TX/TUNE·统计·无声) → 瀑布+标尺（点击 QSY）→
 * S 表 → 仪表（+ ATR 行）→ 五键行 → 芯片行 → 音量 → 步进 → VFO 行 → 记忆格；
 * 底部固定 PTT/CQ/TUNE/REC——**REC 在底栏**，与手机网页版 `#btn-record` 同一摆位
 * （网页底栏也是 `PTT ｜ CQ · TUNE · REC`，顶栏从来没有录音入口）。
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun MainScreen(
    vm: MainViewModel,
    prefs: UiPrefs,
    onOpenSettings: () -> Unit,
    fullscreen: Boolean = false,
    onToggleFullscreen: () -> Unit = {},
    onAfVol: (Int) -> Unit = {},
) {
    // RadioState 是可变普通类：必须读出 version 才会订阅（否则只靠瀑布流带着重组）
    val stateVersion by vm.version.collectAsState()
    val state = vm.state
    val bands by vm.bands.collectAsState()
    val modes by vm.modes.collectAsState()
    val connected by vm.connected.collectAsState()
    val listenOnly by vm.listenOnly.collectAsState()
    val mem by vm.memChannels.collectAsState()
    val rec by vm.recordingState.collectAsState()
    val recAvailable by vm.recordingsAvailable.collectAsState()
    val cq by vm.cq.collectAsState()
    val cqAvailable by vm.cqAvailable.collectAsState()
    val error by vm.error.collectAsState()
    val notice by vm.notice.collectAsState()
    val userOff by vm.userOff.collectAsState()
    val caps by vm.caps.collectAsState()
    val atrEnabled by vm.atr1000Enabled.collectAsState()
    val atr by vm.atrState.collectAsState()
    val atrTuning by vm.atrTuning.collectAsState()
    val rttMs by vm.rttMs.collectAsState()
    val rxKbps by vm.rxKbps.collectAsState()
    val txKbps by vm.txKbps.collectAsState()

    var showRecPanel by remember { mutableStateOf(false) }
    var showFreqInput by remember { mutableStateOf(false) }
    var showBandPicker by remember { mutableStateOf(false) }
    var showModePicker by remember { mutableStateOf(false) }
    var showMemManager by remember { mutableStateOf(false) }
    var stepHz by remember { mutableStateOf(1_000L) }
    val spanHz = remember(stateVersion) { caps.spanHz(state.scopeSpan) }
    // 屏幕档位：紧凑（大陆主流手机）/ 标准（平板、折叠屏展开）
    val m = LocalScreenMetrics.current

    Column(Modifier.fillMaxSize().background(MrrcColors.BgPrimary)) {
        Column(
            Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .testTag("mainScroll")
                .padding(horizontal = ScreenFit.PAGE_PAD_H.dp, vertical = ScreenFit.PAGE_PAD_V.dp),
            verticalArrangement = Arrangement.spacedBy(m.gap),
        ) {
            // ── 顶栏：一行"工具+状态"（全宽）+ 下面主频显示屏与 S 表 ──────────
            // 用户 2026-10-07 定案：频率上方**只要一行**，RX/TX 等状态紧跟波段·模式之后，
            // 所有图标与信息都在这一行。它必须**横跨页宽**（344dp）——若塞进显示屏内部
            // 只有 bezelContentWidth≈167dp，装不下 ~280dp 的内容。
            Row(
                Modifier.fillMaxWidth().height(m.headerRowHeight).testTag("secToolRow"),
                horizontalArrangement = Arrangement.spacedBy(3.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                // 菜单在最左
                HeaderIconButton(HeaderIconKind.MENU, "设置") { onOpenSettings() }
                // 信息组：波段·模式 + 全部状态，紧跟在 ☰ 之后（用户要求这个顺序）。
                // 外层 weight(1f) 吃掉剩余宽度 → 右侧动作区自然贴右边；
                // 组内只有"波段·模式"带 weight(fill=false)，**空间不够时它先让路出省略号**，
                // 而不是把 ⏺⛶⏻/VFO 挤出屏幕。
                Row(
                    Modifier.weight(1f),
                    horizontalArrangement = Arrangement.spacedBy(3.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        "${state.bandName.ifEmpty { "—" }} · ${state.modeName.ifEmpty { "—" }}",
                        color = MrrcColors.TextMuted,
                        fontSize = 9.sp,
                        letterSpacing = 0.2.sp,
                        maxLines = 1,
                        softWrap = false,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                    Text(
                        when (state.txStatus) {
                            2 -> "TUNE"
                            1 -> "TX"
                            else -> "RX"
                        },
                        color = if (state.isTransmitting) MrrcColors.Danger else MrrcColors.TextSecondary,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.3.sp,
                        maxLines = 1,
                    )
                    val pk = vm.txPeak()
                    Text(
                        if (state.txStatus != 0) "TX pk:$pk" else "↓$rxKbps↑$txKbps",
                        color = if (state.txStatus != 0 && pk < 400) MrrcColors.Warning else MrrcColors.TextMuted,
                        fontSize = 8.5.sp,
                        fontFamily = MonoFont,
                        maxLines = 1,
                    )
                    if (rec.recording) {
                        Text(
                            fmtSeconds(rec.duration),
                            color = Color(0xFFFF6B6B),
                            fontSize = 9.sp,
                            fontFamily = MonoFont,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                        )
                    }
                    if (listenOnly) {
                        Text(
                            "只读",
                            color = MrrcColors.Accent,
                            fontSize = 9.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            modifier =
                                Modifier.clickable {
                                    vm.showNotice("只读登录（listen-only）：发射与设备设置已被服务端禁用")
                                },
                        )
                    }
                    if (state.rxAudioSilent) {
                        Text(
                            "无声",
                            color = MrrcColors.Danger,
                            fontSize = 9.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            modifier =
                                Modifier.clickable {
                                    vm.showNotice("RX 音频持续全零——电台 USB 音频可能卡死，请重启电台或重插 USB")
                                },
                        )
                    }
                    // 串口状态点（点按出说明）
                    Box(
                        Modifier
                            .size(7.dp)
                            .background(if (connected) MrrcColors.Success else MrrcColors.TextMuted, CircleShape)
                            .clickable {
                                vm.showNotice(
                                    if (connected) "电台串口已连接" else "电台串口未连接（服务端与电台之间）",
                                )
                            },
                    )
                }
                // 右侧动作区：全屏 / 电源（Canvas 自绘）+ VFO 读数。
                // ⚠️ 录音**不在这行**：对齐手机网页版，REC 键在底栏 PTT 旁（见文件底部），
                // 顶栏没有录音图标——网页的 `#btn-record` 也在 `.ptt-footer` 里（2026-10-18）。
                HeaderIconButton(HeaderIconKind.FULLSCREEN, "全屏", active = fullscreen) {
                    onToggleFullscreen()
                }
                HeaderIconButton(
                    HeaderIconKind.POWER,
                    if (userOff) "连接电台" else "断开电台",
                    danger = userOff,
                ) { if (userOff) vm.reconnect() else vm.disconnect() }
                Text(
                    "VFO-${state.activeVfo}",
                    color = MrrcColors.Accent,
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 0.2.sp,
                    maxLines = 1,
                    softWrap = false,
                    modifier =
                        Modifier
                            .clip(RoundedCornerShape(4.dp))
                            .clickable { vm.sendSet("vfo", if (state.activeVfo == "A") "B" else "A") }
                            .padding(horizontal = 2.dp),
                )
            }

            // ── 主频显示屏 + S 表（竖屏上下排 ｜ 横屏与瀑布并排）──────────────
            if (m.wide) {
                // 横屏（2026-10-22）：主频显示屏 / S 表 / 瀑布 **挤进同一行**。三者等高，
                // 省下竖屏里那 116dp 的显示屏高度——横握手机的唯一正当理由就是瀑布变宽，
                // 只有并排才做到。竖屏分支一个像素都不动。
                Row(
                    Modifier
                        .fillMaxWidth()
                        .height(m.landscapeInstrumentHeight(prefs.fftHeight, prefs.wfHeight))
                        .testTag("secHeader"),
                ) {
                    FreqBezel(vm, Modifier.width(m.landscapeFreqWidth).fillMaxHeight()) {
                        showFreqInput = true
                    }
                    Spacer(Modifier.width(ScreenFit.BEZEL_GAP.dp))
                    SmeterArc(
                        raw = state.sMeter,
                        sUnit = state.sUnit,
                        levelDb = state.sMeterDbm,
                        txStatus = state.txStatus,
                        powerWatts = state.powerWatts,
                        swrRatio = state.swrRatio,
                        powerMaxW = caps.powerMaxW,
                        modifier = Modifier.width(m.landscapeMeterWidth).fillMaxHeight(),
                    )
                    Spacer(Modifier.width(ScreenFit.BEZEL_GAP.dp))
                    SpectrumPanel(
                        vm = vm,
                        spanHz = spanHz,
                        vfoFreq = state.activeFrequency,
                        txStatus = state.txStatus,
                        powerWatts = state.powerWatts,
                        swrRatio = state.swrRatio,
                        alcPct = state.alcPct,
                        idAmps = state.idAmps,
                        vdVolts = state.vdVolts,
                        hasVdId = caps.hasVdIdMeters,
                        traceRatio = prefs.fftHeight.toFloat() / (prefs.fftHeight + prefs.wfHeight).coerceAtLeast(1),
                        floor = prefs.scopeFloor,
                        ceil = prefs.scopeCeil,
                        modifier = Modifier.weight(1f).fillMaxHeight(),
                    )
                }
            } else {
                // 高度取 `m.headerHeight`（显示屏 = S 表高）。这里**不要**用
                // `Modifier.height(IntrinsicSize.Min)` 做等高：S 表内部是 BoxWithConstraints
                // （SubcomposeLayout），问它 intrinsic 会启动即崩（v1.1.16 事故）。
                // 原来外面还套了一层 `BoxWithConstraints`，它的 scope 从头到尾没被用过
                // （lint: UnusedBoxWithConstraintsScope），2026-10-22 拆掉——纯死代码。
                val meterH = m.headerHeight
                Row(Modifier.fillMaxWidth().height(meterH).testTag("secHeader")) {
                    FreqBezel(vm, Modifier.weight(1f).fillMaxHeight()) { showFreqInput = true }
                    Spacer(Modifier.width(ScreenFit.BEZEL_GAP.dp))
                    SmeterArc(
                        raw = state.sMeter,
                        sUnit = state.sUnit,
                        levelDb = state.sMeterDbm,
                        txStatus = state.txStatus,
                        powerWatts = state.powerWatts,
                        swrRatio = state.swrRatio,
                        powerMaxW = caps.powerMaxW,
                        modifier = Modifier.width(m.meterWidth).height(meterH).align(Alignment.CenterVertically),
                    )
                }
            }

            error?.let { msg ->
                Text(msg, color = MrrcColors.Danger, fontSize = 11.sp, modifier = Modifier.padding(top = 4.dp))
                LaunchedEffect(msg) {
                    delay(4000)
                    vm.clearError()
                }
            }
            notice?.let { msg ->
                Text(msg, color = MrrcColors.Accent, fontSize = 11.sp, modifier = Modifier.padding(top = 4.dp))
                LaunchedEffect(msg) {
                    delay(5000)
                    vm.clearNotice()
                }
            }

            // ── 频谱显示屏（独立子组件：只有它订阅 waterfall/fft）──────────
            // 横屏时它已经在上面那一行里（与主频/S 表等高并排），只有竖屏才单独占一块
            if (!m.wide) {
                SpectrumPanel(
                    vm = vm,
                    spanHz = spanHz,
                    vfoFreq = state.activeFrequency,
                    txStatus = state.txStatus,
                    powerWatts = state.powerWatts,
                    swrRatio = state.swrRatio,
                    alcPct = state.alcPct,
                    idAmps = state.idAmps,
                    vdVolts = state.vdVolts,
                    hasVdId = caps.hasVdIdMeters,
                    traceRatio = prefs.fftHeight.toFloat() / (prefs.fftHeight + prefs.wfHeight).coerceAtLeast(1),
                    floor = prefs.scopeFloor,
                    ceil = prefs.scopeCeil,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .height(m.spectrumHeight(prefs.fftHeight, prefs.wfHeight))
                            .padding(top = ScreenFit.PAGE_PAD_V.dp),
                )
            }

            if (m.wide) {
                // 横屏下半：四张卡片并排（仪表 ｜ 控制 ｜ 调谐 ｜ 记忆）。
                // 高度给**显式值**（= 最高的那张，通常是调谐卡）：不能问 intrinsic（卡片里
                // 可能有 SubcomposeLayout，问它会启动即崩），也不能让各卡各长各的——
                // 一排参差的卡片很难看。
                val weights = m.landscapeCardWeights
                Row(
                    Modifier
                        .fillMaxWidth()
                        .height(m.landscapeCardsHeight(atrEnabled))
                        .testTag("secCardsRow"),
                ) {
                    MetersCard(
                        vm,
                        caps,
                        atrEnabled,
                        atr,
                        atrTuning,
                        Modifier.weight(weights[0]).fillMaxHeight(),
                    )
                    Spacer(Modifier.width(ScreenFit.LANDSCAPE_CARD_GAP.dp))
                    ControlsCard(
                        vm,
                        caps,
                        listenOnly,
                        modes,
                        onPickMode = { showModePicker = true },
                        onPickBand = { showBandPicker = true },
                        modifier = Modifier.weight(weights[1]).fillMaxHeight(),
                    )
                    Spacer(Modifier.width(ScreenFit.LANDSCAPE_CARD_GAP.dp))
                    TuningCard(
                        vm,
                        prefs,
                        stepHz,
                        onStep = { stepHz = it },
                        onAfVol = onAfVol,
                        modifier = Modifier.weight(weights[2]).fillMaxHeight(),
                    )
                    Spacer(Modifier.width(ScreenFit.LANDSCAPE_CARD_GAP.dp))
                    MemoryCard(
                        vm,
                        mem,
                        onManage = { showMemManager = true },
                        modifier = Modifier.weight(weights[3]).fillMaxHeight(),
                    )
                }
            } else {
                MetersCard(vm, caps, atrEnabled, atr, atrTuning)
                ControlsCard(
                    vm,
                    caps,
                    listenOnly,
                    modes,
                    onPickMode = { showModePicker = true },
                    onPickBand = { showBandPicker = true },
                )
                TuningCard(vm, prefs, stepHz, onStep = { stepHz = it }, onAfVol = onAfVol)
                MemoryCard(vm, mem, onManage = { showMemManager = true })
            }
        }

        // ── 底部固定：PTT / CQ / TUNE / REC（listen-only 整栏隐藏）────
        if (!listenOnly) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .testTag("secPtt")
                    .background(Brush.verticalGradient(listOf(Color(0xFF232323), MrrcColors.BgSecondary)))
                    .drawWithContent {
                        drawContent()
                        drawLine(MrrcSurfaces.Hairline, Offset(0f, 0.5f), Offset(size.width, 0.5f), 1f)
                    }.padding(horizontal = 10.dp, vertical = m.bottomBarPadV),
            ) {
                Row(
                    Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    vm.pttManager?.let { PTTButton(it, Modifier.weight(1f).height(m.pttHeight).testTag("btnPtt")) }
                    Spacer(Modifier.width(8.dp))
                    if (cqAvailable) {
                        val calling = cq?.state == "calling"
                        val cqShape = RoundedCornerShape(14.dp)
                        val cqInteraction = remember { MutableInteractionSource() }
                        val cqPressed by cqInteraction.collectIsPressedAsState()
                        Box(
                            Modifier
                                .width(m.auxButtonSize)
                                .height(m.auxButtonSize)
                                .graphicsLayer {
                                    val k = if (cqPressed) 0.95f else 1f
                                    scaleX = k
                                    scaleY = k
                                }.clip(cqShape)
                                .background(
                                    if (calling) {
                                        Brush.verticalGradient(
                                            listOf(MrrcColors.Success.copy(alpha = 0.32f), MrrcColors.Success.copy(alpha = 0.12f)),
                                        )
                                    } else {
                                        Brush.verticalGradient(listOf(MrrcSurfaces.Key, MrrcSurfaces.Panel))
                                    },
                                    cqShape,
                                ).border(1.dp, MrrcColors.Success.copy(alpha = if (calling) 1f else 0.55f), cqShape)
                                .clickable(
                                    interactionSource = cqInteraction,
                                    indication = ripple(),
                                ) { if (calling) vm.abortCq() else vm.startCq() },
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                if (calling) "%.0fs".format(Locale.US, cq?.elapsedS ?: 0.0) else "CQ",
                                color = MrrcColors.Success,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.Bold,
                                textAlign = TextAlign.Center,
                            )
                        }
                        Spacer(Modifier.width(8.dp))
                    }
                    val tuneShape = RoundedCornerShape(14.dp)
                    val tuneInteraction = remember { MutableInteractionSource() }
                    val tunePressed by tuneInteraction.collectIsPressedAsState()
                    val tuning = state.tunerStatus != 0
                    Box(
                        Modifier
                            .width(m.auxButtonSize)
                            .height(m.auxButtonSize)
                            .graphicsLayer {
                                val k = if (tunePressed) 0.95f else 1f
                                scaleX = k
                                scaleY = k
                            }.clip(tuneShape)
                            .background(
                                Brush.verticalGradient(
                                    if (tuning) {
                                        listOf(MrrcColors.Warning, Color(0xFFB45309))
                                    } else {
                                        listOf(MrrcColors.Warning.copy(alpha = 0.85f), MrrcColors.Warning.copy(alpha = 0.55f))
                                    },
                                ),
                                tuneShape,
                            ).border(1.dp, MrrcColors.Warning, tuneShape)
                            .clickable(interactionSource = tuneInteraction, indication = ripple()) { vm.sendSet("tune", !tuning) },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text("TUNE", color = Color.Black, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    }
                    // REC —— 摆位照抄手机网页版底栏（`PTT ｜ CQ · TUNE · REC`，见 ft710.css
                    // 的 `.record-button`）：单击**直通**开关录音，长按才开列表。
                    // 网页一侧是 `recordBtn.click → sendCommand('recording', !rec.recording)`，
                    // 列表在 ☰ 菜单 → 录音；这里用 App 既有的长按惯例承载列表入口（`⋯`/记忆格
                    // 长按删除同一套手势），于是顶栏不必再挂一个 ⏺。快捷键的语义描述仍由服务端
                    // 广播的 `recording` 快照驱动（两台设备看到的状态一致，不是本地计时器）。
                    if (recAvailable) {
                        Spacer(Modifier.width(8.dp))
                        val recShape = RoundedCornerShape(14.dp)
                        val recInteraction = remember { MutableInteractionSource() }
                        val recPressed by recInteraction.collectIsPressedAsState()
                        val recording = rec.recording
                        Box(
                            Modifier
                                .width(m.auxButtonSize)
                                .height(m.auxButtonSize)
                                .testTag("btnRec")
                                .graphicsLayer {
                                    val k = if (recPressed) 0.95f else 1f
                                    scaleX = k
                                    scaleY = k
                                }.clip(recShape)
                                .background(
                                    if (recording) {
                                        Brush.verticalGradient(listOf(MrrcColors.Danger, Color(0xFFB91C1C)))
                                    } else {
                                        Brush.verticalGradient(listOf(MrrcSurfaces.Key, MrrcSurfaces.Panel))
                                    },
                                    recShape,
                                ).border(1.dp, if (recording) MrrcColors.Danger else MrrcSurfaces.Hairline, recShape)
                                .combinedClickable(
                                    interactionSource = recInteraction,
                                    indication = ripple(),
                                    onClick = { if (recording) vm.stopRecording() else vm.startRecording() },
                                    onLongClick = { showRecPanel = true },
                                ),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                if (recording) "STOP" else "REC",
                                color = if (recording) Color.White else MrrcColors.TextPrimary,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.Bold,
                                textAlign = TextAlign.Center,
                                maxLines = 1,
                            )
                        }
                    }
                }
            }
        }
    }

    if (showRecPanel) RecordingPanel(vm) { showRecPanel = false }
    if (showFreqInput) {
        FrequencyInputDialog(
            currentHz = state.activeFrequency,
            onDismiss = { showFreqInput = false },
            onSubmit = { hz ->
                vm.sendFreqHz(hz)
                showFreqInput = false
            },
        )
    }
    if (showBandPicker) {
        BandPickerDialog(bands, state.bandName, onDismiss = { showBandPicker = false }) { b ->
            vm.sendSet("freq", b.defaultFreq)
            showBandPicker = false
        }
    }
    if (showModePicker) {
        ModePickerDialog(modes, state.modeName, onDismiss = { showModePicker = false }) { m ->
            vm.setMode(m)
            showModePicker = false
        }
    }
    if (showMemManager) {
        MemoryManagerDialog(mem, onDismiss = { showMemManager = false }) { i -> vm.clearMemory(i) }
    }
}

// ── 主屏分区（竖屏与横屏共用同一份内容，只换摆位）──────────────────────
//
// 竖屏：一列七个分区（工具行 → 主频+S表 → 频谱 → 仪表 → 控制 → 调谐 → 记忆）。
// 横屏：工具行 →（主频 ｜ S表 ｜ 瀑布）一行 →（仪表 ｜ 控制 ｜ 调谐 ｜ 记忆）一排。
//
// 拆函数的唯一目的是**让两种摆位复用同一份内容**（不是重构）。卡片里的控件、尺寸、
// 点击语义一行都没改——改的只是外面那层容器。

/** 主频内凹显示屏（竖屏在 S 表左侧，横屏在瀑布左侧）。高度由调用方**显式**给。 */
@Composable
private fun FreqBezel(
    vm: MainViewModel,
    modifier: Modifier,
    onClick: () -> Unit,
) {
    // ⚠️ strong skipping（Kotlin 2.0.20+ 默认）把不稳定参数按**实例**比较：
    // `vm.state` 永远是同一个对象，光传 `state` 进来会让整块被跳过，里面的
    // `state.*` 再也不重读（v1.1.33 的真机事故：频率一直 00.000.00，转屏才对）。
    // 这里用状态版本号重新取一次，把这个组件的重画绑到版本上。
    val version by vm.version.collectAsState()
    val state = remember(version) { vm.state }
    DisplayBezel(
        modifier = modifier.clickable { onClick() }.testTag("freqBezel"),
        contentAlignment = Alignment.Center,
    ) {
        // 显示屏里只有主频（工具/状态都在上面那一行），字号吃满宽高两个约束。
        // ⚠️ `BoxWithConstraints` 的默认 contentAlignment 是 **TopStart**：
        // 不显式给 Center，主频就会贴在左上角（v1.1.26~28 的实际状态，
        // 用户报"频率上下居中"）。外面再包一层 Box(Center) 也没用——
        // 子项 fillMaxSize 会把它填满，居中无从生效。
        BoxWithConstraints(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            val byWidth = (maxWidth.value - 8f) / 6.3f
            val byHeight = (maxHeight.value - 4f) / 1.32f
            val fit = minOf(byWidth, byHeight).coerceIn(16f, 62f)
            FreqText(hz = state.activeFrequency, fitSp = fit)
        }
    }
}

/** 仪表卡：PWR/ALC + SWR/Id/Vd（+ ATR1000 行）。 */
@Composable
private fun MetersCard(
    vm: MainViewModel,
    caps: RadioCaps,
    atrEnabled: Boolean,
    atr: AtrStateDto?,
    atrTuning: Boolean,
    modifier: Modifier = Modifier,
) {
    // ⚠️ strong skipping（Kotlin 2.0.20+ 默认）把不稳定参数按**实例**比较：
    // `vm.state` 永远是同一个对象，光传 `state` 进来会让整块被跳过，里面的
    // `state.*` 再也不重读（v1.1.33 的真机事故：频率一直 00.000.00，转屏才对）。
    // 这里用状态版本号重新取一次，把这个组件的重画绑到版本上。
    val version by vm.version.collectAsState()
    val state = remember(version) { vm.state }
    // 尺寸仍只从 ScreenFit/ScreenMetrics 出，函数内不写死 dp
    val m = LocalScreenMetrics.current
    Panel(m.panelPadH, m.panelPadV, m.innerGap, tag = "secMeters", modifier = modifier) {
        // ── 仪表：PWR/ALC 两列，SWR/Id/Vd 三列 ───────────────────
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            MeterCell(
                "PWR",
                state.powerWatts,
                100f,
                MrrcColors.TextPrimary,
                "%.1f W".format(Locale.US, state.powerWatts),
                Modifier.weight(1f),
            )
            MeterCell("ALC", state.alcPct, 100f, MrrcColors.TextPrimary, "%.0f".format(Locale.US, state.alcPct), Modifier.weight(1f))
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            MeterCell("SWR", state.swrRatio, 3f, MrrcColors.Success, "%.1f".format(Locale.US, state.swrRatio), Modifier.weight(1f))
            if (caps.hasVdIdMeters) {
                MeterCell("Id", state.idAmps, 25f, MrrcColors.Cyan, "%.1f A".format(Locale.US, state.idAmps), Modifier.weight(1f))
                MeterCell("Vd", state.vdVolts, 16f, MrrcColors.Purple, "%.1f V".format(Locale.US, state.vdVolts), Modifier.weight(1f))
            }
        }

        // ── ATR1000 行（web atr-row；未启用时整行隐藏；天调参数并进本行，不再单独一行）──
        if (atrEnabled) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                MeterCell(
                    "ATR",
                    atr?.power ?: 0.0,
                    120f,
                    MrrcColors.Warning,
                    "%.0f W".format(Locale.US, atr?.power ?: 0.0),
                    Modifier.weight(1f),
                )
                MeterCell(
                    "SWR",
                    atr?.swr ?: 0.0,
                    5f,
                    MrrcColors.Success,
                    if ((atr?.swr ?: 0.0) > 0) "%.1f".format(Locale.US, atr!!.swr) else "-",
                    Modifier.weight(1f),
                )
                Box(Modifier.weight(1.1f).height(m.meterCellHeight), contentAlignment = Alignment.Center) {
                    Text(
                        if (atr == null || !atr!!.connected) {
                            "ATR 离线"
                        } else {
                            "${if (atr!!.sw == 1) "CL" else "LC"} L=${atr!!.ind} C=${atr!!.cap}${if (atr!!.tuning) " ⋯" else ""}"
                        },
                        color = MrrcColors.TextSecondary,
                        fontSize = 9.sp,
                        fontFamily = MonoFont,
                        textAlign = TextAlign.Center,
                        maxLines = 2,
                        lineHeight = 10.sp,
                    )
                }
                Box(
                    Modifier
                        .weight(1f)
                        .height(m.meterCellHeight)
                        .background(MrrcColors.BgSecondary, RoundedCornerShape(6.dp))
                        .border(1.dp, MrrcColors.Border, RoundedCornerShape(6.dp))
                        .clickable(enabled = !atrTuning) { vm.atrTune() },
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        if (atrTuning) "···" else "TUNE",
                        color = MrrcColors.Accent,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
        }
    }
}

/** 控制卡：五键行（模式/波段/滤波/ATT/PRE）+ 芯片行（NR/NB/AN/COMP/ATU）。 */
@Composable
private fun ControlsCard(
    vm: MainViewModel,
    caps: RadioCaps,
    listenOnly: Boolean,
    modes: List<String>,
    onPickMode: () -> Unit,
    onPickBand: () -> Unit,
    modifier: Modifier = Modifier,
) {
    // ⚠️ strong skipping（Kotlin 2.0.20+ 默认）把不稳定参数按**实例**比较：
    // `vm.state` 永远是同一个对象，光传 `state` 进来会让整块被跳过，里面的
    // `state.*` 再也不重读（v1.1.33 的真机事故：频率一直 00.000.00，转屏才对）。
    // 这里用状态版本号重新取一次，把这个组件的重画绑到版本上。
    val version by vm.version.collectAsState()
    val state = remember(version) { vm.state }
    // 尺寸仍只从 ScreenFit/ScreenMetrics 出，函数内不写死 dp
    val m = LocalScreenMetrics.current
    Panel(m.panelPadH, m.panelPadV, m.innerGap, tag = "secControls", modifier = modifier) {
        // ── 五键行：模式 / 波段 / 滤波 / ATT / PRE ────────────────
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            PadBtn("模式", Modifier.weight(1f), onLongClick = onPickMode) {
                if (modes.isNotEmpty()) {
                    val idx = modes.indexOf(state.modeName)
                    vm.setMode(modes[(idx + 1).mod(modes.size)])
                }
            }
            PadBtn("波段", Modifier.weight(1f), onLongClick = onPickBand) {
                vm.setBand(BandCycle.next(state.bandName).defaultFreq)
            }
            PadBtn(fmtFilter(state.filterHz), Modifier.weight(1f)) { vm.cycleFilter() }
            PadBtn("ATT${state.attenuatorLabel}", Modifier.weight(1f)) { vm.sendSet("att", (state.attenuator + 1) % 4) }
            PadBtn("PRE${state.preampLabel}", Modifier.weight(1f)) { vm.sendSet("preamp", (state.preamp + 1) % 3) }
        }

        // ── 芯片行：NR / NB / AN / COMP / ATU ────────────────────
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            if (caps.hasNoiseReduction) {
                SmallChip("NR", state.noiseReduction, Modifier.weight(1f)) { vm.sendSet("nr", !state.noiseReduction) }
            }
            if (caps.hasNoiseBlanker) {
                SmallChip("NB", state.noiseBlanker, Modifier.weight(1f)) { vm.sendSet("nb", !state.noiseBlanker) }
            }
            if (caps.hasAutoNotch) {
                SmallChip("AN", state.autoNotch, Modifier.weight(1f)) { vm.sendSet("an", !state.autoNotch) }
            }
            if (caps.hasCompressor) {
                SmallChip("COMP", state.compressor, Modifier.weight(1f)) { vm.sendSet("comp", !state.compressor) }
            }
            if (!listenOnly && caps.hasAtu) {
                SmallChip("ATU", state.tunerStatus != 0, Modifier.weight(1f)) {
                    vm.sendSet("tuner", if (state.tunerStatus == 0) 1 else 0)
                }
            }
        }
    }
}

/** 调谐卡：本机音量 + 步进 + VFO 行。 */
@Composable
private fun TuningCard(
    vm: MainViewModel,
    prefs: UiPrefs,
    stepHz: Long,
    onStep: (Long) -> Unit,
    onAfVol: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    // ⚠️ strong skipping（Kotlin 2.0.20+ 默认）把不稳定参数按**实例**比较：
    // `vm.state` 永远是同一个对象，光传 `state` 进来会让整块被跳过，里面的
    // `state.*` 再也不重读（v1.1.33 的真机事故：频率一直 00.000.00，转屏才对）。
    // 这里用状态版本号重新取一次，把这个组件的重画绑到版本上。
    val version by vm.version.collectAsState()
    val state = remember(version) { vm.state }
    val caps by vm.caps.collectAsState()
    // 尺寸仍只从 ScreenFit/ScreenMetrics 出，函数内不写死 dp
    val m = LocalScreenMetrics.current
    Panel(m.panelPadH, m.panelPadV, m.innerGap, tag = "secTuning", modifier = modifier) {
        // ── 音量 ─────────────────────────────────────────────────
        // ── 音量（本机播放音量，web 🔊 Vol 语义）──────────────────
        VolumeRow(prefs.afVol, onAfVol)

        // ── 步进：◀◀ ◀ [100Hz] ▶ ▶▶ ──────────────────────────────
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            PadBtn("◀◀", Modifier.weight(1f)) { vm.setFrequencyStep(-stepHz * 10) }
            PadBtn("◀", Modifier.weight(1f)) { vm.setFrequencyStep(-stepHz) }
            PadBtn(fmtStep(stepHz), Modifier.weight(1.5f), active = true) {
                onStep(
                    when (stepHz) {
                        10L -> 100L
                        100L -> 1_000L
                        1_000L -> 10_000L
                        else -> 10L
                    },
                )
            }
            PadBtn("▶", Modifier.weight(1f)) { vm.setFrequencyStep(stepHz) }
            PadBtn("▶▶", Modifier.weight(1f)) { vm.setFrequencyStep(stepHz * 10) }
        }

        // ── VFO 行：VFO-A / VFO-B / A=B / SPLIT ──────────────────
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            PadBtn("VFO-A", Modifier.weight(1f), active = state.activeVfo == "A") { vm.sendSet("vfo", "A") }
            if (caps.hasVfoB) {
                PadBtn("VFO-B", Modifier.weight(1f), active = state.activeVfo == "B") { vm.sendSet("vfo", "B") }
                PadBtn("A=B", Modifier.weight(1f)) { vm.sendSet("vfo_b_freq", state.activeFrequency) }
            }
            if (caps.hasSplit) {
                PadBtn("SPLIT", Modifier.weight(1f), active = state.split, danger = state.split) { vm.sendSet("split", !state.split) }
            }
        }
    }
}

/** 记忆卡：6 个记忆格 + 行末管理入口（竖屏 1×6，横屏 3×2，列数由 ScreenMetrics 给）。 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun MemoryCard(
    vm: MainViewModel,
    mem: List<MemoryChannel?>,
    onManage: () -> Unit,
    modifier: Modifier = Modifier,
) {
    // 尺寸仍只从 ScreenFit/ScreenMetrics 出，函数内不写死 dp
    val m = LocalScreenMetrics.current
    Panel(m.panelPadH, m.panelPadV, m.innerGap, tag = "secMemory", modifier = modifier) {
        // ── 记忆频道（竖屏 1×6，横屏 3×2）─────────────────────
        for (row in 0 until m.memoryRowsCount) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(m.memoryInnerGap)) {
                for (col in 0 until m.memoryColumns) {
                    val index = row * m.memoryColumns + col
                    val ch = mem.getOrNull(index)
                    val memShape = RoundedCornerShape(10.dp)
                    val memInteraction = remember(index) { MutableInteractionSource() }
                    val memPressed by memInteraction.collectIsPressedAsState()
                    Box(
                        Modifier
                            .weight(1f)
                            .height(m.memoryCellHeight)
                            .testTag("memCell$index")
                            .graphicsLayer {
                                val k = if (memPressed) 0.97f else 1f
                                scaleX = k
                                scaleY = k
                            }.clip(memShape)
                            .background(if (ch != null) MrrcColors.AccentDim.copy(alpha = 0.10f) else MrrcSurfaces.Key)
                            .background(
                                Brush.verticalGradient(listOf(MrrcSurfaces.Hairline, Color.Transparent)),
                                memShape,
                            ).border(
                                1.dp,
                                if (ch != null) MrrcColors.Accent.copy(alpha = 0.55f) else MrrcSurfaces.Stroke,
                                memShape,
                            ).combinedClickable(
                                interactionSource = memInteraction,
                                indication = ripple(),
                                onClick = { vm.recallMemory(index) },
                                onLongClick = { vm.saveMemory(index) },
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        // 只显示频率（用户 2026-10-07 定：标签不要了，太挤会变形）。
                        // 单行之后每格只剩一个字符串，字号可以放开到 11sp（原来两行只有 7.5sp）。
                        // 仍然强制 maxLines=1 + softWrap=false + Ellipsis：
                        // 格高固定，一换行整格就顶变形。
                        val text =
                            if (ch != null) {
                                "%.3f".format(Locale.US, ch.freq / 1e6)
                            } else {
                                "M${index + 1}"
                            }
                        Text(
                            text,
                            color = if (ch != null) MrrcColors.Accent else MrrcColors.TextMuted,
                            fontSize = m.memoryFreqFont(text).sp,
                            fontFamily = MonoFont,
                            fontWeight = if (ch != null) FontWeight.SemiBold else FontWeight.Normal,
                            maxLines = 1,
                            softWrap = false,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                // 记忆管理入口：图标，不占文字（原先藏在被删掉的分区标题里）
                if (row == 0) {
                    Box(
                        Modifier
                            .width(m.memoryManageWidth)
                            .height(m.memoryCellHeight)
                            .clip(RoundedCornerShape(10.dp))
                            .background(MrrcSurfaces.Key)
                            .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(10.dp))
                            .clickable { onManage() },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text("⋯", color = MrrcColors.Accent, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                    }
                } else {
                    Spacer(Modifier.width(m.memoryManageWidth))
                }
            }
        }
    }
}

// ── 复用小组件（对齐 Web 的 .pad-btn / .chip / 仪表样式）────────────

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun PadBtn(
    label: String,
    modifier: Modifier = Modifier,
    active: Boolean = false,
    danger: Boolean = false,
    fontSize: TextUnit = 11.sp,
    btnHeight: Dp? = null,
    onLongClick: (() -> Unit)? = null,
    onClick: () -> Unit,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val bg =
        when {
            danger -> MrrcColors.Danger.copy(alpha = 0.16f)
            active -> MrrcColors.AccentDim
            else -> MrrcSurfaces.Key
        }
    val bd =
        when {
            danger -> MrrcColors.Danger.copy(alpha = 0.85f)
            active -> MrrcColors.Accent
            else -> MrrcSurfaces.Stroke
        }
    val fg =
        when {
            danger -> MrrcColors.Danger
            active -> MrrcColors.Accent
            else -> MrrcColors.TextPrimary
        }
    Box(
        modifier
            .height(btnHeight ?: LocalScreenMetrics.current.padBtnHeight)
            .defaultMinSize(minWidth = 30.dp)
            // 按下去：轻微缩小 + 变暗，做出物理键的手感
            .graphicsLayer {
                val k = if (pressed) 0.96f else 1f
                scaleX = k
                scaleY = k
                alpha = if (pressed) 0.82f else 1f
            }.clip(MrrcSurfaces.KeyRadius)
            .background(bg)
            .background(Brush.verticalGradient(listOf(MrrcSurfaces.Hairline, Color.Transparent)), MrrcSurfaces.KeyRadius)
            .border(1.dp, bd, MrrcSurfaces.KeyRadius)
            .then(
                if (onLongClick != null) {
                    Modifier.combinedClickable(
                        interactionSource = interaction,
                        indication = ripple(),
                        onClick = onClick,
                        onLongClick = onLongClick,
                    )
                } else {
                    Modifier.clickable(interactionSource = interaction, indication = ripple()) { onClick() }
                },
            ),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            label,
            color = fg,
            fontSize = fontSize,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = 0.4.sp,
            maxLines = 1,
        )
    }
}

@Composable
private fun SmallChip(
    label: String,
    on: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val pill = RoundedCornerShape(percent = 50)
    Box(
        modifier
            .height(LocalScreenMetrics.current.chipHeight)
            .graphicsLayer {
                val k = if (pressed) 0.95f else 1f
                scaleX = k
                scaleY = k
            }.clip(pill)
            .background(if (on) MrrcColors.AccentDim else MrrcSurfaces.Key)
            .border(1.dp, if (on) MrrcColors.Accent.copy(alpha = 0.9f) else MrrcSurfaces.Stroke, pill)
            .clickable(interactionSource = interaction, indication = ripple()) { onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Text(
            label,
            color = if (on) MrrcColors.Accent else MrrcColors.TextSecondary,
            fontSize = 10.sp,
            fontWeight = if (on) FontWeight.Bold else FontWeight.SemiBold,
            letterSpacing = 0.6.sp,
        )
    }
}

/**
 * 频谱显示屏 —— 布局照搬 esp32-watch（`mrrc-esp32/mrrc-watch/main/ui.c`）：
 * 顶部 `SPECTRUM SCOPE` + span → 上迹线 / 下瀑布（最新在上、2dp 行）→ 底部三点频率标尺；
 * 发射中整块换成 TX 面板（功率/SWR/Id/Vd/ALC），迹线与瀑布留白。
 *
 * **单独成组件是性能要求**：`waterfall`/`fft` 每帧都变，若在主屏顶层
 * `collectAsState()`，每帧都会重组整个主屏（顶栏、S 表弧、仪表、记忆格…）——
 * 中端机（荣耀）就是这么卡到把音频线程饿死的。收进子组件后每帧只重组这一块。
 * 注意：TX 读数以**原始类型**参数传入（不是 `vm.state`），既满足 strong skipping
 * 的值比较，也不让 SpectrumPanel 订阅 `vm.version` 而每次状态刷新都重画瀑布。
 */
@Composable
private fun SpectrumPanel(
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
    modifier: Modifier = Modifier,
) {
    val waterfall by vm.waterfall.collectAsState()
    val fft by vm.fft.collectAsState()
    val m = LocalScreenMetrics.current
    // 尺寸由调用方给：竖屏 = 页宽 × 频谱高度，横屏 = 仪表行里的 `weight(1f) + 满高`。
    // 两种摆位共用**同一份**内容，不存在第二条瀑布渲染路径。
    DisplayBezel(modifier = modifier.testTag("secSpectrum")) {
        Column(Modifier.fillMaxSize()) {
            ScopeHeader(
                spanHz = spanHz,
                modifier = Modifier.fillMaxWidth().height(m.scopeHeaderHeight).padding(horizontal = m.scopeSidePad),
            )
            Row(Modifier.weight(1f).fillMaxWidth().padding(horizontal = m.scopeSidePad)) {
                DbAxisCanvas(
                    traceRatio = traceRatio,
                    modifier = Modifier.width(m.scopeDbAxisWidth).fillMaxHeight(),
                )
                Box(Modifier.weight(1f).fillMaxHeight()) {
                    WaterfallCanvas(
                        rows = waterfall,
                        fft = fft,
                        traceRatio = traceRatio,
                        gap = m.scopeGap,
                        rowHeight = m.scopeRowHeight,
                        floor = floor,
                        ceil = ceil,
                        modifier = Modifier.fillMaxSize(),
                        onQsyFraction = { vm.qsy(it) },
                    )
                    if (txStatus > 0) {
                        ScopeTxOverlay(
                            txStatus = txStatus,
                            powerWatts = powerWatts,
                            swrRatio = swrRatio,
                            alcPct = alcPct,
                            idAmps = idAmps,
                            vdVolts = vdVolts,
                            hasVdId = hasVdId,
                            modifier = Modifier.align(Alignment.TopStart).fillMaxWidth(),
                        )
                    }
                }
            }
            ScopeScaleCanvas(
                vfoFreq = vfoFreq,
                spanHz = spanHz,
                modifier =
                    Modifier
                        .fillMaxWidth()
                        .height(m.scopeScaleHeight)
                        .padding(start = m.scopeSidePad + m.scopeDbAxisWidth, end = m.scopeSidePad),
            )
        }
    }
}

/** watch `draw_scope_label`：左 `SPECTRUM SCOPE`，右 span（100K / 1M）。 */
@Composable
private fun ScopeHeader(
    spanHz: Long,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier,
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            "SPECTRUM SCOPE",
            color = MrrcColors.TextSecondary,
            fontSize = 8.sp,
            fontFamily = MonoFont,
            letterSpacing = 0.4.sp,
            maxLines = 1,
        )
        Text(
            FreqScale.spanLabel(spanHz),
            color = MrrcColors.TextSecondary,
            fontSize = 8.sp,
            fontFamily = MonoFont,
            maxLines = 1,
        )
    }
}

/**
 * 发射中的顶部信息条（design 2026-12-25）：panadapter 继续显示（冻结最后一帧），
 * 发射读数以半透明条叠在画布顶部，两行：TX 秒数 / PO / SWR，ALC / ID / VD。
 * 秒数由界面自己计时（服务端状态没有 tx_secs），松键离开组合即取消。
 */
@Composable
private fun ScopeTxOverlay(
    txStatus: Int,
    powerWatts: Double,
    swrRatio: Double,
    alcPct: Double,
    idAmps: Double,
    vdVolts: Double,
    hasVdId: Boolean,
    modifier: Modifier = Modifier,
) {
    var secs by remember(txStatus) { mutableIntStateOf(0) }
    LaunchedEffect(txStatus) {
        if (txStatus > 0) {
            secs = 0
            while (true) {
                delay(1000)
                secs = secs + 1
            }
        }
    }
    val swrColor =
        when {
            swrRatio > 3.0 -> MrrcColors.ScopeDanger
            swrRatio > 2.0 -> MrrcColors.Warning
            else -> MrrcColors.Success
        }
    val subColor = MrrcColors.ScopeTicks.copy(alpha = 0.75f)
    Column(
        modifier
            .background(MrrcColors.ScopeInset.copy(alpha = 0.80f))
            .border(1.dp, MrrcColors.ScopeGridV)
            .padding(horizontal = 4.dp, vertical = 2.dp),
        verticalArrangement = Arrangement.spacedBy(1.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                "TX ${secs}s",
                color = MrrcColors.ScopeDanger,
                fontSize = 8.5.sp,
                fontFamily = MonoFont,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
            Text(
                "PO %.1f W".format(Locale.US, powerWatts),
                color = MrrcColors.ScopeSoft,
                fontSize = 8.5.sp,
                fontFamily = MonoFont,
                maxLines = 1,
            )
            Text(
                "SWR %.2f".format(Locale.US, swrRatio),
                color = swrColor,
                fontSize = 8.5.sp,
                fontFamily = MonoFont,
                maxLines = 1,
            )
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                "ALC %.0f".format(Locale.US, alcPct),
                color = subColor,
                fontSize = 8.5.sp,
                fontFamily = MonoFont,
                maxLines = 1,
            )
            if (hasVdId) {
                Text(
                    "ID %.2f A".format(Locale.US, idAmps),
                    color = subColor,
                    fontSize = 8.5.sp,
                    fontFamily = MonoFont,
                    maxLines = 1,
                )
                Text(
                    "VD %.1f V".format(Locale.US, vdVolts),
                    color = subColor,
                    fontSize = 8.5.sp,
                    fontFamily = MonoFont,
                    maxLines = 1,
                )
            }
        }
    }
}

/**
 * panadapter 左侧相对 dB 轴（design 2026-12-25）：顶部 0 → 底部 -60（[ScopeAxis]）。
 * 只覆盖迹线区高度（与 WaterfallCanvas 同一 traceRatio、同一 y 公式）；
 * 标签 0 / -20 / -40 / -60 —— **相对 dB**，不是 dBm（频谱 bins 未标定）。
 */
@Composable
private fun DbAxisCanvas(
    traceRatio: Float,
    modifier: Modifier = Modifier,
) {
    val measurer = rememberTextMeasurer()
    val labels = remember { ScopeAxis.LABELS_DB.map { it.toString() } }
    val style = remember { TextStyle(color = MrrcColors.TextSecondary, fontSize = 6.5.sp, fontFamily = MonoFont) }
    val layouts = remember(labels) { labels.map { measurer.measure(AnnotatedString(it), style) } }
    Canvas(modifier) {
        val w = size.width
        val traceH = (size.height * traceRatio.coerceIn(0.2f, 0.8f)).coerceAtLeast(1f)
        for ((i, lay) in layouts.withIndex()) {
            val db = ScopeAxis.LABELS_DB[i]
            val yc = ScopeAxis.yForDb(db, traceH)
            val y =
                when (i) {
                    0 -> 0f
                    labels.lastIndex -> (traceH - lay.size.height).coerceAtLeast(0f)
                    else -> (yc - lay.size.height / 2f).coerceAtLeast(0f)
                }
            drawText(lay, topLeft = Offset((w - lay.size.width - 2.dp.toPx()).coerceAtLeast(0f), y))
        }
    }
}

/** 顶栏工具行的图标种类（录音不在其中：REC 键在底栏，对齐网页版）。 */
internal enum class HeaderIconKind { MENU, FULLSCREEN, POWER }

/**
 * 顶栏工具行的图标按钮：**Canvas 自绘**，不用字体字符。
 *
 * 为什么不用 `☰ ⛶ ⏻`：这些符号在不少机型上没有对应字形，会走字体回退，
 * 渲染出来粗细不一、笔画缺失（用户报的"关闭 icon 变形"）。自绘的好处是
 * 线宽随图标尺寸按比例算，任何 dpi/字体设置下都一致。
 *
 * 尺寸跟着屏幕档位走（[ScreenFit.headerIconTap] 点击区 / [ScreenFit.headerIconGlyph] 图形），
 * 与同一行的 9sp 文字视觉齐平；`contentDescription` 兼顾无障碍与测试可查。
 */
@Composable
private fun HeaderIconButton(
    kind: HeaderIconKind,
    description: String,
    active: Boolean = false,
    danger: Boolean = false,
    onClick: () -> Unit,
) {
    val m = LocalScreenMetrics.current
    val color =
        when {
            danger -> MrrcColors.Danger
            active -> MrrcColors.Accent
            else -> MrrcColors.TextSecondary
        }
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    Box(
        Modifier
            .size(m.headerIconTap)
            .clip(RoundedCornerShape(6.dp))
            .clickable(interactionSource = interaction, indication = ripple(), onClick = onClick)
            .semantics { contentDescription = description }
            .graphicsLayer { alpha = if (pressed) 0.55f else 1f },
        contentAlignment = Alignment.Center,
    ) {
        Canvas(Modifier.size(m.headerIconGlyph)) {
            val g = size.width
            // 线宽按图形尺寸的比例走：小图标不会糊成一团，大图标不会细成发丝
            val st = (g * 0.13f).coerceAtLeast(1.1f)
            val i = st / 2f
            when (kind) {
                HeaderIconKind.MENU -> {
                    val gap = g * 0.27f
                    for (k in -1..1) {
                        val y = g / 2f + k * gap
                        drawLine(color, Offset(i, y), Offset(g - i, y), strokeWidth = st, cap = StrokeCap.Round)
                    }
                }

                HeaderIconKind.FULLSCREEN -> {
                    // 四角括号（比"方框"更像全屏，且在 10dp 下不糊）
                    val arm = g * 0.34f
                    val l = i
                    val r = g - i
                    val t = i
                    val b = g - i
                    drawLine(color, Offset(l, t), Offset(l + arm, t), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(l, t), Offset(l, t + arm), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(r, t), Offset(r - arm, t), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(r, t), Offset(r, t + arm), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(l, b), Offset(l + arm, b), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(l, b), Offset(l, b - arm), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(r, b), Offset(r - arm, b), st, cap = StrokeCap.Round)
                    drawLine(color, Offset(r, b), Offset(r, b - arm), st, cap = StrokeCap.Round)
                }

                HeaderIconKind.POWER -> {
                    // 标准电源符号：顶部留缺口的圆环 + 中间竖线
                    // 0° = 三点钟方向、顺时针；缺口开在正上方（-120°~-60°）
                    drawArc(
                        color = color,
                        startAngle = -60f,
                        sweepAngle = 300f,
                        useCenter = false,
                        topLeft = Offset(i, i),
                        size = Size(g - st, g - st),
                        style = Stroke(width = st, cap = StrokeCap.Round),
                    )
                    drawLine(
                        color,
                        Offset(g / 2f, i * 0.6f),
                        Offset(g / 2f, g * 0.52f),
                        strokeWidth = st,
                        cap = StrokeCap.Round,
                    )
                }
            }
        }
    }
}

/**
 * S 表 —— 弧表 + 双刻度（design 2026-12-25 Instrument Blue，按 710 Console 重构）。
 *
 *  - 上弧 = S 刻度：S1–S9 近白，+20/+40/+60 红（[MrrcColors.ScopeDanger]），分界 = `SMeter.MARKERS[9]`
 *  - 下弧 = PO 刻度（瓦特）：按机型额定功率 `powerMaxW` 自适应（`SMeter.powerTicks`）
 *  - 指针（红色细线 [MrrcColors.ScopeDanger]）：RX 指 S 刻度（raw/255），
 *    TX/TUNE 指 PO 刻度（watts / powerMaxW）；从 S 弧上的位置贯穿两条弧垂到面板底部
 *  - 读数：RX = 左 S 值（冷蓝）/ 右 dB；TX = 左 SWR（>3 红 / >2 黄）/ 右 PO 瓦数（冷蓝）
 *  - 非激活刻度的标签/刻度压暗；近黑底 [MrrcColors.ScopeInset]
 */
@Composable
private fun SmeterArc(
    raw: Int,
    sUnit: String,
    levelDb: Double,
    txStatus: Int,
    powerWatts: Double,
    swrRatio: Double,
    powerMaxW: Int,
    modifier: Modifier = Modifier,
) {
    BoxWithConstraints(
        modifier
            .background(MrrcColors.ScopeInset, RoundedCornerShape(6.dp))
            .border(1.dp, MrrcColors.ScopeGrid, RoundedCornerShape(6.dp))
            .padding(horizontal = 5.dp, vertical = 4.dp),
    ) {
        // 缩放基准取短边：手机与平板共用一份代码
        val base = minOf(maxWidth.value, maxHeight.value)
        val labelFs = (base * 0.095f).coerceIn(7.5f, 11.5f)
        val poLabelFs = (labelFs * 0.82f).coerceIn(6f, 9.5f)
        val readFs = (base * 0.155f).coerceIn(11f, 20f)
        val measurer = rememberTextMeasurer(cacheSize = 40)
        val activeIsPower = txStatus != 0
        val maxW = powerMaxW.coerceAtLeast(1)

        val sLabels = SMeter.LABELS.map { if (it.startsWith("S")) it.drop(1) else it }
        val anchors = SMeter.MARKERS.indices.filter { it % 2 == 0 }
        val sStyle = remember(labelFs) { TextStyle(color = MrrcColors.ScopeTicks, fontSize = labelFs.sp, fontFamily = MonoFont) }
        val poStyle = remember(poLabelFs) { TextStyle(color = MrrcColors.ScopeTicks, fontSize = poLabelFs.sp, fontFamily = MonoFont) }
        val sLayouts = remember(labelFs) { sLabels.map { measurer.measure(AnnotatedString(it), sStyle) } }
        val poTicks = remember(maxW) { SMeter.powerTicks(maxW) }
        val poLayouts =
            remember(poLabelFs, maxW) {
                poTicks.map { measurer.measure(AnnotatedString(it.toString()), poStyle) }
            }

        val valueText =
            if (activeIsPower) {
                "SWR %.2f".format(Locale.US, swrRatio)
            } else if (sUnit.isEmpty()) {
                "S0"
            } else {
                sUnit
            }
        val subText = if (activeIsPower) "%.1f W".format(Locale.US, powerWatts) else "%.0f dB".format(Locale.US, levelDb)
        val valueStyle =
            remember(readFs) {
                TextStyle(
                    color = MrrcColors.ScopeSoft,
                    fontSize = readFs.sp,
                    fontFamily = MonoFont,
                    fontWeight = FontWeight.Bold,
                )
            }
        val subStyle =
            remember(readFs) {
                TextStyle(color = MrrcColors.ScopeTicks, fontSize = (readFs * 0.6f).sp, fontFamily = MonoFont)
            }
        val valueLayout = remember(readFs, valueText) { measurer.measure(AnnotatedString(valueText), valueStyle) }
        val subLayout = remember(readFs, subText) { measurer.measure(AnnotatedString(subText), subStyle) }
        val valueColor =
            when {
                activeIsPower && swrRatio > 3.0 -> MrrcColors.ScopeDanger
                activeIsPower && swrRatio > 2.0 -> MrrcColors.Warning
                else -> MrrcColors.ScopeSoft
            }
        val subColor = if (activeIsPower) MrrcColors.ScopeSoft else MrrcColors.TextSecondary

        val arcS1 = remember { Path() }
        val arcS2 = remember { Path() }
        val arcP = remember { Path() }

        Canvas(Modifier.fillMaxSize()) {
            val w = size.width
            val h = size.height
            val readH = maxOf(valueLayout.size.height, subLayout.size.height).toFloat()
            val sLabelH = sLayouts[0].size.height.toFloat()
            val poLabelH = poLayouts[0].size.height.toFloat()
            val tickH = (h * 0.06f).coerceAtLeast(2.5f)
            val poTickH = tickH * 0.75f
            val gap = labelFs * 0.15f
            val arcPeakY = readH + gap + sLabelH + tickH
            // 两条弧的平行间距：PO 标签放在 S 弧下方 ~4dp，再是 PO 刻度 + PO 弧
            val sep = poLabelH + poTickH + 4f
            val avail = (h - arcPeakY).coerceAtLeast(sep + 4f)
            val rise = minOf(w * 0.07f, h * 0.10f, ((avail - sep) * 0.5f).coerceAtLeast(2f))
            val sBaseY = arcPeakY + rise
            val sCtrlY = 2f * arcPeakY - sBaseY

            fun pt(t: Float) = Offset(SMeter.arcX(t, w), SMeter.arcY(t, sBaseY, sCtrlY))

            val strokeW = (h * 0.032f).coerceIn(2.0f, 5.5f)
            val splitT = SMeter.MARKERS[9] / SMeter.RAW_MAX.toFloat()

            fun buildArc(
                path: Path,
                yOffset: Float,
                from: Float,
                to: Float,
            ) {
                path.reset()
                val n = 36
                for (k in 0..n) {
                    val q = pt(from + (to - from) * k / n)
                    if (k == 0) path.moveTo(q.x, q.y + yOffset) else path.lineTo(q.x, q.y + yOffset)
                }
            }
            buildArc(arcS1, 0f, 0f, splitT)
            buildArc(arcS2, 0f, splitT, 1f)
            buildArc(arcP, sep, 0f, 1f)

            val dim = if (activeIsPower) 0.5f else 1f
            drawPath(arcS1, MrrcColors.ScopeTicks.copy(alpha = 0.9f * dim), style = Stroke(strokeW, cap = StrokeCap.Round))
            drawPath(arcS2, MrrcColors.ScopeDanger.copy(alpha = 0.95f * dim), style = Stroke(strokeW, cap = StrokeCap.Round))
            drawPath(
                arcP,
                MrrcColors.ScopeTicks.copy(alpha = if (activeIsPower) 0.9f else 0.42f),
                style = Stroke(strokeW * 0.7f, cap = StrokeCap.Round),
            )

            // S 刻度：向外（向上）辐射；S 区近白 / dB 区红；非激活时压暗
            SMeter.MARKERS.forEachIndexed { i, m ->
                val t = m / SMeter.RAW_MAX.toFloat()
                val q = pt(t)
                val major = i % 2 == 0
                val len = tickH * (if (major) 1f else 0.55f)
                val tilt = (t - 0.5f) * len * 0.4f
                val color =
                    if (i <= 8) {
                        MrrcColors.ScopeTicks.copy(alpha = (if (major) 0.75f else 0.35f) * dim)
                    } else {
                        MrrcColors.ScopeDanger.copy(alpha = (if (major) 0.95f else 0.5f) * dim)
                    }
                drawLine(color, q, Offset(q.x + tilt, q.y - len), strokeWidth = if (major) 1.3f else 1f, cap = StrokeCap.Round)
            }

            // S 数字：刻度上方，跟着弧度走
            anchors.forEachIndexed { i, markIdx ->
                val t = SMeter.MARKERS[markIdx] / SMeter.RAW_MAX.toFloat()
                val q = pt(t)
                val lay = sLayouts[i]
                val color =
                    if (i <= 4) {
                        MrrcColors.ScopeTicks.copy(alpha = if (activeIsPower) 0.45f else 0.9f)
                    } else {
                        MrrcColors.ScopeDanger.copy(alpha = if (activeIsPower) 0.5f else 0.95f)
                    }
                drawText(
                    lay,
                    color = color,
                    topLeft =
                        Offset(
                            (q.x - lay.size.width / 2f).coerceIn(0f, (w - lay.size.width).coerceAtLeast(0f)),
                            q.y - tickH - lay.size.height - 1f,
                        ),
                )
            }

            // PO 刻度和数字（下弧）：S 弧下方 ~4dp；非激活时压暗
            val poAlpha = if (activeIsPower) 0.95f else 0.45f
            poTicks.forEachIndexed { i, watts ->
                val t = watts / maxW.toFloat()
                val q = pt(t)
                val base = Offset(q.x, q.y + sep)
                val tilt = (t - 0.5f) * poTickH * 0.4f
                drawLine(
                    MrrcColors.ScopeTicks.copy(alpha = poAlpha * 0.8f),
                    base,
                    Offset(base.x + tilt, base.y - poTickH),
                    strokeWidth = 1f,
                    cap = StrokeCap.Round,
                )
                val lay = poLayouts[i]
                drawText(
                    lay,
                    color = MrrcColors.ScopeTicks.copy(alpha = poAlpha),
                    topLeft =
                        Offset(
                            (q.x - lay.size.width / 2f).coerceIn(0f, (w - lay.size.width).coerceAtLeast(0f)),
                            q.y + sep - poTickH - lay.size.height - 1f,
                        ),
                )
            }

            // 指针：RX 指 S 刻度，TX/TUNE 指 PO 刻度；红色细线，贯穿两条弧落到面板底部
            val frac =
                if (activeIsPower) SMeter.powerFraction(powerWatts, maxW) else SMeter.fraction(raw)
            val np = pt(frac)
            drawLine(
                MrrcColors.ScopeDanger,
                np,
                Offset(np.x + (frac - 0.5f) * h * 0.10f, h),
                strokeWidth = (strokeW * 0.42f).coerceIn(1.2f, 2.2f),
                cap = StrokeCap.Round,
            )

            // 读数：RX = S 值（冷蓝）+ dB；TX = SWR（告警色）+ PO 瓦数
            drawText(valueLayout, color = valueColor, topLeft = Offset(0f, 0f))
            drawText(subLayout, color = subColor, topLeft = Offset(w - subLayout.size.width, 0f))
        }
    }
}

@Composable
private fun MeterCell(
    label: String,
    value: Double,
    max: Float,
    color: Color,
    text: String,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier
            .height(LocalScreenMetrics.current.meterCellHeight)
            .clip(MrrcSurfaces.KeyRadius)
            .background(MrrcSurfaces.Key)
            .border(1.dp, MrrcSurfaces.Stroke, MrrcSurfaces.KeyRadius)
            .padding(horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            label,
            color = MrrcColors.TextSecondary,
            fontSize = 9.sp,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = 0.8.sp,
            modifier = Modifier.width(30.dp),
        )
        Canvas(Modifier.weight(1f).height(6.dp)) {
            val r = size.height / 2f
            val frac = (value.toFloat() / max).coerceIn(0f, 1f)
            drawRoundRect(MrrcSurfaces.Inset, cornerRadius = CornerRadius(r, r))
            if (frac > 0f) {
                drawRoundRect(
                    brush = Brush.horizontalGradient(listOf(color.copy(alpha = 0.6f), color)),
                    size = Size((size.width * frac).coerceAtLeast(size.height), size.height),
                    cornerRadius = CornerRadius(r, r),
                )
            }
        }
        Spacer(Modifier.width(7.dp))
        Text(
            text,
            color = MrrcColors.TextPrimary,
            fontSize = 10.sp,
            fontFamily = MonoFont,
            textAlign = TextAlign.End,
            modifier = Modifier.width(46.dp),
        )
    }
}

@Composable
private fun VolumeRow(
    afGain: Int,
    onCommit: (Int) -> Unit,
) {
    var local by remember { mutableStateOf<Float?>(null) }
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth().height(LocalScreenMetrics.current.sliderRowHeight),
    ) {
        Slider(
            value = local ?: afGain.toFloat(),
            onValueChange = { local = it },
            onValueChangeFinished = {
                local?.let { v -> onCommit(v.toInt()) }
                local = null
            },
            valueRange = 0f..255f,
            modifier = Modifier.weight(1f).padding(start = 4.dp, end = 8.dp),
            colors =
                SliderDefaults.colors(
                    thumbColor = MrrcColors.Accent,
                    activeTrackColor = MrrcColors.Accent,
                    inactiveTrackColor = MrrcColors.Border,
                ),
        )
        Text(
            "${(local ?: afGain.toFloat()).toInt()}",
            color = MrrcColors.Accent,
            fontSize = 11.sp,
            fontFamily = MonoFont,
            textAlign = TextAlign.End,
            modifier = Modifier.width(32.dp),
        )
    }
}

/**
 * 主频读数：内凹显示屏 + 琥珀辉光。
 * 末两位（10Hz）淡化缩小，模仿真机面板的读数层次；字号由调用方按可用宽度算好传进来。
 */
@Composable
private fun FreqText(
    hz: Long,
    fitSp: Float,
    modifier: Modifier = Modifier,
) {
    val s = fmtMhz(hz)
    val cut = s.lastIndexOf('.') + 1
    Box(modifier) {
        Text(
            buildAnnotatedString {
                withStyle(
                    SpanStyle(
                        color = MrrcColors.Accent,
                        fontSize = fitSp.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.5.sp,
                    ),
                ) { append(s.substring(0, cut)) }
                withStyle(
                    SpanStyle(
                        color = MrrcColors.Accent.copy(alpha = 0.5f),
                        fontSize = (fitSp * 0.86f).sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.5.sp,
                    ),
                ) { append(s.substring(cut)) }
            },
            fontFamily = MonoFont,
            style = TextStyle(shadow = Shadow(color = MrrcColors.AccentGlow, blurRadius = 18f)),
            maxLines = 1,
            softWrap = false,
        )
    }
}

// ── 纯函数格式化（Web 同款）─────────────────────────────────────────

/** Web 主频显示：2 位 MHz . 3 位 kHz . 2 位十Hz（例 07.013.50）。 */
internal fun fmtMhz(hz: Long): String = "%02d.%03d.%02d".format(Locale.US, hz / 1_000_000, (hz / 1000) % 1000, (hz % 1000) / 10)

internal fun fmtFilter(hz: Int): String = if (hz >= 1000) "%.1fk".format(Locale.US, hz / 1000f) else "${hz}Hz"

internal fun fmtStep(hz: Long): String = if (hz >= 1000) "${hz / 1000}k" else "${hz}Hz"

/**
 * panadapter 底部频率轴（design 2026-12-25）：五点（左 / 25% / 50% / 75% / 右），
 * 频率 = `FreqScale.fiveHz(vfoFreq, spanHz)`，格式 `FreqScale.fmtMhz`（MHz.kHz）。
 * 中心 VFO 用冷蓝高亮，其余灰；每个点上方 2dp 刻度线。范围恒为 VFO ± span/2
 * （`scope_start_freq` 在调谐后滞后，不可用）。
 */
@Composable
internal fun ScopeScaleCanvas(
    vfoFreq: Long,
    spanHz: Long,
    modifier: Modifier = Modifier,
) {
    val measurer = rememberTextMeasurer()
    val freqs = remember(vfoFreq, spanHz) { FreqScale.fiveHz(vfoFreq, spanHz) }
    val labels = remember(freqs) { freqs.map { FreqScale.fmtMhz(it) } }
    val dimStyle = remember { TextStyle(color = MrrcColors.TextSecondary, fontSize = 8.sp, fontFamily = MonoFont) }
    val centerStyle =
        remember {
            TextStyle(color = MrrcColors.ScopeSoft, fontSize = 8.sp, fontFamily = MonoFont, fontWeight = FontWeight.Bold)
        }
    val layouts = remember(labels) { labels.map { measurer.measure(AnnotatedString(it), dimStyle) } }
    val centerLayout = remember(labels) { measurer.measure(AnnotatedString(labels[2]), centerStyle) }
    Canvas(modifier.fillMaxWidth()) {
        val w = size.width
        val tickH = 2.dp.toPx()
        for (i in 0..4) {
            val x = w * i / 4f
            drawLine(
                if (i == 2) MrrcColors.ScopeSoft else MrrcColors.ScopeLabelDim,
                Offset(x, 0f),
                Offset(x, tickH),
                strokeWidth = 1f,
            )
        }
        val textY = tickH + 0.5.dp.toPx()
        for (i in 0..4) {
            val lay = if (i == 2) centerLayout else layouts[i]
            val x =
                when (i) {
                    0 -> 0f
                    4 -> (w - lay.size.width).coerceAtLeast(0f)
                    else -> (w * i / 4f - lay.size.width / 2f).coerceIn(0f, (w - lay.size.width).coerceAtLeast(0f))
                }
            drawText(lay, topLeft = Offset(x, textY))
        }
    }
}
