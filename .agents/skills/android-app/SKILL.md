---
name: android-app
description: MRRC Modern 安卓客户端（FT710Android/）的构建、真机分诊与 APK-only 发布——JVM 单测/Release 门槛、release.sh --apk-only 与 publish-card.sh 的边界（绝不跑全站 deploy）、真机反馈按状态行诊断行（A/F/D/J/G/T/W/E/Dr/Un/ch/TX/pk）分段定位、以及固定陷阱（fullState 真实形状、s_unit 字符串、scope_span 值域、四路聚合闸门、Opus JNI 帧长、Compose collectAsState 必须读出、抖动缓冲水位、麦克风采集源/AEC、edge-to-edge insets）。当需要出安卓包、修安卓真机问题（没声音/没频谱/没功率/延迟涨/滑块调不了/进设置出不来）、判断"是 App 还是服务端"、更新官网安卓下载卡、或改动 FT710Android/ 下任何代码时使用。
license: GPL-3.0
metadata:
  repo: HAM/hub/mrrc_modern（安卓线：worktree .worktrees/android-v1.0.0，分支 feat/android-1.0.0）
  design: docs/superpowers/specs/2026-10-05-android-client-v1.1.0-parity-design.md
  plan: docs/superpowers/plans/2026-10-05-android-client-v1.1.0-parity.md
  app-doc: FT710Android/CLAUDE.md（协议事实/不变量全文）
  build-guide: FT710Android/BUILD_GUIDE.md（签名/密钥/命令）
---

# MRRC Modern 安卓客户端

## 何时用 / 何时不用

**用**：要给安卓出包或修安卓问题；用户报"真机上没声音/没频谱/没功率/延迟越来越大/某个滑块调不了/设置退不出来"；要判断症状落在 App 还是服务端；要更新官网安卓下载卡；要改 `FT710Android/` 下任何代码。

**不用**：服务端/Web 本体 → 仓库根 `AGENTS.md` 与 `sdd-guardian`；Windows/macOS 安装包 → `windows-installer` / `macos-installer`；发版全链路与热修通道 → `mrrc-release`。

## 30 秒分诊：先读状态行诊断行

主屏状态行下方有一行等宽小字（每秒刷新），把安卓链路分段。**先要这一行，再动手**（`FT710Android/CLAUDE.md` 有完整表）：

```
A:on F:1234 D:1184640 J:180 G:5.02 T:3 W:6200 E:0 Dr:0 Un:2 S:120 ch:R+ A+ T+ S+ TX[off mic:ok 48000 src:1997 pk:812 R:0 X:0] tx:0
```

| 读到 | 断点 |
| --- | --- |
| `ch:` 里有 `-` | 那一路 WS 没连上（`R`=radio `A`=audioRX `T`=audioTX `S`=spectrum）；`A-` → 播放器不会启动，`R-` → PTT 会被拒 |
| `A:off` | RX 播放器没跑（`/WSaudioRX` 未在线） |
| `A:on F:0` | 音频帧没到（服务端停发或通道假连） |
| `F>0 D:0` | 解码失败（JNI/帧长） |
| `D>0 J:0` | 播放循环没消费（AudioTrack 起不来） |
| `G:0.00` 非发射 | 被 TX 静音卡住（`tx_status` 非 0） |
| `T:-1` / `T:1` | AudioTrack 未创建 / 未在播 |
| `E:` 涨 | 写 AudioTrack 失败 |
| `Dr:` 涨 | 延迟被 800ms 上限夹住（正常自愈）；长期 `J:`>500 才是问题 |
| `TX[mic:NO ...]` | 麦克风权限没给（TX 采集静默失败 → 没调制 = 没功率） |
| `TX[..., pk:0]` 按住说话 | 采集到了但全是 0：采集源/音量问题（`src:` 看采集源） |
| `TX[vol:100 ... pk:300]` | 电平偏低：调大 🎙 Vol（0..400）或电台 Mic Gain |
| `TX[..., pk:几十]` | 调制度太小：换 `UNPROCESSED`/调 `🎙 Vol`（默认 150，可到 400）/电台 `mic_gain` |
| `tx:1` 但没功率 | 电台在发射、缺调制（SSB 无话音 = 无功率） |

## 构建与门槛

```bash
cd FT710Android
export JAVA_HOME=$(/usr/libexec/java_home -v 17)   # AGP 8.x 需 JDK 17
export ANDROID_HOME="$HOME/Library/Android/sdk"
./gradlew test assembleDebug lintDebug              # 日常门槛
./gradlew test assembleDebug lintDebug assembleCar       # 车机版（car 构建类型，与手机版共存）
./gradlew test assembleDebug lintDebug assembleRelease   # 发版前四连
```

- 纯逻辑必须 JVM 单测（协议/能力表/频率解析/S 表/重采样/增益/调色板/Cloud REST/ChannelFlags）；UI 靠 build + 真机验收。
- 提交前 `python3 .agents/skills/sdd-guardian/harness/sdd_context.py check --staged` 必须 clean；每任务一次 commit。
- 工具链/签名/密钥见 `BUILD_GUIDE.md`；缺 `keystore.properties` 时 `assembleRelease` 直接失败（故意）。

## 发布：两条命令，边界明确

```bash
cd FT710Android
./release.sh --apk-only     # 构建手机版 + 车机版 → 签名核对 → 上传两组 APK（版本化 + 稳定别名）→ 线上 SHA-256 复核
./publish-card.sh           # 抓线上页面 → 只改 android-download / android-car-download 标记块与 hero 安卓按钮 → 传回 → reload nginx → 复核
```

**铁律**

- **绝不跑不带 `--apk-only` 的 `release.sh`，绝不跑站点全站 `deploy.sh`**：站点树（`~/HAM/website/mrrc_modern` → `/Users/cheenle/HAM/mrrc_modern/website`）与 Windows/macOS 发布波共用，全站部署会把对方的下载卡片回退（2026-10-05 实测：一次 Android 发版把线上 v1.25.3 刷回 v1.25.0）。
- 卡片改动只允许动 `<!-- android-download:start/end -->`（手机版）、`<!-- android-car-download:start/end -->`（车机版）标记块与 hero 的 `<i class="fab fa-android">` 版本号；`publish-card.sh` 会 diff 复核"除 Android 行外逐字节不变"。
- 🔴 **对方的全站部署会删掉 Android 别名 + 回退卡片**（2026-10-07 23:39 实测）：APK 在 `.gitignore` 里、不在他们 checkout，`rsync --delete` 式部署把 `downloads/MRRC-Modern-Android.apk` **整个删掉**（下载 404）、页面卡片打回旧版本号，而我上传的版本化 APK 反而留着。**处置：重跑一次 `./publish-card.sh` 即可完全恢复**（它开头自带别名自愈：`ssh sha256sum` 比对，不符就从服务器上的版本化文件 `cp -p` 回来；版本化文件也不对才从本地 dist 重传）。该分支已真实演练过。
- ⚠️ **验证别信 curl 的 200**：别名被删后 nginx `open_file_cache` 仍会用**已删除文件的旧 inode** 回 200 + 旧内容（一直被访问就一直不失效）。判真伪要用 `ssh sha256sum` 看真实文件，或 curl 下载后核对 SHA。
- 站点 nginx 开了 `open_file_cache`（valid 60s）：换文件后**必须** `systemctl reload nginx`，否则最长 60 秒仍在服务旧 inode（表现为"服务器文件已是新版、外网还回旧版"）。
- 稳定别名 `MRRC-Modern-Android.apk`（手机版）与 `MRRC-Car-Android.apk`（车机版，独立包名 `com.hamradio.ft710android.car`）永远指向最新 APK，卡片文字滞后不影响下载；`publish-card.sh` 对两个别名都做自愈。
- 版本号：`app/build.gradle.kts` 的 `versionCode`/`versionName` 递增（**当前 v1.1.47 / versionCode 50**；手机版与车机版共用同一版本号）；`CHANGELOG.md` 顶部加条目（中文，写"症状→根因→修法"）。

## 服务端协议事实（会咬人的那些）

- **`fullState` 真实形状**：`bands` 是**对象数组** `[{name,start,end,bsr,default_freq}]`；`filterTables` 是 `[[idx,hz]…]` **数对**；顶层还有 `radioDisplayName`、`capabilities`。DTO 按简单类型写会**整条解析失败**（事件被丢，表现为"连上但无状态"）。
- **`capabilities`**：`scope_spans` 值域决定 `scope_span`；`civ27` 的 `freq` 是半幅要 ×2；无 capabilities 时回退 FT-710 表。`filter_model` 决定滤波循环（`width_table` 策划表 / `fil123` 1→2→3），ATT/PRE 用 `att_steps/preamp_steps` 长度。
- **S 表**：`s_unit` 是**字符串**（`"S9"`/`"+20"`/`"+60"`）；`s_meter_dbm` 是**相对 S9 的 dB**（不是 dBm）；raw 0..255。
- **PTT 仲裁**（服务端）：按键会话成为 `_ptt_key_ws`（只有它能释放）；`_claim_tx_owner_for_token` 在按键时把 **TX 上行**判给按键会话——所以 App 与浏览器并存时，App 按键后其音频才会被采纳（多客户端本身不是故障）。
- **可选选件（ATR-1000）判定权在服务端配置**：`config.py` 读 `MRRC_ATR1000_HOST`（`_env` 带 legacy 回退 `MRRC_*` → `FT710_*`）→ 空则 `atr = None`（server.py L162/2785/2884）→ `fullState.atr1000Enabled = atr is not None`（L3645）。App 侧两条都要门控：**渲染**（`if (atrEnabled)` 才出 ATR 行）与**连接**（`ConnectionManager.setAtrEnabled()` 由 VM 在 fullState 时调用，启用才连 `/WSatr1000`；未启用时服务端 accept 后立刻以 **4000 "ATR1000 disabled"** 关闭，白握手）。紧凑档一屏已塞满，一行 26dp 很贵，没配就别渲染。加可选通道后用 `ConnectionManager.openedPaths` 断言"只连了该连的"。
- **ATU ≠ ATR**：`ATU` 芯片是电台**内置**天调，门控 `caps.has_atu`（FT-710 backend 为 True，有真实 `AC`/`set_tuner` CAT 命令）；ATR-1000 是**外接可选选件**。用户说"ATR"时先分清是哪一个。
- **只读登录**：`/WSaudioTX`、`/WSatr1000` 以 **4003** 关闭 → `listenOnly`（隐藏发射类 UI，连接判据去掉 TX 通道）。
- **ATR1000 / Cloud Hub REST**：见 `FT710Android/CLAUDE.md` 的 v1.1.0 增量一节（字段与阶段枚举逐字对齐）。

## 客户端不变量（改代码前必须知道）

1. **通道标志必须线程安全**：`Network/ChannelFlags.kt`（`ConcurrentHashMap.newKeySet`）。4+1 路 OkHttp 回调线程并发写，普通 `mutableSetOf` 丢一个 add 就永不补齐。
2. **播放器/PTT 各自只看自己的通道**：`onAudioRxChange` → `rxPlayer.start()/stop()`（只看 `/WSaudioRX`）；`PTTManager.isCtrlConnected` 只看 `/WSradio`。**禁止**把新功能挂到"四路全齐"的聚合上（聚合曾同时门控播放器与 PTT，造成"控制通、频谱通、无声、不键控"）。
3. **频谱帧要推到 UI 流**：`onSpectrumFrame` 解析后写 `_waterfall/_fft`，只喂 `SpectrumProcessor` 不会更新界面。
4. **Compose 订阅**：`collectAsState()` 的返回值**必须被读出**；`RadioState` 是普通可变类，靠 `vm.version` 驱动 → `val v by vm.version.collectAsState()`，服务端侧取值放 `remember(v) { … }`。
5. **抖动缓冲=时间水位**：220ms 冷启动 / 90ms 欠载恢复 / **800ms 硬上限丢最旧**，进 TX `flush()`（对齐 `static/rx_worklet_processor.js`）。无上限队列会让延迟永久增长。
6. **RX 增益** = `min(10, afVol/255 × audio_gain_boost)`，TX/TUNE 期间 0；**TX 采集源**优先 `UNPROCESSED` → `MIC`（**不要 `VOICE_COMMUNICATION`**：强制 AGC/降噪把话音压小），每个候选先探 700ms 无数据就换下一个；手机麦弱，`🎙 Vol` 默认 150、上限 400（4×）。
7. **JNI `frame_size` 是样本数**：编码/解码都传 960（20ms@48k）；`GetArrayLength(jshortArray)` 不是字节数。
8. **PTT 安全铁律不退化**：`release()` 无条件发 `ptt:false`；手势 `finally`；`onStop` → `forceRelease()`；看门狗 500ms×3；txhb 按键即发、每 500ms。
9. **权限**：登录后申请 `RECORD_AUDIO`（+13 的 `POST_NOTIFICATIONS`）；采集错误必须接到界面（`tx.onError`），禁止静默失败。
10. **平台外壳**：根布局 `WindowInsets.safeDrawing`（Android 15 强制 edge-to-edge）；状态栏浅色图标；设置页要有 `onBack` + `RootScreen` 的 `BackHandler`。
11. **瀑布必须增量绘制**：`SpectrumProcessor` 每帧 `addLast+removeFirst`（列表整体位移一格），所以"每帧重建整幅位图"= 850×120＝102,000 次查表 + 408KB 分配 + 整幅 `setPixels`，全在主线程 draw → 中端机（荣耀）卡到把音频线程饿死。用 `WaterfallRingBuffer`（环形位图只写新行）+ `WaterfallRing`（纯函数下标数学，有测试）。
12. **频谱流只能在子组件订阅**：`waterfall`/`fft` 每帧都变；在主屏顶层 `collectAsState()` 会让整屏（FlowRow / S 表弧 / 仪表 / 记忆格）以 20~30Hz 重组。订阅点必须在 `SpectrumPanel` 内。
13. **音频线程要设优先级**：`playLoop()` 第一行 `Process.setThreadPriority(THREAD_PRIORITY_URGENT_AUDIO)`（必须在该线程内调用）。UI 卡顿时这是"声音出不来"的最后一道防线。draw 阶段不要分配（位图/LUT/文本 layout 全部 `remember`）。
14. **尺寸单一数据源**：dp 只从 `Data/ScreenFit.kt` 出，经 `UI/ScreenMetrics.kt`（`LocalScreenMetrics`）下发；Composable 里不许就地写死。档位按 `Configuration.screenHeightDp ≤ 900` = 紧凑（大陆主流直板机），否则标准（平板/折叠屏）。卡片内节奏由 `Panel(spacing=…)` 统一给，卡内别再写 `padding(top=…)`。M3 的 48dp 最小交互尺寸已在根部关掉，否则音量行会吃掉预算。改任何高度/间距 → 跑 `ScreenFitTest`（真机档位断言"一屏放得下"）。
- **适配下限 = 360×728**（`ScreenFit.SUPPORTED_MIN_HEIGHT_DP`，5.5" 直板机 + 三键导航）。**5" 及以下不适配**（用户 2026-10-06 明确"不用考虑"），滚动兜底即可；别再为它压尺寸。
- **横屏（v1.1.33 起，2026-10-22）**：方向锁已去掉（跟随系统）。横屏走 `ScreenFit.isWide()` 分支——
  `工具行 → 主频 ｜ S表 ｜ 瀑布（同一行，等高）→ 仪表 ｜ 控制 ｜ 调谐 ｜ 记忆（一排，等高）`，
  整页仍是一条 `mainScroll`。**竖屏公式一行未改**，`ScreenFitTest` 有一条"横屏不许改变竖屏取值"的守卫。
  三个坑：① 横屏档位**不能**沿用竖屏的 900dp 紧凑阈值（会把平板横屏压成手机尺寸，另有 `LANDSCAPE_COMPACT_MAX_HEIGHT_DP = 560`）；
  ② 记忆格横屏 3×2，格宽必须用 `memoryCellWidthInCard(卡片宽, …)`（按整屏宽反推字号会大 ~2 倍 → 真溢出）；
  ③ 四卡与仪表行都**显式给高度**（`landscapeCardsHeight` / `landscapeInstrumentHeight`），绝不 `IntrinsicSize`。
  旋转**保持发射**：`MainActivity.onStop()` 用 `shouldReleaseOnStop(isChangingConfigurations)` 判定——
  配置变更不松手（否则"说着一半转手机 = 断话"），真退后台仍无条件释放；松手实现只有这一处。
  实测：728×360 滚 30dp（用户定案"尽量一屏、不够就滚"，上限 32dp），832×384 滚 6dp，892×411 及以上一屏；平板横屏富余很大。
- **频谱面板为 710 Console 式 panadapter**（2026-12-25 Instrument Blue，取代 2026-12-18 的 esp32-watch 布局；spec `docs/superpowers/specs/2026-12-25-instrument-blue-ui-design.md`）：顶部 `SPECTRUM SCOPE` + span 标题行 → 左侧 **18dp 相对 dB 轴**（`SCOPE_DB_AXIS_DP`，标签 `0/-20/-40/-60` + 每 10 dB 水平网格线；**相对 dB 不是 dBm**）＋右侧画布（上迹线区占 46%：亮蓝折线 `ScopeTrace` + 蓝色渐变填充 `ScopeFill` + 25/50/75% 竖向网格 + 中心 10dp 光标带；下瀑布区**最新一行在最上**、每行固定 **2dp**、Jet 64 级；**中间无间隙**）→ 底部五点频率轴（左/25%/VFO/75%/右 `MHz.kHz`，中心高亮）。发射中 panadapter 保持可见（冻结），顶部叠半透明 TX 信息条（`TX n s · PO x.x W · SWR x.xx` / `ALC · ID · VD`，秒数由 `LaunchedEffect`/`mutableIntStateOf` 自己计时）。
  归一化对齐 watch `spec_frame`（`Spectrum/ScopeLevels.kt` + `ScopeLevelsTest`）：850 bins→410 列，迹线列均值 / 瀑布列最大值；floor=列值 p20 EMA 3/4、peak=列最大值 EMA 7/8、`peak-floor≥24` 兜底；迹线高度 EMA 3/4；两者共用 floor/peak。设置页仅删 **配色**（固定 Jet）；**Floor/Ceil 保留**（默认 5/220 = 自适应，拖动后固定范围映射，v1.1.41 恢复）；**Spec H / WF H 保留**（默认 69/81，v1.1.40 恢复）。
  🔴 **Compose draw lambda 记忆化坑**：`Canvas { ... }` 若只捕获 `remember` 的 `levels`/`ring`（跨帧同实例），Compose 会复用上一帧 `onDraw`，真机画面冻住（v1.1.37 现场「频谱/瀑布不动」）；draw lambda 必须引用每帧变化的 `rows`/`fft`（`UiLayoutSafetyTest` 源码守卫），且 Robolectric `view.draw()` 绕 RenderNode 缓存测不出来。绘制定量化：迹线 2 次 drawPath（复用 Path），瀑布 2 次 drawImage（`WaterfallRing.visibleSegments` 两段连续行，取代逐行 30~40 次 drawImage 与 820 次 drawRect）。
  **频谱高度** = `round((Spec H + WF H) × spectrumScale) + 29`（`SCOPE_HEADER_DP 12 + SCOPE_GAP_DP 3 + SCOPE_SCALE_DP 14`），紧凑档 `spectrumScale = 0.74`、标准档 1.0；默认 Spec H = 69 / WF H = 81（合计 150，比例 0.46 = watch 46:54）→ **140dp / 179dp**。v1.1.37 曾误删高度滑块，v1.1.40 恢复；迹线占比 = `Spec H / (Spec H + WF H)`。曾有 `spectrumBonus` 已移除，别再自动填充。副作用高屏底部留白，内容顶对齐不裁切。
- 加新卡片/新行之前先看 `build/screenshots/one-screen-fit.txt` 的实测余量：小米三键 360×728 只剩 **36dp**，中档 384×816 剩 119dp，荣耀 400×832 剩 131dp —— **下限机型几乎没有余量**，再加东西就会开始滚动。
- **`IntrinsicSize` 绝不能包住 `BoxWithConstraints` / `Lazy*` / `TabRow`**（都是 `SubcomposeLayout`，不支持 intrinsic 测量）→ 布局阶段抛 `IllegalStateException` = **装上打开就退出**（v1.1.16 事故）。要跟固定尺寸的兄弟等高就**显式给高度**。异常原文可在 `~/.gradle/caches` 的 `ui-release.aar` 里字节级搜到（`LayoutNodeSubcompositionsState`）——**查崩溃先拿证据，别猜**。门槛：`UiLayoutSafetyTest`。
  - 写这类源码级门槛测试有三个静默失效坑：① 提取函数体要先配对跳过参数列表（`() -> Unit = {}` 的 `{}` 会被当成整个体）；② 扫描前剥注释（否则注释里提一嘴就误报）；③ Gradle 要给 Test 任务声明 `inputs.dir("src/main/java")`，否则改源码后判 UP-TO-DATE **跳过测试**。

- **对"参数默认值里带 lambda"的函数做文本插入，必须核对插入点**：`private fun connect(..., onClosedCode: (Int) -> Unit = {})` 之后第一个 `{` 是**默认参数的 lambda**、不是函数体。脚本按"第一个 `{`"插语句会把代码塞进默认 lambda → 语义全变（只有回调触发时才执行），而**编译照样通过**。这类改动只能靠测试兜住（本次是 `openedPaths` 恒空被断言抓到）。
- **文字不给 `color` 就是黑色**：`Text` 默认色取自 `LocalContentColor`，而 **M3 的 `MaterialTheme` 不提供它**（只有 `Surface` 提供），默认 `Color.Black` → 深色 App 里黑字压深底 = **完全看不见**（2026-10-08 登录页：实测 **1.07:1**，WCAG 小字要求 4.5:1；用户反馈"好多人看不见下边的小字"）。规矩：每个 `Text` 显式给色；根容器显式 `.background(...)`（`RootScreen` 已铺 `BgPrimary` 兜底，否则露出 `themes.xml` 的 `windowBackground #0B0B0C`）。
- **可读性门槛 `LoginScreenContrastTest`**：Robolectric `@GraphicsMode(NATIVE)` 真渲染 → 截位图 → 按语义节点 `boundsInRoot` 采样像素 → 算 WCAG 相对亮度对比度（小字 ≥4.5:1、大字 ≥3:1）。"布局对、节点在、就是看不见"这类问题 **build/lint/组合冒烟测试全都发现不了**，只有量像素才暴露。要让依赖 Android 专有 API 的界面能在 JVM 渲染就**抽窄接口**（`LoginCredentials`）传假实现，**别为测试改生产错误语义**（`SettingsStore` 一构造就要 `AndroidKeyStore`，Robolectric 没有）。
- **UI 冒烟门槛**：`app/src/testDebug/…/UI/MainScreenComposeTest.kt`（Robolectric + `ui-test-junit4`）用真实 `MainViewModel` + 真实 fullState 把整屏 measure/layout 一遍，专治"build 全绿但装上打开就退出"。四条固定坑：① `@Config(application = Application::class)`，否则 `FT710App.onCreate` 会去 `loadLibrary("opus_jni")` 直接 `UnsatisfiedLinkError`；② 测试必须放 `src/testDebug`（`ui-test-manifest` 只给了 debug 变体，`gradlew test` 会连 release 变体一起跑 → 必红）；③ VM 要在 `setContent` **外面**建；④ fixture 用服务端真实形状（`scope_spans` 是键控字典、模式名是独立的 `mode_name`）——形状错了 `parseWsEvent` **静默**变 `Unknown`、整条 fullState 被丢，只表现为"频率是 00.000.00"。断言用 `assertExists`（滚动视口外的节点"存在但不可见"），重复文案（`7.117`、`TUNE`）用 `assertCountEquals`。
- **发版别加 `--skip-tests`**：`release.sh` 有 `set -euo pipefail`，会自己跑 `test lintDebug assembleRelease` 并在失败时中止。**绝不**写 `./gradlew … | grep | head && ./release.sh`：管道退出码取自 `head`，gradle 的红灯会被吞掉（2026-10-06 就这样把 v1.1.20 带着红灯重发了一次）。要过滤输出就分开跑、逐个查 `$?`。
- **脚本改代码后必须验证替换生效**：`str.replace` 锚点不匹配会**静默失效**，编译过、测试绿、代码却没变（本仓踩了三次：顶栏内联比例公式没被换成 `m.headerHeight`、ATR 行 TUNE 的 `height(30.dp)` 漏改、测试断言没更新）。写法：`assert old in s` 再 replace，改完 `grep` 复核关键符号。
- **"一屏放得下"要量不要算**：`OneScreenFitTest` 在 7 个真机档位上真 measure/layout，读 `VerticalScrollAxisRange.maxValue`（= 内容高 − 视口高，>0 就要滚动），并逐分区打 `testTag`（`secToolRow`/`secHeader`/`secSpectrum`/`secMeters`/`secControls`/`secTuning`/`secMemory`）量高度写报告。`ScreenFit` 只是**设计期模型**：v1.1.18~21 期间 UI 用的是内联公式、`ScreenMetrics.headerHeight` 是死代码，模型自洽所以 `ScreenFitTest` 全绿，而真机 360dp 宽实际超出 20dp。**两者不一致以实测为准**，且尺寸一律从 `LocalScreenMetrics` 取。
- **不装 APK 看设计**：`ScreenshotTest`（Robolectric `@GraphicsMode(NATIVE)`）渲染主屏 RX/TX 两张 PNG 到 `app/build/screenshots/`。注意当前模型不支持图像输入，图是给**人**看的。
- **shell 里 `$VAR` 紧跟中文/全角字符必须写 `${VAR}`**：`LANG=zh_CN.UTF-8` + `set -u` 下，`$VERSION（` 会把全角括号首字节 `0xEF` 并进变量名 → `VERSION﹖: 未绑定的变量` 并中止（2026-10-08 实测，`publish-card.sh` 的仓库回写段崩在这，留下"线上已改、仓库没回写"的半完成态）。`LC_ALL=C` 下不复现 → **别用换 locale 或 `bash -n` 当验证**，要在真实 locale 下实跑。批量排查：`re.compile(rb'\$([A-Za-z_][A-Za-z0-9_]*)([\x80-\xff])')`。
- 🔴 **可能有另一个会话在同一 worktree / 同一分支并发工作**（2026-10-08 实测：对方在本分支提交频谱流量档并把版本推到 v1.1.29、同时其 `release.sh` 把我当时**尚未提交**的改动一起打包发布，导致"线上包的 SHA 无法对应任何一个提交"）。所以：① 发版前先 `git log/status` 看 HEAD 是不是自己上次那条；② 版本号被占用就**顺移一版**，别复用；③ 改完立刻提交，不要把未提交改动留在共享 worktree 里过夜；④ 同一版本的产物字节不稳定（同版本重建 SHA 会变），**别指望用 SHA 反推某个包含不含某次改动**。
- **绝不在同一工程并行跑两条 gradle / 发布命令**（2026-10-07 踩三次）：①两个 `gradlew` 并发写同一 `build/test-results/` → 报 `Could not write XML test results`（**看着像测试失败其实是构建互踩**，已写出的 XML 仍全绿）；②`publish-card.sh` 与 `release.sh` 并发 → 卡片读到上传前旧页面，**版本号落后一版**。发布严格串行：`release.sh` 完 → `publish-card.sh` → **等 ~65s**（nginx `open_file_cache` valid 60s）再 curl 复核中英文页。改完文档必须 `grep` 本次删除的符号，确认 CLAUDE.md/skill 无残留指向（已两次提交出"文档教人用已删/崩溃写法"）。
- **发版前必做结构 diff**（血的教训：v1.1.14 用"从 A 注释到 B 注释整段替换"改 ATR 行，把五键行/芯片行/音量/步进/VFO 行整段吞掉，残缺包发上了官网；`gradlew test`+`lint` 全绿也拦不住，因为 UI 结构没有测试）。做法：`git show <上一个好版本>:…/MainScreen.kt` 取参照，比对 `PadBtn("…")`/`SmallChip("…")`/`MeterCell("…")` 标签、`vm.*(` 调用、`state.*`/`prefs.*` 字段、`*Dialog`/`*Panel` 的集合——**少任何一项就不发版**。⚠️ 若是**有意**移除某控件（如 v1.1.26 把 `⛶/⏻` 从 PadBtn 改成自绘图标），diff 会报"丢失"——此时必须做**能力保全核查**（grep `onToggleFullscreen`/`vm.disconnect` 等调用点仍在）并在 CHANGELOG 记明"有意"。大块改动用"精确锚点 + 重插"，别用大范围区间替换。
- **设计令牌只在两处**：`UI/Theme.kt`（`MrrcColors`，对齐 web `ft710.css :root`）与 `UI/Surfaces.kt`（`MrrcSurfaces` 三层表面 + `Panel`/`DisplayBezel`/`SectionLabel`/`Gap`）。就地写死颜色会让后续美化改不动。

- **顶栏布局（v1.1.28）**：① **工具行**（全宽独立一行，高=`ScreenFit.headerRowHeight`=图标点击区 22/26dp）：`☰`(最左) ｜ `波段·模式` ｜ `RX/TX · 速率|TXpk · 录音时长 · 只读/无声 · 串口点` ｜ `⛶ ⏻ VFO-A/B`(右侧动作区——**录音不在其中**，v1.1.32 起 REC 在底栏)；② 主频显示屏（`DisplayBezel`，里面**只有主频**）+ **S 表独立区域**（宽=页宽×44% 即 132–240dp）等高。⚠️ 等高靠**显式 `height(meterH)`**，**绝不用 `IntrinsicSize.Min`**（S 表内部是 `BoxWithConstraints`=SubcomposeLayout，问 intrinsic 会启动即崩，v1.1.16 事故）。
  - 用户明确要求：**频率上方只此一行**，RX/TX 紧跟波段·模式，所有状态图标与信息都在这一行。它必须**横跨页宽**（344dp）——塞回显示屏内只有 `bezelContentWidth`≈167dp，装不下 `TOOL_ROW_CONTENT_W`≈246dp。
  - **抗挤压**：信息组包在 `weight(1f)` 的嵌套 Row 里，组内只有"波段·模式"是 `weight(1f, fill=false)` → 挤不下时**它先出省略号**，右侧图标不被裁。这一行**不折行**（定高 Row），加项前先跑 `ScreenFitTest` 的宽度断言。
  - **图标一律 Canvas 自绘（`HeaderIconButton`）、禁用字体符号**：`☰ ⛶ ⏻`(U+2630/26F6/23FB) 在部分机型无字形会走**字体回退** → 粗细不一/缺笔画（用户报的"关闭 icon 变形"）。自绘线宽按图形尺寸比例算（`g×0.13`），任何 dpi/字体下一致；尺寸走 `ScreenFit.headerIconTap`(22/26dp) + `headerIconGlyph`(11/13dp)，带 `contentDescription`（无障碍 + 测试可查）。
  - **录音 REC 在底栏**（v1.1.32，对齐手机网页版 `.ptt-footer` 的 `PTT ｜ CQ · TUNE · REC`）：`testTag("secPtt")`/`btnPtt`/`btnRec`；**单击直通开关**（键面 `REC` ↔ `STOP` 红底）、**长按开 `RecordingPanel`**（列表/回放/导出/删除，面板内已无开始按钮）。时长仍在工具行；`recording.available=false` 不渲染 REC。
  - **主频字号取 `min(byWidth, byHeight)`**（夹 16~62sp）：只按宽算会超高被裁（"频率缺一截"）。
  - 工具行**不在** `DisplayBezel` 内 → 语义未被合并，`onNodeWithTag("secToolRow")` **不需要** `useUnmergedTree`（v1.1.27 那条坑已消失；但若把东西放回带 `clickable` 的 bezel 里就会复现，报错信息会明说 "unmerged tree contains 1 node"）。RTT·J 在设置页诊断行，不占工具行。
- **S 表 = 弧表 + 双刻度**（2026-12-25 Instrument Blue，按 710 Console 重构；取代 2026-10-07 的 `smeter-s7.svg` 单刻度版）：上弧 = S 刻度（S1–S9 近白 `ScopeTicks`、+20/+40/+60 红 `ScopeDanger`，分界 `SMeter.MARKERS[9]`；刻度向外辐射，数字跟弧度走）；下弧 = **PO 刻度（瓦特）**（`SMeter.powerTicks(powerMaxW)`：0/10%/25%/50%/100%，100 W → `0 10 25 50 100`、20 W → `0 2 5 10 20`；`powerMaxW` 来自能力 `power_max_w`，老服务端回退 100）。指针红色细线 `ScopeDanger`：RX 指 S（`SMeter.fraction(raw)`），TX/TUNE 指 PO（`SMeter.powerFraction(watts, powerMaxW)`），贯穿两条弧落到底部；非激活刻度压暗；近黑底 `ScopeInset`。读数 RX = S 值（冷蓝 `ScopeSoft`）+ dB；TX = `SWR %.2f`（>3 红 / >2 黄）+ `%.1f W`。弧几何纯函数（`SMeter.arcX/arcY`）+ `SMeterTest` 逐标签宽度断言（两排标签在最小面板 132dp 不重叠）。**仪表类 UI 一律按屏幕给独立区域**，不要挤在文字行高里。ALC/COMP 归仪表卡，S 表不重复。
- **频率轴（panadapter 五点式）**：范围恒 `VFO ± span/2`，**绝不用 `scope_start_freq`**（服务端恒 CENTER，调谐后滞后）；`Data/FreqScale.kt` 的 `fiveHz/leftHz/rightHz/fmtMhz/spanLabel`（`fmtMhz` 按 kHz 整数截断 `7.029`，`spanLabel` = `100K`/`1M`）；旧 Web 多刻度函数与 watch 三点标尺已删；QSY 必须用同一 VFO 居中公式。
- **主屏不放说明性文字**（用户 2026-10-06 两次强调）：分区标题**全档位取消**（`ScreenFit.showSectionLabels()` 恒 false）、工具行只留 `☰ 波段·模式 RX/TX 速率 状态点 ⛶ ⏻ VFO`（内容估宽 246dp）、PTT 无副标、音量行无 `Vol` 标签、记忆格无「空」字。诊断数字（RTT/J）进设置页诊断行，不占工具行。机型名/徽章/诊断行也都在设置页。**唯一例外**是用户指定保留的 panadapter 面板：`SPECTRUM SCOPE` + span 标题行与底部五点频率轴（中间点即 VFO）。
- **任何入口不得藏在分区标题的 `trailing` 里**：v1.1.18 把记忆「管理」写在 `SectionLabel(trailing=…)`，紧凑档标题一隐藏 → 手机上 `MemoryManagerDialog` 彻底打不开（`showMemManager=true` 只有一个触发点）。要入口就给图标按钮（现在是记忆格行末的 `⋯`，26dp 无文字；标准档第二行用等宽 `Spacer` 保持列对齐），并在 Compose 冒烟测试里断言它存在。
- **记忆格只显示频率**（2026-10-07 用户定案：标签太挤会变形）：格内单个 `%.3f`，空槽 `M1`…`M6`；标签只在行末 `⋯` 管理对话框里看。字号上限 11sp（紧凑）/13sp（标准），格高 34dp/40dp。
- **记忆格文字：按格宽反推字号 + 强制单行省略号**。紧凑档一行 6 格 + `⋯`，360dp 屏上每格只剩 **47dp** → **绝不能写死字号、绝不能换行**（格高固定，一换行整格顶变形）。做法：`ScreenFit.memoryFreqFontSize(text, cellWidth, compact)` = `格宽/(字符数×0.62)`（等宽数字恒半角），夹在 5.5sp~上限；配 `maxLines=1 + softWrap=false + TextOverflow.Ellipsis`。守卫两层：`ScreenFitTest` 不变量（要么放得下、要么已到下限交给省略号）+ `MainScreenComposeTest` 实测（逐格：只有一个文本节点、内容等于预期频率、宽度 ≤ 格宽、单行；长/中文标签在主屏一处都不出现）。⚠️ 要恢复显示标签的话 `memoryLabelFontSize` 已删，需重新实现并按 **CJK 1.0em / 半角 0.62em** 估宽。
- 🔴 **strong skipping：读了 `vm.state` 的 composable 必须自己订阅 `vm.version`**（Kotlin 2.0.20+ 默认行为，按**实例**比较不稳定参数）。只把 `state` 当参数传给子组件 → 判「没变」→ 整块跳过 → `state.*` 冻在首次组合的值。**v1.1.33 事故**：连得上、有声、有频谱、能控制电台，只有频率一直 `00.000.00`，转屏/点一下才对（"动一动就好"就是它的指纹）。写法：`val version by vm.version.collectAsState(); val state = remember(version) { vm.state }`。守卫：`MainScreenRecomposeTest`（推一条 stateUpdate，不点不转屏，读数必须变）+ `UiLayoutSafetyTest` 的源码扫描（读过 `vm.state` 而没有 `vm.version.collectAsState()` 即失败，已变异验证）。由 `StateFlow` 驱动的不适用（`waterfall`/`fft`/`memChannels` 自己会重画）。
- **后台必须停频谱通道**：`/WSspectrum` **30fps** × 1701B ≈ 51KB/s ≈ **180MB/小时**（`SPECTRUM_BROADCAST_FPS = 30` 硬编码；⚠️ `_broadcast_spectrum_loop` 的 docstring 写 "5 fps" 是**陈旧的**，引用帧率先读常量别信 docstring；只读会话另有 `LISTEN_SPECTRUM_DIVIDER = 3` 降到 ~10fps）。链路：`MainActivity.onStart/onStop` → `vm.onAppForeground` → `setSpectrumPaused`。🔒 暂停期间 `/WSspectrum` **不能计入连接判据**（纯函数 `requiredChannels(listenOnly, spectrumPaused)`，有测试），否则 `isConnected` 变 false → `syncBackground()` 把后台接收自己关掉 = 用户以为在收音其实断了。后台重连也不能把频谱拉回来（`start()` 尊重暂停状态）；诊断用 `S(p)` 区分暂停与断线。
- 记忆格列数由 `m.memoryColumns` 决定（紧凑 1×6 / 标准 2×3），索引必须 `row * m.memoryColumns + col`，别写死 3。管理入口是行末 `⋯`（`ScreenFit.MEMORY_MANAGE_W`=22dp）。
- **底部留白是有意保留的**（用户在三选一中选了"就这样"）：频谱高度是确定值，多余空间不再自动灌给任何区域，滚动列内容顶对齐。
- **字号**：`☰` 15sp、模式徽章 9sp、状态行 VFO 芯片 9sp（`PadBtn(fontSize=…)`）；用户嫌顶栏字大。
- **对齐手机端 Web，不发明**：令牌唯一来源 `static/ft710.css :root`（`UI/Theme.kt` 的 `MrrcColors`）；QSY 公式 = `wireScopeQSY`；频率输入解析 = `commitFreq`。**例外**：S 表与频谱按用户要求向 **710 Console Instrument Blue** 重构（2026-12-25）—— 新令牌 `Scope*`（`Theme.kt`，只这两个组件使用）、固定 Jet（`WaterfallCanvas.JET64`）、自适应归一化、瀑布最新在上、S 表双刻度 + panadapter（design `docs/superpowers/specs/2026-12-25-instrument-blue-ui-design.md`）；App 其余界面仍是琥珀主题。
- 大字号（如主频）要**按可用宽度自适应**（`BoxWithConstraints` 算 `maxWidth/字符数/0.62`），手机上不溢出、平板吃满。
- 松手才提交的滑块：本地 `local` 值显示中、`onValueChangeFinished` 提交，服务端值由版本号驱动重算——三者缺一就会"拖完弹回"。
- 新页面/新面板：`onBack`、insets、错误可见（禁止静默失败）三件套。

## 验收清单（真机，发布后）

1. 官网下载 + SHA-256 与卡片一致；安装后版本号在设置页可见
2. 登录（LAN / Hub），频率·波段·模式·记忆**立即出现**
3. RX 有声音；按 PTT 有话音（`pk` 有读数）、功率/SWR 表动；松手回 RX
4. 频谱滚动 + 点击 QSY；频谱为 panadapter（左侧 dB 轴、五点频率轴、最新在上 2dp 行瀑布、迹线渐变填充）；TX 时 panadapter 冻结显示 + 顶部半透明 TX 信息条；S 表双刻度（RX 指 S、TX 指 PO）；量程/SPD 生效（配色固定 Jet）
5. 设置里 RF PWR/RF Gain/Mic Gain/NR/NB 拖动**留在新值**；能返回主屏
6. 连续跑 10 分钟以上：`J:` 稳定（100~300ms），无秒级累积
7. 后台接收：退后台仍有声、通知常驻可断开；TX 在退后台时立即释放
8. 录音面板：启停/合计/播放拖动/导出/删除
9. Cloud Hub 向导 / ATR 行 / 只读登录降级（有则验）

## 常用文件速查

| 关注点 | 文件 |
| --- | --- |
| 协议/DTO/ATR 文案 | `Network/Protocol.kt`、`Network/CloudApi.kt`、`Network/RecordingsApi.kt` |
| 通道/统计/门控 | `Network/ConnectionManager.kt`、`Network/ChannelFlags.kt`、`Network/NetworkStats.kt` |
| 状态镜像/偏好 | `Data/RadioState.kt`、`Data/SettingsStore.kt`、`Data/Capabilities.kt`、`Data/SMeter.kt`、`Data/FreqInput.kt` |
| 音频 | `Audio/RxAudioPlayer.kt`（水位）、`Audio/TxAudioCapture.kt`（采集源）、`Audio/RxGain.kt`、`Audio/Resampler.kt`、`Audio/TxFraming.kt`、`cpp/opus_jni.c` |
| UI | `UI/MainScreen.kt`、`UI/SettingsScreen.kt`、`UI/Dialogs.kt`、`UI/CloudHubDialog.kt`、`UI/UiPrefs.kt`、`App/RootScreen.kt`、`App/RxForegroundService.kt` |
| 发布 | `release.sh`、`publish-card.sh`、`app/build.gradle.kts`、`CHANGELOG.md` |
