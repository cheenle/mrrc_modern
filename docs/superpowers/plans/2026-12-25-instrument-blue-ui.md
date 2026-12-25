# Instrument Blue UI 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [x]`）语法来跟踪进度。

**目标：** Web 主控制页换成 Instrument Blue 皮肤（已完成）；Android S 表改成弧表双刻度（S + 自适应 PO），频谱改成 710 Console 式 panadapter。

**架构：** 服务端新增 `power_max_w` 能力字段（纯增量）；Android 侧新增 Instrument 颜色令牌、`SMeter` 纯函数（PO 刻度/比例）、`FreqScale.fiveHz`，重写 `SmeterArc` 与 `WaterfallCanvas`（保留文件/函数签名以兼容车机版），`SpectrumPanel` 改为「dB 轴 + 画布 + 五点频率轴 + TX 顶部信息条」。

**技术栈：** Python FastAPI 后端（RadioCapabilities）、Kotlin + Jetpack Compose（Android，Robolectric 测试）、Web CSS/JS。

**规格：** `docs/superpowers/specs/2026-12-25-instrument-blue-ui-design.md`

---

## 任务 0：Web 皮肤（已完成）

- [x] 分支 `feat/ui-instrument-blue`；提交 `eac2518a`
- [x] `static/ft710.css` / `index.html` / `manifest.json` / `ft710_ui.js` / `sw.js` 与测试版本钉
- [x] `.venv/bin/python -m unittest tests.test_server_ws_protocol ...`（377 通过）

## 任务 1：服务端 `power_max_w` 能力字段

**文件：**

- 修改：`backends/base.py`（`RadioCapabilities` 加 `power_max_w: int = 100`）
- 修改：`backends/ft710/backend.py`（`power_max_w=100`）
- 修改：`backends/ic7300/backend.py`（`power_max_w=int(round(p.meter_cal.rated_power_w))`）
- 修改：`backends/yaesu/backend.py`（`power_max_w=p.power_max_w`）
- 修改：`backends/kenwood/backend.py`（`power_max_w=p.power_max_w`）
- 修改：`backends/flex/backend.py`（`power_max_w=int(POWER_RATED_W)`）
- 修改：`backends/sunsdr/backend.py`（显式 `power_max_w=100`）
- 测试：`tests/test_power_max_capability.py`（新建）

- [x] **步骤 1：写测试**

```python
from backends import create_backend  # or instantiate classes directly, like existing capability tests

def test_ft710_capability_has_100w():
    caps = FT710Backend().capabilities
    assert caps.power_max_w == 100
    assert caps.to_dict()["power_max_w"] == 100

def test_ic705_is_10w_and_ic7760_is_200w():
    assert IC705Backend(...).capabilities.power_max_w == 10
    assert IC7760Backend(...).capabilities.power_max_w == 200

def test_g90_is_20w_and_ftdx101mp_is_200w_and_flex_is_100w():
    ...
```

（按各后端现有测试的实例化方式写，避免需要硬件；运行 `.venv/bin/python -m unittest tests.test_power_max_capability -v`）

- [x] **步骤 2：实现字段与各后端填值**（见上文件列表）
- [x] **步骤 3：运行测试并跑全量服务端相关测试**
- [x] **步骤 4：Commit** `feat(server): expose power_max_w capability`

## 任务 2：Android `power_max_w` 解析 + Instrument 令牌 + 纯函数

**文件：**

- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/Network/Protocol.kt`
- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/Data/Capabilities.kt`
- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/UI/Theme.kt`
- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/Data/SMeter.kt`
- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/Data/FreqScale.kt`
- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/Data/ScreenFit.kt`、`UI/ScreenMetrics.kt`
- 测试：`CapabilitiesTest.kt`、`SMeterTest.kt`、`FreqScaleTest.kt`

- [x] **步骤 1：写失败测试**（`powerMaxW` 解析/回退、`SMeter.powerTicks/powerFraction`、`FreqScale.fiveHz`、`SCOPE_DB_AXIS_DP == 18`）
- [x] **步骤 2：实现**

```kotlin
// Protocol.kt CapabilitiesDto
@SerialName("power_max_w") val powerMaxW: Int = 100

// Capabilities.kt RadioCaps
val powerMaxW: Int = 100,
// from(dto): powerMaxW = dto.powerMaxW.coerceAtLeast(1)

// SMeter.kt
fun powerFraction(watts: Double, maxW: Int): Float =
    (watts / maxW.coerceAtLeast(1)).toFloat().coerceIn(0f, 1f)

fun powerTicks(maxW: Int): List<Int> {
    val max = maxW.coerceAtLeast(1)
    return listOf(0.0, 0.10, 0.25, 0.50, 1.00)
        .map { kotlin.math.round(max * it).toInt().coerceIn(0, max) }
        .distinct()
}

// FreqScale.kt
fun fiveHz(vfoFreq: Long, spanHz: Long): List<Long> =
    (0..4).map { k -> vfoFreq + ((k - 2) * spanHz / 4) }
```

- [x] **步骤 3：跑 `./gradlew testDebugUnitTest --tests '*SMeterTest' --tests '*CapabilitiesTest' --tests '*FreqScaleTest' --tests '*ScreenFitTest'`**
- [x] **步骤 4：Commit** `feat(android): power_max_w capability + Instrument tokens + meter/axis pure functions`

## 任务 3：Android S 表双刻度（`SmeterArc`）

**文件：** `FT710Android/app/src/main/java/com/hamradio/ft710android/UI/MainScreen.kt`

- [x] **步骤 1：扩展签名并在两处调用点传入** `txStatus`、`powerWatts`、`swrRatio`、`powerMaxW`
- [x] **步骤 2：重绘** 近黑底 `ScopeInset`；上弧 S 刻度（白 + 红 dB 区）；下弧 PO 刻度（`powerTicks`）；红色指针（RX=S 比例，TX=PO 比例）；读数区 RX `sUnit`/`dB`，TX `SWR`/`W`；非激活刻度压暗
- [x] **步骤 3：`SMeterTest` 加最小面板宽 132dp 下两排标签不重叠的断言；跑单测**
- [x] **步骤 4：Commit** `feat(android): S-meter arc with S + PO dual scale`

## 任务 4：Android 频谱 panadapter

**文件：**

- 重写：`FT710Android/app/src/main/java/com/hamradio/ft710android/Spectrum/WaterfallCanvas.kt`（保留 `WaterfallCanvas` 函数名与参数签名，车机版 `CarScopeWidgets` 继续编译）
- 修改：`FT710Android/app/src/main/java/com/hamradio/ft710android/UI/MainScreen.kt`（`SpectrumPanel`、新增 `DbAxisCanvas`、`ScopeScaleCanvas` 改五点轴、新增 `ScopeTxOverlay`、删除 `ScopeTxPanel`）
- 修改：`UI/Theme.kt`（Instrument 令牌）
- 测试：新增 `Spectrum/ScopeAxisTest.kt`（dB 轴标签/网格映射纯函数），更新/运行 `ScopeRenderTest`、`UiLayoutSafetyTest`

- [x] **步骤 1：纯函数 + 测试**（dB 标签映射：`ScopeAxis.dbLabels = [0,-20,-40,-60]`，`gridDb = [0,-10,...,-60]`，`yForDb(db, traceH) = traceH * (-db/60f)`）
- [x] **步骤 2：重写 `WaterfallCanvas`**：无间隙；迹线折线 `#6eaaff` + 渐变填充；水平 10 dB 网格；25/50/75% 竖向网格；中心光标带（10dp、`ScopeCursor`）；瀑布环形位图沿用（`wfTop = traceH`）；draw lambda 引用 `rows`/`fft`
- [x] **步骤 3：`SpectrumPanel`**：`Row { DbAxisCanvas(18dp); Box(weight 1f){ WaterfallCanvas(...); if (txStatus>0) ScopeTxOverlay(...) } }`；底部 `ScopeScaleCanvas` 五点（`FreqScale.fiveHz`，中心高亮）；保留 `DisplayBezel`/标题行/总高度；TX 冻结显示 + 顶部半透明两行信息条
- [x] **步骤 4：跑测试** `./gradlew testDebugUnitTest`（含 `ScopeRenderTest`、`UiLayoutSafetyTest`、`ScreenshotTest`）
- [x] **步骤 5：Commit** `feat(android): 710 Console-style panadapter for the spectrum panel`

## 任务 5：收尾

- [x] **构建门槛**：`cd FT710Android && export JAVA_HOME=$(/usr/libexec/java_home -v 17) && export ANDROID_HOME="$HOME/Library/Android/sdk" && ./gradlew test assembleDebug lintDebug assembleCar`
- [x] **文档**：`FT710Android/CHANGELOG.md` 顶部 Unreleased 条目；`FT710Android/CLAUDE.md` 更新 S 表/频谱小节；`docs/scope-watch-layout.md` 顶部注明已被 panadapter 取代；`tests/README.md` 若有计数变化同步
- [x] **SDD 检查**：`python3 .agents/skills/sdd-guardian/harness/sdd_context.py check --staged` 必须 clean
- [x] **Commit**（文档 + 计划勾选）；不发版、不动 versionName/versionCode
