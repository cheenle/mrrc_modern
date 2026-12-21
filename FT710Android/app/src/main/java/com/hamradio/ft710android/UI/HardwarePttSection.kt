package com.hamradio.ft710android.UI

import android.accessibilityservice.AccessibilityServiceInfo
import android.content.Context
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.hamradio.ft710android.App.PttAccessibilityService
import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.PTT.CarKeyHotkeys
import com.hamradio.ft710android.PTT.HardwarePtt
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/**
 * 设置页「硬件 PTT / 物理按键」卡片（手机版）。
 *
 * v1.1.46 起与车机版同一套**多键映射**（`CarKeyAction` / `SettingsStore.carKeys`）：
 * 可把音量键、侧键、蓝牙手咪映射为 PTT 按住/点按、上一/下一记忆、步进±、下一波段/模式。
 * 旧的单键「硬件 PTT」配置会在启动时由 `ServiceLocator` 一次性迁移进映射表，不丢已学的键。
 * 学习页是页内浮层 `HardwarePttLearnOverlay`（不是 AlertDialog：Dialog 窗口收不到 Activity 按键）。
 */
@Composable
fun HardwarePttSection(
    settings: SettingsStore,
    prefs: UiPrefs,
    scope: CoroutineScope,
    onOpenMapping: () -> Unit,
) {
    val context = LocalContext.current
    val hw = prefs.hwPtt
    val a11yOn = rememberAccessibilityEnabled()

    Section("硬件 PTT / 物理按键")
    Row(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp)
            .border(1.dp, MrrcColors.Border, RoundedCornerShape(8.dp))
            .clickable { onOpenMapping() }
            .padding(horizontal = 12.dp, vertical = 10.dp)
            .testTag("hwPttMappingEntry"),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text("按键映射", fontSize = 13.sp)
            Text(
                if (prefs.carKeys.isEmpty()) {
                    "未绑定 · 支持音量键 / 侧键 / 蓝牙手咪"
                } else {
                    "${prefs.carKeys.size} 个按键 · PTT 按住/点按、上下记忆、步进、波段/模式"
                },
                color = if (prefs.carKeys.isEmpty()) MrrcColors.TextMuted else MrrcColors.Accent,
                fontSize = 11.sp,
            )
        }
        Text("管理 ›", color = MrrcColors.Accent, fontSize = 12.sp)
    }

    // 无障碍只能由用户在系统里开，这里如实显示状态并跳转，绝不在 UI 上假装已开启
    Row(
        Modifier.fillMaxWidth().padding(vertical = 4.dp).clickable {
            runCatching {
                context.startActivity(
                    Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                )
            }
        },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text("后台与息屏生效", fontSize = 13.sp)
            Text(
                if (a11yOn) "无障碍服务已开启 ✓" else "未开启 — 目前只有 App 在前台时认这些键",
                color = if (a11yOn) MrrcColors.Accent else MrrcColors.TextMuted,
                fontSize = 10.sp,
            )
        }
        Box(
            Modifier
                .border(1.dp, MrrcColors.Border, RoundedCornerShape(6.dp))
                .padding(horizontal = 10.dp, vertical = 5.dp),
        ) { Text(if (a11yOn) "系统设置" else "去开启", color = MrrcColors.Accent, fontSize = 12.sp) }
    }

    SwitchRowLocal("按下时唤醒并切到前台", hw.wakeAndFocus) { on ->
        scope.launch { settings.putHwPttWake(on) }
    }

    Text(
        "支持音量键、侧键、蓝牙手咪：PTT 按住说话 / 点击切换、上一/下一记忆、步进±、下一波段 / 下一模式。" +
            "键值由「学习」现抓，不认固定码表。",
        color = MrrcColors.TextMuted,
        fontSize = 10.sp,
        modifier = Modifier.padding(top = 2.dp),
    )
}

/**
 * 学习物理按键的页内浮层（同一 Activity 窗口）。
 *
 * 关键：不要改回 AlertDialog —— Dialog 是独立窗口，音量键/侧键事件到不了
 * `MainActivity.dispatchKeyEvent`（2026-12-21 客户反馈根因）。浮层默认自己管理
 * `HardwarePtt.setKeyCapture(true)`；嵌在 `HardwarePttKeysOverlay` 里时传
 * `manageCapture = false`，由外层在整张映射页期间持有吞键状态。
 */
@Composable
internal fun HardwarePttLearnOverlay(
    onDismiss: () -> Unit,
    onConfirm: (Int, Int) -> Unit,
    manageCapture: Boolean = true,
) {
    val learned by HardwarePtt.learned.collectAsState()
    val owner = LocalLifecycleOwner.current
    val focus = LocalFocusManager.current

    // 打开即「只识别、不发射」；退后台必须退出学习并释放吞键（否则在别的 App 里继续吞键）。
    DisposableEffect(owner) {
        HardwarePtt.learn()
        if (manageCapture) HardwarePtt.setKeyCapture(true)
        focus.clearFocus()
        val observer =
            LifecycleEventObserver { _, e ->
                when (e) {
                    Lifecycle.Event.ON_RESUME -> {
                        HardwarePtt.learn()
                        if (manageCapture) HardwarePtt.setKeyCapture(true)
                        focus.clearFocus()
                    }

                    Lifecycle.Event.ON_STOP -> {
                        HardwarePtt.cancelLearn()
                        if (manageCapture) HardwarePtt.setKeyCapture(false)
                    }

                    else -> {
                        Unit
                    }
                }
            }
        owner.lifecycle.addObserver(observer)
        onDispose {
            owner.lifecycle.removeObserver(observer)
            HardwarePtt.cancelLearn()
            if (manageCapture) HardwarePtt.setKeyCapture(false)
        }
    }
    BackHandler(onBack = onDismiss)

    Box(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .clickable { /* 吃掉空白点击，避免误触底层 */ }
            .padding(20.dp)
            .testTag("hwLearnOverlay"),
        contentAlignment = Alignment.Center,
    ) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
            Text("学习 PTT 按键", color = MrrcColors.Accent, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(14.dp))
            Text(
                "现在按一下要当 PTT 的物理键：侧键、音量键、蓝牙手咪或车机方向盘键。",
                color = MrrcColors.TextPrimary,
                fontSize = 15.sp,
                lineHeight = 21.sp,
            )
            Spacer(Modifier.height(18.dp))
            val k = learned
            Box(
                Modifier
                    .fillMaxWidth()
                    .border(
                        1.dp,
                        if (k != null) MrrcColors.Accent else MrrcColors.Border,
                        RoundedCornerShape(10.dp),
                    ).padding(horizontal = 14.dp, vertical = 16.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    k?.let { "识别到：${keyLabel(it.keyCode, it.scanCode)}" } ?: "等待按键…",
                    color = if (k != null) MrrcColors.Accent else MrrcColors.TextMuted,
                    fontSize = 16.sp,
                    fontWeight = FontWeight.Bold,
                    textAlign = TextAlign.Center,
                )
            }
            if (k != null && CarKeyHotkeys.isLikelySystemHotkey(k.keyCode)) {
                Spacer(Modifier.height(10.dp))
                Text(
                    "提示：这是系统/车机常用快捷键（语音 / 媒体 / 应用键），按下可能同时触发系统界面；" +
                        "若被挡住，请点「重新学习」换一颗键。",
                    color = MrrcColors.Warning,
                    fontSize = 12.sp,
                    lineHeight = 17.sp,
                )
            }
            Spacer(Modifier.height(12.dp))
            Text(
                "学习期间不会发射，也不会改动系统音量；返回键/主页键不会被绑定。",
                color = MrrcColors.TextMuted,
                fontSize = 11.sp,
                lineHeight = 16.sp,
            )
            Spacer(Modifier.height(22.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    onClick = onDismiss,
                    modifier = Modifier.weight(1f).testTag("hwLearnCancel"),
                ) { Text("取消", color = MrrcColors.TextSecondary, fontSize = 14.sp) }
                OutlinedButton(
                    onClick = {
                        HardwarePtt.learn()
                        if (manageCapture) HardwarePtt.setKeyCapture(true)
                        focus.clearFocus()
                    },
                    modifier = Modifier.weight(1f).testTag("hwLearnRelearn"),
                ) { Text("重新学习", color = MrrcColors.Accent, fontSize = 14.sp) }
                Button(
                    onClick = { k?.let { onConfirm(it.keyCode, it.scanCode) } },
                    enabled = k != null,
                    colors =
                        ButtonDefaults.buttonColors(
                            containerColor = MrrcColors.Accent,
                            contentColor = MrrcColors.BgPrimary,
                        ),
                    modifier = Modifier.weight(1.1f).testTag("hwLearnConfirm"),
                ) {
                    Text(
                        "确定",
                        color = if (k != null) MrrcColors.BgPrimary else MrrcColors.TextMuted,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
        }
    }
}

/** KEYCODE_F1 · 扫描码 87 —— 两者都显示，现场排查"按了没反应"时一眼能对。 */
internal fun keyLabel(
    keyCode: Int,
    scanCode: Int,
): String {
    if (keyCode == 0) return "未设置"
    val name = runCatching { KeyEvent.keyCodeToString(keyCode) }.getOrNull() ?: keyCode.toString()
    return "$name·$scanCode"
}

/** 无障碍服务是否真的被系统启用（不猜、不信本地开关）。 */
@Composable
private fun rememberAccessibilityEnabled(): Boolean {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var on by remember { mutableStateOf(isPttServiceEnabled(context)) }
    DisposableEffect(owner) {
        val observer =
            LifecycleEventObserver { _, e ->
                if (e == Lifecycle.Event.ON_RESUME) on = isPttServiceEnabled(context)
            }
        owner.lifecycle.addObserver(observer)
        on = isPttServiceEnabled(context)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    return on
}

private fun isPttServiceEnabled(context: Context): Boolean {
    val am = context.getSystemService(AccessibilityManager::class.java) ?: return false
    return am
        .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
        .any {
            it.resolveInfo.serviceInfo
                ?.name
                ?.endsWith(PttAccessibilityService::class.java.simpleName) == true
        }
}

@Composable
private fun SwitchRowLocal(
    label: String,
    checked: Boolean,
    onChange: (Boolean) -> Unit,
) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, fontSize = 13.sp, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
