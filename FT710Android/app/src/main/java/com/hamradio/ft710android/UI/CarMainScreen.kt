package com.hamradio.ft710android.UI

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import com.hamradio.ft710android.App.CarLinkUi
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.ViewModel.MainViewModel

/** 车机版驾驶仪表盘主屏（占位：任务 4 实现）。 */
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
    Box(Modifier.fillMaxSize().background(MrrcColors.BgPrimary), contentAlignment = Alignment.Center) {
        Text("MRRC 车机版", color = MrrcColors.Accent)
    }
}
