package com.hamradio.ft710android.UI

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hamradio.ft710android.App.CarLinkKind
import com.hamradio.ft710android.App.CarLinkUi
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.MemoryChannel
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.delay
import java.util.Locale

/**
 * 车机版「驾驶仪表盘」主屏（方案 A，1280×720 基准，按 CarMetrics 缩放）：
 *
 *   顶栏：超大频率（点击弹数字键盘）｜波段·模式·RX/TX + 连接/录音/只读/无声状态｜大「菜单」
 *   左栏：大 S 表 → 6 个记忆大格（3×2，单击回放 / 长按保存/清除）→ AF 音量（− 滑块 +）
 *   右栏：大频谱/瀑布（点按 QSY；TX 切大号 TX 面板）→ [CQ] [TUNE] [超大 PTT]
 *
 * 全部命令复用现有 MainViewModel；PTT 仍走同一个 PTTManager / PTTButton 手势铁律；
 * 只读登录隐藏发射区。尺寸只从 CarMetrics 取，不在 Composable 里另写死高度/字号。
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CarMainScreen(
    vm: MainViewModel,
    prefs: UiPrefs,
    m: CarMetrics,
    link: CarLinkUi,
    onOpenMenu: () -> Unit,
    onAfVol: (Int) -> Unit,
    onReconnect: () -> Unit,
) {
    // strong skipping：RadioState 是可变普通类，必须读 version 才订阅重组
    val version by vm.version.collectAsState()
    val state = remember(version) { vm.state }
    val mem by vm.memChannels.collectAsState()
    val caps by vm.caps.collectAsState()
    val listenOnly by vm.listenOnly.collectAsState()
    val connected by vm.connected.collectAsState()
    val error by vm.error.collectAsState()
    val notice by vm.notice.collectAsState()
    val rec by vm.recordingState.collectAsState()
    val cq by vm.cq.collectAsState()
    val cqAvailable by vm.cqAvailable.collectAsState()

    var showFreqDialog by remember { mutableStateOf(false) }
    var memDialogIndex by remember { mutableStateOf<Int?>(null) }
    val spanHz = remember(version) { caps.spanHz(state.scopeSpan) }

    LaunchedEffect(error) {
        if (error != null) {
            delay(4000)
            vm.clearError()
        }
    }
    LaunchedEffect(notice) {
        if (notice != null) {
            delay(5000)
            vm.clearNotice()
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .testTag("carMain"),
    ) {
        Column(Modifier.fillMaxSize().padding(m.pagePad.dp)) {
            // ── 顶栏：超大频率 ｜ 波段·模式/状态 ｜ 菜单 ──────────────
            Row(
                Modifier.fillMaxWidth().height(m.topRowHeight.dp).testTag("carTopRow"),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
            ) {
                Box(
                    Modifier
                        .width(m.leftPaneWidth.dp)
                        .fillMaxHeight()
                        .clip(RoundedCornerShape(m.gap.dp))
                        .background(MrrcSurfaces.Inset)
                        .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(m.gap.dp))
                        .clickable { showFreqDialog = true }
                        .padding(horizontal = m.gap.dp)
                        .testTag("carFreq"),
                    contentAlignment = Alignment.CenterStart,
                ) {
                    CarFreqText(state.activeFrequency, m.freqFontSize)
                }
                Column(
                    Modifier.weight(1f).fillMaxHeight(),
                    verticalArrangement = Arrangement.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
                    ) {
                        Text(
                            "${state.bandName.ifEmpty { "—" }} · ${state.modeName.ifEmpty { "—" }}",
                            color = MrrcColors.TextPrimary,
                            fontSize = m.statusFontSize.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                        )
                        val txLabel =
                            when (state.txStatus) {
                                2 -> "TUNE"
                                1 -> "TX"
                                else -> "RX"
                            }
                        Text(
                            txLabel,
                            color = if (state.txStatus != 0) MrrcColors.Danger else MrrcColors.TextSecondary,
                            fontSize = m.statusFontSize.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                        )
                    }
                    Spacer(Modifier.height((m.gap * 0.35f).toInt().coerceAtLeast(1).dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy((m.gap * 0.6f).toInt().coerceAtLeast(2).dp),
                    ) {
                        Box(
                            Modifier
                                .size((m.statusSmallFontSize * 0.62f).toInt().coerceAtLeast(6).dp)
                                .clip(CircleShape)
                                .background(if (connected) MrrcColors.Success else MrrcColors.Danger),
                        )
                        Text(
                            if (connected) {
                                "已连接"
                            } else {
                                when (link.kind) {
                                    CarLinkKind.Retrying -> "重连中（第 ${link.attempt} 次）…"
                                    CarLinkKind.Connecting -> "连接中…"
                                    CarLinkKind.Failed -> "连接失败"
                                    else -> "未连接"
                                }
                            },
                            color = if (connected) MrrcColors.Success else MrrcColors.Danger,
                            fontSize = m.statusSmallFontSize.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                        )
                        if (rec.recording) {
                            Text(
                                "REC ${fmtSeconds(rec.duration)}",
                                color = Color(0xFFFF6B6B),
                                fontSize = m.statusSmallFontSize.sp,
                                fontFamily = MonoFont,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                        }
                        if (listenOnly) {
                            Text(
                                "只读",
                                color = MrrcColors.Accent,
                                fontSize = m.statusSmallFontSize.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                        }
                        if (state.rxAudioSilent) {
                            Text(
                                "无声",
                                color = MrrcColors.Danger,
                                fontSize = m.statusSmallFontSize.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                        }
                        if (!vm.canTransmitAudio()) {
                            Text(
                                "麦克风未授权",
                                color = MrrcColors.Danger,
                                fontSize = m.statusSmallFontSize.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                        }
                    }
                }
                Box(
                    Modifier
                        .height(m.gearButtonSize.dp)
                        .width((m.gearButtonSize * 1.6f).toInt().dp)
                        .clip(RoundedCornerShape(m.gap.dp))
                        .background(Brush.verticalGradient(listOf(MrrcSurfaces.Key, MrrcSurfaces.Panel)))
                        .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(m.gap.dp))
                        .clickable { onOpenMenu() }
                        .testTag("carMenu")
                        .semantics { contentDescription = "菜单" },
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        "菜单",
                        color = MrrcColors.Accent,
                        fontSize = (m.statusFontSize * 0.95f).sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            Spacer(Modifier.height(m.gap.dp))
            // ── 左栏（42%）｜右栏（58%）────────────────────────────
            Row(
                Modifier.fillMaxWidth().height(m.contentHeight.dp),
                horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
            ) {
                Column(
                    Modifier.width(m.leftPaneWidth.dp).fillMaxHeight(),
                    verticalArrangement = Arrangement.spacedBy(m.gap.dp),
                ) {
                    CarSmeterBlock(
                        raw = state.sMeter,
                        sUnit = state.sUnit,
                        levelDb = state.sMeterDbm,
                        m = m,
                        modifier = Modifier.fillMaxWidth().height(m.smeterHeight.dp).testTag("carSmeter"),
                    )
                    Column(
                        Modifier.fillMaxWidth().weight(1f),
                        verticalArrangement = Arrangement.spacedBy(m.memoryGap.dp),
                    ) {
                        for (row in 0 until m.memoryRows) {
                            Row(
                                Modifier.fillMaxWidth().weight(1f),
                                horizontalArrangement = Arrangement.spacedBy(m.memoryGap.dp),
                            ) {
                                for (col in 0 until m.memoryColumns) {
                                    val idx = row * m.memoryColumns + col
                                    val ch = mem.getOrNull(idx)
                                    CarMemoryCell(
                                        index = idx,
                                        ch = ch,
                                        m = m,
                                        modifier = Modifier.weight(1f).fillMaxHeight().testTag("carMem$idx"),
                                        onClick = {
                                            if (ch != null) {
                                                vm.recallMemory(idx)
                                            } else {
                                                vm.showNotice("M${idx + 1} 空槽：长按可保存当前频率")
                                            }
                                        },
                                        onLongClick = { memDialogIndex = idx },
                                    )
                                }
                            }
                        }
                    }
                    CarAfRow(
                        afVol = prefs.afVol,
                        m = m,
                        onCommit = onAfVol,
                        modifier = Modifier.fillMaxWidth().height(m.afRowHeight.dp).testTag("carAfRow"),
                    )
                }
                Column(
                    Modifier.width(m.rightPaneWidth.dp).fillMaxHeight(),
                    verticalArrangement = Arrangement.spacedBy(m.gap.dp),
                ) {
                    CarScopePanel(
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
                        m = m,
                        modifier = Modifier.fillMaxWidth().height(m.spectrumHeight.dp),
                    )
                    if (!listenOnly) {
                        Row(
                            Modifier.fillMaxWidth().height(m.pttRowHeight.dp).testTag("carPttRow"),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
                        ) {
                            if (cqAvailable) {
                                val calling = cq?.state == "calling"
                                CarAuxButton(
                                    label = if (calling) "%.0fs".format(Locale.US, cq?.elapsedS ?: 0.0) else "CQ",
                                    active = calling,
                                    filled = false,
                                    activeColor = MrrcColors.Success,
                                    m = m,
                                    modifier = Modifier.size(m.auxButtonSize.dp).testTag("carCq"),
                                ) { if (calling) vm.abortCq() else vm.startCq() }
                            }
                            val tuning = state.tunerStatus != 0
                            CarAuxButton(
                                label = "TUNE",
                                active = tuning,
                                filled = true,
                                activeColor = MrrcColors.Warning,
                                m = m,
                                modifier = Modifier.size(m.auxButtonSize.dp).testTag("carTune"),
                            ) { vm.sendSet("tune", !tuning) }
                            vm.pttManager?.let { mgr ->
                                PTTButton(
                                    manager = mgr,
                                    modifier = Modifier.weight(1f).fillMaxHeight().testTag("carPtt"),
                                    fontSize = m.pttFontSize.sp,
                                    txFontSize = m.pttFontSize.sp,
                                )
                            }
                        }
                    } else {
                        Box(
                            Modifier
                                .fillMaxWidth()
                                .height(m.pttRowHeight.dp)
                                .clip(RoundedCornerShape(m.gap.dp))
                                .background(MrrcSurfaces.Panel)
                                .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(m.gap.dp))
                                .testTag("carReadOnly"),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                "只读模式 · 仅收听",
                                color = MrrcColors.Accent,
                                fontSize = m.auxFontSize.sp,
                                fontWeight = FontWeight.Bold,
                            )
                        }
                    }
                }
            }
        }

        // ── 掉线横幅（覆盖在内容上方，不占固定预算）──────────────────
        if (!connected) {
            Box(
                Modifier
                    .align(Alignment.TopCenter)
                    .padding(top = (m.pagePad + m.topRowHeight + m.gap + 4).dp)
                    .clip(RoundedCornerShape(m.gap.dp))
                    .background(MrrcSurfaces.Panel)
                    .border(1.dp, MrrcColors.Warning, RoundedCornerShape(m.gap.dp))
                    .clickable { onReconnect() }
                    .padding(horizontal = m.pagePad.dp, vertical = (m.gap * 0.6f).toInt().coerceAtLeast(2).dp)
                    .testTag("carDisconnectedBanner"),
                contentAlignment = Alignment.Center,
            ) {
                val text =
                    when (link.kind) {
                        CarLinkKind.Retrying -> {
                            val secs = ((link.waitMs + 999) / 1000).coerceAtLeast(1)
                            "连接断开 · $secs 秒后自动重连（第 ${link.attempt} 次）· 点此立即重连"
                        }

                        CarLinkKind.Connecting -> {
                            "正在连接… · 点此重试"
                        }

                        CarLinkKind.Failed -> {
                            "连接失败：${link.detail} · 点此重试"
                        }

                        else -> {
                            "未连接 · 点此重连"
                        }
                    }
                Text(
                    text,
                    color = MrrcColors.Warning,
                    fontSize = m.listFontSize.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                )
            }
        }
        val banner = error ?: notice
        if (banner != null) {
            val isErr = error != null
            Box(
                Modifier
                    .align(Alignment.BottomCenter)
                    .padding(bottom = (m.pagePad + m.pttRowHeight + m.gap).dp, start = m.pagePad.dp, end = m.pagePad.dp)
                    .clip(RoundedCornerShape(m.gap.dp))
                    .background(MrrcSurfaces.Panel)
                    .border(1.dp, if (isErr) MrrcColors.Danger else MrrcColors.Accent, RoundedCornerShape(m.gap.dp))
                    .padding(horizontal = m.pagePad.dp, vertical = (m.gap * 0.6f).toInt().coerceAtLeast(2).dp)
                    .testTag("carBanner"),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    banner,
                    color = if (isErr) MrrcColors.Danger else MrrcColors.Accent,
                    fontSize = m.listFontSize.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
    }

    if (showFreqDialog) {
        CarFreqDialog(
            currentHz = state.activeFrequency,
            m = m,
            onDismiss = { showFreqDialog = false },
            onSubmit = { hz ->
                vm.sendFreqHz(hz)
                showFreqDialog = false
            },
        )
    }
    memDialogIndex?.let { idx ->
        CarMemoryDialog(
            index = idx,
            ch = mem.getOrNull(idx),
            m = m,
            onDismiss = { memDialogIndex = null },
            onSave = {
                vm.saveMemory(idx)
                memDialogIndex = null
            },
            onClear = {
                vm.clearMemory(idx)
                memDialogIndex = null
            },
        )
    }
}

/** 超大频率读数（末两位 10Hz 淡化缩小，模仿真机面板层次；数字恒等宽）。 */
@Composable
private fun CarFreqText(
    hz: Long,
    fitSp: Float,
    modifier: Modifier = Modifier,
) {
    val s = fmtMhz(hz)
    val cut = s.lastIndexOf('.') + 1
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
        maxLines = 1,
        softWrap = false,
        modifier = modifier,
    )
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun CarMemoryCell(
    index: Int,
    ch: MemoryChannel?,
    m: CarMetrics,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
) {
    val shape = RoundedCornerShape(m.gap.dp)
    val interaction = remember(index) { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val text = if (ch != null) "%.3f".format(Locale.US, ch.freq / 1_000_000.0) else "M${index + 1}"
    val fs = if (ch != null) m.memoryFont(text) else m.memoryEmptyFontSize
    Box(
        modifier
            .graphicsLayer {
                val k = if (pressed) 0.97f else 1f
                scaleX = k
                scaleY = k
            }.clip(shape)
            .background(if (ch != null) MrrcColors.AccentDim.copy(alpha = 0.10f) else MrrcSurfaces.Key)
            .background(Brush.verticalGradient(listOf(MrrcSurfaces.Hairline, Color.Transparent)), shape)
            .border(1.dp, if (ch != null) MrrcColors.Accent.copy(alpha = 0.55f) else MrrcSurfaces.Stroke, shape)
            .combinedClickable(
                interactionSource = interaction,
                indication = ripple(),
                onClick = onClick,
                onLongClick = onLongClick,
            ),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text,
            color = if (ch != null) MrrcColors.Accent else MrrcColors.TextMuted,
            fontSize = fs.sp,
            fontFamily = MonoFont,
            fontWeight = if (ch != null) FontWeight.SemiBold else FontWeight.Normal,
            maxLines = 1,
            softWrap = false,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun CarAfRow(
    afVol: Int,
    m: CarMetrics,
    onCommit: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    var local by remember { mutableStateOf<Float?>(null) }
    val shown = (local ?: afVol.toFloat()).coerceIn(0f, 255f)
    Row(
        modifier,
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
    ) {
        CarStepButton("−", m, Modifier.size(m.afButtonSize.dp).testTag("carAfMinus")) {
            onCommit((afVol - 16).coerceIn(0, 255))
        }
        Slider(
            value = shown,
            onValueChange = { local = it },
            onValueChangeFinished = {
                local?.let { onCommit(it.toInt().coerceIn(0, 255)) }
                local = null
            },
            valueRange = 0f..255f,
            modifier = Modifier.weight(1f).testTag("carAfSlider"),
            colors =
                SliderDefaults.colors(
                    thumbColor = MrrcColors.Accent,
                    activeTrackColor = MrrcColors.Accent,
                    inactiveTrackColor = MrrcColors.Border,
                ),
        )
        CarStepButton("+", m, Modifier.size(m.afButtonSize.dp).testTag("carAfPlus")) {
            onCommit((afVol + 16).coerceIn(0, 255))
        }
    }
}

@Composable
private fun CarStepButton(
    label: String,
    m: CarMetrics,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(m.gap.dp)
    Box(
        modifier
            .clip(shape)
            .background(Brush.verticalGradient(listOf(MrrcSurfaces.Key, MrrcSurfaces.Panel)))
            .border(1.dp, MrrcSurfaces.Stroke, shape)
            .clickable { onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Text(
            label,
            color = MrrcColors.Accent,
            fontSize = m.afSignFontSize.sp,
            fontWeight = FontWeight.Bold,
        )
    }
}

@Composable
private fun CarAuxButton(
    label: String,
    active: Boolean,
    filled: Boolean,
    activeColor: Color,
    m: CarMetrics,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(m.gap.dp)
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val lit = active || filled
    Box(
        modifier
            .graphicsLayer {
                val k = if (pressed) 0.95f else 1f
                scaleX = k
                scaleY = k
            }.clip(shape)
            .background(
                Brush.verticalGradient(
                    if (lit) {
                        listOf(activeColor, activeColor.copy(alpha = 0.72f))
                    } else {
                        listOf(MrrcSurfaces.Key, MrrcSurfaces.Panel)
                    },
                ),
                shape,
            ).border(1.dp, activeColor.copy(alpha = if (lit) 1f else 0.55f), shape)
            .clickable(interactionSource = interaction, indication = ripple(), onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            label,
            color = if (lit) Color.Black else activeColor,
            fontSize = m.auxFontSize.sp,
            fontWeight = FontWeight.Bold,
            maxLines = 1,
        )
    }
}
