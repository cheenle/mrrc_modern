package com.hamradio.ft710android.UI

import android.app.Application
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.dp
import com.hamradio.ft710android.App.CarLinkKind
import com.hamradio.ft710android.App.CarLinkUi
import com.hamradio.ft710android.Data.CarMetrics
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * 车机版驾驶仪表盘（1280×720 mdpi 基准）：
 *
 *  - 整屏可组合/布局（没有 SubcomposeLayout/IntrinsicSize 类启动崩溃）；
 *  - 频率、6 个记忆大格、S 表、频谱、超大 PTT、CQ/TUNE、菜单都在且在一屏内；
 *  - 回放/长按保存清除、频率数字键盘、只读模式、TX 面板、掉线横幅。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], qualifiers = "w1280dp-h720dp-mdpi", application = Application::class)
class CarMainScreenTest {
    @get:Rule
    val rule = createComposeRule()

    private val m = CarMetrics(1280, 720)

    private fun vm(
        connected: Boolean = true,
        tx: Boolean = false,
    ): MainViewModel =
        fixtureVm(
            CoroutineScope(Dispatchers.Unconfined),
            atrEnabled = false,
            tx = tx,
            connected = connected,
        )

    private fun render(
        vm: MainViewModel,
        link: CarLinkUi = CarLinkUi(CarLinkKind.Connected),
        onMenu: () -> Unit = {},
        onReconnect: () -> Unit = {},
    ) {
        rule.setContent {
            AppTheme {
                CarMainScreen(
                    vm = vm,
                    prefs = UiPrefs(),
                    m = m,
                    link = link,
                    onOpenMenu = onMenu,
                    onAfVol = {},
                    onReconnect = onReconnect,
                )
            }
        }
        rule.waitForIdle()
    }

    private fun assertInsideScreen(tag: String) {
        val root = rule.onNodeWithTag("carMain").fetchSemanticsNode().boundsInRoot
        val b = rule.onNodeWithTag(tag).fetchSemanticsNode().boundsInRoot
        assertTrue(
            "$tag 越界：$b 不在 $root",
            b.left >= root.left - 0.5f && b.top >= root.top - 0.5f &&
                b.right <= root.right + 0.5f && b.bottom <= root.bottom + 0.5f,
        )
    }

    @Test
    fun `dashboard lays out all key elements on one screen`() {
        val vm = vm()
        render(vm)
        val tags =
            listOf(
                "carMain",
                "carTopRow",
                "carFreq",
                "carMenu",
                "carSmeter",
                "carMem0",
                "carMem1",
                "carMem2",
                "carMem3",
                "carMem4",
                "carMem5",
                "carAfRow",
                "carScope",
                "carCq",
                "carTune",
                "carPtt",
            )
        tags.forEach { tag ->
            rule.onNodeWithTag(tag).assertExists()
            assertInsideScreen(tag)
        }
        // 频率与记忆频率读数（fixture：7.11695 MHz / 14.27 / 438.5 …）
        rule.onNodeWithText("07.116.95", useUnmergedTree = true).assertExists()
        rule.onAllNodesWithText("7.117", useUnmergedTree = true).assertCountEquals(1) // M1 记忆格
        rule.onNodeWithText("14.270", useUnmergedTree = true).assertExists()
        rule.onAllNodesWithText("M5", useUnmergedTree = true).assertCountEquals(1)
        rule.onNodeWithText("已连接", useUnmergedTree = true).assertExists()
        // 超大 PTT 尺寸下限：基准档 ≥ 400×140dp 视觉主操作
        val density = rule.density.density
        val ptt = rule.onNodeWithTag("carPtt").fetchSemanticsNode().boundsInRoot
        assertTrue("PTT 高应 ≥ 140dp，实际 ${ptt.height / density}", ptt.height / density >= 140f)
        assertTrue("PTT 宽应 ≥ 400dp，实际 ${ptt.width / density}", ptt.width / density >= 400f)
        // 记忆格够大（拇指好按）
        val cell = rule.onNodeWithTag("carMem0").fetchSemanticsNode().boundsInRoot
        assertTrue("记忆格宽 ≥ 140dp", cell.width / density >= 140f)
        assertTrue("记忆格高 ≥ 110dp", cell.height / density >= 110f)
    }

    @Test
    fun `tapping memory recalls and long press opens save clear dialog`() {
        val vm = vm()
        render(vm)
        rule.onNodeWithTag("carMem1").performTouchInput { longClick() }
        rule.waitForIdle()
        rule.onNodeWithTag("carMemDialog").assertExists()
        rule.onNodeWithTag("carMemSave").assertExists()
        rule.onNodeWithTag("carMemClear").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carMemDialog").assertDoesNotExist()
        // M2（fixture 的 14.270）被清除 → 显示空槽 M2
        rule.onNodeWithText("M2", useUnmergedTree = true).assertExists()
    }

    @Test
    fun `tapping frequency opens the numeric keypad dialog`() {
        val vm = vm()
        render(vm)
        rule.onNodeWithTag("carFreq").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carFreqDialog").assertExists()
        rule.onNodeWithTag("carFreqSubmit").assertExists()
        rule.onNodeWithTag("carFreqCancel").performClick()
        rule.waitForIdle()
        rule.onNodeWithTag("carFreqDialog").assertDoesNotExist()
    }

    @Test
    fun `listen-only hides transmit controls and shows read-only note`() {
        val vm = vm()
        vm.onListenOnly()
        render(vm)
        rule.onNodeWithTag("carReadOnly").assertExists()
        rule.onNodeWithTag("carPtt").assertDoesNotExist()
        rule.onNodeWithTag("carCq").assertDoesNotExist()
        rule.onNodeWithTag("carTune").assertDoesNotExist()
        rule.onNodeWithText("只读模式 · 仅收听", useUnmergedTree = true).assertExists()
    }

    @Test
    fun `tx state shows the large tx panel in the scope area`() {
        render(vm(tx = true))
        rule.onNodeWithText("TRANSMIT", useUnmergedTree = true).assertExists()
        rule.onNodeWithText("POWER", useUnmergedTree = true).assertExists()
        rule.onNodeWithText("SWR", useUnmergedTree = true).assertExists()
    }

    @Test
    fun `disconnected state shows a reconnect banner with backoff detail`() {
        val vm = vm(connected = false)
        render(vm, link = CarLinkUi(CarLinkKind.Retrying, attempt = 2, waitMs = 4_000L, detail = "timeout"))
        rule.onNodeWithTag("carDisconnectedBanner").assertExists()
        rule
            .onAllNodesWithText("连接断开 · 4 秒后自动重连（第 2 次）· 点此立即重连", useUnmergedTree = true)
            .assertCountEquals(1)
    }

    @Test
    fun `menu button invokes open menu`() {
        var opened = false
        render(vm(), onMenu = { opened = true })
        rule.onNodeWithTag("carMenu").performClick()
        rule.waitForIdle()
        assertTrue(opened)
    }
}
