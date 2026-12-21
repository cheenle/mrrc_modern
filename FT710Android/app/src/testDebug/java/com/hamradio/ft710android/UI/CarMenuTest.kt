package com.hamradio.ft710android.UI

import android.app.Application
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.Data.CarSettingsWriter
import com.hamradio.ft710android.PTT.CarKeyBinding
import com.hamradio.ft710android.PTT.HardwarePtt
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** ⚙ 菜单与按键映射页（1280×720）的冒烟/交互测试。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], qualifiers = "w1280dp-h720dp-mdpi", application = Application::class)
class CarMenuTest {
    @get:Rule
    val rule = createComposeRule()

    private val m = CarMetrics(1280, 720)

    /** 不碰 AndroidKeyStore 的偏好写入面（SettingsStore 在 Robolectric 下构造不了）。 */
    private class FakeWriter : CarSettingsWriter {
        val keys = mutableListOf<List<CarKeyBinding>>()
        val steps = mutableListOf<Long>()
        val profiles = mutableListOf<String>()

        override suspend fun putCarKeys(list: List<CarKeyBinding>) {
            keys += list
        }

        override suspend fun putCarStepHz(v: Long) {
            steps += v
        }

        override suspend fun putScopeProfile(v: String) {
            profiles += v
        }

        override suspend fun putMicGain(v: Int) = Unit
    }

    private fun vm(): MainViewModel = fixtureVm(CoroutineScope(Dispatchers.Unconfined), atrEnabled = false, connected = true)

    @Before
    fun setUp() = HardwarePtt.resetForTest()

    @After
    fun tearDown() = HardwarePtt.resetForTest()

    private fun render(
        vm: MainViewModel,
        writer: FakeWriter = FakeWriter(),
        prefs: UiPrefs = UiPrefs(),
        onBack: () -> Unit = {},
        onOpenSettings: () -> Unit = {},
        onDisconnect: () -> Unit = {},
    ) {
        rule.setContent {
            AppTheme {
                CarMenu(
                    vm = vm,
                    settings = writer,
                    prefs = prefs,
                    m = m,
                    onBack = onBack,
                    onOpenSettings = onOpenSettings,
                    onDisconnect = onDisconnect,
                )
            }
        }
        rule.waitForIdle()
    }

    @Test
    fun `menu composes with all big rows and picker works`() {
        render(vm())
        rule.onNodeWithTag("carMenuScreen").assertExists()
        rule.onNodeWithTag("carMenuList").assertExists()
        listOf("模式", "波段", "步进", "滤波宽度", "功率 / 增益", "频谱", "按键映射", "完整设置", "断开连接")
            .forEach { label -> rule.onNodeWithText(label, useUnmergedTree = true).assertExists() }
        // 打开模式选择器并选一项
        rule.onNodeWithText("模式", useUnmergedTree = true).performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carPickerDialog").assertExists()
        rule.onNodeWithTag("carPick1").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carPickerDialog").assertDoesNotExist()
    }

    @Test
    fun `step picker persists the chosen step via settings writer`() {
        val writer = FakeWriter()
        render(vm(), writer = writer)
        rule.onNodeWithText("步进", useUnmergedTree = true).performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carPick2").performClick()
        rule.waitForIdle()
        assertEquals(listOf(1_000L), writer.steps)
    }

    @Test
    fun `settings entry and back callbacks fire`() {
        var back = false
        var settingsOpened = false
        render(vm(), onBack = { back = true }, onOpenSettings = { settingsOpened = true })
        rule.onNodeWithText("完整设置", useUnmergedTree = true).performScrollTo().performClick()
        rule.waitForIdle()
        assertTrue(settingsOpened)
        rule.onNodeWithTag("carMenuBack").performClick()
        rule.waitForIdle()
        assertTrue(back)
    }

    @Test
    fun `keys screen shows existing bindings and can start and cancel learning`() {
        val prefs =
            UiPrefs(carKeys = listOf(CarKeyBinding(131, 55, com.hamradio.ft710android.PTT.CarKeyAction.PttHold)))
        render(vm(), prefs = prefs)
        rule.onNodeWithText("按键映射", useUnmergedTree = true).performScrollTo().performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carKeysScreen").assertExists()
        // 已有绑定：动作标签 + 删除
        rule.onNodeWithText("PTT 按住说话", useUnmergedTree = true).assertExists()
        rule.onNodeWithText("删除", useUnmergedTree = true).assertExists()
        // 开始学习 → 显示提示和取消
        rule.onNodeWithTag("carKeysAdd").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("取消学习", useUnmergedTree = true).assertExists()
        rule.onNodeWithTag("carKeysCancel").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carKeysAdd").assertExists()
    }
}
