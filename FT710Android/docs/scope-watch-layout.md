> **⚠️ 历史文档（2026-12-25 起被取代）**：Android 频谱面板已改为 710 Console 式 panadapter
> （左侧相对 dB 轴、五点频率轴、迹线与瀑布一体、TX 顶部信息条），S 表改为弧表双刻度（S + PO）。
> 当前设计见 `docs/superpowers/specs/2026-12-25-instrument-blue-ui-design.md`；下文保留为
> 2026-12-18 esp32-watch 布局的历史记录。

# Android 频谱 / 瀑布面板 —— esp32-watch 布局说明（v1.1.37）

> 设计记录全文：`docs/superpowers/specs/2026-12-18-android-scope-watch-layout-design.md`
> 设计图：`ui-mockup-v1.1.37.svg` / `ui-mockup-v1.1.37.png`（手机 1 = RX 主屏，手机 2 = 发射中 TX 面板）

## 布局

```
SPECTRUM SCOPE ........................ 100K   ← 标题行 12dp
┌ 迹线（蓝色连续阶梯线 + 暗蓝下沿 + 中心虚线）─────────┐  ← 占「迹线+瀑布」区 46%
└──────────────────────────────────────────────────────┘
                    间隙 3dp
┌ 瀑布（最新一行在最上；每行固定 2dp；Jet 64 级）────────┐
└──────────────────────────────────────────────────────┘
7.066                    7.116                    7.166   ← 三点标尺 14dp
```

- 面板固定开销 `SPECTRUM_CHROME_DP = 12 + 3 + 14 = 29dp`；
  总高 `round(150 × spectrumScale(compact)) + 29`：
  - 紧凑档（手机）`spectrumScale = 0.74` → **140dp**（迹线+瀑布 111dp）
  - 标准档（平板）`1.0` → **179dp**（150dp）
- 瀑布行高 `SCOPE_ROW_HEIGHT_DP = 2`；迹线占比 `SCOPE_TRACE_RATIO = 0.46`
  （watch `H_PLOT 82 : H_WF 96`）。
- 尺寸全部来自 `Data/ScreenFit.kt` → `UI/ScreenMetrics.kt`；`360×728` 仍一屏，
  横屏 `728×360` 滚动 30dp（上限 32dp）。
- 三点标尺：左/中/右 = `VFO ∓ span/2`、`VFO`、`VFO + span/2`，
  `Data/FreqScale.kt` 的 `leftHz/rightHz/fmtMhz/spanLabel`；
  `fmtMhz` 按 kHz 整数截断（`7.029`），`spanLabel` 出 `100K` / `1M`。

## 自适应归一化（`Spectrum/ScopeLevels.kt`）

照搬 watch/mrrc-touch 的 `spec_frame`：

1. `ScopeColumns.mean/max`：850 bins → 410 列；迹线用**列均值**，瀑布用**列最大值**。
2. 迹线列 256 桶直方图 → 累计 `cols/5` 为 **p20 本底**；列最大值为当前峰。
3. `floor = (floor*3 + p20)/4`；`peak = (peak*7 + max)/8`；首帧直接取实测值；
   `peak - floor < 24` 时 `peak = floor + 24`。
4. 迹线高度：`h = clamp((mean[x]-floor)/span, 0, 1)`，高度 EMA `(old*3 + h)/4`。
5. 瀑布索引：`(max_col[x]-floor)*63/span` → `0..63`，写固定 Jet 64 级表。
   迹线与瀑布共用同一组 floor/peak（"高"与"亮"同义）。

## 渲染（`Spectrum/WaterfallCanvas.kt`）

- 单个 `Canvas` 画迹线 + 间隙 + 瀑布；点击按 x 比例 QSY（发射中不响应）。
- 迹线：逐列从上一列高度纵向连到本列高度（不断线），主色 `#3B82F6`，
  下沿压一行暗蓝 `#1F3A6E`；中心只留虚线标记（不再有 Web 红线和三角）。
- 瀑布：`WaterfallRingBuffer`（410×120 环形位图）只写新行；
  `WaterfallRing.visibleSlots` 给出「最新在上」的槽位（`head-1-r` 回绕）；
  按 2dp 行高逐行贴图，不再把 120 行缩放进区域。
- 配色固定 Jet 64 级（`Palettes.argb("jet", i/63f)`）。

## 发射面板（`MainScreen.kt` 的 `ScopeTxPanel`）

发射中（`txStatus > 0`）中间区域换成 watch 的 TX 面板，标题行与标尺保留：

- `TRANSMIT`（左）+ `TX n s`（右，`mutableIntStateOf + LaunchedEffect` 本地计时）
- `POWER` 大号橙字（`%.1f W`）
- `SWR`（>2 红 / 否则绿，`%.2f`）
- `ID %.2f A   VD %.1f V`（仅 `hasVdId` 时显示）
- `ALC %.0f`

`SpectrumPanel` 不订阅 `vm.version`，TX 读数以原始类型参数传入（strong skipping）。

## 设置页精简

仅 **配色** 固定 Jet（v1.1.37 移除）。**Floor / Ceil 保留**（v1.1.41 恢复）：默认 **5 / 220**
= watch 自适应归一化；拖动任一滑块后按手工 `(Floor, Ceil)` 固定范围映射（迹线/瀑布共用，
回到 5/220 恢复自适应；`Ceil <= Floor` 回退自适应）。
**Spec H / WF H 高度滑块保留**（v1.1.37 曾误删，v1.1.40 恢复）：默认 **69 / 81**
（合计 150，比例 0.46），面板高度 = `round((Spec H + WF H) × spectrumScale) + 29`，
迹线占比 = `Spec H / (Spec H + WF H)`。设置页 Scope 区为
SPAN（量程）、SPD（速度）、Floor、Ceil、Spec H、WF H、流量档（AD-025）。
SPAN / SPD / 流量档三组 chip 用 `FlowRow` 自动换行（FT-710 的 10 档 SPAN 在普通 `Row` 里会溢出被裁掉，v1.1.39 修复）。

## 绘制失效与性能（v1.1.38 修正）

- **Compose draw lambda 必须捕获每帧变化的输入**：`Canvas { ... }` 只捕获 `levels`/`ring`
  （`remember` 的同一实例）时，Compose 会记忆化 `onDraw`，`Canvas` 的 modifier 与上一帧相同，
  真机 RenderNode 不失效 → 数据在更新但画面冻住。现在 draw lambda 显式引用 `rows`/`fft`
  （每帧新实例），并由 `UiLayoutSafetyTest` 源码守卫。
- **合批绘制**：迹线用两条复用 `Path`（1 次 `drawPath` 蓝线 + 1 次暗蓝下沿，取代 820 次
  `drawRect`）；瀑布环以 `head` 为最新行、较旧行在 `head+1…`，可见行恒为两段连续行，
  固定 2 次 `drawImage`（`WaterfallRing.visibleSegments`，取代逐行 30~40 次贴图）。
- 回归：`ScopeRenderTest`（帧变化 → scope 像素变化；瀑布每帧向下滚一行）+ 静态守卫。

## 验证

| 项 | 结果 |
| --- | --- |
| `./gradlew test assembleDebug lintDebug` | 全绿 |
| `OneScreenFitTest` | `360×728` 一屏；横屏 `728×360` 滚 30dp（≤32dp） |
| 单测 | `ScopeLevelsTest`、`WaterfallRingTest`、`FreqScaleTest`、`ScreenFitTest`、`MainScreenComposeTest`（标题/span + TX 面板） |
| 发布产物 | `MRRC-Modern-v1.1.37-Android.apk` · 9,455,538 B · SHA-256 `ad496d69d5f9f48cec94e728557e6272dd762d2e94d127f0c8bfb7ac26ad7f00`（v1.1.38 为绘制失效修复版） |
| 真机 | 未做安装验收 |
