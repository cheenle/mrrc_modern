package com.hamradio.ft710android.UI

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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.hamradio.ft710android.Data.CarSettingsWriter
import com.hamradio.ft710android.PTT.CarKeyAction
import com.hamradio.ft710android.PTT.CarKeyBinding
import com.hamradio.ft710android.PTT.CarKeyHotkeys
import com.hamradio.ft710android.PTT.HardwarePtt
import com.hamradio.ft710android.PTT.LearnedKey
import kotlinx.coroutines.launch

/**
 * 手机版「按键映射」全屏页（与车机版同一套动作与存储：`SettingsStore.carKeys` / `carStepHz`）。
 *
 * 流程与车机版一致：列表（动作 + 键名 + 删除）→「＋ 添加按键」→ 页内学习浮层
 * (`HardwarePttLearnOverlay`) → 选动作（页内浮层）→ `settings.putCarKeys` 落盘。
 * 整页打开期间保持 `HardwarePtt.setKeyCapture(true)`：所有非导航物理键不会漏给系统
 * （不会改音量、不会触发车机/系统语音助手）；ON_STOP / 离开页面释放。
 *
 * 绑定表由 `ServiceLocator` 推给 `HardwarePtt.router` 并接到 MainViewModel
 * （PTT 按住/点按、上下记忆、步进±、下一波段/下一模式都复用现有 VM 方法）。
 */
@Composable
internal fun HardwarePttKeysOverlay(
    settings: CarSettingsWriter,
    prefs: UiPrefs,
    onBack: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val owner = LocalLifecycleOwner.current
    val focus = LocalFocusManager.current
    var learning by remember { mutableStateOf(false) }
    var pending by remember { mutableStateOf<LearnedKey?>(null) }
    val learningNow by rememberUpdatedState(learning)

    DisposableEffect(owner) {
        HardwarePtt.setKeyCapture(true)
        val observer =
            LifecycleEventObserver { _, e ->
                when (e) {
                    Lifecycle.Event.ON_START -> {
                        HardwarePtt.setKeyCapture(true)
                    }

                    Lifecycle.Event.ON_STOP -> {
                        HardwarePtt.setKeyCapture(false)
                        if (learningNow) {
                            learning = false
                            HardwarePtt.cancelLearn()
                        }
                    }

                    else -> {
                        Unit
                    }
                }
            }
        owner.lifecycle.addObserver(observer)
        onDispose {
            owner.lifecycle.removeObserver(observer)
            HardwarePtt.setKeyCapture(false)
            HardwarePtt.cancelLearn()
        }
    }

    BackHandler {
        when {
            learning -> {
                learning = false
                HardwarePtt.cancelLearn()
            }

            pending != null -> {
                pending = null
            }

            else -> {
                onBack()
            }
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(MrrcColors.BgPrimary)
            .testTag("hwKeysOverlay"),
    ) {
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
        ) {
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(
                    Modifier
                        .border(1.dp, MrrcColors.Border, RoundedCornerShape(6.dp))
                        .clickable {
                            if (learning) {
                                learning = false
                                HardwarePtt.cancelLearn()
                            }
                            onBack()
                        }.padding(horizontal = 10.dp, vertical = 6.dp)
                        .testTag("hwKeysBack"),
                ) { Text("← 返回", color = MrrcColors.Accent, fontSize = 13.sp) }
                Text("按键映射", color = MrrcColors.TextPrimary, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            }
            Spacer(Modifier.height(10.dp))

            if (prefs.carKeys.isEmpty()) {
                Text(
                    "还没有绑定按键。点下方「＋ 添加按键」，再按一下音量键 / 侧键 / 蓝牙手咪。",
                    color = MrrcColors.TextSecondary,
                    fontSize = 13.sp,
                    lineHeight = 19.sp,
                )
                Spacer(Modifier.height(8.dp))
            }
            prefs.carKeys.forEach { b ->
                Row(
                    Modifier
                        .fillMaxWidth()
                        .padding(vertical = 4.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(MrrcSurfaces.Key)
                        .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(8.dp))
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(
                            b.action.label,
                            color = MrrcColors.Accent,
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            "${keyLabel(b.keyCode, b.scanCode)} · 键码 ${b.keyCode}",
                            color = MrrcColors.TextSecondary,
                            fontSize = 11.sp,
                        )
                    }
                    OutlinedButton(
                        onClick = {
                            val next = prefs.carKeys.filter { it.keyCode != b.keyCode }
                            scope.launch { settings.putCarKeys(next) }
                        },
                        modifier = Modifier.testTag("hwKeyDelete${b.keyCode}"),
                    ) { Text("删除", color = MrrcColors.Danger, fontSize = 12.sp) }
                }
            }

            Spacer(Modifier.height(8.dp))
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text("步进（步进 ± 动作使用）", color = MrrcColors.TextPrimary, fontSize = 13.sp)
                    Text("当前 ${fmtStep(prefs.carStepHz)}", color = MrrcColors.Accent, fontSize = 12.sp)
                }
                OutlinedButton(
                    onClick = {
                        val steps = listOf(10L, 100L, 1_000L, 10_000L)
                        val cur = steps.indexOf(prefs.carStepHz).takeIf { it >= 0 } ?: 2
                        scope.launch { settings.putCarStepHz(steps[(cur + 1) % steps.size]) }
                    },
                    modifier = Modifier.testTag("hwKeysStep"),
                ) { Text("切换", color = MrrcColors.Accent, fontSize = 12.sp) }
            }

            Spacer(Modifier.height(10.dp))
            Text(
                "支持音量键、侧键、蓝牙手咪；动作：PTT 按住说话 / 点击切换、上一/下一记忆、步进±、下一波段 / 下一模式。" +
                    "同步到后台/息屏需开启无障碍服务；音量键保留给系统媒体音量（只在 App 前台学习）。",
                color = MrrcColors.TextMuted,
                fontSize = 11.sp,
                lineHeight = 16.sp,
            )
            Spacer(Modifier.height(16.dp))
            Button(
                onClick = {
                    pending = null
                    learning = true
                    focus.clearFocus()
                },
                enabled = !learning,
                colors =
                    ButtonDefaults.buttonColors(
                        containerColor = MrrcColors.Accent,
                        contentColor = MrrcColors.BgPrimary,
                    ),
                modifier = Modifier.fillMaxWidth().height(46.dp).testTag("hwKeysAdd"),
            ) {
                Text("＋ 添加按键", fontSize = 15.sp, fontWeight = FontWeight.Bold)
            }
            Spacer(Modifier.height(24.dp))
        }

        if (learning) {
            HardwarePttLearnOverlay(
                onDismiss = { learning = false },
                onConfirm = { keyCode, scanCode ->
                    learning = false
                    pending = LearnedKey(keyCode, scanCode)
                },
                manageCapture = false,
            )
        }

        pending?.let { k ->
            HardwarePttActionPicker(
                key = k,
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
                    focus.clearFocus()
                },
                onDismiss = { pending = null },
            )
        }
    }
}

/** 选动作浮层（同一 Activity 窗口；外面 `HardwarePttKeysOverlay` 仍持着吞键状态）。 */
@Composable
private fun HardwarePttActionPicker(
    key: LearnedKey,
    onPick: (CarKeyAction) -> Unit,
    onRelearn: () -> Unit,
    onDismiss: () -> Unit,
) {
    val hotkey = CarKeyHotkeys.isLikelySystemHotkey(key.keyCode)
    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.80f))
            .clickable { /* 吃掉空白点击 */ }
            .padding(20.dp)
            .testTag("hwActionPicker"),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(MrrcSurfaces.Panel)
                .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(12.dp))
                .padding(16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                "选择动作（键码 ${key.keyCode} · ${keyLabel(key.keyCode, key.scanCode)}）",
                color = MrrcColors.Accent,
                fontSize = 16.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
            if (hotkey) {
                Spacer(Modifier.height(8.dp))
                Text(
                    "提示：这是系统/车机常用快捷键（语音 / 媒体 / 应用键），按下可能同时触发系统界面；" +
                        "若被挡住，请点「重新学习」换一颗键。",
                    color = MrrcColors.Warning,
                    fontSize = 12.sp,
                    lineHeight = 17.sp,
                )
            }
            Spacer(Modifier.height(10.dp))
            Column(
                Modifier
                    .fillMaxWidth()
                    .heightIn(max = 380.dp)
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                CarKeyAction.entries.forEachIndexed { i, action ->
                    OutlinedButton(
                        onClick = { onPick(action) },
                        modifier = Modifier.fillMaxWidth().height(44.dp).testTag("hwAction$i"),
                    ) {
                        Text(action.label, color = MrrcColors.TextPrimary, fontSize = 14.sp)
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (hotkey) {
                    Button(
                        onClick = onRelearn,
                        colors =
                            ButtonDefaults.buttonColors(
                                containerColor = MrrcColors.Accent,
                                contentColor = MrrcColors.BgPrimary,
                            ),
                        modifier = Modifier.weight(1f).testTag("hwActionRelearn"),
                    ) { Text("重新学习", fontSize = 14.sp, fontWeight = FontWeight.Bold) }
                } else {
                    OutlinedButton(
                        onClick = onRelearn,
                        modifier = Modifier.weight(1f).testTag("hwActionRelearn"),
                    ) { Text("重新学习", color = MrrcColors.TextPrimary, fontSize = 14.sp) }
                }
                OutlinedButton(
                    onClick = onDismiss,
                    modifier = Modifier.weight(1f).testTag("hwActionClose"),
                ) { Text("关闭", color = MrrcColors.TextPrimary, fontSize = 14.sp) }
            }
        }
    }
}
