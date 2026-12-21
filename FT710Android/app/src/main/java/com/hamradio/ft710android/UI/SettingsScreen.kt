package com.hamradio.ft710android.UI

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hamradio.ft710android.BuildConfig
import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.Spectrum.SpectrumTiers
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.launch
import java.util.Locale

/**
 * 设置页 —— Scope 面板（SPAN/SPD/Floor/Ceil/Spec H/WF H/流量档；配色已随 esp32-watch 布局移除，
 * Floor/Ceil 默认 5/220 走自适应，拖动后按手工范围映射；高度可调）、
 * RF PWR/RF Gain/Mic Gain/🎙 Vol/🔊 Vol、
 * NR/NB 电平、常亮/后台接收开关、机型与版本、连接设置（浏览器）与 🐞 支持入口、重连/退出。
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(
    vm: MainViewModel,
    settings: SettingsStore,
    prefs: UiPrefs,
    onBack: () -> Unit,
    onLoggedOut: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    // 必须**读出** version 才会建立快照订阅：否则 stateUpdate 不会触发重组，
    // state.rfPower / rfGain / nrLevel / nbLevel 等永远是首次读到的旧值，
    // 滑块松手后被旧值弹回去 = "菜单里调不了"（2026-10-05 真机事故）。
    val stateVersion by vm.version.collectAsState()
    val state = vm.state
    // 服务端侧取值统一在这里按版本号重算（拖动中的本地值仍由 PrefSlider 自己记住）
    val radio =
        remember(stateVersion) {
            RadioSettingsValues(
                rfPower = state.rfPower.toFloat(),
                rfGainPct = state.rfGain * 100f / 255f,
                micGain = state.micGain.toFloat(),
                nrLevel = state.nrLevel.toFloat(),
                nbLevel = state.nbLevel.toFloat(),
                scopeSpan = state.scopeSpan,
                scopeSpeed = state.scopeSpeed,
            )
        }
    val caps by vm.caps.collectAsState()
    val displayName by vm.displayName.collectAsState()
    val listenOnly by vm.listenOnly.collectAsState()
    val diag by vm.diag.collectAsState()
    var showCloud by remember { mutableStateOf(false) }
    // 学习硬件 PTT 按键的页内浮层（同一窗口；AlertDialog 窗口收不到 Activity 按键）
    var showHwLearn by remember { mutableStateOf(false) }

    Box(Modifier.fillMaxSize()) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // 返回主屏（也有系统返回键兜底，见 RootScreen.BackHandler）
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .border(1.dp, MrrcColors.Border, RoundedCornerShape(6.dp))
                    .clickable { onBack() }
                    .padding(horizontal = 12.dp, vertical = 6.dp),
            ) { Text("← 返回", color = MrrcColors.Accent, fontSize = 13.sp) }
            Spacer(Modifier.width(10.dp))
            Text("设置", style = MaterialTheme.typography.titleMedium)
        }
        Spacer(Modifier.height(6.dp))
        Text(
            "${displayName.ifEmpty { caps.displayName }} · 客户端 v${BuildConfig.VERSION_NAME}",
            style = MaterialTheme.typography.bodySmall,
        )
        if (!caps.verified) {
            Text(
                if (caps.txGated) "实验性机型 — 发射已禁用" else "实验性机型 — 发射已由环境变量放行",
                color = MrrcColors.Warning,
                fontSize = 11.sp,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        Spacer(Modifier.height(10.dp))

        // ── Scope（S1）───────────────────────────────────────────
        Section("频谱 Scope")
        Text("SPAN", fontSize = 11.sp, color = MrrcColors.TextSecondary, modifier = Modifier.fillMaxWidth())
        // FlowRow 自动换行：FT-710 有 10 档 span（1 kHz … 1 MHz），单行 Row 会溢出被裁掉一半，
        // 后面的 500K/1M 根本点不到（v1.1.37 精简设置后暴露的菜单布局问题）。
        FlowRow(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            caps.spans.forEach { sp ->
                FilterChip(
                    selected = radio.scopeSpan == sp.idx,
                    onClick = { vm.setScopeSpan(sp.idx) },
                    label = { Text(sp.name, fontSize = 10.sp) },
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        Text("SPD", fontSize = 11.sp, color = MrrcColors.TextSecondary, modifier = Modifier.fillMaxWidth())
        FlowRow(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            caps.speeds.forEachIndexed { idx, name ->
                FilterChip(
                    selected = radio.scopeSpeed == idx,
                    onClick = { vm.setScopeSpeed(idx) },
                    label = { Text(name, fontSize = 10.sp) },
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        // Floor / Ceil：默认 5 / 220 = watch 自适应归一化；拖动后按手工范围映射（迹线/瀑布共用）。
        PrefSlider("Floor", prefs.scopeFloor.toFloat(), 0f..200f) { scope.launch { settings.putScopeFloor(it) } }
        PrefSlider("Ceil", prefs.scopeCeil.toFloat(), 50f..255f) { scope.launch { settings.putScopeCeil(it) } }
        Text(
            "Floor / Ceil 默认 5 / 220 = 自适应；拖动后按固定范围映射",
            color = MrrcColors.TextMuted,
            fontSize = 9.sp,
            modifier = Modifier.fillMaxWidth(),
        )
        // 频谱 / 瀑布高度（默认 69 / 81 = watch 46%:54%）：
        // 面板高度 = (Spec H + WF H) × 档位比例 + 29；迹线占比 = Spec H / (Spec H + WF H)。
        PrefSlider("Spec H", prefs.fftHeight.toFloat(), 20f..120f) { scope.launch { settings.putFftHeight(it) } }
        PrefSlider("WF H", prefs.wfHeight.toFloat(), 30f..200f) { scope.launch { settings.putWfHeight(it) } }

        // 频谱带宽档位（服务端 AD-025）：形状 × 帧率分频，由服务端执行。
        // 只写偏好，**不直接调 VM** —— 推送由 RootScreen 的 LaunchedEffect 统一做，
        // 否则启动/重连/用户改档三条路各自为政，会出现“UI 显示 Quarter、线上仍拿满帧”。
        Text("流量档", fontSize = 11.sp, color = MrrcColors.TextSecondary, modifier = Modifier.fillMaxWidth())
        FlowRow(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            SpectrumTiers.NAMES.forEach { name ->
                FilterChip(
                    selected = prefs.spectrumProfile == name,
                    onClick = { scope.launch { settings.putScopeProfile(name) } },
                    label = { Text(SpectrumTiers.label(name), fontSize = 10.sp) },
                )
            }
        }

        // ── 音量与增益（S2/S3；全部松手提交：D3）──────────────────
        Section("音量 / 增益")
        PrefSlider("🔊 Vol", prefs.afVol.toFloat(), 0f..255f) { scope.launch { settings.putAfVol(it) } }
        // 手机麦普遍比 PC 耳麦低十几 dB：上限放到 400（4×），默认 150
        PrefSlider("🎙 Vol", prefs.micVol.toFloat(), 0f..400f) { scope.launch { settings.putMicVol(it) } }
        PrefSlider("RF PWR", radio.rfPower, 5f..100f) { vm.setRfPower(it) }
        if (caps.hasRfGain) {
            PrefSlider("RF Gain", radio.rfGainPct, 0f..100f) { vm.setRfGain((it * 255f / 100f).toInt()) }
        }
        if (caps.hasMicGain) {
            PrefSlider("Mic Gain", radio.micGain, 0f..100f) { g ->
                vm.setMicGain(g)
                scope.launch { settings.putMicGain(g) }
            }
        }
        if (caps.hasNrLevel) {
            PrefSlider("NR Level", radio.nrLevel, 1f..15f) { vm.setNrLevel(it) }
        }
        if (caps.hasNbLevel) {
            PrefSlider("NB Level", radio.nbLevel, 0f..10f) { vm.setNbLevel(it) }
        }

        // ── 本地开关（M6/L1）──────────────────────────────────────
        Section("本机")
        SwitchRow("保持屏幕常亮", prefs.keepScreenOn) { scope.launch { settings.putKeepScreenOn(it) } }
        SwitchRow("后台接收（退后台继续听）", prefs.backgroundRx) { scope.launch { settings.putBackgroundRx(it) } }

        // ── 物理 PTT（侧键 / 音量键 / 蓝牙咪）───────────────────
        // 车机版用新的多键映射（菜单 → 按键映射），隐藏手机版单键「硬件 PTT」区块
        if (!BuildConfig.CAR_EDITION) {
            HardwarePttSection(
                settings = settings,
                prefs = prefs,
                scope = scope,
                onNotice = vm::showNotice,
                onOpenLearn = { showHwLearn = true },
            )
        }

        // ── 入口（S7/S9）─────────────────────────────────────────
        Section("入口")
        LinkRow("接入云端（Cloud Hub）…") { showCloud = true }
        LinkRow("连接设置（浏览器）") {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(vm.baseUrlForUi())))
        }
        LinkRow("🐞 遇到问题（浏览器）") {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(vm.baseUrlForUi() + "/support.html")))
        }

        // ── 设备信息 / 诊断（原主屏那两行挪过来：主屏保持干净）──────
        Section("设备 / 诊断")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(displayName.ifEmpty { "—" }, color = MrrcColors.TextSecondary, fontSize = 12.sp)
            if (!caps.verified) {
                Spacer(Modifier.width(6.dp))
                Box(
                    Modifier
                        .background(Color(0xFF78350F), RoundedCornerShape(8.dp))
                        .padding(horizontal = 6.dp, vertical = 1.dp)
                        .clickable {
                            vm.showNotice(
                                if (caps.txGated) {
                                    "该机型未硬件实测 — 发射已禁用（MRRC_ALLOW_UNVERIFIED_TX=1 可放行）"
                                } else {
                                    "该机型未硬件实测 — 发射已由环境变量放行"
                                },
                            )
                        },
                ) { Text("实验性", color = Color(0xFFFBBF24), fontSize = 10.sp) }
            }
        }
        if (listenOnly) {
            Spacer(Modifier.height(4.dp))
            Text(
                "只读登录（listen-only）：发射与设备设置已被服务端禁用",
                color = MrrcColors.Accent,
                fontSize = 11.sp,
            )
        }
        Spacer(Modifier.height(6.dp))
        Text("诊断（排查问题时把这行发给我）", color = MrrcColors.TextMuted, fontSize = 10.sp)
        Text(
            diag.ifEmpty { "（未连接）" },
            color = MrrcColors.TextSecondary,
            fontSize = 9.sp,
            fontFamily = FontFamily.Monospace,
        )

        Spacer(Modifier.height(16.dp))
        TextButton(onClick = { vm.connectionManager.reconnectAll() }) { Text("重连") }
        TextButton(onClick = { onBack() }) { Text("返回主屏") }
        Button(onClick = {
            scope.launch {
                vm.logout()
                settings.clearCredentials()
                onLoggedOut()
            }
        }) { Text("退出登录") }
        Spacer(Modifier.height(24.dp))
    }

        if (showHwLearn) {
            HardwarePttLearnOverlay(
                onDismiss = { showHwLearn = false },
                onConfirm = { keyCode, scanCode ->
                    scope.launch {
                        settings.putHwPttKey(keyCode, scanCode)
                        settings.putHwPttEnabled(true)
                    }
                    showHwLearn = false
                    vm.showNotice("硬件 PTT 已绑定：${keyLabel(keyCode, scanCode)}（按一下侧键试试）")
                },
            )
        }
    }

    if (showCloud) CloudHubDialog(vm) { showCloud = false }
}

/** 按 stateVersion 重算的服务端侧取值（Compose 里普通可变对象不可观察，靠版本号驱动）。 */
private data class RadioSettingsValues(
    val rfPower: Float,
    val rfGainPct: Float,
    val micGain: Float,
    val nrLevel: Float,
    val nbLevel: Float,
    val scopeSpan: Int,
    val scopeSpeed: Int,
)

@Composable
internal fun Section(title: String) {
    Text(
        title,
        color = MrrcColors.Accent,
        fontSize = 13.sp,
        fontWeight = FontWeight.Bold,
        modifier = Modifier.fillMaxWidth().padding(top = 14.dp, bottom = 4.dp),
    )
}

@Composable
private fun SwitchRow(
    label: String,
    checked: Boolean,
    onChange: (Boolean) -> Unit,
) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, fontSize = 13.sp, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}

@Composable
private fun LinkRow(
    label: String,
    onClick: () -> Unit,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp)
            .clickable { onClick() }
            .border(1.dp, MrrcColors.Border, RoundedCornerShape(6.dp))
            .padding(horizontal = 10.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, fontSize = 13.sp, color = MrrcColors.TextPrimary)
    }
}

/** 拖动中显示本地值、松手才 onCommit（D3 的“松手提交”统一实现）。 */
@Composable
private fun PrefSlider(
    label: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    onCommit: (Int) -> Unit,
) {
    var local by remember { mutableStateOf<Float?>(null) }
    val shown = local ?: value
    Row(Modifier.fillMaxWidth().padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, fontSize = 12.sp, color = MrrcColors.TextSecondary, modifier = Modifier.width(64.dp))
        Slider(
            value = shown.coerceIn(range.start, range.endInclusive),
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
            "%.0f".format(Locale.US, shown),
            fontSize = 11.sp,
            color = MrrcColors.Accent,
            modifier = Modifier.width(34.dp),
        )
    }
}
