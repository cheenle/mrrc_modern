# FT710Android Changelog

App 版本独立于服务端版本；全功能需服务端 ≥ v1.22（txhb 闸门），更低版本自动降级。

## [1.1.49] — 2026-12-26

### 🔧 修安卓/车机版「能按 PTT、无功率」：`/WSaudioTX` 掉线自动重连 + 缺通道拒绝静默载波

**症状（BG2HCO，Android 680 + 荣耀手机，手机版与车机版）**
- 按 PTT 电台能键控（TX 状态亮），但没有功率；同一时间网页版发射正常。
- 盒子日志（2026-12-26 09:01–09:06）显示 `TX session: frames=0 fed=0 written=0 peak=0%`，且这些 PTT 期间 `/WSradio`、`/WSaudioRX` 已连接、**`/WSaudioTX` 没有连接**；另一次音频电平调整期间（10:45）出现两路 Audio TX 都在线但按键仍 0 帧。

**根因**
1. 固定 IP/弱网下四路独立 WebSocket 的新建 TCP 很容易单路超时（实测 30–80% 新连接超时）；网页版 `MRRCP2P` 有逐路 fallback + 重连，Android `ConnectionManager` 失败后不重试，`/WSaudioTX` 一旦没连上就永久缺失。
2. `PTTManager` 只要求 `/WSradio` 在线就受理按键，缺 `/WSaudioTX` 时仍会键控出静默载波 → SSB 无功率 / FM 静默载波。
3. `TxAudioCapture.probe()` 用阻塞 `AudioRecord.read()`；设备上音频源打开却不吐数据时会卡死协程、绕过 700ms 探测超时，同样表现为一帧不发且没有错误提示。

**修复**
- `ConnectionManager`：核心四路（`/WSradio` `/WSaudioRX` `/WSaudioTX` `/WSspectrum`）各自失败后按 500ms→1s→2s→4s→5s 退避重连；新增连接代际 `connectionEpoch` 与每路 `channelSeq`，旧 socket 的迟到回调不会污染新连接；主动 `close()`（`WebSocketConnection.closedByUs`）不再触发失败回调；只读 4003、后台频谱暂停、可选 ATR 不参与重连。
- `PTTManager`：按键前检查 `isAudioTxConnected`；缺失时通过 `onRejected` 在界面提示「语音上行通道未连接，正在重连…」并拒绝键控（`ServiceLocator` 接到 `vm.showError`），不再发射静默载波。新增 `ConnectionManager.isAudioTxConnected`。
- `TxAudioCapture.probe()`：改用 `AudioRecord.READ_NON_BLOCKING`，让 700ms 候选探测和错误回调真正生效。

**验证**
- 新增 `ConnectionManagerReconnectTest`：MockWebServer 让 `/WSaudioTX` 首次升级返回 503，断言自动重试后四路齐全；新增 `PTTManagerTest` 无语音通道拒绝按键并给出提示。
- `./gradlew test lintDebug lintCar assembleRelease assembleCar` 全绿（手机版与车机版同版本号 1.1.49 / versionCode 52）。

## [1.1.48] — 2026-12-25

### 🎛 Instrument Blue：S 表双刻度 + 频谱 panadapter（借鉴 710 Console）

**界面**
- Web 主控制页换肤为 Instrument Blue（`static/ft710.css` / `index.html` / `ft710_ui.js` / `manifest.json`）：近黑底 `#030304`、冷蓝 `#3d8bff`、红 `#e8392e`，圆角收紧，频率数字冷蓝；只换颜色与字体栈，DOM/结构不变（`ft710.css?v=30`、`ft710_ui.js?v=61`、`sw.js mrrc-v74`）。
- Android S 表改为**弧表 + 双刻度**：上弧 S 刻度（白/红双段），下弧 PO 刻度（按机型额定功率自适应：100 W → 0/10/25/50/100，20 W → 0/2/5/10/20，200 W → 0/20/50/100/200）；RX 指针指 S，TX/TUNE 指针切到 PO；读数区 RX = S 值 + dB，TX = SWR（>3 红 / >2 黄）+ 瓦数；指针红色细线、非激活刻度压暗、近黑底。
- Android 频谱改为 710 Console 式 **panadapter**：左侧相对 dB 轴（0/-20/-40/-60 标签 + 每 10 dB 水平网格线，**相对 dB 不是 dBm**）、底部五点频率轴（左/25%/VFO/75%/右）、25/50/75% 竖向网格、中心 10dp 调谐光标带、亮蓝迹线 + 蓝色渐变填充、迹线与瀑布一体无间隙；发射时 panadapter 保持可见（冻结），顶部叠半透明 TX 信息条（TX 秒数 / PO / SWR / ALC / ID / VD）。瀑布环形位图增量绘制、Jet 64 级与自适应归一化不变。
- 服务端 `RadioCapabilities` 新增 `power_max_w`（FT-710 100、IC-705 10、IC-7760 200、G90 20、G7250 100、FTDX101MP 200，其余 100），供 S 表 PO 刻度自适应；老客户端忽略、老服务端回退 100。

**验证**：Web 相关 377 项测试；Android `./gradlew test assembleDebug lintDebug assembleCar` 全绿（含 `ScopeRenderTest`、`ScreenshotTest` 重出 `app/build/screenshots/`）；服务端 `tests/test_power_max_capability.py` 8 项。规格 `docs/superpowers/specs/2026-12-25-instrument-blue-ui-design.md`。

## [1.1.47] — 2026-12-22

### 🚀 P2P 直连：登录后优先直连盒子，失败自动回落入口

**功能**
- 新增 `P2PDiscovery`：登录后带 Bearer 请求 `/api/p2p`，解析 Hub 已验证的直连 URL（仅接受 `https://` 且不同于入口），3 秒探测 `/api/health` 探活。
- `ConnectionManager.startWithP2P`：探活通过后把全部 WebSocket 切到直连，直连握手用 `Authorization: Bearer` 请求头（令牌不进 URL）；4 秒内未全部连上自动回落入口并进入 60 秒冷却；该会话重连时重新走发现。
- 诊断行新增 `P2P:relay` / `P2P:direct:https://…` / `P2P:… (fallback)`，现场可一眼确认走的是直连还是中转。
- 老服务端没有 `/api/p2p`（404 / 失败）时完全按旧行为走入口；手机版与车机版共用同一实现。

**验证**：`./gradlew test lintDebug lintCar assembleRelease assembleCar` 全绿；新增 `P2PDiscoveryTest` 4 项与 `ConnectionManagerTest` P2P 用例。

## [1.1.46] — 2026-12-21

### 🎛 手机版物理按键升级为车机版同款「多键映射」

**功能**
- 设置 →「硬件 PTT / 物理按键」→「按键映射」：可现场学习**音量键、侧键、蓝牙手咪**，
  每个键独立选动作 —— PTT 按住说话 / PTT 点击切换、上一/下一记忆频道、步进 ±、下一波段、
  下一模式（与车机版共用 `CarKeyAction` / `SettingsStore.carKeys` / `carStepHz` 与
  `ServiceLocator` 的硬件按键动作分发；音量键不再只能单键 PTT）。
- 手机端映射页 `HardwarePttKeysOverlay`（全屏页内浮层）：动作+键名列表、删除、步进切换
  （10/100/1k/10k Hz）、「＋ 添加按键」→ 页内学习浮层 `HardwarePttLearnOverlay` → 选动作落盘；
  系统热键警告 +「重新学习」；整页期间 `HardwarePtt.setKeyCapture(true)` 吞掉非导航键
  （不改音量/不漏给系统），退后台/离开释放。
- **旧单键「硬件 PTT」自动迁移**：启动时把 `hwPttEnabled && keyCode != 0` 的旧配置转为
  映射表里的 `PttHold` / `PttToggle` 并停用旧单键路由（`CarKeyActions.migrateLegacySingleKey`），
  老用户不丢已学的键。
- 设置卡片改为：映射数量/入口、无障碍状态、旧「按下时唤醒并切到前台」开关（对所有映射键生效）、
  支持说明；学习/选动作都在同一 Activity 窗口内完成（AlertDialog 独立窗口收不到物理键），
  前台按键由 `MainActivity.dispatchKeyEvent` 先交给 `HardwarePtt.router`。

**验证**：`./gradlew test lintDebug lintCar assembleDebug assembleRelease assembleCar` 全绿
（新增 `HardwarePttKeysOverlayTest`、`CarKeysTest` 迁移用例）。

## [1.1.45] — 2026-12-21

### ⌨️ 前台硬件按键改在 `Activity.dispatchKeyEvent` 先过 Router

**修法**：`MainActivity` 不再只在 `onKeyDown/onKeyUp` 接物理键，而是在 `dispatchKeyEvent`
（视图树/Compose 焦点之前）先交给 `HardwarePtt.router`：学习捕获、吞键（`setKeyCapture`）、
物理 PTT 映射全部优先；只有 Router 不认的键才交回 `super.dispatchKeyEvent`。
彻底避免音量键 / PDC680 侧键被焦点节点先消费、或学习页按钮有焦点时被物理确认键误触。
`@SuppressLint("RestrictedApi")` 带原因注释（androidx.core 的 `ComponentActivity.dispatchKeyEvent`
标了 RestrictTo，但它是 Android 标准按键分发入口）。

## [1.1.44] — 2026-12-21

### 🚗 真机客户反馈修复（长城炮车机 / 手机音量键 / PDC680）

**症状**
- 手机端「硬件 PTT」无法学习音量键，也没有别的键可学；PDC680 侧键全学不到，只有大 PTT
  上方那颗键会让「键码 300」和「确定」按钮快速闪现，手快才偶尔绑上，之后能键控但无功率。
- 车机版在长城炮上把方向盘音量 ± / 上一首下一首设为 PTT：能键控、显示发射状态，但无功率输出；
  PDC680 车机版用 PTT 下方侧键则正常有功率。

**根因 / 修法**
1. **学习框是 AlertDialog 独立窗口**：物理键事件到不了 `MainActivity.onKeyDown`（车机版用页内浮层
   所以正常）→ 手机端改为 `HardwarePttLearnOverlay` 页内浮层（盖在 SettingsScreen 上，同一
   Activity 窗口）；打开期间 `HardwarePtt.setKeyCapture(true)` 吞掉所有非导航键（音量键不再
   同时改系统音量、捕获后多余键不再漏给系统），ON_STOP/离开立即释放。
2. **PDC680 键 300 闪烁 / 学不稳**：300 是 `FEATURED_APP_4` 类系统热键，原来经 Dialog 窗口
   重复事件外泄 → 页内浮层 + 吞键后只剩稳定「识别到」；学到系统热键时提示并给「重新学习」主按钮，
   手机端可直接改学下方侧键（与车机版同一套键）。
3. **键控但无功率（静默载波）**：
   - `TxAudioCapture` 探测旧逻辑只看 `read() > 0`：车机 `UNPROCESSED` 能读但全 0（数字静音）
     也被接受 → 一直发静音帧。现在必须看到**非零样本**才接受；全零音源直接跳过换 MIC
     （同音源不再试另一个采样率；最后全静音才回落兜底）。
   - 缺 `RECORD_AUDIO` / 采集失败时旧逻辑已经发了 `ptt:true` → 电台成静默载波。现在
     `MainViewModel.onPttGesture` 无麦克风权限直接拒绝键控并报错；`TxAudioCapture.onError`
     触发时若正在 TX 自动 `forceRelease` 松手。
   - `TxAudioCapture` 两个生命周期 bug：循环检查类级 `scope.isActive`（`stop()` 后读循环不退出，
     每次按 PTT 泄一条死循环并争用 AudioRecord）→ 改当前协程 `isActive`；探测失败后 `job`
     不清空 → LAZY 启动 + finally 按身份清理，失败后可再次起采。
   - 后台硬件 PTT：`RxForegroundService` 声明 `foregroundServiceType="mediaPlayback|microphone"`
     并加 `FOREGROUND_SERVICE_MICROPHONE`；有录音权限时带 microphone 类型（权限回来后
     `onMicPermissionChanged()` 再 start 升级），Android 10+/14+ 后台录音才合法。
   - 可见性：车机顶栏显示「麦克风未授权」；TX 面板显示 `MIC pk`，键控 1.5 s 仍无非零采样时
     提示「MIC 无输入 · 无功率」，无权限提示「无麦克风权限 · 无话音」。

**新增测试**：`HardwarePttLearnOverlayTest`（页内浮层捕获音量键 / 系统热键警告 / 重新学习 /
吞键）、`MainViewModelTest`（无麦克风权限拒绝键控，授权后正常）。

## [1.1.43] — 2026-12-21

### 🚗 真机车机实测修正（13804.mov）

**症状（真实车机）**：
1. 在「按键映射」页学习方向盘语音键（keyCode 291 = `VIDEO_APP_3`）后，选动作的弹窗期间只要再按一次
   实体键，事件就从弹窗窗口漏给车机系统 —— 车机自带语音助手弹出（「帅哥你好 / 正在录音… / 您好像
   没说话，请按语音键重说！」），挡住触摸，按键映射显示仍是 `0 个按键`。
2. 车机版「完整设置」仍是手机版 SettingsScreen：SPAN/SPD 芯片与滑杆标签只有 10~13sp，在 10 寸
   车机屏上太小；主屏状态行 / S 表刻度 / 菜单字阶也偏小。

**修法**：
- 按键映射页打开期间 `HardwarePtt.setKeyCapture(true)`：Router 吞掉所有非导航键
  （BACK/HOME/APP_SWITCH 放行；学习捕获优先于吞键）；退后台/离开页面/`onStop` 立即释放，避免
  在别的 App 里吞键。
- 选动作弹窗从独立 `Dialog` 窗口改为**本页内浮层**（同一 Activity 窗口），并将「重新学习」做成
  主按钮；学习到车机系统快捷键（`VIDEO_APP_*`/`VOICE_ASSIST`/媒体/应用键）时显示警告：
  按下可能同时唤起车机自带语音助手，建议换一颗键（`CarKeyHotkeys`）。
- 车机版「完整设置」按 `LocalDensity × 1.75` 整页放大（dp/sp 同步放大、仍可滚动，不复制设置逻辑）。
- 车机字阶微调：状态行 26/20sp、频谱标题/标尺 22sp、菜单 28sp / 行高 72dp、小字 20sp、对话框标题
  30sp / 按钮 28sp；S 表刻度文字更大更亮（alpha 0.90）；对话框遮罩加深（0.78）。
- 新增测试：`HardwarePttCarKeysTest`（吞键/放行导航/学习优先/恢复）、`CarKeysTest`（热键判定）、
  `CarMenuTest`（系统热键警告 → 重新学习 → 选动作落盘、离开页面释放捕获）。

**验证**：`./gradlew test lintDebug lintCar assembleDebug assembleRelease assembleCar` 全绿；
`release.sh --apk-only` + `publish-card.sh` 更新线上手机版/车机版 1.1.43 与两张下载卡。

## [1.1.42] — 2026-12-21

### 🚗 新增「MRRC 车机版」（`car` 构建类型，与手机版共存）

**背景**：1280×720 安卓车机上跑手机版横屏布局时字和按钮太小、每次上车要手动开 App/登录、没有方向盘/面板/蓝牙键交互。

**新增**：
- `car` 构建类型：`./gradlew assembleCar` → `app/build/outputs/apk/car/app-car.apk`，包名
  `com.hamradio.ft710android.car`，应用名「MRRC 车机版」，与手机版共存；手机版 `assembleRelease`
  与 `release.sh` 产物路径不变。
- 驾驶仪表盘主屏（`CarMainScreen`）：1280×720 基准按 `CarMetrics` 缩放、一屏无滚动：
  超大频率（点击弹数字键盘，`FreqInput` 解析）/ 波段·模式·RX-TX·连接状态 / 大 S 表 /
  6 个记忆大格 3×2（单击回放、长按保存/清除）/ AF 音量（− 滑块 +）/ 大频谱瀑布
  （复用 `WaterfallCanvas`/`ScopeLevels`，点按 QSY、TX 切大号 TX 面板）/ `[CQ][TUNE][超大 PTT]`。
- `⚙` 菜单（`CarMenu`）：模式、波段、步进（持久化）、滤波、ATU、ATT/PRE、NR/NB/AN/COMP、
  RF 功率、麦克风增益、SPAN/SPD/流量档、录音、ATR 调谐、按键映射、完整设置、断开连接。
- 自动登录与自动重连（`CarRootScreen` + `CarRetryPolicy`）：启动有保存凭据直接连接（不显示登录页）；
  网络类失败按 1→2→4→8→15→30s 退避自动重试，401/429 停止并提示；主屏掉线自动重连（先强制释放 PTT）；
  回前台/亮屏立即重试；手动断开后不自连。
- 官网下载页新增独立 App 下载卡「MRRC 车机版」与 hero「车机版 APK」按钮：稳定别名
  `MRRC-Car-Android.apk`（版本化 `MRRC-Car-v<ver>-Android.apk`）；与手机版共存，同版本号发布。
- 物理按键映射（`CarKeys` + `HardwarePttRouter` 扩展）：现场学习方向盘/面板/蓝牙键 →
  动作（PTT 按住/点击切换、上一/下一记忆、步进±、下一波段、下一模式）；音量键保留给系统；
  后台/息屏复用 `PttAccessibilityService`，学习时不发射、双路径去重、服务中断补释放。

**验证**：`./gradlew test assembleDebug lintDebug assembleCar` 全绿（含新增 `CarMetricsTest`、
`CarRetryPolicyTest`、`CarKeysTest`、`HardwarePttCarKeysTest`、`CarMainScreenTest`、`CarMenuTest`）；
`CarScreenshotTest` 生成 1280×720 RX/TX 截图到 `app/build/screenshots/`。
真机验收（车机 1280×720）：自动登录/断网重连、记忆大格、频谱 QSY、大 PTT、物理键映射、只读隐藏发射。

## [1.1.41] — 2026-12-19

### 🎚 恢复「Floor / Ceil」滑块

**症状**：设置页有 Spec H / WF H 了，但 Floor / Ceil 没了（v1.1.37 按 watch 布局精简时一并删除）。

**修法**：恢复 Floor（0..200）/ Ceil（50..255）滑块，语义兼容 watch 自适应：

- **默认 5 / 220** → 保持 watch 自适应归一化（p20 本底 + 峰值 EMA，不受影响）；
- **拖动任一滑块**（非默认值）→ 按手工 `(Floor, Ceil)` 固定映射范围，迹线与瀑布共用，
  与旧版 Web/安卓的 Floor/Ceil 语义一致；回到 5/220 恢复自适应；
- 非法的 `Ceil <= Floor` 自动回退自适应，不会除零；
- 设置页 Scope 顺序：SPAN（FlowRow）→ SPD（FlowRow）→ Floor → Ceil（含默认值提示）→
  Spec H → WF H → 流量档（FlowRow）。配色仍固定 Jet。

**验证**：`./gradlew test assembleDebug lintDebug assembleRelease` 全绿；`ScopeLevelsTest`
新增手工范围覆盖 / 非法范围回退 / 回默认恢复自适应 用例。

## [1.1.40] — 2026-12-19

### 🎚 恢复「Spec H / WF H」高度滑块（watch 布局下仍可调）

**症状**：v1.1.37 按 watch 布局精简设置页时把 Spec H / WF H 一并删了，用户反馈「频谱和瀑布的高度 H 之前有，现在没了」。

**修法**：恢复两个高度滑块（`SettingsStore` 原键仍在，无需迁移）：

- 默认 **Spec H = 69 / WF H = 81**（合计 150，比例 0.46 = watch 的 46%:54%）；
- 面板高度 = `round((Spec H + WF H) × spectrumScale) + 29`（紧凑档 0.74、标准档 1.0；
  默认仍是 140dp / 179dp）；
- 迹线/瀑布比例 = `Spec H / (Spec H + WF H)`，拖滑块同时改高度与占比；
- 设置页 Scope 顺序：SPAN（FlowRow 自动换行）→ SPD（FlowRow）→ **Spec H** → **WF H** → 流量档（FlowRow）。
- 仅配色 / Floor / Ceil 仍按自适应归一化固定（Jet + 自动 floor/peak）。

**验证**：`./gradlew test assembleDebug lintDebug assembleRelease` 全绿；`ScreenFitTest` 增加默认
69/81、比例 0.46 与高度随滑块变化的断言。

## [1.1.39] — 2026-12-19

### 🐞 设置页「频谱 Scope」的 SPAN/SPD 选项被裁掉

**症状**：打开 ☰ → 设置 → 频谱 Scope，SPAN 只有前几档能看到，200 kHz / 500 kHz / 1 MHz 被裁到屏幕外，点不到。

**根因**：SPAN 是普通 `Row`，FT-710 的 10 档量程 chip 加起来远超手机宽度，`Row` 不换行也不滚动，溢出部分直接被裁掉；v1.1.37 精简 Scope 区块后只剩 SPAN/SPD/流量档，问题更明显。

**修法**：SPAN / SPD / 流量档三组 chip 改用 `FlowRow` 自动换行（`ExperimentalLayoutApi`），任何屏宽下所有档位都可见可点。

**验证**：`./gradlew test assembleDebug lintDebug assembleRelease` 全绿。

## [1.1.38] — 2026-12-19

### 🐞 频谱/瀑布画面冻住不动（v1.1.37 现场反馈）

**症状**：安装 v1.1.37 后频谱和瀑布不更新/像冻住（"不正常/不动"）。

**根因（Compose 绘制 Lambda 记忆化）**：`WaterfallCanvas` 的 `Canvas { ... }` 绘制
lambda 只捕获 `levels` / `ring` 这两个 `remember` 出来的**同一实例**；每帧变化的
`rows` / `fft` 只在前面的 `remember(rows, fft)` 里用了，没有进 draw lambda 的捕获。
Kotlin 2.0 Compose 编译器会把非 composable lambda 也记忆化，于是 `onDraw` 与
`Canvas` 的 modifier 永远和上一帧一样 → 真机 RenderNode 不失效、绘制不重画，
数据一直在更新而画面冻住。Robolectric 的手动 `view.draw()` 会重新执行绘制，绕过
RenderNode 缓存，原有 UI 冒烟测试因此没抓到这个问题。
同时新绘制每帧 820 次 `drawRect`（410 列 × 2）+ 30~40 次 `drawImage`（逐行贴瀑布），
低端机上还有性能退化风险。

**修法**：

- `Canvas` 的 draw lambda 显式引用 `rows` / `fft`（每帧都是新实例的 Compose key）→
  每帧重建 lambda 并使 `drawBehind` 失效；`UiLayoutSafetyTest` 增加源码守卫：
  draw lambda 必须引用 `rows` 或 `fft`。
- 绘制定量化：迹线用两条复用 `Path` 合并为 2 次 `drawPath`（蓝线 + 暗蓝下沿），
  取代 820 次 `drawRect`；瀑布环改为 `head` 指最新行、较旧行在 `head+1…`，可见行
  恒为位图里两段连续行 → 固定 2 次 `drawImage`（`WaterfallRing.visibleSegments`），
  取代 30~40 次逐行贴图。
- 回归测试：新增 `ScopeRenderTest`（喂入不同频谱帧，scope 面板像素必须变化；且瀑布
  每帧向下滚一行）、`UiLayoutSafetyTest` 静态守卫、更新 `WaterfallRingTest`（两段语义）。

**验证**：`./gradlew test assembleDebug lintDebug assembleRelease` 全绿；
`ScopeRenderTest`、`WaterfallRingTest`、`UiLayoutSafetyTest` 通过。

## [1.1.37] — 2026-12-18

### 📺 频谱/瀑布按 esp32-watch 布局重排

按用户定案 A 把 scope 面板整套对齐 `esp32-watch`（`mrrc-watch/main/ui.c`）：

- **布局**：顶部 `SPECTRUM SCOPE` + span（`100K`/`1M`）→ 上频谱迹线（蓝色连续阶梯线 +
  暗蓝下沿 + 中心虚线，占迹线+瀑布区 46%）→ 3dp 间隙 → 瀑布（**最新一行在最上**、
  每行固定 2dp、Jet 64 级）→ 底部三点频率标尺（左/中/右 `MHz.kHz`，按 kHz 截断）。
- **渲染**：新增 `Spectrum/ScopeLevels.kt`（逐帧自适应归一化，照搬 watch `spec_frame`）——
  850 bins 聚成 410 列，迹线取列均值、瀑布取列最大值；floor = 列值 20 百分位 EMA 3/4、
  peak = 列最大值 EMA 7/8、`peak-floor≥24` 兜底；迹线高度 EMA 3/4；频谱与瀑布共用
  同一 floor/peak（"高"与"亮"同义）。
- **TX**：发射中中间区域换成 TX 面板（TRANSMIT / POWER / SWR / ID / VD / ALC），
  标题与标尺保留；频谱与瀑布隐藏。
- **设置精简**：移除 配色 / Floor / Ceil / Spec H / WF H 五项；面板固定 Jet + 自适应归一化
  + 固定比例，`UiPrefs` 不再收集旧偏好。面板高度 = `round(150 × spectrumScale) + 29`
  （标题 12 + 间隙 3 + 标尺 14），紧凑档 140dp、标准档 179dp。
- **验证**：`./gradlew test assembleDebug lintDebug` 全绿；新增 `ScopeLevelsTest`、
  `FreqScaleTest`（watch 格式/span 标签）、`WaterfallRingTest`（最新在上）、
  `MainScreenComposeTest`（标题/span 与 TX 面板）；`OneScreenFitTest` 360×728 仍一屏、
  横屏 728×360 滚动 30dp（上限 32dp）。

## [1.1.36] — 2026-11-09

### 🎙 物理 PTT：侧键 / 音量键 / 蓝牙手咪（海能达 PNC 系、RugGear、Inrico、车机方向盘键）

需求：机器在支架上、戴蓝牙手咪时，不用再去屏幕上找那个红色软按钮。

**为什么只能“学习”、不能写死键码**：Android 没有标准 PTT 键码（API 35 的 319 个
`KEYCODE_*` 里没有 `KEYCODE_PTT`），厂商各用私有码或把标准键重映射（摩托罗拉 LEX F10 /
Sonim XP10 = 228，Ulefone = 381/301/131，UROVO DT30 = 520–522，三星 Active Key = 1015）。
设置页「硬件 PTT → 学习」现按一次就记下来，之后按键可随时改。

**两条捕获路径**（共用同一个 router，同一次按下只算一次）：

- 前台：`MainActivity.onKeyDown/onKeyUp`（不是 `dispatchKeyEvent` —— 后者在
  `ComponentActivity` 上是 `@RestrictTo`，lint 直接红）。
- 后台/息屏：`PttAccessibilityService`（`canRequestFilterKeyEvents`）。这是 RCForb 安卓端
  “息屏后外部键失效”的根治办法：Android 的按键只送焦点窗口，退后台就收不到了。
  设置页如实显示系统里的真实开关状态并提供跳转，绝不在 UI 上假装已开启。

**安全**：

- 学习期间**绝不发射**（用户按的就是那颗键），返回/主页/任务键不参与学习；
- 自动重复（`repeatCount>0`）一律吞掉，按住不会反复 press；
- 松手必 `forceRelease()`；无障碍服务被系统收回 / 进程被杀时补一次释放；
- 音量键被绑成 PTT 时**不全局拦截**（别的界面照常调音量），前台由 Activity 消费；
- 模式默认「按住说话」；「点按切换」在界面上写明“离开界面可能解不开”，只给有 TX 超时兜底的场景。

**海能达**：PDC760 / PTC760 的 PTT 归窄带电台引擎，第三方 App 拿不到（现场只能抓报警键/
可编程键）；PNC370/380/550 这类 PoC 安卓机的 PTT 是普通按键，能抓。调研见
`docs/hardware-ptt-hytera.md`。

守卫：`HardwarePttRouterTest`（14 条）。真机验收：设置 →「硬件 PTT」→ 学习 → 按侧键 →
按住说话 / 松手回 RX；再开无障碍、息屏重测一遍。

## [1.1.35] — 2026-10-28

### 🐞 接 Yaesu 家族（FTX-1 / FTDX10 / 101D / 101MP / FT-891）整屏没状态

现场：安卓 1.1.34 连 FTX-1，屏幕能出来、通道全连上，但**频率一直 `00.000.00`，波段
列表空的，模式不显示，按什么都没反应** —— 用户原话「前端显示不正常/都不工作」。

**根因（客户端，一个字段就能打死整屏）**：`fullState.bands` 在服务端有**两种形状**。
FT-710 / Icom 发对象 `{"name","start","end","default_freq"}`；**Yaesu 家族发三元数组**
`["160m", 1800000, 2000000]`（`backends/yaesu/backend.py:bands`）。`List<BandDto>` 解不了
数组，`parseWsEvent` 的 `runCatching` 于是把**整条 fullState** 变成 `Unknown` 丢掉 ——
状态、能力表、波段、模式、记忆全没了。频率停在 0、PTT 拿不到能力只能按默认走，
所以看起来"什么都不工作"。五台 Yaesu 机型是同一个后端，也就同一处坏。

**修法（两侧都改）**

- 客户端：`bands` 用自定义 `BandListSerializer`，**对象与三元数组都收**；数组里没有
  `default_freq`，由 `BandCycle.withDefaults()` 用本地波段表（与 web
  `DEFAULT_BAND_CYCLE` 逐字一致）补齐 —— 波段格发的是 `freq`，补 0 会直接调到 0 Hz。
  表里没有的（2m / 70cm / 空气段）取波段中点并向下对齐 1 kHz。
  这样**老服务端**（已经装在现场盒子上的 1.28.x）也能直接用。
- 服务端：Yaesu 的 `bands` 改发对象（`yaesu_profiles.band_entry`），并带上
  `default_freq`（表在 profile 里，与 web/安卓同一张）。这同时修掉一个浏览器侧的老问题：
  `band` 命令读 `band["name"]`，对三元数组直接 `TypeError` —— 网页点波段键一直是
  "界面跳了、电台没动"。

**验证**：安卓 `ProtocolTest` 新增"Yaesu 三元数组的 fullState 必须解析成 FullState"
（先红后绿，红的正是这条）+ `BandCycleTest` 三条补默认频率的用例；
服务端 `test_server_ws_protocol` 新增"用真实 FTX-1 波段表点 20m → 14.270 MHz + USB"，
`test_yaesu_backend` 改成断言对象形状与默认频率落在波段内。

## [1.1.34] — 2026-10-24

### 🐞 修 v1.1.33 的「频率一直是 00.000.00，转一下屏才对」

现场反馈：连得上、有声音、有频谱、能控制电台，**只有主频读数不动**，一直 `00.000.00`；
转一次屏、或者点一下别的地方，频率就出来了。

**根因（不是服务端，也不是解析）**：Kotlin 2.0.21 起 Compose 默认开启 **strong skipping**——
所有 composable 都可跳过，不稳定参数按**实例相等**比较。v1.1.33 为了横屏把四个分区抽成了
组件，参数里传的是 `vm.state` 这个**可变的普通类实例**（`RadioState`）。父组件因
`vm.version` 变化而重组时，子组件看到的仍是「同一个 `state` 实例」→ 判定参数没变 →
**整块跳过** → 里面的 `state.activeFrequency` 再也不重读，屏幕就冻在第一次组合时的 0。
转屏会重建整个组合、点一下会改别的参数，所以「动一动就好」——正是它的指纹。

顺带说明为什么其它东西都正常：频谱、音频、PTT 走各自的通道或由 `StateFlow` 直接驱动，
不受这个跳过影响；只有放在被跳过组件里的读数被冻住（仪表卡同样受影响）。

**修法**：吃 `vm.state` 的组件自己订阅状态版本，把重画绑到版本上——

```kotlin
val version by vm.version.collectAsState()
val state = remember(version) { vm.state }
```

（`FreqBezel` / `MetersCard` / `ControlsCard` / `TuningCard` 四处；`MemoryCard`、`SpectrumPanel`
不读 `vm.state`，各自由 `memChannels`/`waterfall` 流驱动，无需改。）

**门槛**：
- `MainScreenRecomposeTest`（新增，先红后绿）：推一条 `stateUpdate`，**不点、不转屏**，
  频率与仪表必须跟着变。这条测试在修复前是红的，正是它把根因钉死的。
- `UiLayoutSafetyTest` 新增源码级守卫：**凡是读了 `vm.state` 的 composable，必须订阅
  `vm.version`**。已做变异验证——把订阅拿掉，守卫立刻红。
- 全套 `test assembleDebug lintDebug` 绿。

## [1.1.33] — 2026-10-22

### 📱 横屏自适应（手机横握 / 平板横放，功能一个不少）

用户要求："竖屏界面再整一个横屏的自适应手机/PAD 界面，自动适配但功能不变"。

**症状**：平板横放、手机横握时界面被系统强制竖着渲染（`AndroidManifest.xml` 里
`android:screenOrientation="portrait"` 锁死），横屏完全不可用。

**根因不是"少写了一个布局"**：主屏是一条单列，七个分区合计约 620dp + 底栏 88dp ≈ 709dp，
而手机横屏可用高只有 300~450dp。**横屏不是多了一块屏幕，而是换了个形状**——
竖屏 344×620 ≈ 横屏 728×300，面积几乎一样，只能靠二维排布把同样的内容摆进去。

**修法**：

- 去掉方向锁（跟随系统自动旋转），新增**横屏双行布局**：
  `工具行` → `主频显示屏 ｜ S 表 ｜ 瀑布`（三者同一行、等高）→ `仪表 ｜ 控制 ｜ 调谐 ｜ 记忆`
  （一排、等高）。横握手机终于能把瀑布摊宽——这是横屏唯一说得过去的理由。
- **竖屏一个像素都没动**：`ScreenFitTest` 七个竖屏档位的实测末卡底（601/608/597/592/603/785dp）
  与改动前逐行相同。
- 手机横屏与平板横屏**共用一套双列**，尺寸按屏宽放大；横屏另给一档紧凑上限（560dp），
  否则竖屏那条 900dp 规则会把平板横屏（高 800）压成手机尺寸。
- 记忆格横屏排 **3×2**（6×1 每格只剩 14dp，"438.500" 会被省略号吃掉）；
  格宽按**卡片**宽反推（按整屏宽会高估一倍，字号就真的溢出了）。
- **旋转时保持发射**：放开方向锁后 `onStop()` 每次旋转都会被调一次，原来那里无条件
  `vm.onPttRelease()` —— **说着一半把手机转过去就断话**。现在配置变更不松手，
  真正的退后台仍然无条件释放（判定收敛到纯函数 `shouldReleaseOnStop`，有单测）。
- 登录页 / 波段选择 / 记忆管理在横屏会顶出屏幕 → 加滚动兜底。
- **窄横屏（分屏/多窗口 400~480dp 宽）**：主频 182 + S 表 240 会把瀑布挤成 0 宽，
  S 表宽度在横屏再夹一次"剩余宽度的一半"（400dp 宽时 S 表 111dp、瀑布仍 111dp）。

**代价（实测）**：最紧的 728×360 横屏要滚 **23dp**（四卡最下面一点）；832×384 及以上
一屏放得下，平板横屏富余很大。用户定案"尽量一屏、不够就滚，不额外压缩尺寸"。

**门槛测试**：`ScreenFitTest` +6 条（横屏预算、首屏必须看全仪表行、竖屏常量逐值不变）、
`OneScreenFitTest` +4 档真 measure、`MainScreenComposeTest` +1 条横屏结构（三者在同一行且等高、
四卡同一排、记忆 3×2、控件一个不少）、`RotationPolicyTest`、`ScreenshotTest` +2 张图。
`PadBtn/MeterCell/SmallChip/HeaderIconButton/vm.*` 调用数改动前后逐项相同（15/8/6/4/61）。

## [1.1.32] — 2026-10-18

### 🔧 录音键改成手机网页版的摆位：底栏 `PTT ｜ CQ · TUNE · REC`

用户要求："安卓的录音功能参考手机移动网页版的摆放"。

**网页怎么摆的**（`static/index.html` + `ft710.css` + `ft710_ui.js`）：

- `.ptt-footer` 里一行 `PTT`（`flex:1`）｜ 右侧 `.ptt-side` 的 `CQ` / `TUNE` / `REC` 三个等宽小键（`min-width/min-height: 60px`）
- `REC` **单击直通开关**：`recordBtn.click → sendCommand('recording', !rec.recording)`，录音中键面变 `STOP` + `.record-active` 红底，时长只在 tooltip 里给
- 录音**列表**在 ☰ 菜单 → 录音，面板里只有播放/下载/删除，**没有**开始按钮

**安卓原来**：⏺ 在顶栏工具行（`HeaderIconKind.RECORD`），点开 `RecordingPanel`——面板里开始/停止与列表混在一起；底栏只有 PTT / CQ / TUNE。跟网页的摆位是两套。

**修法**：

- 底栏加第三个等宽键 **REC**（`testTag("btnRec")`，尺寸走 `m.auxButtonSize`），位置在 TUNE 右侧，与网页同序
- **单击直通开关**（`vm.startRecording()/stopRecording()`）：待机键面 `REC`（暗底描边），录音中红底白字 `STOP`——对齐网页 `.record-button` / `.record-active`
- **长按**开 `RecordingPanel`（列表/回放拖动/导出/删除）：网页把它放在 ☰ 菜单里，这里用 App 既有的长按惯例承载，于是顶栏不必再挂一个图标
- 顶栏 `⏺` 撤掉：`HeaderIconKind.RECORD` 与 `HeaderIconButton(filled=…)` 一并删除（**有意移除**，不是被脚本吞掉）
- `RecordingPanel` 删掉"开始录音/停止"按钮（开关只留 REC 一处，避免两处入口打架），只留状态行 + "主屏底栏 REC 键开关录音" 提示
- 录音时长仍显示在工具行——网页只在 tooltip 里给，安卓多给一项更实用

**尺寸代价**：360dp 下限机上底栏 = `340 − 24(三个 8dp 间隙) − 174(58×3)` → PTT 仍有 **142dp**，仍是底栏最宽的一块（网页 `.ptt-button` 同为 `flex:1`）。`OneScreenFitTest` 七个真机档位仍全部一屏（底栏高度不变，取 `pttHeight`）。

**门槛测试**：

- 新增 `rec key lives in the bottom bar beside PTT, CQ and TUNE`：REC 落在 `secPtt` 内、与 TUNE 同排、在 TUNE 右侧、不溢出页宽、PTT 比它宽；`OnClick` 与 `OnLongClick` 两个语义都在（"录音打不开"就是这里红）
- 改写 `recording state turns the bottom bar REC key into STOP…`：录音中键面是 `STOP`、`REC` 一处不剩、工具行仍显示 `1:23`
- 顶栏用例改为断言**任何位置都没有 ⏺ 的语义**（`录音` / `停止录音（录音中）` 计数 0）——防止以后又把图标挂回顶栏

### ⚠ 换了签名密钥：已装旧版必须**先卸载**再安装

发布时 `keystore.properties` 不在这台机器上（gitignore，换 checkout 时丢了），而旧 keystore 的口令是
2026-10-03 随机生成、只向用户打印过一次：全盘 find / shell 历史 / macOS 钥匙串 / `~/.gradle`
都没有留存（`app/build.gradle.kts` 刻意没有 env 回退）—— **旧密钥已不可用**，只能换新的。

用户侧后果：

- 已装 v1.1.31 及更早版本的手机会报**「应用未安装」**：Android 不允许换签名覆盖升级
- 必须先**卸载**旧 App 再装新包；卸载会清掉 `SettingsStore`（服务器地址/口令/云端凭据）→ 需重新登录/重接云端

防复发：

- 新口令存三份：`FT710Android/keystore.properties`（0600）、`~/.android-keystores/mrrc-modern-release.properties`（0600）、
  macOS 钥匙串 `mrrc-modern-android-keystore`
- 新指纹（SHA-256）记入 `BUILD_GUIDE.md` §5；旧 keystore 留档 `mrrc-modern-release.legacy-20261003.jks`
- 官网 Android 卡片这一版额外带一行卸载提醒（`CARD_NOTE_ZH`/`CARD_NOTE_EN`，下一版不带该变量即自动消失）

## [1.1.31] — 2026-10-08

### 🔴 修复：登录页文字看不见（黑字压近黑底，实测对比度 1.07:1）

用户反馈"好多人看不见下边的小字"。那行小字是：

> 局域网：主机 192.168.x.x / 端口 8888
> 云端：主机 <呼号>.mrrc.vlsc.net / 端口 443

（另有标题下面一行 `服务器证书未验证（自签）`，同样看不见）

**根因两处，都不是"背景色不够好看"**：

1. `RootScreen` 的根 `Box` **没有铺任何背景** → 露出窗口主题色 `#0B0B0C`（`themes.xml` 的 `windowBackground`）
2. `LoginScreen` 三处 `Text` 只给了 `typography.bodySmall`、**没给 `color`** → 落到 `LocalContentColor`，而 M3 的 `MaterialTheme` **不提供**它（只有 `Surface` 提供），默认值是 **`Color.Black`**

→ 黑字 `#000000` 压近黑底 `#0B0B0C` = 对比度 **1.07:1**（WCAG AA 小字要求 4.5:1）。主屏没这问题，是因为它显式 `.background(BgPrimary)` 且每处文字都给了颜色。

**修法**：
- `RootScreen` 根 Box 铺 `BgPrimary`（兜底：以后任何页面忘了铺背景也不会露出窗口近黑色）
- `LoginScreen` 三处文字显式给色：标题 `Accent` 橘 + 粗体、两行说明 `TextSecondary`（#999 压 #1A1A1A ≈ 6.1:1）、错误 `Danger`
- 那行提示拆成两行（局域网 / 云端）+ `lineHeight = 18sp`，不再挤成一长条

### 新增可读性门槛 `LoginScreenContrastTest`

Robolectric `@GraphicsMode(NATIVE)` 真渲染 → 截位图 → 按**语义节点 bounds** 采样像素 → 算 WCAG 相对亮度对比度。

这类"布局是对的、节点也在、就是看不见"的问题，build / lint / 组合冒烟测试**全都发现不了**，只有量像素才暴露。修复前后实测：

| 文字 | 修复前 | 修复后 | 要求 |
| --- | --- | --- | --- |
| `MRRC Modern` | 1.07:1 | **8.10:1** | ≥3.0 ✅ |
| `服务器证书未验证` | 1.07:1 | **6.11:1** | ≥4.5 ✅ |
| `局域网：主机…` | 1.07:1 | **6.11:1** | ≥4.5 ✅ |
| `连接` 按钮 | — | **8.10:1** | ≥3.0 ✅ |

### 为让登录页能在 JVM 上渲染：抽出 `LoginCredentials` 接口

`SettingsStore` 一构造就 `KeyStore.getInstance("AndroidKeyStore")`，Robolectric 没有该 provider（实测 `KeyStoreException: AndroidKeyStore not found`）→ 登录页在 JVM 上根本渲染不出来，也就无从量对比度。

抽出登录页真正用到的四样（`host` / `port` / `savedPassword` / `save`）成窄接口，`SettingsStore` 实现它，测试传假实现。**没有为了测试去改生产的错误语义**（不加 `runCatching` 吞异常），只收窄依赖面。

- 测试 **debug 181 / release 162 全绿**；`OneScreenFitTest` 7 档仍全部 0.0dp 超出

## [1.1.30] — 2026-10-08

- **修复：主频没有居中，一直贴在显示屏左上角**（用户要求"频率上下居中"）。
  - 根因：`BoxWithConstraints` 的默认 `contentAlignment` 是 **`TopStart`**，而调用 `FreqText` 时没传对齐；外面那层 `Box(Modifier.fillMaxSize(), contentAlignment = Center)` **完全无效**——子项 `fillMaxSize` 把它填满，居中无从生效。
  - 实测偏差：文字中心 40.8dp vs 显示屏中心 75.0dp，**偏上 34.3dp**（v1.1.26~29 都是这个状态；build / lint / 组合冒烟测试全绿，只有量坐标才看得出来）。
  - 修法：`BoxWithConstraints(..., contentAlignment = Alignment.Center)` + `DisplayBezel(contentAlignment = Center)`，并删掉那层无效的 Box。
  - 新增断言 `the main frequency is centred inside its display bezel`：量 `freqBezel` 与频率文本的 `boundsInRoot`，上下/左右中心差 ≤2dp 且不得越界。**已验证能抓到旧行为**（去掉 Center 立刻红，报 −34.3dp）。
- **为什么单独发一版**：v1.1.29 由另一条会话在同一 worktree 并发发布（频谱流量档 Full/Half/Quarter），其记录的产物 SHA `a00d7cdf` 与本会话同时刻构建的产物相同，**无法从 SHA 判定线上包是否已含本修复**。为保证线上产物无歧义，本修复单独走 1.1.30。
- 测试 **debug 180 / release 162 全绿**（31 个类）；`OneScreenFitTest` 7 档仍全部 0.0dp 超出。
- 说明：此前几版报告的"165 项"是**少数了** —— 统计脚本对结果目录里的 XML 求和，而带 `--tests` 过滤的运行只写被过滤类的 XML，`ScreenFitTest` 的 15 项没被计入（180−165=15；release 侧 162−148=14 = 15 − 1 条 debug-only 测试）。不是测试回归。

## [1.1.29] — 2026-10-07

### 频谱流量档：设置页可选 Full / Half / Quarter，手机侧真的省流量（服务端 AD-025）

**症状**：频谱是公网出口带宽与移动流量账单的主项，而客户端从来没有旋钮：帧长恒为 1701B、帧率恒为满速，唯一存在的节流是服务端给只读会话的 ÷3。

**根因**：服务端满帧里有一半字节是 `wf2`（第二瀑布）——**它在 FT-710 与 IC-7300 两条路上都是全零，而且没有任何客户端画它**：Web 只把它存进 `window._lastWf2` 备用、iOS 直接忽略、安卓解析出来也从没读过（`SpectrumProcessor.onFrame` 只用 `wf1`）。而旧解析器 `if (frame.size != 1701) return null` 会把短帧**静默丢掉**（`onFrame` 直接 return），表现为“连上了、`ch:` 里 `S` 是 `+`、但瀑布不动”——最难分诊的那类症状。所以服务端不能先发短帧：必须等客户端声明能力。

**为什么安卓侧省下来的是真钱**：OkHttp 4.12 **不提供** `permessage-deflate`（其 dex 里带着 `Request header not permitted: 'Sec-WebSocket-Extensions'` 守卫），所以 1701B 逐个走出电台。这跟浏览器不一样——浏览器协商了 deflate，实测满帧上线只剩 ≈441B，wf2 那 850 个零字节压缩后 ≈1.4B/帧，**砍 wf2 对网页几乎不省钱**，只有降帧率有效。两个因子在两端权重不同，对手机来说形状因子就是全部收益。

**修法**：
- 解析器接受 851B 与 1701B（其余长度仍一律 `null`：半截帧画进瀑布、多余字节被默默忽略，两者都会掩盖服务端的格式漂移）；`wf2` 改可空，短帧时为 `null` 而不是拿全零数组冒充（顺带省掉每帧 3.4KB 没人读的分配）。
- 新增 `Spectrum/SpectrumTiers.kt`：档位值域/默认值/标签/caps JSON，与服务端 `spectrum_profile.CLIENT_PROFILES` 逐字对齐。非法与服务端内部档（`listen`）一律 normalize 到 `high`，**既不上线也不落盘**——服务端会静默忽略非法值，那样 UI 显示“已省流量”而实际在拿满帧。
- `ConnectionManager` 连接后立即声明档位，换档时在**同一条 socket 上补发** caps，服务端下一个 tick（~33ms）就换闸门。**不重连**：重连会惊动 `requiredChannels`，而后台暂停期间把 `/WSspectrum` 拉回来正是 `setSpectrumPaused` 明确禁止的事。后台改档只存值，resume 时由 `connectSpectrum()` 带上去。
- 设置页频谱区新增“流量档”一行 `FilterChip`；**偏好是唯一真相源**，由 `RootScreen` 的 `LaunchedEffect(prefs.spectrumProfile)` 统一推给连接层，所以启动、重连、用户改档三条路走同一条代码。若让设置页直接调 VM（`Mic Gain` 那种双写），重连后就会出现“UI 显示 Quarter、线上仍拿满帧”，而且是**静默**的。

**省多少**（服务端 P1 实测，S-meter 回退态，payload 轴 = 安卓线上轴）：`high` 345.9 kbps → `mid` 88.0 kbps（比 0.254）→ `low` 45.1 kbps（比 0.126）。真频谱态（FT-710 + FTDI 在位，实测 11.1 fps）预期 ≈151 / 38 / 19 kbps，即 ≈68 → ≈17 → ≈9 MB/小时。

**兼容性**：
- 默认仍是 `high`，**不静默改变任何现有用户的观感**（与 Web 端一致）。想自动省流量就是把默认值改成 `mid`，但那会把瀑布刷新率静默砍半，属于产品决定。
- **连老服务端不会坏**：caps 是一条普通文本帧，AD-025 之前的服务端把 `/WSspectrum` 的文本帧当保活直接丢弃（`await ws.receive_text()` 不解析），所以新 App 连老服务端照常工作，只是拿不到短帧。
- 服务端在未收到 caps 前一直发 `high`（1701B 满帧），所以 caps 晚到**不会丢帧**，只是前几帧贵一点。

**顺手改对的两处陈旧数字**（`CLAUDE.md` 与代码注释）：旧说法“~30fps × 1701B ≈ 51KB/s ≈ 180MB/小时”把两个态揉成了一个数字——30 Hz 是广播 tick 率，真频谱只在硬件帧计数前进时出帧（实测 11.1 fps ≈ 151 kbps ≈ 68 MB/小时），51 KB/s 只对回退态成立。同时删掉“`_broadcast_spectrum_loop` 的 docstring 写 5 fps 是陈旧的、别信 docstring”这条警告：服务端 v1.26 起那个 docstring 已经改对，警告留着会让人以为还得绕开它。

**门槛**：`./gradlew test`（debug 179 / release 162，0 失败）+ `assembleDebug` + `lintDebug` + `assembleRelease` 全绿；UI 守卫逐个确认真的跑了（`OneScreenFitTest` 7 个真机档位、`MainScreenComposeTest` 7、`ScreenFitTest` 15、`UiLayoutSafetyTest` 1）。新增 `SpectrumTiersTest` 5 用例、`SpectrumFrameTest` 4→8、`ConnectionManagerTest` +5（连接即声明、换档不重连、重复设置幂等、非法值不上线、暂停时改档不唤醒频谱通道）。

**发布**（`./release.sh --apk-only` → `./publish-card.sh`，严格串行，**未跑全站 deploy.sh**）：`MRRC-Modern-v1.1.29-Android.apk` **9,406,382 bytes** `a00d7cdf2abe808aa59b433d02373f43fa27564c1f1bd4d1c9639b9e35a6f1ac`（签名 `CN=MRRC Modern, OU=Amateur Radio, O=MRRC, C=CN`，证书 SHA-256 `a09e1364…`）。四步复核均通过：① 上传后 `ssh sha256sum` 看**服务器上的真实文件**（稳定别名与版本化 APK 两份都与本地逐字一致、属主 `www-data`）；② 等 68 s 过 nginx `open_file_cache`（valid 60s）窗口后拉线上页面，中英两页的 Android 标记块与 hero 按钮均为 v1.1.29、卡片上的 SHA 与线上一致；③ **别家卡片没被回退**（Windows/macOS 仍为 v1.25.4）——这正是全站 deploy 会犯的错（2026-10-05 实测把线上 v1.25.3 刷回 v1.25.0）；④ 从稳定别名真实下载 9,406,382 bytes 并重算 SHA 相符（不只信 curl 的 200：别名被删后 nginx 会用旧 inode 继续回 200 + 旧内容）。

**未验证**：真机验收（设置页三档切换、瀑布仍滚动、退后台再回前台档位保持、连老服务端不崩）待发布后按 `android-app` 技能清单执行。

## [1.1.28] — 2026-10-07

### 频率上方合并成**一行**（用户定案：RX/TX 跟在波段·模式后面，所有状态图标与信息都在这一行）

```
☰  40m · USB  RX  ↓128↑128  ●          ⏺  ⛶  ⏻  VFO-A     ← 一行，全宽
┌────────────────────────────┬─────────────────────────┐
│                            │  S9            +12 dB    │
│       07.116.95            │   1 3 5 7 9 +20 +40 +60  │  ← 显示屏只剩主频
│                            │        （弧形刻度+指针）  │
└────────────────────────────┴─────────────────────────┘
```

- 这一行必须**横跨页宽**（344dp）：若塞回显示屏内部只有 ~167dp，装不下约 246dp 的内容
- **☰ 在最左**，然后 `波段 · 模式`，紧跟 `RX/TX · 速率|TXpk · 录音时长 · 只读/无声 · 串口点`，右侧动作区 `⏺ ⛶ ⏻ VFO-A`
- **抗挤压**：信息组装在 `weight(1f)` 的嵌套 Row 里，组内只有"波段·模式"是 `weight(fill=false)` → 真挤不下时**它先出省略号**，而不是把右侧图标挤出屏
- 录音按钮改成**自绘图标**（`HeaderIconKind.RECORD`：待机圆环 / 录音中实心红圆），与 ⛶ ⏻ 同一套视觉语言；`⏺`(U+23FA) 同样是会字体回退变形的符号。录音时长移到状态行显示
- 显示屏里现在只有主频 → 字号重新吃满宽高两个约束（上限从 58sp 放宽到 **62sp**）

### S 表按参考图 `smeter-s7.svg` 重画

用户给了 SVG（文本格式，可直接解析），逐条对上：

| 元素 | 参考图 | 实现 |
| --- | --- | --- |
| 弧线 | 两段两色：S1–S9 白、+20/+40/+60 红（`#e01b1b`），分界在 "S9+10" | 同结构，分界取 `SMeter.MARKERS[9]`（=130/255），红用主题 `Danger` |
| 刻度 | 从弧线**向外（向上）**辐射，奇数 S 与每 20dB 为长刻度；dB 区刻度红 | 16 条刻度按 `MARKERS`，主/次长短分明，两端略外倾模仿半径方向 |
| 数字 | `1 3 5 7 9 +20 +40 +60` 在刻度**上方**、跟着弧度走 | 同（原来在弧线下方） |
| 指针 | 细线从弧上垂到底部 | 橘色细线，略外倾 |
| 填充带 | **无**（静态双色刻度 + 指针） | 去掉原来的绿→黄→橙→红"已走弧段"渐变 |

按用户要求与参考图**有意不同**的两处：
- 参考图把 `S7` 放在 **lime 黄圆角底牌**（`#c9d92b`）里 → **去掉底牌**，只留文字
- 文字颜色改用本 App 的橘色 `Accent`（`#F59E0B`），与主界面色调一致
- 参考图左上/右上的大 `S` 与 `dB` 由**实际读数**取代（`S9` + `+12 dB`），占位相同、信息更多

### 清理

- 删掉已成死代码的 `StatusItem`、`FlowRow`/`ExperimentalLayoutApi` 依赖、`ScreenFit.statusItemHeight/statusLines/STATUS_CONTENT_W/bandModeMaxWidth`、未使用的 `wrapContentHeight`/`widthIn` import
- 新增 `ScreenFit.headerRowHeight`（=图标点击区高度）、`TOOL_ROW_CONTENT_W = 246`、`Budget.toolRow`（分区数 6→7、间隔 5→6）
- ⚠️ 工具行不再住在可点击的 `DisplayBezel` 里 → 语义不再被父节点合并，`onNodeWithTag` **不需要** `useUnmergedTree`（v1.1.27 那条坑随之消失）
- 测试 **debug 165 / release 148 全绿**；新增"工具行一行装得下（含叠加两个条件项）"与"行高/显示屏高度分离"两组断言
- `OneScreenFitTest` 7 档仍全部 **0.0dp 超出**；能力保全核查 13 项入口一个不少

## [1.1.27] — 2026-10-07

用户要求：状态行也挪到频率上方（一行不够就再起一行）；菜单要在最左边；录音按钮做成和 ⛶/⏻ 一样的自绘图标。

### 显示屏现在是三行，全部在主频上方

```
┌───────────────────────────────────┬──────────────┐
│ ☰  40m · USB        ⏺  ⛶  ⏻  VFO-A │              │   第1行 工具行
│ RX  ↓128↑128  ●                    │    S 表       │   第2行 状态行
│           07.116.95               │              │   第3行 主频
└───────────────────────────────────┴──────────────┘
```

- **☰ 移到最左**（原来夹在波段与 ⛶ 之间）
- **状态行搬进显示屏**：`RX/TX · 速率|TXpk · 连接点`（+ 条件项 `只读`/`无声`/录音时长）；用 `FlowRow`，**装不下才折行**
- 折行不会挤压主频：**顶栏高度按状态行数动态长高**（`headerHeight(compact, w, statusLines)`，S 表同步等高），主频字号仍取 `min(byWidth, byHeight)`
- **省了空间**：状态行原本自己占 31dp + 4dp 间隔，搬进去只多 16dp 一行 → 末卡底 610 → **588dp**（荣耀档位），一屏更宽松

### 录音按钮改自绘图标

- `⏺`(U+23FA) 和 `⛶`/`⏻` 一样是字体符号，在不少机型没有字形会走**字体回退**而变形 → 新增 `HeaderIconKind.RECORD`，Canvas 画**圆环**（待机）/ **实心红圆**（录音中），与 ⛶/⏻ 完全同一套视觉语言（同 22dp 点击区、同线宽比例、涟漪、按压变暗）
- 录音中时长移到状态行显示（红色等宽 `1:23`），信息没丢
- 四个图标现在齐排在右侧：`⏺ ⛶ ⏻`，`☰` 独占最左

### 模型与测试

- `STATUS_CONTENT_W` 115 → **85**（录音钮上移后状态行只剩 3 项）；`statusLines` 改用 **`bezelContentWidth`**（显示屏内容宽，360dp 屏只有 167dp）——继续用页宽会严重低估折行
- 实测：全部支持档位（360~432dp）**状态行都是 1 行**，叠加 2 个条件芯片（145dp）仍 ≤167dp；折行只在远低于支持下限（<260dp）时发生
- `headerHeight` 紧凑档比例 0.50 → **0.58**（要装下工具行 22 + 状态行 16 + 主频）；主频字号实测 **25.6sp**（360dp），与改动前持平，没退步
- ⚠️ 状态行进显示屏后被 `DisplayBezel` 的 `clickable` **合并语义**，`onNodeWithTag("secStatus")` 必须加 `useUnmergedTree = true` 才找得到（7 条实测断言一开始全红，错误信息直接点明了这点）
- 能力保全核查：12 个入口（设置/全屏/断开/重连/录音面板/VFO切换/频率输入/串口说明/只读说明/无声说明/录音时长/TX峰值）**一个不少**
- 测试 **debug 164 / release 148 全绿**；`OneScreenFitTest` 7 档仍全部 **0.0dp 超出**

## [1.1.26] — 2026-10-07

用户要求：菜单/全屏/电源那一行放回**频率上方**（波段·模式那一行），字号与图标跟着那一行走；修掉变形的电源图标；整行重新排。

### 顶栏工具行（显示屏上沿）

- `☰ ⛶ ⏻` 从状态行移回**显示屏上沿**，与 `波段 · 模式` / `VFO-A` 同一行，视觉级别统一（文字 9sp）
- **图标改为 Canvas 自绘**（修"关闭 icon 变形"）：`⏻`/`⛶` 是字体符号，不少机型没有对应字形会走**字体回退**，渲染出来粗细不一、笔画缺失。自绘后线宽按图形尺寸比例算（`g × 0.13`），任何 dpi / 系统字体设置下都一致：
  - 菜单 = 三条圆头横线；全屏 = 四角括号（10dp 下比方框清楚）；电源 = 顶部留缺口的圆环 + 中间竖线（标准电源符号，`drawArc(startAngle=-60°, sweep=300°)`）
- 点击区 **22dp**（标准档 26dp）+ 涟漪 + 按压变暗；`contentDescription` 兼顾无障碍与测试可查
- **电源语义随状态翻转**：连接中 = "断开电台"，已断开 = "连接电台"（红色）——点下去之前就知道会发生什么
- `波段 · 模式` 改为 `weight(1f)` + 省略号：长波段名（如 `60m(Ch1)`）不再把 VFO 挤出屏
- VFO 读数补了 `clip + padding` 的点击区（原来只有文字本身可点，太小）

### 主频防裁切

上沿工具行占了 22dp，字号只按宽度算就可能超出剩余高度被裁掉（看起来像"频率缺一截"）。改为 **`min(byWidth, byHeight)`**：
`byWidth = (宽−6)/6.3`、`byHeight = (高−2)/1.32`，夹在 16~58sp。实测各档位仍是宽度先触顶（360dp → 25.5sp），高度约束只在极端情况兜底。

### 其它

- 状态行内容估宽 **210 → 120dp**（少了三个按钮），`ScreenFit.STATUS_CONTENT_W` 同步
- 结构 diff 报 `⛶/⏻` 两个 PadBtn 消失 = **有意**（改自绘图标）；能力保全核查确认 `onOpenSettings` / `onToggleFullscreen` / `vm.disconnect` / `vm.reconnect` 各仍 1 处
- 测试 **debug 163 / release 147 全绿**，新增 2 条：工具行三图标存在且可点、电源语义随断开状态翻转
- `OneScreenFitTest` 7 档仍全部 **0.0dp 超出**（荣耀末卡底 613 → 610dp）

## [1.1.25] — 2026-10-07

### 记忆格只显示频率（用户定案）

- 标签不再显示，格内只剩 `%.3f` 频率（空槽显示 `M1`…`M6`）；标签仍可在记忆管理对话框（行末 `⋯`）里看到
- 单行之后空间宽松，字号上限从 **7.5sp 放开到 11sp**（标准档 13sp），仍按格宽反推 + 强制单行 + 省略号
- 格高 **40 → 34dp**（标准档 46 → 40dp）：只剩一行字，40dp 显得空；34dp 仍高于 PadBtn 的 32dp 点击下限
- 实测断言改为：每格**只有一个**文本节点、内容等于预期频率、宽度 ≤ 格宽、单行；并断言长标签与中文标签在主屏**一处都不出现**

### 后台自动停掉频谱通道（省流量）

服务端 `/WSspectrum` 按 **~30fps** 推 1701B 的瀑布帧 ≈ **51 KB/s ≈ 180 MB/小时**（server.py 该端点 docstring 原文："Sends waterfall rows at ~30 fps"）。退到后台看不见瀑布还一直收，纯属浪费流量与 CPU。

- `ConnectionManager.setSpectrumPaused(Boolean)`：退后台关闭 `/WSspectrum`，回前台自动重连；幂等
- 由 `MainActivity.onStart/onStop` 驱动（`vm.onAppForeground(...)`）
- 🔒 **关键安全点**：暂停期间 `/WSspectrum` **不计入连接判据**（新增纯函数 `requiredChannels(listenOnly, spectrumPaused)`）。否则 `isConnected` 会变 false → VM 的 `syncBackground()` 依赖它 → **后台接收被自己关掉**，用户以为还在收音其实早断了
- 后台期间的会话重连（网络切换等）**不会**把频谱又拉起来（`start()` 尊重暂停状态）
- 诊断摘要区分"主动暂停"与"断了"：`ch:R+ A+ T+ S(p)`
- 暂停不影响音频与 PTT：RX 播放只看 `/WSaudioRX`、PTT 只看 `/WSradio`（v1.1.3 的通道分离原则）

### 其它

- `ScreenFit.memoryLabelFontSize` 及其 CJK em 估算随之删除（已无调用点，避免死代码）
- 测试 **debug 161 / release 147 全绿**；`OneScreenFitTest` 7 档仍全部 **0.0dp 超出**（荣耀末卡底 613 → 610dp）

## [1.1.24] — 2026-10-07

- **底部留白保留**（用户在三个选项里选了 1）：滚动列内容顶对齐，多出的空间就是呼吸位，不再自动灌给频谱。
- **记忆格文字改为按格宽自适应，"非常紧凑、绝不变形"**（用户要求）：
  - 紧凑档一行 6 格 + 一个 `⋯`，360dp 屏上每格只剩 **47dp**，而标签是用户自己存的（`40m SSB Contest`、中文、呼号都可能），固定字号必然裁半个字或换行 → 就是"变形"
  - 字号改为**按可用宽度反推**：`格宽 / (字符数 × em)`，夹在 5.5sp 与档位上限（紧凑 8.5 / 标准 10）之间；**CJK 按 1.0em 计**（半角 0.62em），中文标签不会被当成半角而溢出
  - 一律 `maxLines = 1` + `softWrap = false` + `TextOverflow.Ellipsis`：放不下就显示 `40m SSB…`，**绝不换行**（格高固定，一换行整格顶变形）
  - 频率行同样按宽度夹一次（`%.3f` 恒半角）
  - `⋯` 管理入口 26 → **22dp**、格间距 5 → **4dp**（走 `innerGap`），给文字多腾 5dp
- **新增 `ScreenFit.memoryCellWidth` / `memoryLabelFontSize` / `memoryFreqFontSize`**（纯函数），配 5 组模型测试，含这条不变量：**任何标签要么放得下，要么已到 5.5sp 下限交给省略号**（12 个真实标签 × 4 个屏宽档位全过）
- **实测断言**（`MainScreenComposeTest`，360dp 最窄机）：量真实布局，逐格校验 ①格宽与模型一致 ②**文字宽度 ≤ 格宽** ③**必须单行**。公式写错或有人动了 `maxLines`，这条会红
- fixture 增加长标签（`40m SSB Contest`）与中文标签（`中文标签测试`）作为常驻压测样本
- 测试 **debug 161 / release 147 全绿**；`OneScreenFitTest` 7 档仍全部 0.0dp 超出

## [1.1.23] — 2026-10-07

用户看过荣耀档位截图后要求：瀑布区再减小 30% 高度；频率存储（记忆格）字体减小一号。

- **移除"屏幕余量自动灌给频谱"机制**（`spectrumBonus` / `SPECTRUM_BONUS_CAP_DP` / `BONUS_SAFETY_DP` 全部删除）。
  这是前提：只要它还在，把瀑布调矮就**无效** —— 省下的空间会立刻被填回去（荣耀上 118+80=198dp，砍基准只会让 bonus 涨到封顶）。
- **频谱高度改为确定值**：紧凑档 `spectrumScale` 0.68 → **0.78**，即 `round((SpecH+WfH) × 0.78) + 16` = **133dp**（标准档/平板 166dp）。各档位实测：

  | 档位 | 频谱 footprint | 变化 |
  | --- | --- | --- |
  | 荣耀 400×832 | 198 → **133dp** | **−33%** |
  | 华为 Mate 432×880 | 198 → 133dp | −33% |
  | 小米12/Pixel 411×892 | 198 → 133dp | −33% |
  | 小米/红米 360×728（支持下限） | 132 → 133dp | ≈不变（本来就紧） |

- **代价（已知、待用户定夺）**：高屏机型底部出现留白 —— 荣耀 131dp、411×892 189dp、平板 295dp。滚动列内容顶对齐，不会被裁切；`OneScreenFitTest` 仍 7 档全 0.0dp 超出。
- **记忆格字号各减一号**：紧凑档标签 9.5→**8.5sp**、频率 8.5→**7.5sp**；标准档 11→10sp、10→9sp。
- `spectrumHeight` 改用 `roundToInt`：`150 × 0.78f` 在 Float 下是 `116.99999…`，`toInt()` 截断会白丢 1dp（测试当场抓到 132 vs 133）。
- 测试 **155 项全绿**；`ScreenFitTest` 里两条 bonus 用例换成"频谱高度是确定值"的新语义，并把 **133dp / 166dp 写进断言**，防止以后被无声改回去。

## [1.1.22] — 2026-10-07

这一版的核心是**给"一屏放得下"装上可测量的证据**，顺带修掉两个由它暴露出来的真 bug。

### 新增：`OneScreenFitTest`（量真实布局，不是算模型）

用 Robolectric 在 **7 个真机档位**上把主屏真正 measure/layout 一遍，读 Compose 的 `VerticalScrollAxisRange.maxValue`（= 内容高 − 视口高）：**> 0 就说明要滚动才能看全**。逐分区打 `testTag` 量高度，结果写进 `build/screenshots/one-screen-fit.txt`。

| 档位 | 滚动视口 | 超出 | 结果 |
| --- | --- | --- | --- |
| 小米/红米 360×728（三键导航，支持下限） | 640dp | 0.0 | ✅ |
| 小米/红米 360×744（手势导航） | 656dp | 0.0 | ✅ |
| 中档 384×816 | 728dp | 0.0 | ✅ |
| 荣耀 400×832 | 744dp | 0.0 | ✅ |
| 小米12/Pixel 411×892 | 804dp | 0.0 | ✅ |
| 华为 Mate 432×880 | 792dp | 0.0 | ✅ |
| 平板 800×1200（标准档） | 1088dp | 0.0 | ✅ |

### 🔴 它当场抓出两个真 bug（此前 4 个版本都带着）

1. **顶栏 S 表在手机上一直用标准档比例**：`MainScreen` 里还留着内联的 `(maxWidth * 0.44f)` / `(meterW * 0.64f)`，`ScreenMetrics.headerHeight` 是**死代码**。原因是 v1.1.18 那次 `str.replace` 锚点没匹配上、**静默失效**，编译照过。实测 Header 97dp（0.64 比例）而模型按 75dp（紧凑档 0.50）算 → 360dp 宽的机器**内容超出 20dp、需要滚动**，与"一屏放得下"的说法不符。
2. **ATR 行的 TUNE 按钮硬编码 `height(30.dp)`**：同一次静默失效漏改（旁边的参数框已改成档位高度），把整行撑高 4dp。

### 其它

- 频谱高度模型修正：UI 是 `.height(X).padding(top=6)`，**footprint 就是 X**（padding 在内部吃掉），预算里不该再加 6dp
- 余量分配加 **10dp 安全边界**（`BONUS_SAFETY_DP`）：预算是算术模型，与真实布局可能差几 dp，宁可留白也不顶出滚动条
- 滚动列末尾那个 `Spacer(8.dp)` 删掉（间距已由 `spacedBy` 给，它只会白增滚动范围）
- `ScreenshotTest`：Robolectric NATIVE 模式把主屏渲染成 PNG（RX / TX 各一张，822×1784）存到 `app/build/screenshots/`，**不装 APK 就能看设计**
- 三个 UI 测试类共用一份 `fixtureVm`（`TestFixtures.kt`）：fixture 形状写错过一次（`scope_spans` 当成数组 → fullState 被静默丢弃），只留一份就不会再分叉
- 测试 **debug 154 / release 142 全绿**

## [1.1.21] — 2026-10-06

用户要求：各区域的说明性文字占位置，功能用户都知道，去掉以节省空间。

- **分区标题全部取消**（仪表 / 控制 / 调谐 / 记忆频道 · 长按保存 / 点按调用）：不再只是紧凑档隐藏，`ScreenFit.showSectionLabels()` 全档位返回 false，卡片分组与控件本身的文字已足够说明用途
- **频谱下那行红色 VFO 频率删掉**（`7.117`）：与顶部主频重复，标尺本身已有红线 + 三角标出 VFO → 省 15dp 纵向（`SPECTRUM_CHROME_DP` 31 → 16）
- **状态行瘦身**（内容估宽 269 → 210dp）：去掉 `RTT·J`（**移到诊断行**，新增 `RTT:` 字段，抖动 `J:` 本来就在）、去掉 `Serial` 三字（只留状态点，点按仍有文字说明）、`录音` 两字改 `⏺` 图标（录音中仍显示时长）
- **PTT 去掉「按住说话」副标**；**音量行去掉 `Vol` 标签**（滑条 + 数值已足够）；记忆格的「空」字全档位去掉
- 🔴 **顺带修掉一个 v1.1.18 引入的功能丢失**：记忆频道的「管理」入口原本写在分区标题的 `trailing` 里，紧凑档标题一隐藏 → **手机上 `MemoryManagerDialog` 从 v1.1.18 起就打不开了**。改为记忆格行末的 `⋯` 图标按钮（26dp，无文字；标准档第二行用等宽 Spacer 保持列对齐），并加了 Compose 断言守住它
- 🐛 修 `val index = row * 3 + col` 写死 3 列：紧凑档是 1×6，靠 `row` 恒为 0 侥幸没出错，改成 `row * m.memoryColumns`
- 省下的空间照旧进频谱（余量封顶 80dp）：小米 360×744 频谱 164dp、360×728 148dp、荣耀/华为 204dp，全部一屏
- 测试 **145 项全绿**（Compose 冒烟测试新增 5 条断言：分区标题为 0、`7.117` 只剩 1 处、`Vol` 为 0、`⋯` 必须存在）

## [1.1.20] — 2026-10-06

- **ATR-1000（可选选件）没配置时，App 连碰都不碰它**：
  - 显示侧**本来就是对的**（已核实全链路）：`server.py` 里 `atr = None`（L162），只有 `if ATR1000_HOST:`（L2785）才建 `ATR1000Client`，否则保持 None（L2884）→ `fullState.atr1000Enabled = atr is not None`（L3645）→ App `if (atrEnabled)` 不渲染 ATR 行。配置读取还带 legacy 前缀回退（`config.py:_env`：`MRRC_*` → `FT710_*`）。
  - **连接侧有漏**：`ConnectionManager.start()` 无条件连 `/WSatr1000`。没装 ATR 的部署，服务端会 `accept` 后立刻以 **4000 "ATR1000 disabled"** 关闭 —— 每次会话白握手一次，还制造无意义的关闭事件。
  - 改为**惰性连接**：新增 `setAtrEnabled(Boolean)`（幂等、`@Synchronized`），由 VM 在 fullState 到达时调用；启用才 `connectAtr()`，禁用则关掉；`stopAll()` 清标志，新会话等 fullState 再决定（重连场景下 `start()` 只在"上次已知启用"时补连）。
  - 新增 `openedPaths`（本次会话请求打开过的通道）作为可观测点 + 测试断言面。
- **测试 +3 → 140 项全绿**：
  - `ATR channel stays closed until the server says it is enabled`：四路核心通道之外不多连；`setAtrEnabled(true)` 才出现 `/WSatr1000`；重复调用**幂等**；`stopAll` 后新会话不补连
  - `ATR tune is a no-op while the optional channel is absent`：没连 ATR 时 `sendAtrTune()` 返回 false 且不抛
  - `atr1000Enabled defaults to false when the server omits it`：fullState 缺该键 → false（否则会渲染出一条没用的 ATR 行，白占 26dp —— 紧凑档一屏已经塞满）
- **顺带修掉一个自己埋的坑**：给 `connect()` 加日志时，脚本把语句插进了 `onClosedCode` 的**默认 lambda**（`private fun connect(` 之后第一个 `{` 是默认参数的 lambda 而不是函数体），导致只有连接关闭时才记录、`openedPaths` 恒为空。**编译能过，是测试抓到的** —— 按参数默认值里带 lambda 的函数做文本插入时必须核对插入点。
- 说明：本机 `.env` 里 `FT710_ATR1000_HOST=192.168.1.63` 经 legacy 回退**是生效的**，且该设备 60001 端口实测可达 → 所以你自己这台看到 ATR 行属于正确显示。要在本机隐藏，把 `.env` 那两行注释掉再重启服务端即可（运行期配置，我没动）。

## [1.1.19] — 2026-10-06

- **5" 小屏（360×584）移出适配范围**（用户明确"不用考虑"）。适配下限写进代码：`ScreenFit.SUPPORTED_MIN_HEIGHT_DP = 728`（5.5" 直板机 + 三键导航），更小的屏滚动兜底；对应测试从"小屏超出可接受"改成"支持下限必须一屏放得下"。
- **屏幕余量不再留白，全部给频谱**：紧凑档算完后主流机型普遍还剩 25~145dp，原先只是在记忆卡和底栏之间空着。现在按 `bonus = min(可用高度 − 固定预算, 80dp)` 加到频谱显示屏高度上 —— 电台里最值钱的实时区域，瀑布行数固定 120，越高每行越清楚。

  | 机型档位 | 频谱高 | 其中余量 | 合计/可用 | 底部留白 |
  | --- | --- | --- | --- | --- |
  | 小米/红米 360×744（手势） | 139 → **164dp** | +25 | 744/744 | 0 |
  | 小米/红米 360×728（三键） | 139 → **148dp** | +9 | 728/728 | 0 |
  | 荣耀 400×832 | 139 → **219dp** | +80 | 808/832 | 24 |
  | 华为 Mate 432×880 | 139 → **219dp** | +80 | 815/880 | 65 |
  | 小米12 393×817 | 139 → **219dp** | +80 | 806/817 | 11 |
  | 平板 800×1200（标准档） | 187 → **267dp** | +80 | 1149/1200 | 51 |

  按构造安全：`bonus ≤ 可用 − 固定预算`，所以**加了余量也绝不会超出一屏**（`ScreenFitTest` 对全部档位断言）。用户在设置里调的 Spec H / WF H 仍是基准值，余量是叠加项，比例（FFT:瀑布）不变。
- 测试 **137 项全绿**（新增 2 组余量分配测试）

## [1.1.18] — 2026-10-06

### 🔴 修复：荣耀等中端机卡顿 + 声音几乎出不来（真机反馈）

三条根因，全部有代码证据：

1. **瀑布每帧重建整幅位图**（主线程 draw 阶段）：`850×120 = 102,000` 次查表 + 每帧 `IntArray(102000)` 分配（408KB）+ 整幅 `setPixels` + 缩放绘制。频谱 20~30fps → 每秒约 300 万次查表、12MB 垃圾。
   → 改**环形位图增量绘制**：位图固定 850×120，每帧只写新到的那一行（850 像素 + 一次单行 `setPixels`），再用两段 `drawImage` 展开成"最旧在上、最新在下"。**每帧成本降约 120 倍**。
   → 环形下标数学抽成纯函数 `Spectrum/WaterfallRing.kt`（`newRowCount` / `firstRingIndex` / `segments`）+ **7 组 JVM 测试**（含"整周期每格恰好写一次"、"回绕段行数之和 = filled"）。
2. **频谱流在主屏顶层订阅** → 每帧（20~30Hz）重组**整个主屏**（状态行 FlowRow、S 表弧、仪表、记忆格…）。
   → 拆出子组件 `SpectrumPanel` 自己 `collectAsState()`，每帧只重组这一块。
3. **音频线程是默认优先级**：主线程被打满时 `rx-player` 被饿死 → AudioTrack 欠载 → "声音几乎出不来"。
   → `Process.setThreadPriority(THREAD_PRIORITY_URGENT_AUDIO)`（必须在该线程内调用才生效）。

### 屏幕适配：大陆主流机型（小米/红米/华为/荣耀）一屏放得下

- 新增 `Data/ScreenFit.kt`（纯算术，**尺寸的单一数据源**）+ `UI/ScreenMetrics.kt`（CompositionLocal 下发）。按 `Configuration.screenHeightDp` 分档：**紧凑档**（≤900dp，覆盖直板机）/ **标准档**（平板、折叠屏展开）。
- 紧凑档收紧：顶栏 S 表 0.50 比例（74~116dp）、频谱按 **0.68** 压一档（仍尊重设置里的 Spec H / WF H 滑条）、仪表格 30→26、按键 34→32、芯片 28→26、音量行 →34、记忆格 **3×2 → 1×6**（46→40）、PTT 96→74、CQ/TUNE 66→58、卡片内边距 10/9→8/7、卡片间距 8→4dp、**不显示分区标题**（靠卡片分组区分）。
- 卡片内节奏统一由 `Panel(spacing=…)` 给，删掉所有 ad-hoc `padding(top=…)` —— 否则预算和真实布局会脱节。
- 关掉 M3 的 48dp 最小交互尺寸（`LocalMinimumInteractiveComponentSize provides 0.dp`），否则音量行被撑到 48dp、直接吃掉一屏预算。
- **预算可测**（`ScreenFitTest`，9 组）：用真机可用高度断言"一屏放得下"——

  | 机型档位 | 合计 | 可用 | 结果 |
  | --- | --- | --- | --- |
  | 小米/红米 360×744（手势导航） | 719dp | 744 | ✅ |
  | 小米/红米 360×728（三键导航） | 719dp | 728 | ✅ |
  | 荣耀 400×832 | 728dp | 832 | ✅ |
  | 华为 Mate 432×880 | 735dp | 880 | ✅ |
  | 小米12/Pixel 393×817 | 726dp | 817 | ✅ |
  | 412×892 | 731dp | 892 | ✅ |
  | 平板 800×1200（标准档） | 1069dp | 1200 | ✅ |
  | 小屏 5" 360×584 | 719dp | 584 | ⚠️ 超 135dp → 滚动兜底 |

- 测试 **135 项全绿**（新增 WaterfallRing 7 + ScreenFit 9）

## [1.1.17] — 2026-10-05

### 🔴 修复：v1.1.16 启动即崩溃（装上打开就退出）

- **根因**：为了把主频显示屏与 S 表做成等高，顶栏写了 `Row(Modifier.height(IntrinsicSize.Min))`，而这一行里两个子项都含 `BoxWithConstraints` —— Compose 的 `SubcomposeLayout` 家族**不支持 intrinsic 测量**，布局阶段直接抛 `IllegalStateException`：
  > Asking for intrinsic measurements of SubcomposeLayout layouts is not supported. This includes components that are built on top of SubcomposeLayout, such as lazy lists, BoxWithConstraints, TabRow, etc.
- **证据（不是猜）**：从 `~/.gradle/caches` 的 `ui-release.aar`（compose-ui 1.7.6）拆出 class，字节级搜到上面这条原文，出处 `LayoutNodeSubcompositionsState`
- **修法**：等高改用**显式高度** `Row(Modifier.height(meterH))`（`meterH` 本来就由屏宽算出），删除 `IntrinsicSize`；视觉效果不变（显示屏与 S 表仍等高）

### 新增门槛：`UiLayoutSafetyTest`（这类崩溃以后在构建阶段就拦住）

静态扫描 `src/main/java`：某个函数体里**同时**出现 `IntrinsicSize.Min/Max/Fixed` 与 SubcomposeLayout 家族（`BoxWithConstraints` / `Lazy*` / `TabRow` / `SubcomposeLayout`）即失败。已验证：把 bug 放回去 → 测试红；改回来 → 绿。

顺带修掉三个会让门槛**静默失效**的坑（都是实测踩到的）：
1. 函数体提取必须先**配对跳过参数列表** —— `onToggleFullscreen: () -> Unit = {}` 的 `{}` 会被当成整个函数体，扫描范围变成空
2. 扫描前**剥注释**（保持字符偏移）—— 否则我自己在代码里写的"不能用 IntrinsicSize"注释会被判违规（第一版就误报了）
3. `app/build.gradle.kts` 给 Test 任务声明 `inputs.dir("src/main/java")` —— 否则改源码后 Gradle 判 UP-TO-DATE **直接跳过测试**，门槛等于没有

测试 119 项全绿。

## [1.1.16] — 2026-10-05

- **状态行改成全宽单行**（真机反馈"字体小些/最好一行能装下"）：
  - 原先它挤在左列（约 187dp）里，被折成三行。现在移出左列、占满页面宽度
  - 字体降到 8.5~9sp、行高 32→26dp、项间距 7→5dp；`⛶/⏻` 改 26dp 小按钮（最小宽 30dp）
  - 内容瘦身：`Serial` 文字去掉只留状态点（点按出说明）；速率与 RTT 合并成紧凑格式 `↓128↑128`、`RTT23·J180`；发射时该段自动换成 `TX pk:`（此时 RX 本来没有码率）
  - 估宽 **269dp**，344dp 页面余量 75dp；即使叠加"只读 + 无声 + TX pk"也 ≤343dp → **一行装下**（FlowRow 仅作极窄屏兜底）
- **波段 / 模式 / VFO 移进主频显示屏上沿**（真机面板的层次：左 `15m · USB`，右 `VFO-A`）
  - 点显示屏上沿的 `VFO-A/B` 仍可切换；波段/模式的选择器仍在"控制"卡片的五键行（长按）
  - 主频显示屏与 S 表**等高**（`IntrinsicSize.Min` + `fillMaxHeight`），顶栏看起来是一台机器而不是两块拼图
- 结构 diff 命中一项（`VFO-${activeVfo}` 芯片消失）→ 已核实为有意迁移，`vm.sendSet("vfo", …)` 仍有两处调用点，能力未丢
- 测试 118 项全绿

## [1.1.15] — 2026-10-05

### 🔴 修复：v1.1.14 误删主屏控制行（严重回归）

v1.1.14 的包**缺少**：五键行（模式 / 波段 / 滤波 / ATT / PRE）、芯片行（NR / NB / AN / COMP / ATU）、音量滑条、步进（◀◀ ◀ step ▶ ▶▶）、VFO 行（VFO-A / VFO-B / A=B / SPLIT）。

- 原因：改 ATR 行时脚本替换的范围一直划到"录音入口"，中间所有控制行被一并吞掉；JVM 单测与 lint 都覆盖不到 UI 结构，所以没被拦住
- 处置：从 v1.1.13 取回整段控制行并插回原位；**如果你装了 v1.1.14，请直接升级到 v1.1.15**
- 防线：此后 UI 结构性改动一律做**结构 diff**（PadBtn/SmallChip/MeterCell 标签、`vm.*` 调用、`state.*`/`prefs.*` 字段、组件定义的集合比对），少了任何一项就不发版

### 界面美化（本轮）

- **设计令牌与表面体系**：新增 `UI/Surfaces.kt` —— 三层表面（内凹显示屏 `Inset` / 卡片 `Panel` / 按键 `Key`）+ 顶部高光 `Hairline` + 淡描边 `Stroke` + 统一圆角，颜色不再各处写死
- **主频显示屏**：内凹玻璃罩 + 琥珀辉光（`Shadow`），末两位（10Hz）淡化缩小 86%，做出真机读数的层次；字号仍按可用宽度自适应
- **频谱一体化**：瀑布 + 标尺 + VFO 红标装进同一块内凹显示屏（中间 1px 高光分隔），不再是三块散件
- **分区卡片**：仪表（PWR/ALC/SWR/Id/Vd + ATR）、控制（五键 + 芯片）、调谐（音量 + 步进 + VFO）、记忆频道 —— 四组各自装进圆角卡片，带小字距分区标题
- **按键质感**：`PadBtn` / `SmallChip` / 记忆格 / CQ / TUNE 统一为「凸起面 + 顶部高光 + 描边」，按下**缩放 0.95~0.97 + 变暗 + 涟漪**；芯片改药丸形
- **仪表条**：圆角胶囊 + 暗轨道 + 同色渐变填充（原来是方角平涂）
- **记忆格**：已存频道=琥珀微光底 + 琥珀描边，空=暗面；46dp 高、10dp 圆角
- **PTT**：常态暗红渐变凸起键 + "按住说话"副标；**发射时外发光（红晕 shadow）+ 提亮 + 白描边 + 字号微增**，松手动画 120ms 回落（`release()` 安全铁律未动）
- **底部栏**：竖向渐变面 + 顶部 1px 高光，与内容区分层
- 测试 118 项全绿

## [1.1.14] — 2026-10-05

真机反馈的一轮"瘦身 + 精修"：

- **S 表精修**：轨道改成弧形导轨（暗底 + 已走部分铺 Web 同款绿→黄→橙→红渐变）、主/次刻度长短分明、指针为红点压弧 + 白芯红线、COMP 条改圆角细条、面板底改极淡竖向渐变
- **删掉两行**：① 机型名 + 「实验性」徽章行；② 设备诊断行（A:/F:/D:… 那行）→ 都挪到 **设置页「设备 / 诊断」**（排查时照旧能取到，主屏不再有杂讯）
- **删掉频谱下方的 S 表直条与数字**（`SMeterBar` 整个删除；右上角弧形表已覆盖该信息）
- **录音入口不再独占一行**：改成状态行里的紧凑芯片（录音中显示红点 + 时长）
- **天调参数不再单独一行**：`CL/LC L=… C=…`（离线时"ATR 离线"）并进 ATR 行，成为第 3 格，ATR 行 4 格
- **字号降两号**：`☰` 19→15sp、模式徽章 11→9sp、状态行 `VFO-A/B` 芯片 11→9sp（`PadBtn` 新增 `fontSize` 参数）
- 顶栏状态行重写为干净的 FlowRow 结构；测试 118 项全绿

## [1.1.13] — 2026-10-05

- **S 表改成右上角独立区域，尺寸按屏幕自适应**（真机反馈"太小了、不要受限于频率的字高度"）：
  - 顶栏改两列：左列 = 主频 + 状态行（`FlowRow`，☰ 挪到这里）；右列整块给 S 表
  - S 表宽 = 页面宽 × 44%（夹在 140–240dp），高 = 宽 × 0.64（夹在 96–168dp）→ 手机 158×101dp、平板 240×154dp（旧版 116×34dp）
  - 弧内部全部随区域缩放：标签字号（8–12sp）、S 值读数（10.5–17sp）、刻度高、线宽、COMP 条厚，按短边比例算
  - 读数升级：左上大号 S 值 + 右上相对 S9 的 `dB`，底部 COMP 条 + 标签
  - 主频因此降为 ~32sp（344dp 宽手机）；把 ☰ 移出主频行就是为了让它吃满左列
- 测试 118 项全绿

## [1.1.12] — 2026-10-05

- **主频右侧新增 FT-710 面板样式的 S 表**（用户要求"按照这个样子"）：
  - 弧形刻度（二次贝塞尔）+ 16 条刻度线 + 8 个标签 `1 3 5 7 9 +20 +40 +60 dB`，刻度/标签沿用 Web 的 `SMeter.MARKERS/LABELS`（只是画在弧上）
  - 红针（当前位置的线与圆点）+ 左上角实时 S 值读数
  - 底部 COMP 细条（面板上那根压缩表）：发射时用 ALC 驱动
  - 几何（`SMeter.arcX/arcY/labelXPositions`）为纯函数，新增 4 组 JVM 测试（端点/对称/单调 + 逐标签不重叠——这条测试当场抓到 `+20/+40` 在 100dp 内会压字，据此把面板加宽到 116dp 并把弧区让出 `dB`）
- **顶栏重排**：第 1 行只留 `☰ · 主频（自适应） · S 表`，`⛶/⏻/VFO` 与波段/模式/统计一起进状态行，状态行改 `FlowRow`（窄屏自动折行，不再溢出）；行内小项统一 32dp 行高垂直居中
- 测试 118 项全绿

## [1.1.11] — 2026-10-05

- **修频谱下方频率标注**（真机反馈）。旧实现有三个问题，逐条对齐 Web `renderFreqScale` / `_freqStep` / `_formatFreqLabel`：
  - **用了 `scope_start_freq`**：服务端恒为 CENTER 模式，该字段调谐后滞后 → 标尺读数与瀑布/点击位置对不上。改为 **VFO ± span/2** 计算
  - **固定 6 等分刻度** → 改为自适应步进（200/500/1k/2.5k/5k/10k/25k/50k/100k，屏幕上约 8~12 个）
  - **标签位置与格式**：改为按真实频率位置绘制（Canvas），格式随步进变化（`7050.0k` / `7050k` / `7.05` / `7.050`）
- 新增 `Data/FreqScale.kt` + 5 组 JVM 测试（步进表、格式、居中范围、刻度数量与位置）
- 测试 114 项全绿

## [1.1.10] — 2026-10-05

- **继续修发射"极微弱/没功率"**（二次真机反馈）。核对过服务端 TX 链路（`_feed_tx_from_uplink` 无软件增益）与 Web TX 链路（`_txMicGainNode` 默认 1.0=unity，上限 2×）——差异来自**采集器件电平**（手机麦比 PC 耳麦低十几 dB），不是链路丢包。三项改动：
  - **采集源探测 + 自动回退**：每个候选先探 700ms，没数据就换下一个（`UNPROCESSED@48k → MIC@48k → UNPROCESSED@44.1k → MIC@44.1k`，**不含 VOICE_COMMUNICATION**）。某些机型 `UNPROCESSED` 能 `STATE_INITIALIZED` 却永远不给样本，旧实现会静默无声
  - **🎙 Vol 上限 200 → 400（4×），默认 100 → 150**：手机麦需要补偿；Web 的 unity 默认在手机上就是"极微弱"
  - **发射时状态行显示 `TX pk:N`**（本帧峰值）：按住 PTT 一眼看到调制度，现场直接调 🎙 Vol / 电台 Mic Gain
- 诊断行 TX 段补 `vol:`（当前软件增益）
- 测试 109 项全绿

## [1.1.9] — 2026-10-05

- **修复设置页滑块"调不了"**（用户反馈：RF PWR / RF Gain / NR Level / NB Level 在菜单里拖完就弹回）：设置页写了 `vm.version.collectAsState()` 但**没有读出返回值**，Compose 因而从不因 `stateUpdate` 重组——`state.rfPower/rfGain/nrLevel/nbLevel` 永远停留在首次打开时的值，松手即被旧值弹回。现在真正订阅状态版本，并把四个服务端值放进 `remember(stateVersion)` 重算（拖动中的本地值仍由滑块自己记住）。Floor/Ceil/Vol 这些"能调"的滑块其实只是因为写 DataStore 顺带触发了整页重组，掩盖了此 bug
- **修复发射"出不去功率"/话音极小**：`AudioSource.VOICE_COMMUNICATION` 会强制 AGC/降噪把话音压下去；Web 是明确 `echoCancellation/noiseSuppression/autoGainControl: false`。改为优先 `UNPROCESSED` → `MIC`（48k 优先、44.1k 兜底），并在诊断行加 `src:` 与 `pk:`（本帧峰值），方便看清调制度
- **修复 RX 延迟随时间涨到秒级**：抖动缓冲改为 Web `rx_worklet_processor.js` 的时间水位（冷启动 220ms / 欠载恢复 90ms / **硬上限 800ms 丢最旧帧**），并在进入 TX 时 flush；早期实现是无上限队列，卡过一次后永远落后（到达速率=消费速率，差额再也追不回来）。诊断行加 `Dr:`（丢帧）/`Un:`（欠载）
- 麦克风权限：登录后主动申请 `RECORD_AUDIO`（缺权限时 TX 采集静默失败 = 无调制无功率），并把采集错误接到界面错误条
- 测试 109 项全绿

## [1.1.8] — 2026-10-05

- **修复"发射经常出不去功率"**（用户反馈；Web 浏览器同机正常）。根因是 **App 从未申请过 `RECORD_AUDIO` 运行时权限**，而 `TxAudioCapture.start()` 在无权限时**静默返回**、`onError` 又没接线——结果：PTT 命令发到服务端、电台键控，但一个麦克风采样都没有，SSB 无调制 = 没有功率。浏览器有麦克风权限，所以 Web 正常
  - 登录成功后一次性申请麦克风权限（拒绝时给出可操作提示：系统设置 → 应用 → 权限 → 麦克风）
  - `tx.onError` 接到界面错误条（采集失败不再静默）
  - 诊断行 TX 段加权限状态：`TX[rec mic:ok 48000 R:… X:…]`，`mic:NO` 一眼可见
- 服务端无需改动：`_claim_tx_owner_for_token` 在按键时把 TX 上行判给按键会话（浏览器 + App 并存也正确）
- 测试 109 项全绿

## [1.1.7] — 2026-10-05

- **修复 S 表显示与数字**（用户反馈），三处都对着服务端/Web 校准过：
  - `s_unit` 服务端是**显示字符串**（`"S9"` / `"+20"` / `"+60"`），App 之前按 `Int` 解析 → 永远显示 `S0`；现在原样显示
  - `s_meter_dbm` 是**相对 S9 的 dB**（S9 = 0 dB 参考），之前标成 `dBm`；现在显示 `X dB`
  - 填充比例改为 `raw/255`（旧实现 `raw/32`，一有信号就顶满）；刻度补上 `+60`；条改为 Web `renderSMeter` 的横向渐变（绿→黄→橙→红）+ 16 条刻度线（`[0,12,27,…,255]`）
- 测试 105 → 109 项（新增 S 表标尺 3 项 + `s_unit` 字符串解析 1 项）

## [1.1.6] — 2026-10-05

- **PTT 按钮高度 +50%**（用户反馈）：64 → 96dp，标签 18 → 22sp；同一行的 CQ / TUNE 保持 64dp 垂直居中
- 测试 105 项全绿

## [1.1.5] — 2026-10-05

- **修复设置页无法返回**（用户反馈：进去后只能退出登录）：设置页加顶部「← 返回」与底部「返回主屏」，并用 `BackHandler` 接管系统返回键/手势——在设置页按返回回主屏，不再直接退出 App
- 测试 105 项全绿

## [1.1.4] — 2026-10-05

- **尊重系统窗口插入区**：targetSdk 35 在 Android 15 上强制 edge-to-edge，之前顶部内容画在系统状态栏底下（用户反馈"手机/平板原来的显示没保留"）。现在根布局应用 `WindowInsets.safeDrawing`：顶部给状态栏留出空间、底部避开导航/手势条；并把状态栏/导航条图标设为浅色（深色背景上可读）
- **主频字号翻倍**：32 → 64sp，并按可用宽度自适应（手机不溢出、平板拿满 64sp）
- 测试 105 项全绿

## [1.1.3] — 2026-10-05

- **修复聚合闸门单点故障**（真机：控制通、频谱通，但 RX 无声且 PTT 不键控 → 无功率/无话音）：`connectedFlags` 是非线程安全的 `mutableSetOf`，被 4+1 路 OkHttp 回调线程并发 add/remove，丢一个 add 就再也不会补齐 → 四路聚合永不成立；而 `rxPlayer.start()` 与 `PTTManager.press()` 都挂在这个聚合上，频谱与控制却不挂 → 症状完全吻合。改用 `ChannelFlags`（`ConcurrentHashMap.newKeySet`）+ `@Synchronized updateConnected`
- **拆掉单点闸门**：RX 播放只看 `/WSaudioRX` 自己的在线状态（`onAudioRxChange`）；PTT 的 `isCtrlConnected` 只看 `/WSradio`（与 Web `ptt_manager.js` 语义一致，不再等音频通道）
- 诊断行扩展：补每路通道标志 `ch:R+ A+ T+ S+` 与 TX 侧计数 `TX[rec 48000 R:样本 X:Opus帧] tx:<tx_status>`，一条截图即可定位 RX/发射各自的断点
- 测试 101 → 105 项全绿（新增 ChannelFlags 并发不变量 4 项）

## [1.1.2] — 2026-10-05

- **修复 JNI 的 Opus 帧长错误**：`GetArrayLength` 对 `jshortArray` 返回的是**样本数**，编码/解码却都传了 `len/2` → 每包只按 10ms 处理（RX 只播一半、TX 半速）。现按 960 样本（20ms@48k）收发
- **新增设备侧音频诊断行**（状态行下方等宽小字），定位“控制通、频谱通、没声音”卡在哪一段：
  - `A:on/off` 播放器是否在跑（`on` 说明连接聚合已齐、`start()` 已调）
  - `F:` 收到的 `/WSaudioRX` 帧数 · `D:` 解码样本总数 · `S:` 频谱行数
  - `J:` 抖动缓冲毫秒 · `G:` 当前播放增益（`0.00` = 被 TX 静音卡住）
  - `T:` AudioTrack 状态（3=PLAYING / 1=STOPPED / -1=未创建）· `W/E:` 写成功/失败次数
- 测试 101 项全绿

## [1.1.1] — 2026-10-05

- **修复：真机上无 RX 声音、无频谱**（控制正常）。两个 v1.0.x 遗留接线缺口，规划期与 JVM 单测都看不到（测试注入的是 null 播放器/处理器）：
  - `RxAudioPlayer.start()` **无任何调用点**：`running=false` 时 `onFrame` 直接丢弃所有音频帧 → 永远静音。现在音频播放随连接聚合启停（`MainViewModel.onConnectionChange`），`start/stop` 自身幂等
  - `MainViewModel._waterfall/_fft` **无任何写入点**：频谱帧只喂了 `SpectrumProcessor`，UI 流始终为空 → 瀑布/FFT 空白。现在 `onSpectrumFrame` 解析后推送两个流
- 新增回归测试：频谱帧能到达 UI 流；音频播放器随连接聚合启停（虚拟播放器计数）
- 测试 99 → 101 项全绿

## [1.1.0] — 2026-10-05

- **修复阻断缺陷**：v1.0.1 无法解析真实 `fullState`——服务端 `bands` 是对象数组（`name/start/end/bsr/default_freq`）、`filterTables` 是 `[idx,hz]` 数对，而 DTO 写成了 `List<String>/List<Int>`，每次解码抛异常、事件被丢弃，登录后一直“连上但无状态”。现按真实形状解析并用与服务端同形的 fixture 锁死（D0）
- **量程修复**：Scope SPAN 改用服务端 `capabilities.scope_spans`（`civ27` 半幅 ×2），旧版“50k/100k/1M”实际发的是 1k/2k/5k；标尺/点击 QSY 与设置页共用同一张表
- **主屏对齐手机端 Web**：点击瀑布/FFT QSY、点击频率数字输入 MHz、ATR1000 行（PWR/SWR/L-C + TUNE，含自动调谐阶段提示）、状态行码率 ↓↑/RTT/抖动、无声告警、TUNE 状态、连接开关 ⏻、全屏 ⛶、记忆频道 label、未验证机型“实验性”徽章
- **设置对齐**：Scope 面板（全量程/SPD/6 套配色/Floor/Ceil/Spec H/WF H）、RF Gain（0-100%↔0-255）、Mic Gain（本地持久化并在重连后回推）、🎙 Vol、🔊 Vol、NR/NB 电平、波段/模式选择器、Memory Manager（含清除）、机型与版本显示
- **新增**：Cloud Hub 接入向导（`/api/cloud/state|apply|refresh|restart`，含 `cert_reload_required` 的重启流程）、「🐞 遇到问题」与「连接设置」浏览器入口
- **音频**：本机播放音量（web 🔊 Vol 语义）+ 每种机型的 `audio_gain_boost`（FT-710 = 10×）+ TX/TUNE 期间静音防自噪回声；TX 采集 48k 优先、只给 44.1k 时 882↔960 重采样；Mic Vol 本机软件增益
- **后台接收**：`mediaPlayback` 前台服务 + 常驻通知（可断开），退后台继续听；TX 仍在 `onStop` 无条件释放
- **录音面板**：进度拖动 seek + 列表合计（条数/字节）
- **测试**：JVM 单测 52 → 99（协议真实形状、能力表、频率解析/QSY、ATR、重采样、增益、6 套调色板锚点、Cloud REST）；`test + assembleDebug + lintDebug + assembleRelease` 全绿
- 发版：`versionCode 3`；APK 与官网（en/zh）下载卡同步更新

## [1.0.1] — 2026-10-03

- **界面按手机端 Web 全量重做**（用户要求「根据手机端 WEB 更新」）：设计令牌逐字取自 `static/ft710.css :root`（`#1a1a1a` 底 / `#f59e0b` 琥珀 / `#ef4444` 红 / 圆角 6·10·14 / 等宽频率），新增 `UI/Theme.kt` 挂成全局 Material3 深色主题，登录/设置/录音面板一并继承
- 主屏布局对齐 Web：`☰ + 07.013.50` 大号琥珀频率 + VFO 徽标 → 状态行（波段 / 琥珀模式徽章 / RX·TX / Serial 点）→ **蓝色 jet 瀑布 + 青色 FFT + 红色中心标记 + 琥珀频率标尺** → 分段 S 表（S1…+40 刻度）→ 仪表 PWR·ALC / SWR·Id(青)·Vd(紫) → 五键行 → NR·NB·AN·COMP + ATU 芯片 → 音量滑条 → `◀◀ ◀ [1k] ▶ ▶▶` 步进 → VFO-A/B·A=B·SPLIT → 录音入口 → 记忆格；底部固定**红 PTT + CQ + 黄 TUNE**
- 瀑布配色改为实现 Web 的 `WF_PALETTES.jet` 分段函数，逐像素一次成图（Bitmap + 256 色查表），替代原逐行 drawRect
- 波段循环表移植 Web `DEFAULT_BAND_CYCLE`（12 波段含默认频率，未知波段→80m、末位→160m）
- 新增 JVM 测试：波段循环 4 条、jet 调色板锚点 2 条（共 52 条全绿）
- 发版：`versionCode 2`；APK 与官网下载卡同步更新
- `release.sh` 修复：同步刷新官网 hero 安卓按钮上的版本文字（旧版只改下载卡，导致按钮写着 v1.0.0 而链接已指 v1.0.1）；找不到该按钮时直接报错，不再静默放过

## [1.0.0] — 2026-10-03

- 首个公开发布：官网签名 APK（LAN + Cloud Hub 接入），显示名 MRRC Modern，应用图标，minSdk 26
- 新增：txhb 发射心跳（声明服务端活性闸门能力，AD-007 V2.63 / SDD15 §15.6）
- 新增：录音面板——启停、列表、本地播放 + 拖动进度、导出（系统分享）、删除（AD-017）
- 新增：一键 CQ 呼叫，含进度与中止（AD-020）
- 修复：连接指示灯永远灰；设置页不可达；只读登录（4003）静默失败
- 发布：`release.sh` 一键构建/签名/上传/线上 SHA-256 复核；keystore 仓库外保管
