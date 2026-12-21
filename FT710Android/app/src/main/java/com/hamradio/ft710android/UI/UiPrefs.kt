package com.hamradio.ft710android.UI

import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.PTT.CarKeyBinding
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
    /** Floor/Ceil（默认 5/220 = watch 自适应；拖动后按手工范围映射）。 */
    val scopeFloor: Int = 5,
    val scopeCeil: Int = 220,
    /** 频谱带宽档位（服务端 AD-025）；high = 与旧服务端逐字节相同的流。 */
    val spectrumProfile: String = SpectrumTiers.DEFAULT,
    /** 物理 PTT（侧键/音量键/蓝牙咪）：键值由用户学习，见 `PTT/HardwarePtt.kt`。 */
    val hwPtt: HardwarePttConfig = HardwarePttConfig(),
    /** 车机版：物理按键绑定表与调谐步进（Hz）。 */
    val carKeys: List<CarKeyBinding> = emptyList(),
    val carStepHz: Long = 1_000L,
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
    val withLevels =
        combine(base, settings.scopeFloor, settings.scopeCeil) { p, fl, ce ->
            p.copy(scopeFloor = fl, scopeCeil = ce)
        }
    val withBg =
        combine(withLevels, settings.keepScreenOn, settings.backgroundRx) { p, keepOn, bgRx ->
            p.copy(keepScreenOn = keepOn, backgroundRx = bgRx)
        }
    val withHw = combine(withBg, settings.hwPtt) { p, hw -> p.copy(hwPtt = hw) }
    val carPrefs = combine(settings.carKeys, settings.carStepHz) { keys, step -> keys to step }
    return combine(withHw, carPrefs) { p, (keys, step) ->
        p.copy(carKeys = keys, carStepHz = step)
    }
}
