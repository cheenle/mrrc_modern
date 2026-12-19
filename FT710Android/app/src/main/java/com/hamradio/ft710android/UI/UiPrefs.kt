package com.hamradio.ft710android.UI

import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.PTT.HardwarePttConfig
import com.hamradio.ft710android.Spectrum.SpectrumTiers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine

/** MainScreen 与 SettingsScreen 共用的本地偏好快照（默认值与 SettingsStore 一致）。 */
data class UiPrefs(
    val afVol: Int = 128,
    val micVol: Int = 150,
    val keepScreenOn: Boolean = true,
    val backgroundRx: Boolean = true,
    /** 频谱/瀑布高度（dp 基准）：默认 69/81 = watch 46%:54%，合计 150。 */
    val fftHeight: Int = 69,
    val wfHeight: Int = 81,
    /** 频谱带宽档位（服务端 AD-025）；high = 与旧服务端逐字节相同的流。 */
    val spectrumProfile: String = SpectrumTiers.DEFAULT,
    /** 物理 PTT（侧键/音量键/蓝牙咪）：键值由用户学习，见 `PTT/HardwarePtt.kt`。 */
    val hwPtt: HardwarePttConfig = HardwarePttConfig(),
)

/** 把 SettingsStore 的偏好流合成一个快照（逐层 combine，避开 5 流以上的重载限制）。 */
fun UiPrefsFlow(settings: SettingsStore): Flow<UiPrefs> {
    val base =
        combine(
            settings.afVol,
            settings.micVol,
            settings.scopeProfile,
            settings.fftHeight,
            settings.wfHeight,
        ) { af, mic, prof, fftH, wfH ->
            UiPrefs(afVol = af, micVol = mic, spectrumProfile = prof, fftHeight = fftH, wfHeight = wfH)
        }
    val withBg =
        combine(base, settings.keepScreenOn, settings.backgroundRx) { p, keepOn, bgRx ->
            p.copy(keepScreenOn = keepOn, backgroundRx = bgRx)
        }
    return combine(withBg, settings.hwPtt) { p, hw -> p.copy(hwPtt = hw) }
}
