package com.hamradio.ft710android.UI

import android.app.Application
import android.graphics.Bitmap
import android.graphics.Canvas
import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import com.hamradio.ft710android.Spectrum.SpectrumProcessor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * 渲染回归：喂进两帧明显不同的频谱，scope 面板的像素必须跟着变。
 *
 * 背景（v1.1.37 现场）：改成 watch 布局后，Canvas 的 draw lambda 只捕获
 * `levels` / `ring` 这类 `remember` 对象，不再捕获每帧变化的 `fft` / `rows`。
 * Compose 的 lambda 记忆化会让 draw lambda 与上一帧相同 → DrawBehind 元素相等 →
 * 不失效绘制，结果数据一直在更新而画面冻住（用户报「瀑布和频谱不动」）。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], qualifiers = "w411dp-h892dp-xhdpi", application = Application::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class ScopeRenderTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private fun frame(peakAt: Int, peak: Int = 220, noise: Int = 70, secondPeakAt: Int = -1): ByteArray {
        val out = ByteArray(1701)
        out[0] = 0x01
        for (i in 0 until 850) {
            val v = noise + ((i * 7) % 9)
            out[1 + i] = v.coerceIn(0, 255).toByte()
        }
        for (d in -12..12) {
            val i = (peakAt + d).coerceIn(0, 849)
            val v = (peak - kotlin.math.abs(d) * 5).coerceIn(0, 255)
            if (v > (out[1 + i].toInt() and 0xFF)) out[1 + i] = v.toByte()
        }
        if (secondPeakAt >= 0) {
            for (d in -10..10) {
                val i = (secondPeakAt + d).coerceIn(0, 849)
                val v = (peak - kotlin.math.abs(d) * 4).coerceIn(0, 255)
                if (v > (out[1 + i].toInt() and 0xFF)) out[1 + i] = v.toByte()
            }
        }
        return out
    }

    private fun captureScopePixels(): IntArray {
        val view = rule.activity.window.decorView
        val bmp = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        view.draw(Canvas(bmp))
        val b = rule.onNodeWithTag("secSpectrum").fetchSemanticsNode().boundsInRoot
        val x0 = b.left.toInt().coerceIn(0, bmp.width - 1)
        val y0 = b.top.toInt().coerceIn(0, bmp.height - 1)
        val x1 = b.right.toInt().coerceIn(x0 + 1, bmp.width)
        val y1 = b.bottom.toInt().coerceIn(y0 + 1, bmp.height)
        val w = x1 - x0
        val h = y1 - y0
        val px = IntArray(w * h)
        bmp.getPixels(px, 0, w, x0, y0, w, h)
        return px
    }

    private fun diffRatio(a: IntArray, b: IntArray): Float {
        val n = minOf(a.size, b.size)
        var d = 0
        for (i in 0 until n) if (a[i] != b[i]) d++
        return d.toFloat() / n
    }

    @Test
    fun `scope pixels follow incoming spectrum frames`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val proc = SpectrumProcessor()
        val vm = fixtureVm(scope, spectrumProcessor = proc)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()

        // 帧 1：峰在左 1/4
        vm.onSpectrumFrame(frame(peakAt = 200))
        rule.waitForIdle()
        val p1 = captureScopePixels()

        // 帧 2：峰挪到右 3/4，形状明显不同
        vm.onSpectrumFrame(frame(peakAt = 650, secondPeakAt = 300))
        rule.waitForIdle()
        val p2 = captureScopePixels()

        val ratio = diffRatio(p1, p2)
        val colors = p1.toSet().size
        assertTrue("截取的 scope 区域没有内容（纯色 $colors）", colors > 5)
        assertTrue("scope 面板像素没有随新帧变化（diff=$ratio）——绘制没有失效", ratio > 0.01f)
    }

    /** 瀑布必须每来一帧就向下滚一行（最新在最上），并且新帧改变顶部那行。 */
    @Test
    fun `waterfall scrolls downward one row per frame`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope, spectrumProcessor = SpectrumProcessor())
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()

        fun snapshot(): Bitmap {
            val view = rule.activity.window.decorView
            val bmp = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
            view.draw(Canvas(bmp))
            return bmp
        }

        // 喂几帧，让瀑布填满历史
        for (i in 0 until 6) {
            vm.onSpectrumFrame(frame(peakAt = 120 + i * 20, peak = 220))
            rule.waitForIdle()
        }
        val b1 = snapshot()
        vm.onSpectrumFrame(frame(peakAt = 700, peak = 235, noise = 55))
        rule.waitForIdle()
        val b2 = snapshot()

        val b = rule.onNodeWithTag("secSpectrum").fetchSemanticsNode().boundsInRoot
        val dens = rule.density.density
        // 面板内部：{6dp top pad} + 标题 12 + 迹线 + 间隙 3 + 瀑布 + 标尺 14
        // 高度按 ScreenFit.spectrumHeight(compact=true)=140；内部可用 140-6-12-14=108，
        // trace = (108-3)*0.46 = 48.3，wfTop ≈ 6+12+48.3+3 = 69.3dp，行高 2dp
        val x0 = b.left.toInt() + (b.width * 0.10f).toInt()
        val x1 = b.left.toInt() + (b.width * 0.90f).toInt()
        val wfTop = b.top.toInt() + ((6f + 12f + 48.3f + 3f) * dens).toInt()
        val rowPx = (2f * dens).toInt().coerceAtLeast(1)
        var diffRow0 = 0
        var diffShift = 0
        var total = 0
        for (x in x0 until x1) {
            val a0 = b1.getPixel(x, wfTop + rowPx / 2)
            val a1 = b1.getPixel(x, wfTop + rowPx + rowPx / 2)
            val c0 = b2.getPixel(x, wfTop + rowPx / 2)
            val c1 = b2.getPixel(x, wfTop + rowPx + rowPx / 2)
            if (a0 != c0) diffRow0++
            if (a1 != c1 || a0 != c1) {} // 记录但不强断言像素完全相等（绘制取整）
            if (a0 != a1) diffShift++
            total++
        }
        // 新帧改变顶部行（应只在一个小峰位置变化，容忍大于 0）
        assertTrue("新帧没有改变瀑布顶部行（变化 $diffRow0/$total）", diffRow0 > 0)
        // 上一帧顶部行应出现在这一帧的第二行：第二行等于 b1 顶部行（允许取整差异）
        var same = 0
        for (x in x0 until x1) {
            if (b2.getPixel(x, wfTop + rowPx + rowPx / 2) == b1.getPixel(x, wfTop + rowPx / 2)) same++
        }
        assertTrue("瀑布没有向下滚一行（旧顶行匹配 $same/$total）", same > total * 0.80)
    }
}
