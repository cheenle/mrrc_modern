package com.hamradio.ft710android.UI

import android.app.Application
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onChildren
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.printToLog
import com.hamradio.ft710android.Data.ScreenFit
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * 主屏「能组合、能布局」的冒烟测试 —— 补上 JVM 单测与 lint 都盖不到的那一块。
 *
 * **为什么需要它**：布局期的异常在 CI 上是隐形的，只会在真机上表现为「装完打开就退出」。
 * v1.1.16 就是这么发出去的：顶栏写了 `Row(Modifier.height(IntrinsicSize.Min))`，而子项里有
 * `BoxWithConstraints`（SubcomposeLayout，不支持 intrinsic 测量）→ 组合即抛
 * `IllegalStateException`。当时 135 个测试全绿、lint 干净、assembleRelease 成功，
 * 只有用户的手机发现。有了这条测试，同类问题在 `gradlew test` 阶段就红。
 *
 * 用**真实 MainViewModel**（可选依赖全 null）+ 真实 fullState，所以状态行、S 表弧、
 * 频谱显示屏、仪表卡、控制卡、记忆格、底栏 PTT 都会被真正 measure/layout 一遍。
 */
@RunWith(RobolectricTestRunner::class)
// application 用框架自带的：真的 FT710App.onCreate → ServiceLocator → RxAudioPlayer
// → OpusBridge.<clinit> 会 System.loadLibrary("opus_jni")，JVM 测试里没有这个 native 库
@Config(sdk = [33], qualifiers = "w411dp-h892dp-xhdpi", application = Application::class)
class MainScreenComposeTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `main screen composes and lays out without crashing`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        // VM 必须在 setContent **外面**建：写在里面每次重组都会新建一个
        val vm = fixtureVm(scope)
        assertEquals("fullState 必须真的应用了", 7116950L, vm.state.vfoAFreq)
        rule.setContent {
            AppTheme {
                ProvideScreenMetrics {
                    MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {})
                }
            }
        }
        rule.waitForIdle()
        // 主频：fmtMhz(7116950) = "07.116.95"（末两位 10Hz 是独立 span，但语义文本是整串）
        rule.onNodeWithText("07.116.95", useUnmergedTree = true).assertExists()
        // 显示屏上沿：波段 · 模式 读数（band_name + mode_name 两个字段都要有）
        rule.onNodeWithText("40m · USB", useUnmergedTree = true).assertExists()
        // 频谱下那行 VFO 红字已删（与主频重复）→ 7.117 只剩记忆格 M1 一处
        rule.onAllNodesWithText("7.117", useUnmergedTree = true).assertCountEquals(1)
        // 分区标题全部去掉（用户要求：各区域功能已知，标题白占空间）
        rule.onAllNodesWithText("仪表", useUnmergedTree = true).assertCountEquals(0)
        rule.onAllNodesWithText("控制", useUnmergedTree = true).assertCountEquals(0)
        rule.onAllNodesWithText("调谐", useUnmergedTree = true).assertCountEquals(0)
        // 记忆管理入口必须还在：v1.1.18 把它藏在分区标题的 trailing 里，
        // 紧凑档标题一隐藏，手机上 MemoryManagerDialog 就再也打不开了
        rule.onNodeWithText("⋯", useUnmergedTree = true).assertExists()
        // 音量行的 "Vol" 标签也去掉了
        rule.onAllNodesWithText("Vol", useUnmergedTree = true).assertCountEquals(0)
        // 底栏 PTT
        rule.onNodeWithText("PTT", useUnmergedTree = true).assertExists()
        // TUNE 两处：底栏那个 + ATR 行那个（本用例 atr1000Enabled=true）
        rule.onAllNodesWithText("TUNE", useUnmergedTree = true).assertCountEquals(2)
    }

    @Test
    fun `main screen composes when the ATR option is not configured`() {
        // 没装 ATR-1000 的部署：fullState.atr1000Enabled=false → ATR 行不渲染，且不能崩
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope, atrEnabled = false)
        assertFalse(vm.atr1000Enabled.value)
        rule.setContent {
            AppTheme {
                ProvideScreenMetrics {
                    MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {})
                }
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("TUNE", useUnmergedTree = true).assertExists() // 电台内置 ATU 的 TUNE 仍在
        rule.onNodeWithText("ATR 离线", useUnmergedTree = true).assertDoesNotExist()
    }

    @Test
    fun `main screen composes in listen-only and on a narrow screen`() {
        // 只读登录（发射类 UI 隐藏）+ 极窄屏（FlowRow 折行）都不该崩
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        vm.onListenOnly()
        assertTrue(vm.listenOnly.value)
        rule.setContent {
            AppTheme {
                ProvideScreenMetrics {
                    MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {})
                }
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("只读", useUnmergedTree = true).assertIsDisplayed()
    }

    /**
     * 记忆格"不变形"的实测保证（2026-10-07 起**只显示频率**）：
     * 紧凑档一行 6 格、每格只有约 47dp。量真实布局：
     * ①格宽与模型一致 ②每格**只有一个**文本节点（标签确实不显示了）
     * ③文字宽度 ≤ 格宽 ④必须单行（格高固定，换行会顶变形）。
     * 只靠字号公式不够——公式错了或有人改了 `maxLines`，这里会红。
     */
    @Test
    @Config(qualifiers = "w360dp-h728dp-xxhdpi")
    fun `memory cells show only the frequency and never overflow their cell`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()

        // 360dp 屏、紧凑档：模型算出每格 47dp 左右
        val expected = ScreenFit.memoryCellWidth(360, compact = true)
        val density = rule.density.density
        // fixture：M1=7.117  M2=14.270  M3=438.500（7 字符，最长）  M4~M6 空
        val expectText = listOf("7.117", "14.270", "438.500", "M4", "M5", "M6")

        for (index in 0 until 6) {
            val cell = rule.onNodeWithTag("memCell$index").fetchSemanticsNode().boundsInRoot
            val cellW = cell.width / density
            assertEquals("memCell$index 宽度与模型不符", expected, cellW, 1.5f)

            val texts = cellChildrenTexts(index)
            assertEquals("memCell$index 应当只有频率一行（标签不再显示）：$texts", 1, texts.size)
            val (text, widthDp, lines) = texts[0]
            assertEquals("memCell$index 内容不对", expectText[index], text)
            assertTrue(
                "memCell$index 的 \"$text\" 宽 ${"%.1f".format(widthDp)}dp 超出格宽 ${"%.1f".format(cellW)}dp",
                widthDp <= cellW + 0.5f,
            )
            assertEquals("\"$text\" 必须单行（换行会顶变形）", 1, lines)
        }
        // 标签（含中文）在主屏上一处都不该出现——只在记忆管理对话框里看得到
        rule.onAllNodesWithText("40m SSB", substring = true, useUnmergedTree = true).assertCountEquals(0)
        rule.onAllNodesWithText("中文标签测试", useUnmergedTree = true).assertCountEquals(0)
    }

    /** 取某个记忆格内所有文本节点的宽度（dp）与行数。 */
    private fun cellChildrenTexts(index: Int): List<Triple<String, Float, Int>> {
        val density = rule.density.density
        return rule
            .onNodeWithTag("memCell$index", useUnmergedTree = true)
            .onChildren()
            .fetchSemanticsNodes()
            .map { n ->
                val text =
                    n.config
                        .getOrNull(SemanticsProperties.Text)
                        ?.joinToString("") { it.text }
                        .orEmpty()
                val lines = n.config.getOrNull(SemanticsProperties.Text)?.size ?: 0
                Triple(text, n.boundsInRoot.width / density, lines)
            }.filter { it.first.isNotEmpty() }
    }

    /**
     * 顶栏工具行（波段·模式 ｜ 菜单/全屏/电源 ｜ VFO）：
     * 图标是 Canvas 自绘的，没有文本节点，只能按 `contentDescription` 查。
     * 用字体字符（`⏻`/`⛶`）时不同机型会走字体回退、渲染变形，所以改自绘——
     * 这条测试守住"三个入口都在、且都可点"。
     *
     * ⚠️ 录音**不在**这行（2026-10-18 起对齐手机网页版，REC 键在底栏 PTT 旁）。
     */
    @Test
    fun `header tool row carries menu, fullscreen and power as drawn icons`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()

        listOf("设置", "全屏", "断开电台").forEach { desc ->
            val node = rule.onNodeWithContentDescription(desc, useUnmergedTree = true)
            node.assertExists()
            assertTrue("$desc 必须可点", node.fetchSemanticsNode().config.contains(SemanticsActions.OnClick))
        }
        // 录音图标已撤出顶栏：它现在在底栏（见 rec key… 用例），任何位置都不该再有 ⏺ 的语义
        rule.onAllNodesWithContentDescription("录音", useUnmergedTree = true).assertCountEquals(0)
        rule.onAllNodesWithContentDescription("停止录音（录音中）", useUnmergedTree = true).assertCountEquals(0)
        // VFO 读数与波段·模式仍在同一行（VFO 可点切 A/B）。
        // "VFO-A" 有两处：顶栏工具行的读数 + 调谐卡的 VFO-A 按钮
        rule.onAllNodesWithText("VFO-A", useUnmergedTree = true).assertCountEquals(2)
        rule.onNodeWithText("40m · USB", useUnmergedTree = true).assertExists()
        // 旧的字体字符图标不该再出现
        rule.onAllNodesWithText("☰", useUnmergedTree = true).assertCountEquals(0)
        rule.onAllNodesWithText("⛶", useUnmergedTree = true).assertCountEquals(0)
        rule.onAllNodesWithText("⏻", useUnmergedTree = true).assertCountEquals(0)
    }

    /**
     * 录音键按**手机网页版**摆位：底栏 `PTT ｜ CQ · TUNE · REC`（对应 `ft710.css` 的
     * `.record-button`、`index.html` 的 `.ptt-side`），不在顶栏。
     * 单击直通开关、长按开列表——两者都必须可点，否则"录音打不开"。
     */
    @Test
    fun `rec key lives in the bottom bar beside PTT, CQ and TUNE`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()

        val rec = rule.onNodeWithTag("btnRec", useUnmergedTree = true)
        rec.assertExists()
        val cfg = rec.fetchSemanticsNode().config
        assertTrue("REC 必须可单击（开关录音）", cfg.contains(SemanticsActions.OnClick))
        assertTrue("REC 必须可长按（打开录音列表）", cfg.contains(SemanticsActions.OnLongClick))
        assertEquals("待机时键面是 REC", "REC", labelOf("btnRec"))

        // 摆位：必须落在底栏容器里，且在同一行（与 CQ / TUNE 的竖直中心一致）
        val density = rule.density.density
        val bar = rule.onNodeWithTag("secPtt").fetchSemanticsNode().boundsInRoot
        val recBox = rule.onNodeWithTag("btnRec", useUnmergedTree = true).fetchSemanticsNode().boundsInRoot
        assertTrue("REC 不在底栏内", recBox.top >= bar.top - 1f && recBox.bottom <= bar.bottom + 1f)
        // 底栏那个 TUNE（ATR 行也有一个同名键，所以按"在底栏内"筛）
        val tune =
            rule
                .onAllNodesWithText("TUNE", useUnmergedTree = true)
                .fetchSemanticsNodes()
                .map { it.boundsInRoot }
                .first { it.top >= bar.top - 1f }
        assertEquals(
            "REC 与 TUNE 不在同一行",
            (tune.top + tune.bottom) / 2f / density,
            (recBox.top + recBox.bottom) / 2f / density,
            2f,
        )
        assertTrue("REC 应该在 TUNE 右边（网页顺序 CQ · TUNE · REC）", recBox.left > tune.right - 1f)
        // PTT 仍是底栏最宽的一块（网页 `.ptt-button` 是 flex:1）
        val ptt =
            rule
                .onNodeWithTag("btnPtt", useUnmergedTree = true)
                .fetchSemanticsNode()
                .boundsInRoot
        assertTrue("PTT 应比 REC 宽（网页 .ptt-button 是 flex:1）", ptt.width > recBox.width)
        assertTrue("底栏内容不得溢出页宽", recBox.right <= bar.right + 1f)
    }

    /** 语音识别/测试用：取某个 testTag 节点里的按键文字（子节点，未合并树）。 */
    private fun labelOf(tag: String): String =
        rule
            .onNodeWithTag(tag, useUnmergedTree = true)
            .onChildren()
            .fetchSemanticsNodes()
            .mapNotNull { n ->
                n.config.getOrNull(SemanticsProperties.Text)?.joinToString("") { it.text }
            }.firstOrNull()
            .orEmpty()

    /** 断开状态下电源图标语义要翻过来（否则用户点下去不知道会发生什么）。 */
    @Test
    fun `power icon description flips when the user has disconnected`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        vm.disconnect() // 用户主动断开 → userOff=true，电源图标语义翻转成"连接电台"
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()
        rule.onNodeWithContentDescription("连接电台", useUnmergedTree = true).assertExists()
        rule.onAllNodesWithContentDescription("断开电台", useUnmergedTree = true).assertCountEquals(0)
    }

    /**
     * 录音中：底栏 REC 键面翻成 **STOP**（网页 `recordBtn.textContent = 'STOP'` + 红底），
     * 状态行同时给出已录时长——两处都不能丢（时长是安卓比网页多给的一项）。
     */
    @Test
    fun `recording state turns the bottom bar REC key into STOP and shows elapsed time`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope, recording = true)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()
        assertEquals("录音中键面应为 STOP", "STOP", labelOf("btnRec"))
        rule.onAllNodesWithText("REC", useUnmergedTree = true).assertCountEquals(0)
        // 时长 83.0s → "1:23"（fmtSeconds），显示在状态行
        rule.onNodeWithText("1:23", useUnmergedTree = true).assertExists()
        // 顶栏不再有录音图标的语义
        rule.onAllNodesWithContentDescription("录音", useUnmergedTree = true).assertCountEquals(0)
    }

    /**
     * 横屏（2026-10-22）结构 + 功能保全。
     *
     * 横屏不是"把竖屏压扁"，而是换了个摆法：主频显示屏 / S 表 / 瀑布 **同一行**，
     * 仪表 / 控制 / 调谐 / 记忆 **同一排**。这里量真实布局，盯三件事：
     *  ① 摆位真的是并排（不是回退成竖屏那一列）；
     *  ② 记忆格在横屏是 3×2（6×1 每格只剩 14dp，字会被省略号吃掉）；
     *  ③ 控件一个都不少（五键、五芯片、PTT/CQ/TUNE/REC、菜单/全屏/电源、⋯管理）。
     */
    @Test
    @Config(qualifiers = "w728dp-h360dp-xxhdpi")
    fun `landscape puts the instrument cluster in one row and the four cards side by side`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()
        val density = rule.density.density

        // ① 仪表行：主频在 S 表左边、S 表在瀑布左边，三者等高（显式高度，不靠 intrinsic）
        val freq = rule.onNodeWithTag("freqBezel", useUnmergedTree = true).fetchSemanticsNode().boundsInRoot
        val header = rule.onNodeWithTag("secHeader").fetchSemanticsNode().boundsInRoot
        val spectrum = rule.onNodeWithTag("secSpectrum").fetchSemanticsNode().boundsInRoot
        assertTrue("主频应贴在仪表行最左", kotlin.math.abs(freq.left - header.left) <= 1f)
        assertTrue("主频应在瀑布左边", freq.right <= spectrum.left)
        assertTrue("瀑布应占满仪表行右侧", kotlin.math.abs(spectrum.right - header.right) <= 1f)
        assertEquals("主频与瀑布必须等高", header.height, freq.height, 1f)
        assertEquals("瀑布与仪表行必须等高", header.height, spectrum.height, 1f)
        // 竖屏那条"频谱在仪表行下面"的摆法不能出现在横屏
        assertTrue("横屏不该再单独占一块频谱", spectrum.top >= header.top - 1f)

        // ② 四卡一排
        val cards =
            listOf("secMeters", "secControls", "secTuning", "secMemory")
                .map { rule.onNodeWithTag(it).fetchSemanticsNode().boundsInRoot }
        cards.zipWithNext().forEach { (a, b) ->
            assertEquals("卡片不在同一行", a.top, b.top, 1f)
            assertTrue("卡片没有左右排开", b.left >= a.right - 1f)
        }
        assertEquals("四张卡片不等高", cards[0].height, cards[3].height, 1f)

        // ③ 记忆格 3×2：前三格同一行，第四格落到下一行
        val cells =
            (0 until 6).map {
                rule.onNodeWithTag("memCell$it", useUnmergedTree = true).fetchSemanticsNode().boundsInRoot
            }
        (0..2).forEach { assertEquals("memCell$it 不在第一行", cells[0].top, cells[it].top, 1f) }
        (3..5).forEach { assertEquals("memCell$it 不在第二行", cells[3].top, cells[it].top, 1f) }
        assertTrue("第二行应在第一行下面", cells[3].top >= cells[0].bottom - 1f)
        assertTrue("横屏记忆格太窄", cells[0].width / density >= 30f)

        // ④ 功能保全（"功能不变"）：竖屏有的入口横屏一个都不能少
        rule.onNodeWithText("40m · USB", useUnmergedTree = true).assertExists()
        listOf("模式", "波段", "NR", "NB", "COMP").forEach {
            rule.onNodeWithText(it, useUnmergedTree = true).assertExists()
        }
        rule.onAllNodesWithText("TUNE", useUnmergedTree = true).assertCountEquals(2)
        rule.onNodeWithText("⋯", useUnmergedTree = true).assertExists()
        rule.onNodeWithTag("btnPtt", useUnmergedTree = true).assertExists()
        rule.onNodeWithTag("btnRec", useUnmergedTree = true).assertExists()
        listOf("设置", "全屏", "断开电台").forEach {
            rule.onNodeWithContentDescription(it, useUnmergedTree = true).assertExists()
        }
        // 主频读数照旧（fmtMhz 不变）
        rule.onNodeWithText("07.116.95", useUnmergedTree = true).assertExists()
        // 底栏仍横跨全宽、PTT 仍是最宽的一块
        val bar = rule.onNodeWithTag("secPtt").fetchSemanticsNode().boundsInRoot
        val ptt = rule.onNodeWithTag("btnPtt", useUnmergedTree = true).fetchSemanticsNode().boundsInRoot
        assertTrue("PTT 应是底栏最宽的一块", ptt.width > cells[0].width * 3)
        assertTrue(
            "底栏应横跨页宽",
            bar.width >= rule
                .onRoot()
                .fetchSemanticsNode()
                .boundsInRoot.width - 1f,
        )
    }

    /**
     * 主频必须在显示屏里**上下左右都居中**（用户 2026-10-07 要求）。
     *
     * 这是个真实的回归坑：`BoxWithConstraints` 的默认 `contentAlignment` 是 `TopStart`，
     * 而外面包的 `Box(Center)` 因为子项 `fillMaxSize` 而失效 —— 主频就这样贴了三版左上角，
     * build/lint/组合冒烟测试全绿，只有量坐标才看得出来。
     */
    @Test
    fun `the main frequency is centred inside its display bezel`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()

        val density = rule.density.density
        val bezel = rule.onNodeWithTag("freqBezel").fetchSemanticsNode().boundsInRoot
        val freq =
            rule
                .onNodeWithText("07.116.95", useUnmergedTree = true)
                .fetchSemanticsNode()
                .boundsInRoot

        val bezelCx = (bezel.left + bezel.right) / 2f / density
        val bezelCy = (bezel.top + bezel.bottom) / 2f / density
        val freqCx = (freq.left + freq.right) / 2f / density
        val freqCy = (freq.top + freq.bottom) / 2f / density

        assertTrue(
            "主频上下没居中：文字中心 ${"%.1f".format(freqCy)}dp vs 显示屏中心 ${"%.1f".format(bezelCy)}dp（差 ${"%.1f".format(freqCy - bezelCy)}dp）",
            kotlin.math.abs(freqCy - bezelCy) <= 2f,
        )
        assertTrue(
            "主频左右没居中：文字中心 ${"%.1f".format(freqCx)}dp vs 显示屏中心 ${"%.1f".format(bezelCx)}dp（差 ${"%.1f".format(freqCx - bezelCx)}dp）",
            kotlin.math.abs(freqCx - bezelCx) <= 2f,
        )
        // 主频必须真的落在显示屏内（居中不能把它推出边界）
        assertTrue("主频顶边超出显示屏", freq.top >= bezel.top - 1f)
        assertTrue("主频底边超出显示屏", freq.bottom <= bezel.bottom + 1f)
    }

    /** esp32-watch 布局守卫：顶部标题行（`SPECTRUM SCOPE` + span），RX/TX 两块共用。 */
    @Test
    fun `scope panel shows the watch-style header and span label`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()
        rule.onNodeWithText("SPECTRUM SCOPE", useUnmergedTree = true).assertExists()
        // fixture scope_span=6 → 100 kHz → watch 写法 "100K"
        rule.onNodeWithText("100K", useUnmergedTree = true).assertExists()
        // 发射面板不应在 RX 出现
        rule.onAllNodesWithText("TRANSMIT", useUnmergedTree = true).assertCountEquals(0)
    }

    /** 发射中 scope 区换成 watch 的 TX 面板（功率/SWR/ID/VD/ALC）。 */
    @Test
    fun `transmitting replaces the scope plot with the watch TX panel`() {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val vm = fixtureVm(scope, tx = true)
        rule.setContent {
            AppTheme { ProvideScreenMetrics { MainScreen(vm = vm, prefs = UiPrefs(), onOpenSettings = {}) } }
        }
        rule.waitForIdle()
        listOf("TRANSMIT", "POWER", "ALC 35", "ID 12.50 A   VD 13.8 V").forEach {
            rule.onNodeWithText(it, useUnmergedTree = true).assertExists()
        }
        // SWR 有三处：仪表卡、ATR 行、以及新加的 TX 面板
        rule.onAllNodesWithText("SWR", useUnmergedTree = true).assertCountEquals(3)
        rule.onNodeWithText("48.5", useUnmergedTree = true).assertExists()
        rule.onNodeWithText("1.40", useUnmergedTree = true).assertExists()
        // 标题行/标尺仍在，只替换了中间区域
        rule.onNodeWithText("SPECTRUM SCOPE", useUnmergedTree = true).assertExists()
    }
}
