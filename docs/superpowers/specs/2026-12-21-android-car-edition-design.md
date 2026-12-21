# 安卓车机版设计（MRRC 车机版）

- 日期：2026-12-21
- 基线：FT710Android v1.1.41（v1.1.42 起带车机版构建类型）
- 相关：`docs/superpowers/specs/2026-10-05-android-client-v1.1.0-parity-design.md`、
  `FT710Android/CLAUDE.md`、`docs/hardware-ptt-hytera.md`

## 1. 背景与目标

用户在 1280×720 安卓车机上使用现有手机版 App（横屏布局），主要痛点是：

- **A 看不清 / 点不准**：手机版的字号与按钮尺寸按手机 dp 设计，在车机 mdpi 大屏上
  元素小而密，开车时不敢碰；
- **B 上车太麻烦**：每次要手动开 App、点连接；现有 `ConnectionManager` 的 WS
  失败不会自动重连；
- **D 缺驾驶专属交互**：没有利用方向盘键、车机面板键/旋钮、外接蓝牙咪/按键。

用户的主要使用方式是 **C（在固定记忆频道间切换）+ E（看频谱/瀑布找信号）**。
明确不做：开机自启、替换桌面、强制沉浸 kiosk（只选 B、D 的自动化范围）。

目标：在**同一代码库**新增一个独立的「MRRC 车机版」构建，与手机版共存；主屏按
「驾驶仪表盘」布局重排（超大频率/大 S 表/6 个记忆大格/大频谱瀑布/超大 PTT），
自动登录+自动重连，物理按键可现场学习映射；手机版界面与发布流程不受影响。

## 2. 交付形态与构建

- 在 `FT710Android/app/build.gradle.kts` 增加 **`car` 构建类型**
  （不是 product flavor，避免改动 `assembleRelease` / `release.sh` 的产物路径）：
  - `initWith(release)`（签名、minify 同 release），`applicationIdSuffix = ".car"`，
    包名 `com.hamradio.ft710android.car`（与手机版共存）；
  - `BuildConfig.CAR_EDITION = true`（debug/release 为 false）；版本号与手机版共用
    `versionCode` / `versionName`。
- `app/src/car/res/values/strings.xml` 覆盖 `app_name = "MRRC 车机版"`。
- 构建命令：`./gradlew assembleCar` → `app/build/outputs/apk/car/app-car.apk`。
  （2026-12-21 发布时用户要求把它作为一个新 App 发到官网下载页：`release.sh --apk-only`
  同时构建/上传 `MRRC-Car-v<ver>-Android.apk` + 稳定别名 `MRRC-Car-Android.apk`；
  `publish-card.sh` 维护官网 en/zh 页的 `<!-- android-car-download -->` 标记块与 hero
  「车机版 APK」按钮；手机版下载链路不变。）
- 所有车机代码放 `src/main`，以 `BuildConfig.CAR_EDITION` 在入口分流，
  这样 debug 变体的 Robolectric 测试也能覆盖车机界面（`src/testDebug`）。
- `MainActivity`：`CAR_EDITION` 时锁 `SCREEN_ORIENTATION_SENSOR_LANDSCAPE`，
  `setContent` 走 `CarRootScreen`；其余生命周期（onStart/onStop/物理按键）沿用。

## 3. 主屏（方案 A：「驾驶仪表盘」）

基准屏 1280×720dp（mdpi 车机），全屏单页、**无滚动**。尺寸全部来自新的纯函数
`Data/CarMetrics.kt`：`scale = min(w / 1280, h / 720)`，所有高度/字号/内边距按比例
缩放并取整（1024×600、1920×720 等自动适配；`CarMetricsTest` 钉住关键尺寸与预算）。

```
┌──────────────────────────────────────────────────────────────┐
│ 14.270.00   20m·USB   RX        ● 已连接              [⚙]     │
├────────────────────────────┬─────────────────────────────────┤
│  S 表（大弧 + 大读数）      │   频谱迹线（大）                 │
│                            │ ─────────────────────────────── │
│  ┌───────┐┌───────┐┌──────┐│   瀑布（大、高对比、最新在上）    │
│  │14.270 ││ 7.050 ││13.630││                                 │
│  └───────┘└───────┘└──────┘│   （点频谱/瀑布直接 QSY）        │
│  ┌───────┐┌───────┐┌──────┐│                                 │
│  │ 5.050 ││ 3.850 ││15.550││                                 │
│  └───────┘└───────┘└──────┘│                                 │
│ [AF−] ▬▬▬▬▬▬▬ [AF+]         │ [ CQ ] [ TUNE ] [    PTT    ]   │
└────────────────────────────┴─────────────────────────────────┘
```

- **顶栏**：超大频率（`fmtMhz` 显示，点击打开大号数字键盘 `CarFreqDialog`，
  解析复用 `FreqInput.parse`）｜波段·模式·RX/TX + 连接状态/重连提示｜录音/只读标记｜
  右上大 `⚙`（点击进 `CarMenu`）。
- **左栏（约 42%）**：
  - 大 S 表：复用 `SMeter` 的纯数学（刻度/弧线/标签锚点），新画大号 `CarSmeterCanvas`；
  - 记忆格 3×2：每格巨大、只显示频率（空位 `M1`…`M6`）；单击 `vm.recallMemory(i)`，
    长按打开 `CarMemoryDialog`（保存当前 `/` 清除此格 / 关闭）；
  - AF 音量行：大 `−` / 大滑块 / 大 `+`；松手提交，沿用 `settings.putAfVol` →
    `vm.setAfVol`（本地播放音量）。
- **右栏（约 58%）**：
  - 大频谱+瀑布：复用 `WaterfallCanvas` / `ScopeLevels` / `ScopeLevels` 管线
    （增量环、draw lambda 捕获 rows/fft、后台暂停、带宽档全部不变），
    仅把标题/标尺/行高/字号按 `CarMetrics` 放大；点按 QSY 沿用 `vm.qsy(fraction)`；
    TX 时显示大号 TX 面板（POWER/SWR/ID/VD/ALC + 秒数）。
  - 底部行动行：`[CQ] [TUNE] [超大 PTT]`。PTT 复用同一个 `PTTManager` 与
    `PTTButton` 的按住/松手逻辑（给 `PTTButton` 增加可选字号参数，手机默认值不变），
    只读登录时隐藏发射区。
- 主屏不出现：仪表卡、VFO/SPLIT/滤波/步进/模式/ATT/PRE/NR/NB 等小按钮、记忆管理 `⋯`
  （全部进 `⚙` 菜单）。错误/提示（`vm.error` / `vm.notice`）与「只读」「无声」
  以大字显示在主屏顶部或横幅，可见不静默。

## 4. `⚙` 菜单（次要功能）

满屏可滚动的大按钮/大行（同样走 `CarMetrics` 字号），命令全部复用现有 VM 方法：

- 模式（列表来自 `vm.modes`，`vm.setMode`）、波段（`vm.bands`，`vm.sendSet("freq", b.defaultFreq)`）；
- 步进（10/100/1k/10k，写 `settings.putCarStepHz`；`CarMetrics` 外共享给硬件键）；
- 滤波宽度（显示 `fmtFilter(state.filterHz)`，点击 `vm.cycleFilter()`）；
- 天调 ATU（`caps.hasAtu`，`vm.sendSet("tuner", …)`）、ATT/PRE 循环（`att`/`preamp`）；
- NR/NB/AN/COMP 开关（按 `caps` 门控）；
- RF 功率（`vm.setRfPower`）、麦克风增益（`caps.hasMicGain`，`vm.setMicGain` + `settings.putMicGain`）；
- 频谱：SPAN（`caps.spans` → `vm.setScopeSpan`）、SPD（`caps.speeds` → `vm.setScopeSpeed`）、
  流量档（`SpectrumTiers.NAMES` → `settings.putScopeProfile`，由根 `LaunchedEffect` 推给 VM）；
- 录音：启停（`vm.startRecording/stopRecording`，`recording.available` 门控）；
- ATR 调谐（`atr1000Enabled` 时 `vm.atrTune()`）；
- **按键映射**（见 §6）、**完整设置**（复用现有 `SettingsScreen`；
  车机版隐藏单键 `HardwarePttSection`，由新的多键映射替代）、
  **断开连接**（`vm.disconnect()` 并停自动重连）、**返回驾驶主屏**。

## 5. 自动登录与自动重连（B + D）

- 启动：读 `SettingsStore` 保存的 host/port/加密密码。
  - 有密码 → 直接进入 `CarRootScreen` 的连接页状态并自动 `vm.connect`，
    成功后进主屏；**不显示登录表单**。
  - 无密码 / 首次使用 / 用户点「修改服务器」→ 车机版大字号登录表单
    （预填保存值，`AuthResult` 401/429/网络错误大字提示）。
- 自动重连策略（纯函数 `App/CarRetryPolicy.kt`）：
  - 连续网络失败的重试延迟：1s → 2s → 4s → 8s → 15s → 30s（之后保持 30s）；
  - `401`（密码错误）/ `429`（限流）**停止自动重试**，显示错误与「修改服务器/密码」；
  - 连接成功即重置退避；主屏中 `vm.connected` 变 false（含任一必需通道断开）
    在短暂宽限（约 1s）后自动重试；
  - 每次重试前调用 `vm.onPttRelease()` 强制松开 PTT；重调用 `vm.connect(host, port, pw)`
    重新登录拿新 token（覆盖过期 token），成功后四路重连、恢复频谱；
  - App 回前台（`ON_START`，含车机息屏唤醒）若未连接则立即触发一次重试并重置退避；
  - 手动「断开连接」/ 退出登录后停止自动重连，显示带大「连接」按钮的连接页，
    按下后重新进入自动连接流程。
- 连接判据继续走现有 `ConnectionManager.requiredChannels`（包含后台暂停频谱的规则）；
  频谱暂停沿用 `onAppForeground`。权限申请（`RECORD_AUDIO`、13+ 通知）登录成功后沿用
  现有 `RootScreen` 流程；缺麦克风权限时主屏大字提示。

## 6. 物理按键映射（方向盘 / 面板键 / 蓝牙咪）

- 新纯逻辑 `PTT/CarKeys.kt`：
  - `enum CarKeyAction`：`PttHold`、`PttToggle`、`MemPrev`、`MemNext`、`StepUp`、
    `StepDown`、`BandNext`、`ModeNext`；
  - `data class CarKeyBinding(keyCode, scanCode, action)` + JSON 编解码
    （`CarKeyMap.parse/toJson`，非法项忽略）；
  - 无状态辅助：`nextMemoryIndex(mem, currentFreq, direction)`（当前频率匹配不到时
    取第一个/最后一个非空格）、`cycleBandFreq(bands, currentBand)`、`cycleMode(modes, current)`；
  - 键位匹配按 `keyCode`（`scanCode` 仅展示）；同一键重新学习即覆盖。
- 复用 `HardwarePttRouter` + `PttAccessibilityService`（后台/息屏仍可收发）：
  - Router 新增车机绑定表与动作分发 `(CarKeyAction, Boolean /*down*/) -> Unit`；
    保持原有单键 PTT 逻辑给手机版不变；
  - 铁律沿用：学习模式绝不触发任何动作；`repeatCount > 0` 忽略；`down` 集合对
    Activity 与无障碍两条路径去重；`PttHold` 的 up 才释放；`reset()`（服务中断/销毁）
    对仍按住的 `PttHold` 键补发释放；学习忽略 HOME/BACK/APP_SWITCH，
    车机学习额外忽略音量键（音量键保留给系统媒体音量，不提供映射）；
  - 取消学习在页面退出/ON_STOP 时执行（避免在别的 App 里继续吞键）。
- `ServiceLocator` 收集 `settings.carKeys` / `settings.carStepHz` 配置 router；
  动作执行：
  - PTT 按住/切换 → `vm.onPttGesture()/vm.onPttRelease()`（切换看 `vm.pttManager?.isTX`）；
  - 记忆上/下一格 → `nextMemoryIndex` → `vm.recallMemory`；
  - 步进 ± → `vm.setFrequencyStep(±carStepHz)`；
  - 波段循环 → `cycleBandFreq` → `vm.sendSet("freq", hz)`；
  - 模式循环 → `cycleMode` → `vm.setMode(mode)`。
- 「按键映射」页（在 `CarMenu` 内）：已绑定列表（键名/键码 + 动作 + 删除）；
  「＋ 添加按键」→ 按提示按一下实体键（`HardwarePtt.learn(ignoreVolume = true)`，
  收集 `HardwarePtt.learned`）→ 从大按钮列表选动作 → `settings.putCarKeys` 落盘。
  未启用无障碍服务时提示前台可用 + 提供跳转系统无障碍设置按钮。

## 7. 复用与改动边界

新增文件（均在 `FT710Android/app/src/main/java/com/hamradio/ft710android/`）：

| 文件 | 职责 |
| --- | --- |
| `Data/CarMetrics.kt` | 车机尺寸模型（纯算术，JVM 可测） |
| `PTT/CarKeys.kt` | 按键绑定模型、JSON、循环辅助（纯 Kotlin） |
| `App/CarRetryPolicy.kt` | 重连退避/停止条件（纯 Kotlin） |
| `App/CarRootScreen.kt` | 车机根：自动登录/重连、连接页、权限、路由（主屏/菜单/完整设置） |
| `UI/CarMainScreen.kt` | 驾驶仪表盘主屏（含 `CarSmeterCanvas`、记忆格、AF 行） |
| `UI/CarDialogs.kt` | 频率数字键盘、记忆格操作、大号列表选择、按键学习/选择动作 |
| `UI/CarMenu.kt` | `⚙` 菜单与按键映射页 |

改动现有文件（尽量小、保持手机版行为不变）：

- `app/build.gradle.kts`：`car` 构建类型、`CAR_EDITION` 字段、版本号；
- `app/src/car/res/values/strings.xml`：车机版应用名；
- `App/MainActivity.kt`：`CAR_EDITION` 分流到 `CarRootScreen` 并锁横屏；
- `PTT/HardwarePtt.kt`：Router 增加车机绑定表/动作分发/车机学习忽略音量；
- `Data/SettingsStore.kt`、`UI/UiPrefs.kt`：新增 `carKeys`、`carStepHz` 偏好；
- `App/ServiceLocator.kt`：收集车机偏好并绑定车机动作到 router；
- `UI/PTTButton.kt`：增加可选字号参数（默认值保持手机版不变）；
- `UI/SettingsScreen.kt`：`CAR_EDITION` 时隐藏 `HardwarePttSection`；
- `FT710Android/CHANGELOG.md`、`FT710Android/CLAUDE.md`、`BUILD_GUIDE.md`：记录车机版。

不改：服务端任何协议/代码、`release.sh`、下载卡脚本、现有手机版 UI 布局、音频/频谱/PTT 核心算法。

## 8. 错误与安全

- 连接失败/401/429/网络超时：连接页或主屏大字状态 + 明确按钮（重试/修改）；
- RX 无声/只读/麦克风权限缺失/`vm.error`/`vm.notice`：主屏大字可见；
- PTT 安全链一字不改：`PTTButton` 手势 `finally` 释放；`MainActivity.onStop` 强制释放
  （配置变更除外）；看门狗、`txhb`、强制释放仍由 `PTTManager` 负责；
  重连前额外 `vm.onPttRelease()`；硬件键学习期间绝不发射；服务中断/销毁补释放；
- 车机主屏只有固定 `BoxWithConstraints` 根 + 固定行/列（不用 `IntrinsicSize`），
  不出现未捕获异常；文字全部显式给色（`MrrcColors` / `MrrcSurfaces`）。
- `Strong skipping`：任何读 `vm.state` 的 car composable 必须读 `vm.version.collectAsState()`
  并用 `remember(version) { vm.state }`（与手机版一致，`UiLayoutSafetyTest` 守卫的同类风险）。

## 9. 测试与验收

- JVM 单测：
  - `CarMetricsTest`：1280×720 / 1024×600 / 1920×720 的缩放、频率/记忆字号、左右栏宽度、
    行高合计不超过屏高、触控目标下限；
  - `CarRetryPolicyTest`：退避序列/封顶/重置、401/429 不自动重试；
  - `CarKeysTest`：JSON round-trip/非法忽略、`nextMemoryIndex` 各类输入、
    `cycleBandFreq`/`cycleMode`；
  - `HardwarePttRouterTest` 增补：车机动作分发、按住释放、双路径去重、autorepeat 忽略、
    学习不触发、reset 补释放、音量键保留系统。
- Robolectric Compose（`src/testDebug`）：
  - `CarMainScreenTest`（`@Config(qualifiers = "w1280dp-h720dp-mdpi")`）：
    主屏可组合/布局；频率、6 个记忆格、CQ、TUNE、PTT、`⚙` 存在；触摸目标尺寸下限；
    无越界/无裁切（读语义节点 bounds）；只读模式隐藏发射区；长按记忆格弹出操作框；
  - `CarKeyMap`/`CarMenu` 冒烟：菜单可滚动组合、返回主屏。
- 全量门槛：`./gradlew test assembleDebug lintDebug assembleCar` 全绿（含现有手机版测试、
  `UiLayoutSafetyTest` 源码守卫、`ScreenFitTest` 等）；手机版 `assembleRelease` 路径不变。
- 真机验收清单（车机 1280×720）：
  1. 冷启动零点击自动登录连上（预存地址/密码），断网重连/息屏唤醒后自动恢复；
  2. 主屏一屏可读：频率、S 表、6 记忆大格、频谱/瀑布、超大 PTT；
  3. 单击记忆格回放、长按保存/清除；点瀑布/迹线 QSY；
  4. 超大 PTT 按住发射/松手回 RX；只读会话隐藏发射；
  5. 按键映射：学习方向盘/面板/蓝牙键 → PTT 按住、上一/下一记忆、步进±、波段/模式；
     后台/息屏按键仍有效；音量键仍调系统音量；
  6. `⚙` 菜单各项（模式/波段/步进/滤波/功率/ATR/录音/完整设置）生效；
  7. TX 时频谱区显示 TX 面板；断开后大字提示连自动重连。

## 10. 范围之外（本版不做）

- 开机自启 / 替换桌面 / 强制沉浸 kiosk；
- 语音助手/语音播报、日/夜主题自动切换、独立配色方案；
- 任何服务端协议或 Web/桌面端改动；
- 手机版界面重排与手机版发布流程改动。
