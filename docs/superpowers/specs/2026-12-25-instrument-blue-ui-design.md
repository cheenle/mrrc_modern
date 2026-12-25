# Instrument Blue UI 设计（Web 主控制页换肤 + Android S 表/频谱重构）

日期：2026-12-25 · 分支：`feat/ui-instrument-blue` · 状态：已批准

## 背景

参考软件 **710 Console**（<https://710console.co.uk/>，Yaesu FT-710 的 Windows 桌面控制台）的
界面语言：近黑底 + 冷蓝强调 + 细线框 + 以字号/亮度建立层级 + 仪器化读数。

其官网 CSS 暴露的调色板（本设计直接沿用其数值）：

```
--bg #030304 · --bg-2 #08090b · --panel #0c0d10 · --panel-2 #111317
--line #1d2026 · --line-2 #2c313b
--txt #eef0f3 · --muted #9aa0aa · --dim #5f6570
--accent #3d8bff · --accent-hi #6eaaff · --accent-soft #a6c8ff
--red #e8392e · --ok #3fd07a
```

用户定案的范围（其余结构、页面、主题一律不动）：

1. **Web 主控制页**（`static/index.html` + `static/ft710.css` 等主页面资产）：只换皮肤，结构不变。
2. **Android（FT710Android）**：只重构 **S 表** 与 **频谱**，其余界面结构不变。
   - S 表：弧形仪表 + **双刻度**（上弧 S 刻度 + 下弧 PO 刻度，发射时指针切到 PO 刻度）。
   - 频谱：**完全改成 710 Console 的 panadapter 布局**（左侧 dB 刻度、底部多刻度频率轴、
     迹线与瀑布一体，放弃 2026-12-18 定案的 esp32-watch 布局）。
3. 不照搬：不做 Windows 原生、不抄 710 Console 的资产/文案，不新增其专属功能；不引入外部字体
   （离线环境，只用系统字体栈）。

## 第 1 节：Web 主控制页换肤（已实施，`eac2518a`）

文件：`static/ft710.css`、`static/index.html`（只改内联颜色 + meta）、`static/manifest.json`、
`static/ft710_ui.js`（canvas/JS 硬编码颜色）、`static/sw.js`（缓存版本）。

- `:root` 令牌替换为 Instrument Blue 数值（上表）；新增 `--accent-hi`、`--accent-soft`、
  `--border-strong`；圆角收紧为 4/6/10 px；`--warning` 保留琥珀语义色（TUNE/告警）。
- 频率数字 `.freq-digit` 用 `--accent-soft` + `--accent-glow` 淡蓝辉光；`--font-mono` 前置
  `'IBM Plex Mono'`（不下载，回退 `ui-monospace/SF Mono/Menlo/monospace`）。
- `index.html` 内联琥珀/灰阶（首启横幅、连接设置/云接入弹窗、按钮）→ 新蓝系令牌等效色；
  `theme-color` 与 `manifest.json` 的 `background_color/theme_color` → `#030304`。
- `ft710_ui.js`：S 表 canvas 渐变 = S 区蓝（`#3d8bff`→`#6eaaff`，S9 边界 ≈ 0.51）+ dB 区红
  `#e8392e`；FFT 迹线 `#6eaaff` + 蓝色辉光；实验性徽章/SWR 扫描/录音/ATR 等硬编码色同步。
  瀑布配色表与 Color 选项不动（默认 `jet`）。
- 缓存版本：`ft710.css v30`、`ft710_ui.js v61`、`sw.js mrrc-v74`；同步更新测试钉
  （`test_server_ws_protocol` 的内容哈希表、`test_spectrum_profile_server`、`test_menu_version`、
  `test_audio`、`test_tx_liveness`、`test_ws_token_transport`）。
- 不动 `listen.html` / `settings.html` / `sdr.html` / `ft8/app.css` 等其它页面。

## 第 2 节：Android S 表 + 频谱重构

### 2.0 共用：新增 `power_max_w` 能力字段（服务端 → Android）

现状：没有任何后端下发最大功率（Yaesu/Kenwood 的 `power_max_w`、Icom/Xiegu 的
`MeterCal.rated_power_w` 只在后端内部）。PO 刻度要按机型自适应，所以把它作为能力字段
下发——绝不在客户端按机型名分支。

- `backends/base.py`：`RadioCapabilities.power_max_w: int = 100`（`to_dict()` 经 `asdict` 自动带出）。
- 各后端 capabilities 填值：FT-710 100；Icom/Xiegu 取 `meter_cal.rated_power_w`
  （IC-7300/MK2/7610 100、IC-705 10、IC-7760 200、G90 20、G7250 100）；
  Yaesu 取 `profile.power_max_w`（FTDX101MP 200，其余 100）；Kenwood 取 `profile.power_max_w`（100）；
  Flex 取 `POWER_RATED_W`（100）；SunSDR 100（默认）。
- Android：`Network/Protocol.kt` 的 `CapabilitiesDto` 加 `@SerialName("power_max_w") powerMaxW: Int = 100`；
  `Data/Capabilities.kt` 的 `RadioCaps` 加 `powerMaxW: Int = 100`（`coerceAtLeast(1)` 兜底）。
  老服务端没有该字段 → 回退 100，行为与老版本一致。
- 验证：服务端测试断言 FT-710 100 / IC-705 10 / G90 20 / IC-7760 200 / FTDX101MP 200 / Flex 100；
  Android `CapabilitiesTest` 断言解析与回退。

### 2A. Android S 表：弧表 + 双刻度

只改 `UI/MainScreen.kt` 的 `SmeterArc` 与 `Data/SMeter.kt` 的纯函数；位置/尺寸/占位不变
（顶栏右侧 44%，`m.meterWidth × m.headerHeight`）。

- **双弧**：上弧 = S 刻度（沿用 `SMeter.MARKERS`/`LABELS`，S1–S9 近白 + dB 区红 `#e8392e`）；
  下弧 = PO 刻度（细白刻度 + 标签）。两条弧共用 `arcX(t,w)` 参数 t∈[0,1]（两端对齐）。
- **PO 刻度**：`SMeter.powerTicks(maxW)` 取比例 `[0, 0.10, 0.25, 0.50, 1.00]` 四舍五入并去重
  （100 W → `0 10 25 50 100`，20 W → `0 2 5 10 20`，200 W → `0 20 50 100 200`）；
  `SMeter.powerFraction(watts, maxW)` = `(watts / maxW).coerceIn(0,1)`。
- **指针**：RX 用 `SMeter.fraction(raw)`（S 刻度）；TX/TUNE（`txStatus != 0`）用
  `SMeter.powerFraction(powerWatts, powerMaxW)`（PO 刻度）。指针为红色细线 `#e8392e`，
  从 S 弧上的位置贯穿两条弧落到面板底部；非激活刻度的标签/刻度压暗（`#5f6570`），激活刻度高亮。
- **读数区**：RX = 左 `sUnit`（冷蓝 `#a6c8ff`）/ 右 `%.0f dB`（灰）；
  TX = 左 `SWR %.2f`（`>3` 红 `#e8392e`、`>2` 黄 `#eab308`、否则正常）/ 右 `%.1f W`（冷蓝）。
- **底色**：近黑 `#030304`（新 Instrument 令牌），不再使用琥珀主题的 `MrrcSurfaces.Inset`。
- 垂直预算：现有高度（紧凑档 74–116dp、标准档 96–168dp）内排布 读数 → S 标签 → S 刻度 → 上弧
  → PO 标签 → PO 刻度 → 下弧 → 指针垂落区；两排标签字号按面板短边自适应（约 6–9sp）。
  `SMeterTest` 在最小面板宽（132dp）断言两排标签不重叠、PO 标签落在弧内。
- 调用点（竖屏与横屏两处）传 `txStatus/powerWatts/swrRatio/caps.powerMaxW`。

### 2B. Android 频谱：710 Console 式 panadapter

保留 `SpectrumPanel`（`DisplayBezel`、`testTag("secSpectrum")`）外壳、标题行
（`SPECTRUM SCOPE` + span）与总高度公式（`SPECTRUM_CHROME_DP = 12+3+14 = 29dp` 不变，
`spectrumHeight` 不变 → 一屏适配不变）。重写 `Spectrum/WaterfallCanvas.kt` 的绘制内容，
`MainScreen.kt` 的频谱区改为「左 dB 轴 + 画布 + 底部频率轴」。

- **左侧 dB 轴**（`SCOPE_DB_AXIS_DP = 18dp`，新增于 `ScreenFit`/`ScreenMetrics`）：
  相对 dB 刻度，顶部 `0` → 底部 `-60`（仅覆盖迹线区高度），标签 `0 / -20 / -40 / -60`
  （4 个，避免紧凑档 51dp 迹线区里 7 个标签重叠），灰 `#9aa0aa`。
  ⚠️ 诚实声明：频谱 bins 是 0..255 未标定值，这里是**相对 dB**（归一化高度的映射），
  不标 dBm、不伪造标定；`Floor/Ceil` 设置照旧影响映射。
- **画布布局**（单个 `Canvas`，占满 dB 轴右侧）：
  - 上部 = 迹线区（高度 = `traceRatio` × 画布高，`traceRatio` 仍来自 Spec H / WF H 设置，默认 0.46）；
    下部 = 瀑布区；**去掉中间间隙**。
  - 网格：迹线区每 10 dB 一条水平网格线（`#ffffff` 7% 透明）；25% / 50% / 75% 处竖向网格线
    （白 5% 透明）**贯通迹线 + 瀑布**。
  - 调谐光标带：中心 10dp 宽竖带（`#3d8bff` 16% 透明）贯通迹线 + 瀑布（替代原中心虚线）。
  - 迹线：亮蓝折线 `#6eaaff`（1.5dp，Round join）通过每列高度 `levels.heights[c]`；
    下方渐变填充（`#3d8bff` 35% → 透明，至迹线区底）。复用 `Path`、draw 阶段不分配。
  - 瀑布：沿用 `WaterfallRingBuffer` 环形位图增量绘制（最新在上、2dp 行、Jet 64 级），
    贴到瀑布区；颜色映射与 `ScopeLevels` 自适应归一化不变。
  - QSY：点击按 x / 画布宽映射（不变，TX 中由外层决定是否响应——保持现有行为）。
- **底部频率轴**（原 `SCOPE_SCALE_DP = 14dp` 高度，替换 `ScopeScaleCanvas` 的三点标尺）：
  五点（左 / 25% / 50% / 75% / 右），频率 = `VFO + (k/4 - 0.5) × span`，格式 `FreqScale.fmtMhz`；
  中心（VFO）用冷蓝 `#a6c8ff` 高亮、其余 `#9aa0aa`；每个点上方 2dp 刻度线。
  新增纯函数 `FreqScale.fiveHz(vfoFreq, spanHz): List<Long>`（JVM 可测）。
- **TX 期间**：panadapter **始终可见**（冻结最后一帧）；原 `ScopeTxPanel` 整块替换删除，改为
  **顶部半透明信息条**（叠在画布顶部，位于 dB 轴右侧）：近黑 80% 底 + 1dp 底边线，
  两行 8.5sp 等宽字：
  - 行 1：`TX {secs}s`（红）+ `PO {power:.1f} W`（冷蓝）+ `SWR {swr:.2f}`（>3 红 / >2 黄 / 其余绿 `#3fd07a`）
  - 行 2：`ALC {alc:.0f}` + `ID {id:.2f} A` + `VD {vd:.1f} V`（仅 `hasVdId`；无 Vd/Id 只显示 ALC）
  秒数由 `LaunchedEffect(txStatus)` + `mutableIntStateOf` 本地计时。
- **令牌**（`UI/Theme.kt`，仅这些新组件使用；App 其它部分不动）：
  `ScopeInset #030304`、`ScopeTrace #6eaaff`、`ScopeFill #3d8bff`、`ScopeSoft #a6c8ff`、
  `ScopeDanger #e8392e`、`ScopeGrid 0x12FFFFFF`、`ScopeGridV 0x0DFFFFFF`、`ScopeCursor 0x2B3D8BFF`、
  `ScopeLabelDim #5f6570`、`ScopeTicks #eef0f3`。旧 `ScopeTrace/ScopeTraceDim/ScopeMarker` 移除
  （若车机版仍引用则保留兼容或同步替换，`assembleCar` 必须通过）。
- **性能约束**：`WaterfallCanvas` 的 draw lambda 必须引用每帧变化的 `rows`/`fft`
  （`UiLayoutSafetyTest` 源码守卫，文件路径不变）；瀑布保持环形位图增量；draw 阶段不分配。
  车机版 `CarScopeWidgets` 复用同一个 `WaterfallCanvas` → 签名保持兼容（参数不变），
  `assembleCar` 必须绿。

### 验证

- 服务端：capability 测试（`power_max_w` 各机型值）。
- Android JVM：`SMeterTest`（powerTicks/powerFraction/标签不重叠）、`CapabilitiesTest`（powerMaxW）、
  `FreqScaleTest`（fiveHz）、新增 `ScopeAxisTest`（dB 标签映射/网格位置）；既有
  `ScreenFitTest`、`OneScreenFitTest`、`UiLayoutSafetyTest` 全绿。
- Android Robolectric：`ScopeRenderTest`（帧变化重绘、瀑布滚动）、`ScreenshotTest`（重出 RX/TX 图，
  人工查看 `app/build/screenshots/`）、`MainScreenComposeTest` 通过。
- 门槛：`cd FT710Android && ./gradlew test assembleDebug lintDebug`（有车机版则加 `assembleCar`）。
- 不发版（不动 `versionName/versionCode`、不跑 `release.sh`）；CHANGELOG 顶部加 Unreleased 条目；
  同步更新 `FT710Android/CLAUDE.md` 的 S 表/频谱小节与 `docs/scope-watch-layout.md` 的现状说明。

## 回滚

每个组件独立：Web 皮肤改 `ft710.css :root` 与内联颜色即可回退；Android 的 S 表与频谱分别在
`SmeterArc` 与 `WaterfallCanvas/SpectrumPanel`，可单独 revert；`power_max_w` 是纯增量字段，
老客户端忽略、老服务端回退 100。
