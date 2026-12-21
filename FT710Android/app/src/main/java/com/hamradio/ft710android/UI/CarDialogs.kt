package com.hamradio.ft710android.UI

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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.FreqInput
import com.hamradio.ft710android.Data.MemoryChannel
import java.util.Locale

/** 大号列表选择项（模式 / 波段 / 步进 / SPAN / SPD / 流量档…）。 */
data class CarPickerItem(
    val label: String,
    val selected: Boolean = false,
)

/** 车机版全屏遮罩 Dialog 的统一样式（不用平台默认宽度）。 */
@Composable
private fun CarDialogScaffold(
    m: CarMetrics,
    widthFraction: Float = 0.68f,
    tag: String,
    onDismiss: () -> Unit,
    content: @Composable () -> Unit,
) {
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            Modifier
                .fillMaxSize()
                .background(Color.Black.copy(alpha = 0.62f))
                .padding(m.dialogPad.dp),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                Modifier
                    .fillMaxWidth(widthFraction)
                    .clip(RoundedCornerShape(m.gap.dp))
                    .background(MrrcSurfaces.Panel)
                    .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(m.gap.dp))
                    .padding(m.dialogPad.dp)
                    .testTag(tag),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                content()
            }
        }
    }
}

/** 频率数字键盘：大号显示 + 0-9 . ⌫ + 取消/调谐（解析复用 `FreqInput.parse`）。 */
@Composable
fun CarFreqDialog(
    currentHz: Long,
    m: CarMetrics,
    onDismiss: () -> Unit,
    onSubmit: (Long) -> Unit,
) {
    var text by remember { mutableStateOf("%.3f".format(Locale.US, currentHz / 1_000_000.0)) }
    var invalid by remember { mutableStateOf(false) }
    val keys = listOf("1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "⌫")

    fun press(k: String) {
        invalid = false
        when (k) {
            "⌫" -> text = text.dropLast(1)
            "." -> if (!text.contains('.')) text = if (text.isEmpty()) "0." else "$text."
            else -> if (text.length < 12) text += k
        }
    }

    CarDialogScaffold(m = m, widthFraction = 0.62f, tag = "carFreqDialog", onDismiss = onDismiss) {
        Text("输入频率（MHz）", color = MrrcColors.Accent, fontSize = m.dialogTitleFontSize.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(m.gap.dp))
        Box(
            Modifier
                .fillMaxWidth()
                .height((m.dialogButtonHeight * 1.3f).toInt().dp)
                .clip(RoundedCornerShape(m.gap.dp))
                .background(MrrcSurfaces.Inset)
                .border(1.dp, if (invalid) MrrcColors.Danger else MrrcSurfaces.Stroke, RoundedCornerShape(m.gap.dp))
                .padding(horizontal = m.dialogPad.dp)
                .testTag("carFreqText"),
            contentAlignment = Alignment.CenterEnd,
        ) {
            Text(
                if (text.isEmpty()) "_" else text,
                color = if (invalid) MrrcColors.Danger else MrrcColors.Accent,
                fontSize = (m.freqFontSize * 0.78f).sp,
                fontFamily = MonoFont,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                softWrap = false,
            )
        }
        if (invalid) {
            Spacer(Modifier.height(m.gap.dp))
            Text("无法解析该频率", color = MrrcColors.Danger, fontSize = m.listFontSize.sp)
        }
        Spacer(Modifier.height(m.gap.dp))
        Column(verticalArrangement = Arrangement.spacedBy((m.gap * 0.6f).toInt().dp)) {
            for (row in 0 until 4) {
                Row(horizontalArrangement = Arrangement.spacedBy((m.gap * 0.6f).toInt().dp)) {
                    for (col in 0 until 3) {
                        val k = keys[row * 3 + col]
                        Box(
                            Modifier
                                .size(m.keypadButtonSize.dp)
                                .clip(RoundedCornerShape(m.gap.dp))
                                .background(Brush.verticalGradient(listOf(MrrcSurfaces.Key, MrrcSurfaces.Panel)))
                                .border(1.dp, MrrcSurfaces.Stroke, RoundedCornerShape(m.gap.dp))
                                .clickable { press(k) }
                                .testTag("carKey_$k"),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                k,
                                color = if (k == "." || k == "⌫") MrrcColors.Accent else MrrcColors.TextPrimary,
                                fontSize = m.keypadFontSize.sp,
                                fontFamily = MonoFont,
                                fontWeight = FontWeight.Bold,
                            )
                        }
                    }
                }
            }
        }
        Spacer(Modifier.height(m.gap.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(m.gap.dp)) {
            OutlinedButton(
                onClick = onDismiss,
                modifier = Modifier.weight(1f).height(m.dialogButtonHeight.dp).testTag("carFreqCancel"),
            ) {
                Text("取消", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
            }
            Button(
                onClick = {
                    val hz = FreqInput.parse(text)
                    if (hz == null) invalid = true else onSubmit(hz)
                },
                colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
                modifier = Modifier.weight(1f).height(m.dialogButtonHeight.dp).testTag("carFreqSubmit"),
            ) {
                Text("调谐", fontSize = m.dialogButtonFontSize.sp, fontWeight = FontWeight.Bold)
            }
        }
    }
}

/** 记忆格长按操作：保存当前频率/模式到此格、清除此格、关闭。 */
@Composable
fun CarMemoryDialog(
    index: Int,
    ch: MemoryChannel?,
    m: CarMetrics,
    onDismiss: () -> Unit,
    onSave: () -> Unit,
    onClear: () -> Unit,
) {
    CarDialogScaffold(m = m, widthFraction = 0.56f, tag = "carMemDialog", onDismiss = onDismiss) {
        Text("记忆 M${index + 1}", color = MrrcColors.Accent, fontSize = m.dialogTitleFontSize.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(m.gap.dp))
        Text(
            if (ch != null) {
                "当前：%.3f MHz · %s".format(Locale.US, ch.freq / 1_000_000.0, ch.mode)
            } else {
                "当前：空槽"
            },
            color = MrrcColors.TextPrimary,
            fontSize = m.listFontSize.sp,
        )
        Spacer(Modifier.height(m.pagePad.dp))
        Button(
            onClick = onSave,
            colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Accent, contentColor = MrrcColors.BgPrimary),
            modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp).testTag("carMemSave"),
        ) {
            Text("保存当前频率/模式到此格", fontSize = m.dialogButtonFontSize.sp, fontWeight = FontWeight.Bold)
        }
        if (ch != null) {
            Spacer(Modifier.height(m.gap.dp))
            Button(
                onClick = onClear,
                colors = ButtonDefaults.buttonColors(containerColor = MrrcColors.Danger, contentColor = Color.White),
                modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp).testTag("carMemClear"),
            ) {
                Text("清除此格", fontSize = m.dialogButtonFontSize.sp, fontWeight = FontWeight.Bold)
            }
        }
        Spacer(Modifier.height(m.gap.dp))
        OutlinedButton(
            onClick = onDismiss,
            modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp).testTag("carMemClose"),
        ) {
            Text("关闭", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
        }
    }
}

/** 大号列表选择对话框（模式 / 波段 / 步进 / SPAN / SPD / 流量档）。 */
@Composable
fun CarListPickerDialog(
    title: String,
    items: List<CarPickerItem>,
    m: CarMetrics,
    onDismiss: () -> Unit,
    onPick: (Int) -> Unit,
) {
    CarDialogScaffold(m = m, widthFraction = 0.66f, tag = "carPickerDialog", onDismiss = onDismiss) {
        Text(title, color = MrrcColors.Accent, fontSize = m.dialogTitleFontSize.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(m.gap.dp))
        Column(
            Modifier
                .fillMaxWidth()
                .heightIn(max = (m.heightDp * 0.56f).toInt().dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy((m.gap * 0.5f).toInt().dp),
        ) {
            items.forEachIndexed { i, item ->
                val shape = RoundedCornerShape(m.gap.dp)
                Box(
                    Modifier
                        .fillMaxWidth()
                        .height(m.listRowHeight.dp)
                        .clip(shape)
                        .background(if (item.selected) MrrcColors.AccentDim else MrrcSurfaces.Key)
                        .border(1.dp, if (item.selected) MrrcColors.Accent else MrrcSurfaces.Stroke, shape)
                        .clickable { onPick(i) }
                        .padding(horizontal = m.pagePad.dp)
                        .testTag("carPick$i"),
                    contentAlignment = Alignment.CenterStart,
                ) {
                    Text(
                        item.label,
                        color = if (item.selected) MrrcColors.Accent else MrrcColors.TextPrimary,
                        fontSize = m.listFontSize.sp,
                        fontWeight = if (item.selected) FontWeight.Bold else FontWeight.Normal,
                        maxLines = 1,
                    )
                }
            }
        }
        Spacer(Modifier.height(m.gap.dp))
        OutlinedButton(
            onClick = onDismiss,
            modifier = Modifier.fillMaxWidth().height(m.dialogButtonHeight.dp),
        ) {
            Text("关闭", color = MrrcColors.TextPrimary, fontSize = m.dialogButtonFontSize.sp)
        }
    }
}
