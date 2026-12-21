package com.hamradio.ft710android.UI

import android.view.accessibility.AccessibilityManager
import android.content.Intent
import android.provider.Settings
import android.view.KeyEvent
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

    // 捕获到第一个按键 → 弹动作选择；学习模式永远不触发任何动作
    LaunchedEffect(learned, learning) {
        val k = learned
        if (learning && k != null) {
            learning = false
            pending = k
            HardwarePtt.cancelLearn()
        }
    }
    // 退后台（ON_STOP）必须退出学习，否则会在别的 App 里继续吞键
    DisposableEffect(lifecycleOwner, learning) {
        val obs =
            LifecycleEventObserver { _, event ->
                if (event == Lifecycle.Event.ON_STOP && learning) {
                    learning = false
                    HardwarePtt.cancelLearn()
                }
            }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }
    // 离开本页（返回菜单/关闭）也取消学习
    DisposableEffect(Unit) {
        onDispose { HardwarePtt.cancelLearn() }
    }

    val a11yOn =
        remember {
            runCatching {
                val am = context.getSystemService(AccessibilityManager::class.java) ?: return@runCatching false
                am
                    .getEnabledAccessibilityServiceList(android.accessibilityservice.AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                    .any { it.resolveInfo?.serviceInfo?.packageName == context.packageName }
            }.getOrDefault(false)
        }

    Column(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .padding(pad)
            .testTag("carKeysScreen"),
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
                    .clickable {
                        if (learning) {
                            learning = false
                            HardwarePtt.cancelLearn()
                        }
                        onBack()
                    }.padding(horizontal = pad),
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
                        fontSize = m.smallFontSize.sp,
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
                    "还没有绑定按键。点下方「＋ 添加按键」，再按一下方向盘 / 面板 / 蓝牙上的实体键。\n音量键保留给系统媒体音量，不会被绑定。",
                    color = MrrcColors.TextSecondary,
                    fontSize = m.listFontSize.sp,
                    lineHeight = (m.listFontSize * 1.3f).sp,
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
        CarListPickerDialog(
            title = "选择动作（键码 ${k.keyCode}）",
            items = CarKeyAction.entries.map { CarPickerItem(it.label) },
            m = m,
            onDismiss = { pending = null },
        ) { i ->
            val action = CarKeyAction.entries.getOrNull(i)
            if (action != null) {
                val next =
                    prefs.carKeys.filter { it.keyCode != k.keyCode } +
                        CarKeyBinding(k.keyCode, k.scanCode, action)
                scope.launch { settings.putCarKeys(next) }
            }
            pending = null
        }
    }
}

private fun keyName(keyCode: Int): String =
    runCatching {
        KeyEvent.keyCodeToString(keyCode).removePrefix("KEYCODE_").ifEmpty { "KEY $keyCode" }
    }.getOrDefault("KEY $keyCode")
