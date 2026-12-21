package com.hamradio.ft710android.UI

import android.app.Application
import android.graphics.Bitmap
import android.graphics.Canvas
import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import com.hamradio.ft710android.App.CarLinkKind
import com.hamradio.ft710android.App.CarLinkUi
import com.hamradio.ft710android.Data.CarMetrics
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/**
 * 车机版主屏/菜单真渲染截图（给人看，不是断言）：跑完到 `app/build/screenshots/` 查看
 * `car-main-1280x720.png`、`car-main-tx-1280x720.png`。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], qualifiers = "w1280dp-h720dp-mdpi", application = Application::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class CarScreenshotTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private fun shot(
        name: String,
        content: @androidx.compose.runtime.Composable () -> Unit,
    ) {
        rule.setContent { AppTheme { content() } }
        rule.waitForIdle()
        val view = rule.activity.window.decorView
        val w = view.width.coerceAtLeast(1)
        val h = view.height.coerceAtLeast(1)
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        view.draw(Canvas(bmp))
        val out =
            File("build/screenshots")
                .apply { mkdirs() }
                .resolve("$name-${w}x$h.png")
        out.outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
        println("SCREENSHOT ${out.absolutePath} (${out.length()} bytes)")
    }

    @Test
    fun `car main screenshot rx and tx`() {
        val m = CarMetrics(1280, 720)
        val scope = CoroutineScope(Dispatchers.Unconfined)
        shot("car-main-rx") {
            CarMainScreen(
                vm = fixtureVm(scope, atrEnabled = false, connected = true),
                prefs = UiPrefs(),
                m = m,
                link = CarLinkUi(CarLinkKind.Connected),
                onOpenMenu = {},
                onAfVol = {},
                onReconnect = {},
            )
        }
    }

    @Test
    fun `car main screenshot tx`() {
        val m = CarMetrics(1280, 720)
        val scope = CoroutineScope(Dispatchers.Unconfined)
        shot("car-main-tx") {
            CarMainScreen(
                vm = fixtureVm(scope, atrEnabled = false, connected = true, tx = true),
                prefs = UiPrefs(),
                m = m,
                link = CarLinkUi(CarLinkKind.Connected),
                onOpenMenu = {},
                onAfVol = {},
                onReconnect = {},
            )
        }
    }
}
