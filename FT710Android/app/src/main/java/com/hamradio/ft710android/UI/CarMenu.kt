package com.hamradio.ft710android.UI

import android.content.Intent
import android.provider.Settings
import android.view.KeyEvent
import android.view.accessibility.AccessibilityManager
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.CarSettingsWriter
import com.hamradio.ft710android.PTT.CarKeyAction
import com.hamradio.ft710android.PTT.CarKeyBinding
import com.hamradio.ft710android.PTT.CarKeyHotkeys
import com.hamradio.ft710android.PTT.HardwarePtt
import com.hamradio.ft710android.PTT.LearnedKey
import com.hamradio.ft710android.Spectrum.SpectrumTiers
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.launch

/**
 * 车机版 ⚙ 菜单：满屏大按钮、可滚动；命令全部复用现有 MainViewModel / 偏好写入。
 *
 * 覆盖常用：模式、波段、步进、滤波、ATU、ATT/PRE、NR/NB/AN/COMP、RF 功率、麦克风增益、
 * 频谱 SPAN/SPD/流量档、录音、ATR 调谐、按键映射、完整设置、断开连接。
 */
@Composable
fun CarMenu(
    vm: MainViewModel,
    settings: CarSettingsWriter,
    prefs: UiPrefs,
    m: CarMetrics,
    onBack: () -> Unit,
    onOpenSettings: () -> Unit,
    onDisconnect: () -> Unit,
) {
    var showKeys by remember { mutableStateOf(false) }
    if (showKeys) {
        CarKeysScreen(settings = settings, prefs = prefs, m = m, onBack = { showKeys = false })
        return
    }

    val version by vm.version.collectAsState()
    val state = remember(version) { vm.state }
    val caps by vm.caps.collectAsState()
    val modes by vm.modes.collectAsState()
    val bands by vm.bands.collectAsState()
    val listenOnly by vm.listenOnly.collectAsState()
    val rec by vm.recordingState.collectAsState()
    val recAvailable by vm.recordingsAvailable.collectAsState()
    val atrEnabled by vm.atr1000Enabled.collectAsState()
    val atrTuning by vm.atrTuning.collectAsState()
    val scope = rememberCoroutineScope()

    var picker by remember { mutableStateOf<String?>(null) }
    var showRecPanel by remember { mutableStateOf(false) }
    val pad = m.pagePad.dp
    val gap = m.gap.dp

    Column(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .padding(pad)
            .testTag("carMenuScreen"),
    ) {
        Row(
            Modifier.fillMaxWidth().height(m.listRowHeight.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(gap),
        ) {
            val shape = RoundedCornerShape(gap)
            Box(
                Modifier
                    .height(m.listRowHeight.dp)
                    .clip(shape)
                    .background(MrrcSurfaces.Key)
                    .border(1.dp, MrrcSurfaces.Stroke, shape)
                    .clickable { onBack() }
                    .padding(horizontal = pad)
                    .testTag("carMenuBack"),
                contentAlignment = Alignment.Center,
            ) {
                Text("← 返回驾驶主屏", color = MrrcColors.Accent, fontSize = m.listFontSize.sp, fontWeight = FontWeight.Bold)
            }
            Text("菜单", color = MrrcColors.TextPrimary, fontSize = m.dialogTitleFontSize.sp, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.height(gap))
        Column(
            Modifier
                .fillMaxWidth()
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .testTag("carMenuList"),
            verticalArrangement = Arrangement.spacedBy((m.gap * 0.6f).toInt().coerceAtLeast(2).dp),
        ) {
            MenuSection("电台", m)
            MenuRow("模式", state.modeName.ifEmpty { "—" }, m) { picker = "mode" }
            MenuRow("波段", state.bandName.ifEmpty { "—" }, m) { picker = "band" }
            MenuRow("步进", fmtStep(prefs.carStepHz), m) { picker = "step" }
            MenuRow("滤波宽度", fmtFilter(state.filterHz), m) { vm.cycleFilter() }
            if (!listenOnly && caps.hasAtu) {
                MenuRow("天调 ATU", if (state.tunerStatus != 0) "开" else "关", m) {
                    vm.sendSet("tuner", if (state.tunerStatus == 0) 1 else 0)
                }
            }
            MenuRow("衰减 ATT", state.attenuatorLabel.ifEmpty { state.attenuator.toString() }, m) {
                vm.sendSet("att", (state.attenuator + 1) % caps.attStepCount.coerceAtLeast(1))
            }
            MenuRow("前置放大 PRE", state.preampLabel.ifEmpty { state.preamp.toString() }, m) {
                vm.sendSet("preamp", (state.preamp + 1) % caps.preampStepCount.coerceAtLeast(1))
            }
            if (caps.hasNoiseReduction) {
                MenuRow("降噪 NR", if (state.noiseReduction) "开" else "关", m) {
                    vm.sendSet("nr", !state.noiseReduction)
                }
            }
            if (caps.hasNoiseBlanker) {
                MenuRow("噪限 NB", if (state.noiseBlanker) "开" else "关", m) {
                    vm.sendSet("nb", !state.noiseBlanker)
                }
            }
            if (caps.hasAutoNotch) {
                MenuRow("自动陷波 AN", if (state.autoNotch) "开" else "关", m) {
                    vm.sendSet("an", !state.autoNotch)
                }
            }
            if (caps.hasCompressor) {
                MenuRow("压缩 COMP", if (state.compressor) "开" else "关", m) {
                    vm.sendSet("comp", !state.compressor)
                }
            }

            MenuSection("功率 / 增益", m)
            CarSliderRow(
                label = "RF 功率",
                value = state.rfPower.toFloat().coerceIn(5f, 100f),
                range = 5f..100f,
                display = { "${it.toInt()} W" },
                m = m,
            ) { vm.setRfPower(it.coerceIn(5, 100)) }
            if (caps.hasMicGain) {
                CarSliderRow(
                    label = "麦克风增益",
                    value = state.micGain.toFloat().coerceIn(0f, 100f),
                    range = 0f..100f,
                    display = { it.toInt().toString() },
                    m = m,
                ) { v ->
                    vm.setMicGain(v)
                    scope.launch { settings.putMicGain(v) }
                }
            }

            MenuSection("频谱", m)
            MenuRow("SPAN", caps.spanName(state.scopeSpan), m) { picker = "span" }
            MenuRow("SPD", caps.speeds.getOrNull(state.scopeSpeed) ?: state.scopeSpeed.toString(), m) { picker = "speed" }
            MenuRow("流量档", SpectrumTiers.label(prefs.spectrumProfile), m) { picker = "profile" }

            MenuSection("选件 / 录音", m)
            if (recAvailable) {
                MenuRow("录音", if (rec.recording) "录音中 ${fmtSeconds(rec.duration)}" else "未录音", m) {
                    if (rec.recording) vm.stopRecording() else vm.startRecording()
                }
                MenuRow("录音列表", null, m) { showRecPanel = true }
            }
            if (atrEnabled) {
                MenuRow("ATR 调谐", if (atrTuning) "调谐中…" else "开始调谐", m) { vm.atrTune() }
            }

            MenuSection("按键 / 系统", m)
            MenuRow("按键映射", "${prefs.carKeys.size} 个按键", m) { showKeys = true }
            MenuRow("完整设置", null, m) { onOpenSettings() }
            MenuRow("断开连接", null, m, danger = true) { onDisconnect() }
        }
    }

    when (picker) {
        "mode" -> {
            CarListPickerDialog(
                title = "选择模式",
                items = modes.map { CarPickerItem(it, it == state.modeName) },
                m = m,
                onDismiss = { picker = null },
            ) { i ->
                modes.getOrNull(i)?.let { vm.setMode(it) }
                picker = null
            }
        }

        "band" -> {
            CarListPickerDialog(
                title = "选择波段",
                items = bands.map { CarPickerItem(it.name, it.name == state.bandName) },
                m = m,
                onDismiss = { picker = null },
            ) { i ->
                bands.getOrNull(i)?.let { b -> if (b.defaultFreq > 0) vm.sendSet("freq", b.defaultFreq) }
                picker = null
            }
        }

        "step" -> {
            val steps = listOf(10L, 100L, 1_000L, 10_000L)
            CarListPickerDialog(
                title = "选择步进",
                items = steps.map { CarPickerItem(fmtStep(it), it == prefs.carStepHz) },
                m = m,
                onDismiss = { picker = null },
            ) { i ->
                steps.getOrNull(i)?.let { step -> scope.launch { settings.putCarStepHz(step) } }
                picker = null
            }
        }

        "span" -> {
            CarListPickerDialog(
                title = "选择频谱量程 SPAN",
                items = caps.spans.map { CarPickerItem(it.name, it.idx == state.scopeSpan) },
                m = m,
                onDismiss = { picker = null },
            ) { i ->
                caps.spans.getOrNull(i)?.let { vm.setScopeSpan(it.idx) }
                picker = null
            }
        }

        "speed" -> {
            CarListPickerDialog(
                title = "选择频谱速度 SPD",
                items = caps.speeds.mapIndexed { i, name -> CarPickerItem(name, i == state.scopeSpeed) },
                m = m,
                onDismiss = { picker = null },
            ) { i ->
                vm.setScopeSpeed(i)
                picker = null
            }
        }

        "profile" -> {
            CarListPickerDialog(
                title = "频谱流量档",
                items = SpectrumTiers.NAMES.map { CarPickerItem(SpectrumTiers.label(it), it == prefs.spectrumProfile) },
                m = m,
                onDismiss = { picker = null },
            ) { i ->
                SpectrumTiers.NAMES.getOrNull(i)?.let { name -> scope.launch { settings.putScopeProfile(name) } }
                picker = null
            }
        }
    }
    if (showRecPanel) RecordingPanel(vm) { showRecPanel = false }
}

@Composable
private fun MenuSection(
    title: String,
    m: CarMetrics,
) {
    Text(
        title,
        color = MrrcColors.Accent,
        fontSize = m.sectionFontSize.sp,
        fontWeight = FontWeight.Bold,
        modifier = Modifier.fillMaxWidth().padding(top = m.gap.dp, bottom = (m.gap * 0.2f).toInt().dp),
    )
}

@Composable
private fun MenuRow(
    label: String,
    value: String?,
    m: CarMetrics,
    danger: Boolean = false,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(m.gap.dp)
    Box(
        Modifier
            .fillMaxWidth()
            .height(m.listRowHeight.dp)
            .clip(shape)
            .background(MrrcSurfaces.Key)
            .border(1.dp, if (danger) MrrcColors.Danger.copy(alpha = 0.6f) else MrrcSurfaces.Stroke, shape)
            .clickable { onClick() }
            .padding(horizontal = m.pagePad.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                label,
                color = if (danger) MrrcColors.Danger else MrrcColors.TextPrimary,
                fontSize = m.listFontSize.sp,
                fontWeight = if (danger) FontWeight.Bold else FontWeight.Normal,
                maxLines = 1,
            )
            if (value != null) {
                Text(
                    value,
                    color = MrrcColors.Accent,
                    fontSize = m.listFontSize.sp,
                    fontFamily = MonoFont,
                    maxLines = 1,
                )
            }
        }
    }
}

/** 松手才提交的大号滑块行（RF 功率 / 麦克风增益）。 */
@Composable
private fun CarSliderRow(
    label: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    display: (Float) -> String,
    m: CarMetrics,
    onCommit: (Int) -> Unit,
) {
    var local by remember { mutableStateOf<Float?>(null) }
    val shown = (local ?: value).coerceIn(range.start, range.endInclusive)
    Row(
        Modifier.fillMaxWidth().height(m.sliderRowHeight.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(m.gap.dp),
    ) {
        Text(
            label,
            color = MrrcColors.TextPrimary,
            fontSize = m.listFontSize.sp,
            maxLines = 1,
            modifier = Modifier.width((m.leftPaneWidth * 0.55f).toInt().dp),
        )
        Slider(
            value = shown,
            onValueChange = { local = it },
            onValueChangeFinished = {
                local?.let { onCommit(it.toInt()) }
                local = null
            },
            valueRange = range,
            modifier = Modifier.weight(1f),
            colors =
                SliderDefaults.colors(
                    thumbColor = MrrcColors.Accent,
                    activeTrackColor = MrrcColors.Accent,
                    inactiveTrackColor = MrrcColors.Border,
                ),
        )
        Text(
            display(shown),
            color = MrrcColors.Accent,
            fontSize = m.listFontSize.sp,
            fontFamily = MonoFont,
            textAlign = TextAlign.End,
            modifier = Modifier.width((m.leftPaneWidth * 0.35f).toInt().dp),
        )
    }
}

/**
 * 物理按键映射页（方向盘 / 车机面板键 / 蓝牙咪或遥控）：
 * 现场学习键值 → 选动作 → 落盘（SettingsStore.carKeys → ServiceLocator 推给 HardwarePtt.router）。
 *
 * 真实车机反馈（13804.mov，2026-12-21）：
 *  - 选动作时用独立 Dialog 窗口，第二次物理按键会落到车机系统：方向盘语音键（keyCode 291 /
 *    VIDEO_APP_3）直接弹出车机自带语音助手「帅哥你好 / 正在录音…」，挡住触摸、绑定没落盘。
 *    现在选动作是**本页内浮层**（同一 Activity 窗口），且本页打开期间 Router 吞掉所有非导航键
 *    （`HardwarePtt.setKeyCapture(true)`），重复按也不会漏进系统；
 *  - 学习到车机系统快捷键时直接警告，并把「重新学习」做成橙色主按钮（语音键通常不能用，改学别的键）。
 */
@Composable
private fun CarKeysScreen(
    settings: CarSettingsWriter,
    prefs: UiPrefs,
    m: CarMetrics,
    onBack: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val learned by HardwarePtt.learned.collectAsState()
    var learning by remember { mutableStateOf(false) }
    var pending by remember { mutableStateOf<LearnedKey?>(null) }
    val pad = m.pagePad.dp
    val gap = m.gap.dp
    val learningNow by rememberUpdatedState(learning)

    // 捕获到第一个按键 → 弹动作选择；学习模式永远不触发任何动作
    LaunchedEffect(learned, learning) {
        val k = learned
        if (learning && k != null) {
            learning = false
            pending = k
            HardwarePtt.cancelLearn()
        }
    }

    // 进入本页即吞掉所有非导航键（见文件头注释）；退后台 / 离开本页必须释放并退出学习
    DisposableEffect(lifecycleOwner) {
        val obs =
            LifecycleEventObserver { _, event ->
                when (event) {
                    Lifecycle.Event.ON_START -> HardwarePtt.setKeyCapture(true)
                    Lifecycle.Event.ON_STOP -> {
                        HardwarePtt.setKeyCapture(false)
                        if (learningNow) {
                            learning = false
                            HardwarePtt.cancelLearn()
                        }
                    }
                    else -> Unit
                }
            }
        lifecycleOwner.lifecycle.addObserver(obs)
        HardwarePtt.setKeyCapture(true)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(obs)
            HardwarePtt.setKeyCapture(false)
            HardwarePtt.cancelLearn()
        }
    }

    // 浮层打开时系统返回键先关浮层（回到按键映射页），不退出整个菜单
    BackHandler(enabled = pending != null) { pending = null }

    val a11yOn =
        remember {
            runCatching {
                val am = context.getSystemService(AccessibilityManager::class.java) ?: return@runCatching false
                am.getEnabledAccessibilityServiceList(
                    android.accessibilityservice.AccessibilityServiceInfo.FEEDBACK_ALL_MASK,
                ).any { it.resolveInfo?.serviceInfo?.packageName == context.packageName }
            }.getOrDefault(false)
        }

    Box(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .testTag("carKeysScreen"),
    ) {
        Column(Modifier.fillMaxSize().padding(pad)) {
            Row(
                Modifier.fillMaxWidth().height(m.listRowHeight.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(gap),
            ) {
                val shape = RoundedCornerShape(gap)
                Box(
                    Modifier
                        .height(m.listRowHeight.dp)
                        .clip(shape)
                        .background(MrrcSurfaces.Key)
                        .border(1.dp, MrrcSurfaces.Stroke, shape)
                        .clickable {
                            if (learning) {
                                learning = false
                                HardwarePtt.cancelLearn()
                            }
                            onBack()
                        }.padding(horizontal = pad)
                        .testTag("carKeysBack"),
                    contentAlignment = Alignment.Center,
                ) {
                    Text("← 返回菜单", color = MrrcColors.Accent, fontSize = m.listFontSize.sp, fontWeight = FontWeight.Bold)
                }
                Text("按键映射", color = MrrcColors.TextPrimary, fontSize = m.dialogTitleFontSize.sp, fontWeight = FontWeight.Bold)
            }
            Spacer(Modifier.height(gap))
            Column(
                Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy((m.gap * 0.6f).toInt().coerceAtLeast(2).dp),
            ) {
                if (!a11yOn) {
                    val shape = RoundedCornerShape(gap)
                    Column(
                        Modifier
                            .fillMaxWidth()
                            .clip(shape)
                            .background(MrrcSurfaces.Panel)
                            .border(1.dp, MrrcColors.Warning.copy(alpha = 0.6f), shape)
                            .padding(pad),
                    ) {
                        Text(
                            "后台 / 息屏按键需要开启无障碍服务「MRRC 硬件 PTT」；未开启时仅在 App 前台可用。",
                            color = MrrcColors.Warning,
                            fontSize = (m.smallFontSize * 1.18f).sp,
                            lineHeight = (m.smallFontSize * 1.5f).sp,
                        )
                        Spacer(Modifier.height(gap))
                        Button(
                            onClick = {
                                runCatching {
                                    context.startActivity(
                                        Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                                    )
                                }
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
                            modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp),
                        ) {
                            Text("打开系统无障碍设置", fontSize = m.dialogButtonFontSize.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                }
                if (prefs.carKeys.isEmpty() && !learning) {
                    Text(
                        "还没有绑定按键。点下方「＋ 添加按键」，再按一下方向盘 / 面板 / 蓝牙上的实体键。\n音量键保留给系统媒体音量；方向盘语音键会同时唤起车机语音助手，建议换一颗键。",
                        color = MrrcColors.TextSecondary,
                        fontSize = m.listFontSize.sp,
                        lineHeight = (m.listFontSize * 1.32f).sp,
                    )
                }
                prefs.carKeys.forEach { b ->
                    val shape = RoundedCornerShape(m.gap.dp)
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .height(m.listRowHeight.dp)
                            .clip(shape)
                            .background(MrrcSurfaces.Key)
                            .border(1.dp, MrrcSurfaces.Stroke, shape)
                            .padding(horizontal = pad),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(gap),
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(
                                b.action.label,
                                color = MrrcColors.Accent,
                                fontSize = m.listFontSize.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                            Text(
                                "${keyName(b.keyCode)} · 键码 ${b.keyCode}",
                                color = MrrcColors.TextSecondary,
                                fontSize = m.smallFontSize.sp,
                                maxLines = 1,
                            )
                        }
                        val delShape = RoundedCornerShape(gap)
                        Box(
                            Modifier
                                .height((m.listRowHeight - m.gap * 1.2f).toInt().dp)
                                .clip(delShape)
                                .background(MrrcColors.Danger.copy(alpha = 0.16f))
                                .border(1.dp, MrrcColors.Danger.copy(alpha = 0.6f), delShape)
                                .clickable {
                                    val next = prefs.carKeys.filter { it.keyCode != b.keyCode }
                                    scope.launch { settings.putCarKeys(next) }
                                }.padding(horizontal = m.pagePad.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("删除", color = MrrcColors.Danger, fontSize = m.listFontSize.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }
            Spacer(Modifier.height(gap))
            if (learning) {
                Text(
                    "请按下要绑定的实体键…（音量键保留给系统，不会被捕获）",
                    color = MrrcColors.Accent,
                    fontSize = m.listFontSize.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(gap))
                OutlinedButton(
                    onClick = {
                        learning = false
                        HardwarePtt.cancelLearn()
                    },
                    modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp).testTag("carKeysCancel"),
                ) {
                    Text("取消学习", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
                }
            } else {
                Button(
                    onClick = {
                        pending = null
                        learning = true
                        HardwarePtt.learn(ignoreVolume = true)
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
                    modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp).testTag("carKeysAdd"),
                ) {
                    Text("＋ 添加按键", fontSize = m.dialogButtonFontSize.sp, fontWeight = FontWeight.Bold)
                }
            }
        }

        pending?.let { k ->
            CarKeysActionOverlay(
                key = k,
                m = m,
                onPick = { action ->
                    val next =
                        prefs.carKeys.filter { it.keyCode != k.keyCode } +
                            CarKeyBinding(k.keyCode, k.scanCode, action)
                    pending = null
                    scope.launch { settings.putCarKeys(next) }
                },
                onRelearn = {
                    pending = null
                    learning = true
                    HardwarePtt.learn(ignoreVolume = true)
                },
                onDismiss = { pending = null },
            )
        }
    }
}

/**
 * 选动作浮层（**不是 Dialog** —— 同一 Activity 窗口：按键仍被 Router 的 swallowKeys 吞掉，
 * 不会在选动作时漏给车机系统的语音助手/快捷键）。
 */
@Composable
private fun CarKeysActionOverlay(
    key: LearnedKey,
    m: CarMetrics,
    onPick: (CarKeyAction) -> Unit,
    onRelearn: () -> Unit,
    onDismiss: () -> Unit,
) {
    val pad = m.pagePad.dp
    val gap = m.gap.dp
    val hotkey = CarKeyHotkeys.isLikelySystemHotkey(key.keyCode)
    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.80f))
            .clickable { /* 吃掉空白处点击，不误触底层 */ }
            .testTag("carKeysPicker"),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            Modifier
                .fillMaxWidth(0.72f)
                .clip(RoundedCornerShape(gap))
                .background(MrrcSurfaces.Panel)
                .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(gap))
                .padding(pad),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                "选择动作（键码 ${key.keyCode} · ${keyName(key.keyCode)}）",
                color = MrrcColors.Accent,
                fontSize = m.dialogTitleFontSize.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
            if (hotkey) {
                Spacer(Modifier.height(gap))
                Box(
                    Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(gap))
                        .background(MrrcColors.Warning.copy(alpha = 0.12f))
                        .border(1.dp, MrrcColors.Warning.copy(alpha = 0.55f), RoundedCornerShape(gap))
                        .padding((m.pagePad * 0.75f).toInt().dp),
                ) {
                    Text(
                        "提示：这是车机系统常用快捷键（语音 / 媒体 / 应用键）。按下时车机自带界面可能同时弹出并挡住触摸；" +
                            "若被挡住，请点「重新学习」换一颗键（方向盘语音键通常不能用）。",
                        color = MrrcColors.Warning,
                        fontSize = (m.smallFontSize * 1.12f).sp,
                        lineHeight = (m.smallFontSize * 1.42f).sp,
                    )
                }
            }
            Spacer(Modifier.height(gap))
            Column(
                Modifier
                    .fillMaxWidth()
                    .heightIn(max = (m.heightDp * 0.42f).toInt().dp)
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy((m.gap * 0.5f).toInt().coerceAtLeast(2).dp),
            ) {
                CarKeyAction.entries.forEachIndexed { i, action ->
                    val shape = RoundedCornerShape(gap)
                    Box(
                        Modifier
                            .fillMaxWidth()
                            .height(m.listRowHeight.dp)
                            .clip(shape)
                            .background(MrrcSurfaces.Key)
                            .border(1.dp, MrrcSurfaces.Stroke, shape)
                            .clickable { onPick(action) }
                            .padding(horizontal = pad)
                            .testTag("carKeyAction$i"),
                        contentAlignment = Alignment.CenterStart,
                    ) {
                        Text(
                            action.label,
                            color = MrrcColors.TextPrimary,
                            fontSize = m.listFontSize.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                        )
                    }
                }
            }
            Spacer(Modifier.height(gap))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(gap)) {
                if (hotkey) {
                    Button(
                        onClick = onRelearn,
                        colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
                        modifier = Modifier.weight(1f).height(m.dialogButtonHeight.dp).testTag("carKeysRelearn"),
                    ) {
                        Text("重新学习", fontSize = m.dialogButtonFontSize.sp, fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = onDismiss,
                        modifier = Modifier.height(m.dialogButtonHeight.dp).testTag("carKeysPickerClose"),
                    ) {
                        Text("关闭", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
                    }
                } else {
                    OutlinedButton(
                        onClick = onRelearn,
                        modifier = Modifier.weight(1f).height(m.dialogButtonHeight.dp).testTag("carKeysRelearn"),
                    ) {
                        Text("重新学习", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
                    }
                    OutlinedButton(
                        onClick = onDismiss,
                        modifier = Modifier.weight(1f).height(m.dialogButtonHeight.dp).testTag("carKeysPickerClose"),
                    ) {
                        Text("关闭", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
                    }
                }
            }
        }
    }
}

private fun keyName(keyCode: Int): String =
    runCatching {
        KeyEvent.keyCodeToString(keyCode).removePrefix("KEYCODE_").ifEmpty { "KEY $keyCode" }
    }.getOrDefault("KEY $keyCode")
