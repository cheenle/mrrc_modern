# 安卓车机版实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 在 FT710Android 同一工程内新增独立的「MRRC 车机版」构建类型，提供 1280×720 驾驶仪表盘主屏、自动登录/自动重连与可学习的物理按键映射，手机版行为不变。

**架构：** 新增 `car` 构建类型（`BuildConfig.CAR_EDITION`、包名 `.car`）；车机界面全部放在 `src/main`，由 `MainActivity` 按 `CAR_EDITION` 分流到 `CarRootScreen`。纯逻辑（`CarMetrics`、`CarKeys`、`CarRetryPolicy`）JVM 单测；界面用 Robolectric Compose 冒烟；复用 `MainViewModel`、`ConnectionManager`、`PTTManager`、`WaterfallCanvas`、`SMeter`、`FreqInput`、`SettingsStore`。

**技术栈：** Kotlin + Jetpack Compose + Material3，OkHttp WebSocket，Gradle 8（JDK 17，compileSdk 35），Robolectric。

**设计：** `docs/superpowers/specs/2026-12-21-android-car-edition-design.md`

---

## 文件结构

- 新增：
  - `FT710Android/app/src/car/res/values/strings.xml` — 车机版 app_name
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/Data/CarMetrics.kt` — 纯尺寸模型
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/PTT/CarKeys.kt` — 按键绑定模型/辅助
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/App/CarRetryPolicy.kt` — 退避策略
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/App/CarRootScreen.kt` — 车机根与连接页
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/UI/CarMainScreen.kt` — 驾驶仪表盘
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/UI/CarDialogs.kt` — 车机大号对话框/键盘
  - `FT710Android/app/src/main/java/com/hamradio/ft710android/UI/CarMenu.kt` — ⚙ 菜单/按键映射
  - 测试：`Data/CarMetricsTest.kt`、`App/CarRetryPolicyTest.kt`、`PTT/CarKeysTest.kt`（`src/test`），
    `UI/CarMainScreenTest.kt`（`src/testDebug`）
- 修改：`app/build.gradle.kts`、`MainActivity.kt`、`PTT/HardwarePtt.kt`、`Data/SettingsStore.kt`、
  `UI/UiPrefs.kt`、`App/ServiceLocator.kt`、`UI/PTTButton.kt`、`UI/SettingsScreen.kt`、
  `CHANGELOG.md`、`CLAUDE.md`、`BUILD_GUIDE.md`

## 任务 1：构建类型 + `CarMetrics`（纯逻辑，TDD）

**文件：** 修改 `app/build.gradle.kts`；创建 `app/src/car/res/values/strings.xml`、`Data/CarMetrics.kt`、`Data/CarMetricsTest.kt`

- [ ] 写 `CarMetricsTest`：1280×720 / 1024×600 / 1920×720 的 `scale`、左右栏宽、顶栏/底部 PTT 行高、
      6 格记忆格宽高、频率/记忆字号、全屏高度预算 ≤ 屏高、触控目标 ≥ 64dp（基准 1280×720）。
- [ ] 运行 `testDebugUnitTest --tests "*CarMetricsTest*"` 确认失败（类不存在）。
- [ ] 在 `build.gradle.kts`：`debug`/`release` 设 `CAR_EDITION=false`，新增
      `create("car") { initWith(release); applicationIdSuffix = ".car"; signingConfig = release.signingConfig； CAR_EDITION=true }`；
      添加 `src/car/res/values/strings.xml` 的 `app_name`；同步提升 `versionCode/versionName`。
- [ ] 实现 `CarMetrics`（`scale = min(w/1280f, h/720f)`，派生 `pagePad/gap/topRowHeight/
      freqFontSize/leftPaneWidth/memCellWidth/memCellHeight/memFontSize/smeterHeight/
      scopeRowHeight/scopeChrome/pttRowHeight/auxButtonSize/gearSize/afRowHeight` 等），使其满足测试。
- [ ] 跑 `./gradlew testDebugUnitTest --tests "*CarMetricsTest*"` 通过。
- [ ] Commit。

## 任务 2：按键绑定纯逻辑 + `HardwarePttRouter` 扩展 + `SettingsStore` 偏好（TDD）

**文件：** 创建 `PTT/CarKeys.kt`、`PTT/CarKeysTest.kt`；修改 `PTT/HardwarePtt.kt`、
`PTT/HardwarePttRouterTest.kt`、`Data/SettingsStore.kt`、`App/ServiceLocator.kt`

- [ ] 写 `CarKeysTest`：JSON round-trip/未知值忽略、`nextMemoryIndex`（匹配当前频率/未匹配/空槽/方向）、
      `cycleBandFreq`、`cycleMode`。
- [ ] 写 `HardwarePttRouterTest` 新车机用例：绑定键按下分发一次、双路径 down 去重、
      autorepeat 忽略、`PttHold` 松手释放、`PttToggle` 只在 down 切换、学习时（含 ignoreVolume）
      不触发且音量键不被捕获、`reset` 对仍按住的 `PttHold` 补释放、音量键行为不变。
- [ ] 运行确认新测试失败。
- [ ] 实现 `CarKeyAction/CarKeyBinding/CarKeyMap/nextMemoryIndex/cycleBandFreq/cycleMode`；
      `HardwarePttRouter` 增加车机绑定与 `carDispatch`（保持原单键 PTT 逻辑不变）；`HardwarePtt`
      增加 `bindCar`/`configureCarKeys`/`learn(ignoreVolume)`；`SettingsStore` 增加
      `carKeys`/`putCarKeys`、`carStepHz`/`putCarStepHz`；`ServiceLocator` 收集并绑定动作。
- [ ] 跑 `./gradlew testDebugUnitTest --tests "*CarKeysTest*" --tests "*HardwarePttRouterTest*"` 通过。
- [ ] Commit。

## 任务 3：自动重连策略 + 车机根/连接页（TDD）

**文件：** 创建 `App/CarRetryPolicy.kt`、`App/CarRetryPolicyTest.kt`、`App/CarRootScreen.kt`；
修改 `App/MainActivity.kt`

- [ ] 写 `CarRetryPolicyTest`：退避序列 1/2/4/8/15/30s 封顶、reset、`shouldAutoRetry(401/429)=false`。
- [ ] 运行确认失败 → 实现 `CarRetryPolicy` → 通过。
- [ ] `MainActivity`：`BuildConfig.CAR_EDITION` 时锁横屏并 `CarRootScreen`；否则保持现有 `RootScreen`。
- [ ] 实现 `CarRootScreen`：
      - 读 `SettingsStore` 的 host/port/password（`LoginCredentials` 接口），有凭据自动 `vm.connect`；
      - 自动重试循环（遵守 `CarRetryPolicy`；401/429 停止并显示修改入口；成功重置；前台 ON_START 立即重试；
        每次重试前 `vm.onPttRelease()`；手动断开停止）；
      - 大字号连接页/登录页（`vm.connect(host, port, password)`、错误提示）；
      - 权限申请（`RECORD_AUDIO`、`POST_NOTIFICATIONS`）与 `AppSetup`；
      - 路由：主屏 `CarMainScreen`、菜单 `CarMenu`、完整设置 `SettingsScreen`（先占位/可编译）。
- [ ] 编译 `./gradlew compileDebugKotlin` 通过。
- [ ] Commit。

## 任务 4：驾驶仪表盘主屏 + 车机对话框（TDD 冒烟）

**文件：** 创建 `UI/CarMainScreen.kt`、`UI/CarDialogs.kt`、`src/testDebug/.../UI/CarMainScreenTest.kt`；
修改 `UI/PTTButton.kt`

- [ ] `PTTButton` 增加可选 `fontSize`/`txFontSize` 参数（默认保持 22/23sp 不变）。
- [ ] 写 Robolectric `CarMainScreenTest`（`w1280dp-h720dp-mdpi`，`@Config(application = Application::class)`）：
      主屏组合/布局成功；频率、6 记忆格、CQ、TUNE、PTT、gear 存在；关键 bounds 不越界；
      记忆长按对话框出现；只读模式隐藏 PTT/CQ/TUNE。
- [ ] 运行确认失败。
- [ ] 实现 `CarMainScreen`：顶栏（频率→`CarFreqDialog`、状态、gear）、左栏（`CarSmeterCanvas`、
      3×2 记忆格单击回放/长按 `CarMemoryDialog`、AF 行）、右栏（`CarScopePanel` 复用
      `WaterfallCanvas` + 大号标尺/TX 面板、底部 `[CQ][TUNE][PTTButton]`）。
- [ ] 实现 `CarDialogs`：`CarFreqDialog`（数字键盘 + `FreqInput.parse`）、`CarMemoryDialog`、
      `CarListPickerDialog`。
- [ ] 跑 `CarMainScreenTest` 通过。
- [ ] Commit。

## 任务 5：⚙ 菜单 + 按键映射页 + 完整设置接线

**文件：** 创建 `UI/CarMenu.kt`；修改 `UI/SettingsScreen.kt`、`App/CarRootScreen.kt`、`UI/CarMainScreenTest.kt`

- [ ] `CarMenu`：大按钮菜单（模式/波段/步进/滤波/ATT/PRE/ATU/NR/NB/AN/COMP/RF PWR/Mic Gain/
      频谱 SPAN/SPD/流量档/录音/ATR 调谐/按键映射/完整设置/断开/返回）；全部调用现有 VM/偏好。
- [ ] `CarKeysScreen`：绑定列表 + 删除 + 添加（`HardwarePtt.learn(ignoreVolume = true)` →
      选动作 → `settings.putCarKeys`）；ON_STOP/退出时 `cancelLearn()`；无障碍未启用提示 + 跳转按钮。
- [ ] `SettingsScreen`：`CAR_EDITION` 时隐藏 `HardwarePttSection`。
- [ ] `CarRootScreen` 接线：菜单/完整设置/断开/登录成功后的 `LaunchedEffect(prefs.spectrumProfile)`
      → `vm.setSpectrumProfile`。
- [ ] 补一个 Robolectric 冒烟测试：`CarMenu` 在 1280×720 可组合、点「返回驾驶主屏」回调触发。
- [ ] 跑相关测试通过；Commit。

## 任务 6：全量验证 + 文档

- [ ] 版本号 `1.1.42` / `versionCode 45`；`CHANGELOG.md` 顶部条目（中文：症状/功能→实现→验证）。
- [ ] 更新 `CLAUDE.md`（车机版小节：构建命令、入口、文件、约束）与 `BUILD_GUIDE.md`（`assembleCar`）。
- [ ] 运行：`./gradlew test assembleDebug lintDebug assembleCar` 全绿（以及可选的 `lintCar`）。
- [ ] 运行 `python3 .agents/skills/sdd-guardian/harness/sdd_context.py check --staged`；
      `git status` 确认只提交本任务相关文件；逐任务 Commit。
- [ ] 交付报告：APK 路径、验证结果、真机验收清单。

## 自检

- 规格覆盖：§1 形态→任务1；§2 主屏→任务4；§3 菜单→任务5；§4 自动登录重连→任务3；
  §5 按键→任务2/5；§6 边界→全部；§7 错误安全→任务3/4/5；§8 测试→各任务；§9 非目标→未触碰。
- 无占位符；类型/方法名以实现任务为准（`CarKeyBinding`、`CarKeyMap`、`CarMetrics`、`CarRetryPolicy`）。
