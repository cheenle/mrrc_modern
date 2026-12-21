package com.hamradio.ft710android.UI

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.ViewModel.MainViewModel

/** 车机版 ⚙ 菜单（占位：任务 5 实现）。 */
@Composable
fun CarMenu(
    vm: MainViewModel,
    settings: SettingsStore,
    prefs: UiPrefs,
    m: CarMetrics,
    onBack: () -> Unit,
    onOpenSettings: () -> Unit,
    onDisconnect: () -> Unit,
) {
    Box(Modifier.fillMaxSize().background(MrrcColors.BgPrimary), contentAlignment = Alignment.Center) {
        Text("菜单", color = MrrcColors.Accent)
    }
}
