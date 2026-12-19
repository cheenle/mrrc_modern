# 安卓客户端频谱/瀑布对齐 esp32-watch 布局 —— 设计

日期：2026-12-18
状态：已实施（`FT710Android/`，**v1.1.37** / versionCode 40）
参考实现：`~/HAM/mrrc-esp32/mrrc-watch/main/ui.c`（`draw_plot` / `draw_waterfall` /
`draw_scale` / `draw_tx_panel` / `spec_frame`）

## 1. 目标

把 `FT710Android` 的 scope 面板（频谱迹线 + 瀑布 + 标尺 + 发射态）整套对齐
**esp32-watch**（watch 的 scope 数学又来自 mrrc-touch）：

- 顶部一行 `SPECTRUM SCOPE`（左）+ span（右，`100K` / `1M`）；
- 上半区是频谱迹线（蓝色连续阶梯线，相邻列纵向连线、下沿暗蓝一像素、中心虚线标记）；
- 3dp 间隙后是瀑布：**最新一行在最上**，每行固定 **2dp**，固定 Jet 64 级色表；
- 底部频率标尺改为 watch 的**三点式**（左 = VFO − span/2、中 = VFO、右 = VFO + span/2，
  格式 `MHz.kHz` 整数截断，如 `7.029`）；
- 频谱与瀑布**共用**逐帧自适应归一化（每帧 p20 本底 + 跑动峰值 EMA），不再依赖
  手工 Floor / Ceil / 配色 / 高度滑条；
- 发射中整块中间区域换成 TX 面板（TRANSMIT / POWER / SWR / ID / VD / ALC），
  标题行与标尺保留。

## 2. 方案选择（用户定案 A）

| 方案 | 内容 | 结果 |
| --- | --- | --- |
| **A（选定）** | 整套照搬：布局 + 迹线样式 + 瀑布方向/行高/Jet + 自适应归一化 + 三点标尺 + TX 面板；移除设置里的配色 / Floor / Ceil / Spec H / WF H | 观感与 watch 一致；设置页精简 5 项 |
| B（未选） | 只搬布局（标题行/比例/最新在上/三点标尺/蓝线），保留现有固定 Floor/Ceil、配色与 Spec H/WF H 滑块 | 只像外壳，本底/亮度仍要手调 |

## 3. 设计

### 3.1 面板结构与尺寸（`Data/ScreenFit.kt`、`UI/ScreenMetrics.kt`）

```
标题行 SPECTRUM SCOPE .................. 100K     SCOPE_HEADER_DP = 12
┌ 迹线（蓝色，占迹线+瀑布区 46%）──────────────────┐
└──────────────────────────────────────────────────┘
                 SCOPE_GAP_DP = 3
┌ 瀑布（最新在上，固定 2dp/行，Jet 64 级）───────────┐
└──────────────────────────────────────────────────┘
7.029                7.079                7.129     SCOPE_SCALE_DP = 14
```

- `SPECTRUM_CHROME_DP = 12 + 3 + 14 = 29`（旧的 16 = 标尺 15 + 分隔 1）。
- 面板总高 = `round(150 × spectrumScale(compact)) + 29`：
  - 紧凑档 `spectrumScale = 0.74` → `111 + 29 = 140dp`；
  - 标准档（平板）`1.0` → `150 + 29 = 179dp`。
- 紧凑档只比接入前（133dp）多 7dp：`360×728` 仍一屏；横屏 `728×360` 滚动 30dp
  （`ScreenFitTest` 上限 32dp）。所有尺寸仍由 `ScreenFit` 经 `LocalScreenMetrics` 下发。
- 面板侧边留白 `SCOPE_SIDE_PAD_DP = 6`，瀑布行高 `SCOPE_ROW_HEIGHT_DP = 2`，
  迹线占比 `SCOPE_TRACE_RATIO = 0.46`（watch 82:96 ≈ 0.46）。

### 3.2 自适应归一化（`Spectrum/ScopeLevels.kt`，纯逻辑 JVM 单测）

逐行照搬 watch 的 `spec_frame`：

1. `ScopeColumns.mean(bins)` / `.max(bins)`：850 bins → 410 列；迹线用**列均值**、
   瀑布用**列最大值**（瀑布是历史，均值会吞掉短促信号）。
2. 对迹线列求 256 桶直方图，取累计到 `cols/5` 的值为 **p20 本底**；取列最大值为**当前峰**。
3. EMA：`floor = (floor*3 + p20)/4`、`peak = (peak*7 + max)/8`；首帧直接使用实测值；
   `peak - floor < 24` 时令 `peak = floor + 24`（防止底噪平稳时把噪声放大成满屏）。
4. 迹线高度：`h = clamp((mean[x]-floor)/span, 0, 1)`，再按 `(old*3 + h)/4` 平滑（`TRACE_KEEP=3`）。
5. 瀑布索引：`(max_col[x]-floor)*63/span` 夹到 `0..63`，喂固定的 Jet 64 级表（`JET64`）。
   迹线与瀑布共用同一组 floor/peak → 「高」与「亮」表达同一件事。

### 3.3 渲染（`Spectrum/WaterfallCanvas.kt`）

- 单个 `Canvas` 画迹线 + 间隙 + 瀑布；点击回调按 x 比例 QSY（发射中由 TX 面板替换，不能点）。
- 迹线：按 410 逻辑列画，每列从上一列高度纵向连到本列高度（不断线），蓝色
  `ScopeTrace`（#3b82f6）主色 + 下沿 `ScopeTraceDim` 一行（2px 视觉厚度）；中心只画虚线标记。
- 瀑布：`WaterfallRingBuffer` 仍是 410×120 环形位图，增量写新行；`WaterfallRing.visibleSlots`
  按「最新在上」给出显示槽位（`head-1-r` 回绕）；每行固定 2dp 逐行贴图（不再把 120 行缩放进区域）。
- 色表固定 Jet 64 级（`Palettes.argb("jet", i/63f)`，同一分段公式，无配色选择）。
- 旧 Web 多刻度标尺 `FreqScaleCanvas` / `FreqScale.ticks/step/label` 删除；
  `Data/FreqScale.kt` 只保留 watch 三点标尺的 `leftHz/rightHz/fmtMhz/spanLabel`。

### 3.4 TX 面板与设置精简

- `ScopeTxPanel`：`TRANSMIT`（左）+ `TX n s`（右）、POWER（大号橙字 + W）、
  SWR（>2 红 / 否则绿）、ID / VD（仅在 `hasVdId` 时）、ALC。秒数由界面用
  `mutableIntStateOf + LaunchedEffect` 自己计时（服务端状态没有 `tx_secs`）。
- `SpectrumPanel` 不订阅 `vm.version`，TX 读数以原始类型参数传入（strong skipping 值比较，
  避免每次状态刷新都重画瀑布）。
- 设置页删除 配色 / Floor / Ceil / Spec H / WF H 五项；`UiPrefs` 不再收集这些偏好
  （`SettingsStore` 旧键保留但不再读取）。

## 4. 验证（Implementation outcome）

- `./gradlew test assembleDebug lintDebug` 全绿；`assembleRelease` 构建 + 签名校验通过。
- 新增/更新测试：
  - `Spectrum/ScopeLevelsTest`：列均值/最大值、首帧 p20/peak 与 min-span、EMA、瀑布索引、
    强信号跟踪；
  - `Spectrum/WaterfallRingTest`：最新在上槽位与回绕；
  - `Data/FreqScaleTest`：VFO±span/2、`fmtMhz` 截断、`spanLabel`；
  - `Data/ScreenFitTest`：固定高度（140/179dp）、watch 布局常量、各档位预算；
  - `UI/MainScreenComposeTest`：`SPECTRUM SCOPE` + `100K`、TX 面板文本；
  - `UI/OneScreenFitTest`：360×728 一屏；横屏 728×360 滚 30dp（上限 32dp）。
- 发布：APK `MRRC-Modern-v1.1.37-Android.apk`，9,455,538 bytes，
  SHA-256 `ad496d69d5f9f48cec94e728557e6272dd762d2e94d127f0c8bfb7ac26ad7f00`；
  官网上传 + 卡片更新已复核。未做真机安装验收。

## 5. 主要文件

| 文件 | 变更 |
| --- | --- |
| `Spectrum/ScopeLevels.kt` | 新增：列聚合 + 自适应归一化（floor/peak EMA、迹线高度、瀑布索引） |
| `Spectrum/WaterfallCanvas.kt` | 重写：watch 迹线/瀑布渲染、JET64、行高与间隙参数 |
| `Spectrum/WaterfallRing.kt` | `visibleSlots`（最新在上），移除旧的最旧在上下标数学 |
| `Data/FreqScale.kt` | watch 三点标尺纯函数（旧的 Web 刻度函数删除） |
| `Data/ScreenFit.kt` / `UI/ScreenMetrics.kt` | 固定面板高度与 watch 布局常量下发 |
| `UI/MainScreen.kt` | `SpectrumPanel` 新布局、`ScopeHeader`、`ScopeScaleCanvas`、`ScopeTxPanel` |
| `UI/UiPrefs.kt` / `UI/SettingsScreen.kt` | 移除 5 项 scope 偏好/控件 |
| `UI/Theme.kt` | 新增 `ScopeTrace` / `ScopeTraceDim` / `ScopeMarker` 令牌 |
| `FT710Android/CHANGELOG.md` | v1.1.37 条目 |
| `FT710Android/CLAUDE.md`、`.agents/skills/android-app/SKILL.md` | 不变量、尺寸与发布事实同步 |
| `FT710Android/docs/scope-watch-layout.md`、`ui-mockup-v1.1.37.svg`/`.png`、`docs/README.md` | 布局说明与当前 mockup（旧 v1.0.0/v1.1.0 留作历史） |


## 6. v1.1.38 修订：绘制失效修复（现场反馈）

v1.1.37 装上后用户反馈「瀑布和频谱不正常/不动」。根因是 Compose 的 lambda 记忆化：
`WaterfallCanvas` 的 `Canvas { ... }` draw lambda 只捕获 `levels`/`ring` 两个 `remember`
同一实例，`rows`/`fft` 只在 `remember(rows, fft)` 的副作用里用到、没有进入 draw lambda
的捕获键 → Compose 复用上一帧的 `onDraw`，`Canvas` 的 modifier 完全不变，真机
RenderNode 不失效（数据在更新、画面冻住）。Robolectric 的手动 `view.draw()` 绕过
RenderNode 缓存，所以 v1.1.37 的 UI 测试未发现。

修复（v1.1.38）：

- draw lambda 显式引用 `rows`/`fft`（每帧新实例），强制每帧重建 `onDraw` 并使
  `drawBehind` 失效；`UiLayoutSafetyTest` 增加源码守卫。
- 合批绘制：迹线 2 次 `drawPath`（两条复用 Path，取代 410 列 × 2 次 `drawRect`）；
  瀑布环改为 `head` = 最新行、较旧行 `head+1…`，可见行恒为两段连续行 →
  2 次 `drawImage`（`WaterfallRing.visibleSegments`，取代逐行 30~40 次 drawImage）。
- 回归：`ScopeRenderTest`（不同帧 → scope 像素变化；瀑布每帧向下滚一行）、
  `WaterfallRingTest`（两段语义）、`UiLayoutSafetyTest`（draw lambda 必须引用帧输入）。


## 7. v1.1.40 修订：恢复 Spec H / WF H

v1.1.37 精简设置页时把高度滑块一并移除（固定 46%:54%）。用户反馈高度不可调后恢复：

- 默认 **Spec H = 69 / WF H = 81**（合计 150，比例 0.46，与 watch 46:54 一致）；
- `spectrumHeight(compact, fftH, wfH) = round((fftH + wfH) × spectrumScale) + 29`
  （默认仍 140dp / 179dp）；`traceRatio = fftH / (fftH + wfH)` 传给 `WaterfallCanvas`；
- 设置页 Scope 顺序：SPAN（FlowRow）→ SPD（FlowRow）→ Spec H → WF H → 流量档（FlowRow）；
- 配色 / Floor / Ceil 仍固定（Jet + 自适应归一化）。


## 8. v1.1.41 修订：恢复 Floor / Ceil

设置页恢复 Floor（0..200）/ Ceil（50..255）滑块：

- 默认 **5 / 220**：保持 watch 自适应 EMA（p20 / peak）；
- 拖动任一滑块（非默认值）→ 以 `(Floor, Ceil)` 作为固定映射范围（旧版语义，迹线与瀑布共用）；
  EMA 状态仍在后台跟随，回到 5/220 即恢复自适应；`Ceil <= Floor` 回退自适应；
- 设置页 Scope 顺序：SPAN → SPD → Floor → Ceil（默认值提示）→ Spec H → WF H → 流量档。
