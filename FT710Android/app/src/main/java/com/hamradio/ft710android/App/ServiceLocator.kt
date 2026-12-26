package com.hamradio.ft710android.App

import com.hamradio.ft710android.Audio.RxAudioPlayer
import com.hamradio.ft710android.Audio.TxAudioCapture
import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.Network.AuthApi
import com.hamradio.ft710android.Network.CloudApi
import com.hamradio.ft710android.Network.ConnectionManager
import com.hamradio.ft710android.Network.RecordingsApi
import com.hamradio.ft710android.PTT.CarKeyAction
import com.hamradio.ft710android.PTT.CarKeyActions
import com.hamradio.ft710android.PTT.HardwarePtt
import com.hamradio.ft710android.PTT.HardwarePttMode
import com.hamradio.ft710android.PTT.PTTManager
import com.hamradio.ft710android.Spectrum.SpectrumProcessor
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

/**
 * 单例装配：构造依赖闭环（ConnectionManager 回调 → MainViewModel，MainViewModel 又持有 ConnectionManager）。
 * 用 lateinit vm + 闭包捕获解决循环引用；无 DI 框架的最小装配点。
 */
object ServiceLocator {
    lateinit var authApi: AuthApi
    lateinit var vmFactory: () -> MainViewModel

    fun assemble() {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
        val client = AuthApi.selfSignedOkHttpClient()
        authApi = AuthApi(client)

        lateinit var vm: MainViewModel
        val rx = RxAudioPlayer()
        val tx = TxAudioCapture(FT710App.instance) { bytes -> vm.connectionManager.sendTxAudioBinary(bytes) }
        tx.onError = { msg ->
            vm.showError(msg) // 采集/权限失败必须可见（此前静默）
            // 采集起不来就不要把电台留在"键控但没话音"状态（SSB 无功率 / FM 静默载波）
            if (vm.pttManager?.isTX == true) vm.onPttRelease()
        }
        val spectrum = SpectrumProcessor()
        val recordingsApi = RecordingsApi(client)
        val cloudApi = CloudApi(client)

        val cm =
            ConnectionManager(
                client,
                scope,
                onRadioEvent = { vm.onWsEvent(it) },
                onAudioRx = { vm.onAudioRxFrame(it) },
                onSpectrum = { vm.onSpectrumFrame(it) },
                onAudioTxText = {},
                onAtrEvent = { vm.onAtrEvent(it) },
                onConnectionChange = { vm.onConnectionChange(it) },
                onAudioRxChange = { vm.onAudioRxChange(it) },
                onListenOnly = { vm.onListenOnly() },
            )
        vm =
            MainViewModel(
                authApi = authApi,
                connectionManager = cm,
                rxPlayer = rx,
                txCapture = tx,
                spectrumProcessor = spectrum,
                memoryChannelsStore = null,
                recordingsApi = recordingsApi,
                cloudApi = cloudApi,
                background =
                    MainViewModel.BackgroundRxController { on ->
                        val ctx = FT710App.instance
                        if (on) RxForegroundService.start(ctx) else RxForegroundService.stop(ctx)
                    },
                pttManager =
                    PTTManager(
                        sendPTT = { on -> cm.sendSet("ptt", on) },
                        sendTXAudioStop = { cm.sendTxAudioText("s:") },
                        sendHeartbeat = { cm.sendHeartbeat() },
                        startTxAudio = { tx.start() },
                        stopTxAudio = { tx.stop() },
                        serverTXStatus = { vm.state.txStatus },
                        isCtrlConnected = { cm.isRadioConnected },
                        onStuckTX = {},
                        isAudioTxConnected = { cm.isAudioTxConnected },
                        onRejected = { msg -> vm.showError(msg) },
                    ),
                scope = scope,
            )
        vmFactory = { vm }

        // 物理 PTT（侧键/音量键/蓝牙咪）：Activity 与无障碍服务都走同一个 router，
        // 这样同一次按下被两条路径各收到一次也只 press 一次。
        HardwarePtt.bind(
            onPress = { vm.onPttGesture() },
            onRelease = { vm.onPttRelease() },
            isKeyed = { vm.pttManager?.isTX == true },
        )

        // 本地偏好 → 运行时：音量/麦克风增益/回推的 mic_gain（web cookie 同义）。
        val settings = SettingsStore(FT710App.instance)
        scope.launch { settings.afVol.collect { vm.setAfVol(it) } }
        scope.launch { settings.micVol.collect { vm.setMicVol(it) } }
        scope.launch { settings.micGain.collect { vm.setSavedMicGain(it) } }
        scope.launch { settings.backgroundRx.collect { vm.setBackgroundRxPref(it) } }
        scope.launch { settings.hwPtt.collect { HardwarePtt.configure(it) } }

        // 手机版旧「单键硬件 PTT」→ 多键映射一次性迁移（保留已学键值/模式，停用旧单键路由）。
        scope.launch {
            val legacy = settings.hwPtt.first()
            val keys = settings.carKeys.first()
            val migrated = CarKeyActions.migrateLegacySingleKey(legacy, keys)
            if (migrated != null) {
                if (migrated.size != keys.size) settings.putCarKeys(migrated)
                settings.putHwPttEnabled(false)
            }
        }

        // 车机版/手机版共用：多键绑定表 + 调谐步进 → 硬件按键动作分发。
        var carStepHz = 1_000L
        scope.launch { settings.carStepHz.collect { carStepHz = it } }
        scope.launch { settings.carKeys.collect { HardwarePtt.configureCarKeys(it) } }
        HardwarePtt.bindCar { action, down ->
            when (action) {
                CarKeyAction.PttHold -> {
                    if (down) vm.onPttGesture() else vm.onPttRelease()
                }

                CarKeyAction.PttToggle -> {
                    if (down) {
                        if (vm.pttManager?.isTX == true) vm.onPttRelease() else vm.onPttGesture()
                    }
                }

                CarKeyAction.MemPrev -> {
                    CarKeyActions
                        .nextMemoryIndex(vm.memChannels.value, vm.state.activeFrequency, -1)
                        ?.let { vm.recallMemory(it) }
                }

                CarKeyAction.MemNext -> {
                    CarKeyActions
                        .nextMemoryIndex(vm.memChannels.value, vm.state.activeFrequency, 1)
                        ?.let { vm.recallMemory(it) }
                }

                CarKeyAction.StepUp -> {
                    vm.setFrequencyStep(carStepHz)
                }

                CarKeyAction.StepDown -> {
                    vm.setFrequencyStep(-carStepHz)
                }

                CarKeyAction.BandNext -> {
                    CarKeyActions
                        .cycleBandFreq(vm.bands.value, vm.state.bandName)
                        ?.let { vm.sendSet("freq", it) }
                }

                CarKeyAction.ModeNext -> {
                    CarKeyActions
                        .cycleMode(vm.modes.value, vm.state.modeName)
                        ?.let { vm.setMode(it) }
                }
            }
        }
    }
}
