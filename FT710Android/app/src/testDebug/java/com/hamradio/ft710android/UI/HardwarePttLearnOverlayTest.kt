package com.hamradio.ft710android.UI

import android.app.Application
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import com.hamradio.ft710android.PTT.HardwarePtt
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * 手机端学习硬件 PTT 的页内浮层（不是 AlertDialog）。
 *
 * 真实反馈（2026-12-21）：手机端音量键学不到、PDC680 侧键学不到，根因是 AlertDialog 是独立窗口，
 * 键事件到不了 MainActivity.onKeyDown；车机版页内浮层却学得到。这里验证页内浮层 + 吞键 + 热键警告。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], qualifiers = "w411dp-h892dp-xhdpi", application = Application::class)
class HardwarePttLearnOverlayTest {
    @get:Rule
    val rule = createComposeRule()

    @Before
    fun setUp() = HardwarePtt.resetForTest()

    @After
    fun tearDown() = HardwarePtt.resetForTest()

    @Test
    fun `overlay captures volume key in-window and confirm returns it`() {
        var confirmed: Pair<Int, Int>? = null
        var dismissed = false
        rule.setContent {
            AppTheme {
                HardwarePttLearnOverlay(
                    onDismiss = { dismissed = true },
                    onConfirm = { keyCode, scanCode -> confirmed = keyCode to scanCode },
                )
            }
        }
        rule.waitForIdle()
        rule.onNodeWithTag("hwLearnOverlay").assertExists()
        assertTrue(HardwarePtt.router.learning)
        assertTrue("学习页打开期间必须吞掉非导航键", HardwarePtt.router.swallowKeys)
        rule.onNodeWithTag("hwLearnConfirm").assertIsNotEnabled()
        // 音量上 (KEYCODE_VOLUME_UP=24)：以前经 AlertDialog 永远到不了 Activity
        assertTrue(HardwarePtt.router.onKeyDown(24, 0, 0))
        assertTrue(HardwarePtt.router.onKeyUp(24, 0))
        rule.waitForIdle()
        rule.onNodeWithText("识别到：", substring = true, useUnmergedTree = true).assertExists()
        rule.onNodeWithTag("hwLearnConfirm").assertIsEnabled()
        rule.onNodeWithTag("hwLearnConfirm").performClick()
        rule.waitForIdle()
        assertEquals(24 to 0, confirmed)
        assertTrue(!dismissed)
    }

    @Test
    fun `system hotkey shows warning and relearn resets the captured key`() {
        rule.setContent {
            AppTheme { HardwarePttLearnOverlay(onDismiss = {}, onConfirm = { _, _ -> }) }
        }
        rule.waitForIdle()
        // PDC680 上方侧键 = 300 (FEATURED_APP_4) —— 系统快捷键
        assertTrue(HardwarePtt.router.onKeyDown(300, 0, 0))
        assertTrue(HardwarePtt.router.onKeyUp(300, 0))
        rule.waitForIdle()
        rule.onNodeWithText("提示：这是系统/车机常用快捷键", substring = true, useUnmergedTree = true)
            .assertExists()
        rule.onNodeWithTag("hwLearnConfirm").assertIsEnabled()
        // 捕获后多余的按键被吞掉，不会漏给系统触发应用/改音量
        assertTrue(HardwarePtt.router.onKeyDown(24, 0, 0))
        assertTrue(HardwarePtt.router.onKeyUp(24, 0))
        rule.onNodeWithTag("hwLearnRelearn").performClick()
        rule.waitForIdle()
        assertNull(HardwarePtt.learned.value)
        assertTrue(HardwarePtt.router.learning)
        rule.onNodeWithTag("hwLearnConfirm").assertIsNotEnabled()
        // 改学音量键：这次可以拿到
        assertTrue(HardwarePtt.router.onKeyDown(25, 0, 0))
        assertTrue(HardwarePtt.router.onKeyUp(25, 0))
        rule.waitForIdle()
        rule.onNodeWithTag("hwLearnConfirm").assertIsEnabled()
    }
}
