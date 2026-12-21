package com.hamradio.ft710android.App

import android.annotation.SuppressLint
import android.content.pm.ActivityInfo
import android.graphics.Color
import android.os.Bundle
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.material3.LocalMinimumInteractiveComponentSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import com.hamradio.ft710android.BuildConfig
import com.hamradio.ft710android.Data.SettingsStore
import com.hamradio.ft710android.PTT.HardwarePtt
import com.hamradio.ft710android.UI.AppTheme
import com.hamradio.ft710android.UI.ProvideScreenMetrics

class MainActivity : ComponentActivity() {
    private val holder: MainViewModelHolder by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 深色背景 → 状态栏/导航条用浅色图标（Android 15 edge-to-edge 下默认可能看不见）
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = false
        }
        val settings = SettingsStore(applicationContext)
        // 车机版：车机屏幕固定横向（不跟随旋转），界面走 CarRootScreen（自动登录/重连 + 驾驶仪表盘）
        if (BuildConfig.CAR_EDITION) {
            requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        }
        setContent {
            AppTheme {
                // 屏幕档位（紧凑/标准）由 Configuration 算出，向下用 CompositionLocal 下发；
                // 尺寸数值全部来自 Data/ScreenFit（ScreenFitTest 用真机档位验证过"一屏放得下"）
                // M3 的 Slider/Switch 默认强制 48dp 最小交互高度，会把紧凑档的音量行撑爆预算
                // （ScreenFit.sliderRowHeight=34）；主屏是密集仪表盘，按档位高度走
                CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides 0.dp) {
                    if (BuildConfig.CAR_EDITION) {
                        CarRootScreen(vm = holder.vm, settings = settings)
                    } else {
                        ProvideScreenMetrics { RootScreen(vm = holder.vm, settings = settings) }
                    }
                }
            }
        }
    }

    // 回前台恢复频谱；退后台停掉频谱省带宽（PTT 仍按安全铁律立即释放）
    override fun onStart() {
        super.onStart()
        holder.vm.onAppForeground(true)
    }

    /**
     * 物理 PTT 的前台捕获路径（后台/息屏由 `PttAccessibilityService` 接管，两者共用同一个
     * router，所以同一次按下被两边各收到一次也只 press 一次）。
     *
     * **在 `dispatchKeyEvent` 里先过 Router**（2026-12-21 客户反馈修正）：以前只在
     * `onKeyDown/onKeyUp` 里接，键要先穿过 Compose 视图树和焦点节点：
     *  - 手机端音量键、PDC680 侧键经常被系统/焦点先消费，学习页是 AlertDialog 时更完全到不了这里；
     *  - 学习/选动作时若某个按钮有焦点，确认键还可能被当成按钮的 Enter 触发。
     * 现在 Activity 在视图树之前就交给 Router（学习捕获 / 吞键 / 物理 PTT 映射都在 router），
     * 只有 router 不认的键才交给 `super.dispatchKeyEvent` 走正常 UI。
     *
     * 学习模式下任何键都只用来「识别」：用户这时按的就是那颗物理键，绝不能发射。
     *
     * `@SuppressLint("RestrictedApi")`：androidx.core 的 ComponentActivity 给
     * `dispatchKeyEvent` 打了 @RestrictTo（防外部调用 super 破坏生命周期），但它就是
     * Android 标准的按键分发入口；这里先过 Router，未命中的键原样交回 `super`，行为不变。
     */
    @SuppressLint("RestrictedApi")
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        when (event.action) {
            KeyEvent.ACTION_DOWN -> {
                if (HardwarePtt.router.onKeyDown(event.keyCode, event.scanCode, event.repeatCount)) return true
            }
            KeyEvent.ACTION_UP -> {
                if (HardwarePtt.router.onKeyUp(event.keyCode, event.scanCode)) return true
            }
        }
        return super.dispatchKeyEvent(event)
    }

    override fun onStop() {
        // 旋转属于"配置变更"，不是用户离开：这时候松手会把正在说的话掐断（2026-10-22
        // 放开方向锁时新加的闸）。判定见 RotationPolicy.kt，真正的退后台仍然无条件释放。
        if (shouldReleaseOnStop(isChangingConfigurations)) {
            holder.vm.onPttRelease()
            holder.vm.onAppForeground(false)
        }
        super.onStop()
    }
}
