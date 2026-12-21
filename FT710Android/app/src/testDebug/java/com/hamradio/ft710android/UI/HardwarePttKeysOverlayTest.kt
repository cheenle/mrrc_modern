package com.hamradio.ft710android.UI

import android.app.Application
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import com.hamradio.ft710android.Data.CarSettingsWriter
import com.hamradio.ft710android.PTT.CarKeyAction
import com.hamradio.ft710android.PTT.CarKeyBinding
import com.hamradio.ft710android.PTT.HardwarePtt
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 手机版多键映射页（与车机版同一套动作）：学习音量键 → 选动作 → 落盘；删除与步进切换。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], qualifiers = "w411dp-h892dp-xhdpi", application = Application::class)
class HardwarePttKeysOverlayTest {
    @get:Rule
    val rule = createComposeRule()

    private class FakeWriter : CarSettingsWriter {
        val keys = mutableListOf<List<CarKeyBinding>>()
        val steps = mutableListOf<Long>()

        override suspend fun putCarKeys(list: List<CarKeyBinding>) {
            keys += list
        }

        override suspend fun putCarStepHz(v: Long) {
            steps += v
        }

        override suspend fun putScopeProfile(v: String) = Unit

        override suspend fun putMicGain(v: Int) = Unit
    }

    @Before
    fun setUp() = HardwarePtt.resetForTest()

    @After
    fun tearDown() = HardwarePtt.resetForTest()

    @Test
    fun `add key captures a volume key and saves the picked action`() {
        val writer = FakeWriter()
        rule.setContent {
            AppTheme {
                HardwarePttKeysOverlay(settings = writer, prefs = UiPrefs(), onBack = {})
            }
        }
        rule.waitForIdle()
        rule.onNodeWithTag("hwKeysOverlay").assertExists()
        assertTrue(HardwarePtt.router.swallowKeys)
        rule.onNodeWithTag("hwKeysAdd").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("hwLearnOverlay").assertExists()
        assertTrue(HardwarePtt.router.learning)
        // 音量上键（24）在页内浮层里可被捕获
        assertTrue(HardwarePtt.router.onKeyDown(24, 0, 0))
        assertTrue(HardwarePtt.router.onKeyUp(24, 0))
        rule.waitForIdle()
        rule.onNodeWithTag("hwLearnConfirm").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("hwActionPicker").assertExists()
        // index 2 = 上一记忆频道
        rule.onNodeWithTag("hwAction2").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("hwActionPicker").assertDoesNotExist()
        assertEquals(1, writer.keys.size)
        val saved = writer.keys.last().single()
        assertEquals(24, saved.keyCode)
        assertEquals(CarKeyAction.MemPrev, saved.action)
        assertTrue("整张映射页期间继续吞键", HardwarePtt.router.swallowKeys)
    }

    @Test
    fun `delete removes a binding and step cycles through the step list`() {
        val writer = FakeWriter()
        val prefs =
            UiPrefs(
                carKeys = listOf(CarKeyBinding(131, 87, CarKeyAction.PttHold)),
                carStepHz = 1_000L,
            )
        rule.setContent {
            AppTheme { HardwarePttKeysOverlay(settings = writer, prefs = prefs, onBack = {}) }
        }
        rule.waitForIdle()
        rule.onNodeWithTag("hwKeyDelete131").performClick()
        rule.waitForIdle()
        assertEquals(emptyList<CarKeyBinding>(), writer.keys.last())
        rule.onNodeWithTag("hwKeysStep").performClick()
        rule.waitForIdle()
        assertEquals(listOf(10_000L), writer.steps)
    }
}
