## [镜像线 v1.29.43 · FP128] — 2026-12-28 — IC-705 现场反馈：WFM/DV 模式、遥控器 UV 调频与小米键位、S905X2 平台备忘

- **现场**（反馈 PDF，IC-705 + MECOOL KM9 Pro S905X2 + 小米蓝牙语音遥控器，1.29.42）：
  1. IC-705 页面的模式循环里没有 WFM；刷 BI1BIF 增强固件后 DV 模式状态不同步；
  2. 遥控器在 UV（2 m/70 cm）模式下 ▲▼ 不调频，直接跳到 60 MHz / 0.03 MHz；要求
     ▲▼ 调频、◀▶ 换波段、菜单键切模式；
  3. 平台启动/Wi-Fi/HOGP 遥控器的踩坑需要文档。
- **IC-705 模式表**（`backends/ic7300/civ_profiles.py`）：CI-V mode 字节是十六进制，旧表
  把 DV 写成十进制 `17`（= 0x11）而不是 **0x17**，IC-7610 的 PSK 也写成 `12/13`
  （应 0x12/0x13）——电台拨到 DV 时回 0x17，对方表里没有这个键，状态显示 `M17`。
  新增 `CivModelProfile.ui_modes`（按型号给），IC-705 的网页模式循环加入 **WFM / DV**
  （IC-7300 保持原表）；`IC7300Backend.ui_modes` 读 profile。`config.MODE_DISPLAY_NAMES`
  补 `WFM`/`DV`。注：BI1BIF 增强固件的 DMR/YSF/P25 接收在电台上走 FM（其源码
  `dmr_mode_text`/`plain_fm`，CI-V 只回 0x05），CAT 无从区分三者，MRRC 显示 FM；
  切到 DV（0x17）可显示 DV。
- **遥控器**（`local_ctl.py`）：`BAND_EDGES_HZ` 补 4 m / 2 m / 70 cm，`step_freq` 与数字
  输入的上限从 60 MHz 提到 500 MHz（`TUNING_MAX_HZ`）——UV 模式下 ▲▼ 在 144–148 /
  430–440 MHz 内正常步进与回绕；新增 `band_prev` 动作；小米 `2717:32b8` 独立键位表：
  ▲▼ 调频、◀▶ `band_prev/band_next` 换波段、菜单键 `mode_next`、音量 ± 不变；
  `docs/W103D_REMOTE_GUIDE.md` 同步按键表。
- **打包/文档**：`mrrc-service-layer.sh` 加 `/etc/modules-load.d/mrrc-hid.conf`
  （`uhid`/`hidp`，早于 bluetoothd 加载，避免 `input-hog profile accept failed`）；
  `stage-tree.sh` 排除仓库根的 `/*.mov`（`/*.mp4`、`/*.mkv`）—— 源码包不再把个人录屏带进去；
  新增 `docs/s905x2_boxes.md`（S905X2 KM9 Pro/X96-Max-2G 启动、DTB、MT7663S Wi-Fi 限制、
  小米 HOGP 前置条件），并登记到 `docs/DOCUMENT_INDEX.md` 与 `docs/hardware-matrix.md`。
- **另**：反馈里「多台终端共用呼号需要后缀（BD1TX-1 / BD1TX-ICOM705）」属 Hub 侧呼号/
  入口设计，不在本仓本轮改动内。
- **测试**：`test_local_ctl` +4、`test_icom_controls` +2；套件 5096 项 / 237 模块
  （仅 1 项既有失败：website `cloud-first-mile.html` 锚点，与本次无关）。
- **交付**：整包 `mrrc-modern-src-1.29.43.tar.gz` **8,923,391 B** / SHA-256
  `86bc2ba84678360f9f29655cf0012262afdbf59db397eeaca5ac9a2bc860b395`；热修
  `mrrc-modern-patch-1.29.43.tar.gz` **49,284 B** / SHA-256
  `8a5d8d25af88df555c909ee259ca7aef7784b0f8d39a07573ce921d1bb48818e`（requires 1.29.42；
  `local_ctl.py`、`backends/ic7300/{backend,civ_profiles}.py`、`config.py`）。

## [镜像线 v1.29.42 · FP127] — 2026-12-26 — 修 RTL-SDR 瀑布/频谱「没有图」：FFT 按 dBFS 归一化 + 自适应噪声底

- **现场**：1.29.41 之后浏览器里没有频谱和瀑布 —— FFT 线贴在顶边、瀑布一色。
- **根因**：`backends/rtlsdr/engine.py::_update_spectrum()` 拿 int16 原值（±32768）直接做
  FFT，`power` 比 dBFS 高约 90 dB（`10·log10(32768²)`）→ 850 个 bin 全部越过 `DB_CEIL=-10`
  被钳成 **255**（`/WSspectrum` 实测 `min=max=mean=255`）；S 表的通带功率同源，`s_meter`
  也恒 255。另两处：850 bin 原来对 dB 求平均（会把组内只有一两个 bin 的窄信号拉暗），
  固定的 −100…−10 dB 窗对 RTL-SDR 也不合适（安静频段 p10..p99 只差 ~7 dB）。
- **修复**（`backends/rtlsdr/engine.py`）：FFT 前 `/32768.0` 归一到 ±1；850 bin 按等宽分组
  求**平均功率**再转 dB；显示窗改成**自适应噪声底**（每帧第 20 百分位，变低立即跟、变高
  0.05/帧慢跟随），`噪声底+1 dB → 0`，向上 30 dB 铺满 0..255。W103D 实测（14.074 MHz
  USB）：帧字节 `min 0 / mean ~15 / max 85–195`，`s_meter 173`（不再靠顶）；界面默认
  floor=5 / ceil=220 的滑块刻度对得上。细节见 `docs/rtlsdr_backend.md` §9.2。
- **测试**：`test_rtlsdr_engine` +2（`SpectrumScaleTests`：纯音归一化、噪声+信号层次），
  假设备补小噪声底；套件 5090 项 / 237 模块。
- **交付**：热修包 1.29.42（requires **1.29.41**，含 `backends/rtlsdr/engine.py`）与整包。

## [镜像线 v1.29.41 · FP126] — 2026-12-26 — 修 RTL-SDR 没有声音：按无符号 8 bit I/Q 读取 + `rtlsdr_read_async` 异步读

- **现场**：W103D 切到 `MRRC_RADIO_MODEL=rtlsdr` 后瀑布/调谐/S 表都动，但浏览器听不到声音。
- **根因**：librtlsdr 输出 **无符号 8 bit I/Q 对**（每复样本 2 字节），而 `engine.py` 与
  `_diag_rtlsdr.py` 按 int16（4 字节/样本）解码 → 每个 20 ms 读块实际是 40 ms 信号却只当
  48k 复样本、且把 8bit 流硬当 int16（削顶噪声）→ RX 音频只有 ~0.45× 实时（日志
  `RX loop shape: 9 ms of audio per tick`），浏览器抖动缓冲永远攒不够 → 无声。
  次生问题：仅把 `read_sync` 放进 Python 读线程仍被 GIL 偷 ~25%（两次 20 ms 读之间 ~10 ms
  空档 → 15 ms/tick）。
- **修复**：`backends/rtlsdr/rtl.py` 绑定 `rtlsdr_read_async`/`rtlsdr_cancel_async`；
  `engine.py` 读线程改用异步读（libusb C 线程，64 KB/块 = 13.65 ms @2.4 MSPS，回调入队），
  DSP 线程消费；按 uint8 解码 `(u8 - 128) * 256` 喂 `Channelizer`；换频/换采样率清空 IQ 队列；
  `_diag_rtlsdr.py` 改按 uint8 计算 RMS/峰值（并对齐 512 B 读长度）。
- **验证（W103D，RTL2832U + FC0013）**：`RX loop shape: 50.0 ticks/s, 20 ms of audio per tick
  (real-time)`；engine 单独实测 996 ms 音频/秒（73 块 × 13.7 ms）；`_diag_rtlsdr.py` 重跑
  真实读数：14.27 MHz -20.5 dBFS / 7.074 MHz(direct sampling) -48.1 dBFS / 106.04 MHz -22.9 /
  145.5 MHz -14.7（先前"接近满幅/恒定 DC"的结论作废，已在 `docs/rtlsdr_backend.md` §9.1
  更正）。测试：`tests/rtlsdr_fakes.py` 改为真实 uint8 I/Q 流（旧 int16 假设备掩盖了 2 字节
  格式），新增 "读块按 2 B/复样本" 与 "_diag_rtlsdr 按 uint8 解码" 回归。
- **交付**：热修包 1.29.41（requires 1.29.39，含 rtlsdr 后端全部文件与 `_diag_rtlsdr.py`）与整包。

## [镜像线 v1.29.40 · FP125] — 2026-12-26 — RTL-SDR 只收电台后端（`rtlsdr`，AD-047）

- **新后端** `backends/rtlsdr/`：`MRRC_RADIO_MODEL=rtlsdr` 后，主控制页把插在盒子上的
  RTL-SDR（RTL2832U）当电台用 —— 瀑布（850 bin）、S 表、调谐、模式/带宽、RX 音频。
  **只收**：`tx_gated` 恒真、PTT/TUNE 永远拒绝、`tx_audio_available=False`。
- `rtl.py`（ctypes → `librtlsdr.so.0`，十来个扁平函数，无 C shim）、`engine.py`（一个工作
  线程：`read_sync` → 8192 点 FFT → `sdr_dsp` 单通道解调 → 48 kHz PCM 队列；pre-AGC 通带
  功率做 S 表/静噪）、`audio.py`、`scope.py`（`keeps_running()→True`）、`backend.py`。
  SPAN = 采样率阶梯 0.96/1.44/1.92/2.4/2.88 MHz。模式 LSB/USB/CW-U/AM/FM/WFM。
- `model_connection("rtlsdr") = {"transport": "usb"}`：server / `/api/setup` / first_run /
  连接设置对话框把 usb 当「无串口无 host」；连接设置机型下拉新增 RTL-SDR。
- 打包：`librtlsdr0` 进 `packages.txt`；服务层与 `mrrc_update.sh` 写 `66-rtlsdr.rules`
  （0bda:2832/2838 0666）与 `mrrc-rtlsdr.conf`（blacklist DVB）；`libsdr_dsp.so` 的构建
  移出 `MRRC_SDR` 门（SDRplay 厂商栈仍被 `MRRC_SDR=off` 挡住）。
- `_diag_rtlsdr.py` 只读体检；`docs/rtlsdr_backend.md` 操作手册；SDD AD-047 / V3.52。
- 已知硬件限制（盒子 `w103d.vlsc.net` 的 FC0013）：增益不响应、tuner ≥13.5 MHz、
  direct sampling 未引出（160m–15m 只有噪底）。
- **测试**：新增 10 个 `test_rtlsdr*` 模块 + `test_diag_rtlsdr`；套件 5086 项 / 237 模块。
  硬件验收记录见 `docs/rtlsdr_backend.md` §9（W103D `MRRC-BG1SB`，RTL2832U + FC0013：连接/WS/1701 B 频谱/Opus RX、
  PTT 被拒、106.04 MHz 有台、<13.5 MHz 无 RF 通路；两处真机才暴露的缺陷已修 `aa6ebf76`）。
- **交付**：热修包 1.29.40（requires 1.29.39，含 `backends/rtlsdr/*`、`backends/__init__.py`、`config.py`、
  `server.py`、`_diag_rtlsdr.py`、`linux/mrrc_update.sh`、`packaging/common/profiles/rtlsdr.env`、
  `static/index.html`、`static/modules/connection_settings.js`）与整包。

## [镜像线 v1.29.39 · FP124] — 2026-12-25 — Instrument Blue 配色统一：底栏按键 / 滑块 / 仪表条全部跟主题令牌

- **改动**（默认 Instrument Blue；Amber（旧）主题经令牌覆盖保持原配色）：
  - **底栏四键统一为仪表键风格**：PTT = 蓝色主按钮（`--ptt-bg` 渐变 + `--ptt-border` 描边，按下/发射时切红
    `--ptt-active-bg` + 红辉光）；TUNE / CQ / REC 共用「深色面 + 1px 描边 + 语义色标签」形态
    （TUNE 琥珀描边、CQ 绿描边、REC 中性灰，仅在激活时填充语义色），不再是大块红/绿/黄实心色块。
  - **滑块**：`.ft-slider` / `.menu-slider` 改为细轨（4px）+ **蓝色已填充段**（`--fill` 百分比，JS
    `_syncRangeFill` 跟随用户拖动与服务端回显）+ 白色圆形拇指（`--slider-thumb`、蓝色描边与辉光），
    对齐 710 Console 的滑块观感；动态生成的高级设置滑块也自动绑定。
  - **仪表条**：PWR/ALC/Id/Vd 改蓝系（`--meter-pwr/alc/id/vd`）；**SWR 条按阈值变色**
    （<2 绿 / 2–3 黄 / >3 红，与 S 表 SWR 读数同阈值）；`.meter-item` / `.slider-row` 加 1px 细边。
  - 其它清理：`#btn-split.split-on` 用 `--danger-dim`；CW 面板/Scope 面板的 slate 灰改为令牌色
    （`--text-secondary`）；FT8 横幅用 `--accent` / `--on-accent`；云接入弹窗（`cloud_hub.js`）与
    瀑布画布里的旧红/灰 rgba 对齐新色值。
  - 缓存戳：`ft710.css?v=32`、`ft710_ui.js?v=63`、`modules/cloud_hub.js?v=5`、`sw.js mrrc-v77`。
- **测试**：`UiThemeSwitchTests` 新增「底栏/滑块/仪表走主题令牌」断言（+1）；6 个相关模块 380 项通过；
  套件 4999 项 / 227 模块。
- **交付**：热修包 1.29.39（requires **1.29.38**，含 `static/{ft710.css,ft710_ui.js,index.html,sw.js}` +
  `static/modules/cloud_hub.js`）与整包。

## [镜像线 v1.29.38 · FP123] — 2026-12-25 — 修「升级后浏览器偶尔报 Radio not connected」：保存的 mic gain 等串口连上再回放

- **现场**：升级到 1.29.36/1.29.37（盒子重启服务）后，**部分浏览器**一打开主控制页就弹
  `Radio not connected`（服务端 `error` 消息 toast），页面其它功能随后正常；没有保存过
  mic gain 的浏览器不弹。
- **根因**：`ft710_main.js` 的 `_applySavedMicGain()` 在每次 `fullState`（页面加载 / WS 重连）
  时把浏览器 cookie `ft710_micGain` 里保存的麦克风增益自动 `set` 回电台，且**不检查**
  `radioState.serial_connected`。盒子升级/重启后服务先起、串口（CAT）稍后才连上；这期间
  `fullState` 已下发（`serial_connected=false`、`mic_gain=50`），浏览器若有非 50 的保存值就
  立刻发 `set mic_gain` → 服务端在 `cat is None or not cat.connected` 守卫处回
  `{"type":"error","message":"Radio not connected"}` → 前端把任何 error 都 toast 出来。
  这是 2026-10-30 `7a9f6d57` 引入的既有边缘行为，不是换肤改了连接逻辑（换肤只动静态样式/颜色）。
- **修复**：`_applySavedMicGain()` 先判 `if (!radioState.serial_connected) return;`；在
  `stateUpdate` 里当 `msg.fields.serial_connected === true`（串口连上那一次脏字段广播）再调用
  它，串口恢复后保存值仍会正确回放一次。缓存戳 `ft710_main.js?v=50`、`sw.js mrrc-v76`。
- **测试**：`CookieSettingsPersistenceTests` 新增断言（serial_connected 守卫在 getCookie 之前、
  stateUpdate 里有 serial_connected 触发）；6 个相关模块 379 项通过；套件 4998 项 / 227 模块。
- **交付**：热修包 1.29.38（requires **1.29.37**，含 `static/{ft710_main.js,index.html,sw.js}`）与整包。

## [镜像线 v1.29.37 · FP122] — 2026-12-25 — 主控制页主题可切换：Instrument Blue ↔ Amber（旧版）

- **改动**：Web 主控制页（`static/index.html` / `ft710.css` / `ft710_ui.js`）在 ☰ 菜单「Theme」里
  新增主题选择：默认 **Instrument Blue**（1.29.36 的新皮肤）或 **Amber（旧）**（1.29.36 之前的
  琥珀配色）。选择存 cookie（`ft710_uiTheme`），刷新后保持；切换即时生效、无需重载。
  - CSS：`:root` 仍是 Instrument Blue；新增 `:root[data-theme="amber"]` 覆盖回旧琥珀令牌
    （底色/强调/圆角），并加 `--on-accent`（蓝底白字 / 琥珀底黑字）。页面内联颜色全部改为
    `var(--…)`，随主题切换。
  - JS：`UI_THEME_PALETTES` 提供 S 表渐变（蓝/红双段 ↔ 旧绿黄橙红）与 FFT 迹线色
    （`#6eaaff` ↔ `#06b6d4`）；其余 canvas / 列表颜色通过 `THEME_JS`（启动与切换时从
    CSS 变量读取并缓存）跟随主题；`<meta name="theme-color">` 同步更新。
  - 缓存戳：`ft710.css?v=31`、`ft710_ui.js?v=62`、`sw.js mrrc-v75`。
- **测试**：`tests/test_server_ws_protocol.py::UiThemeSwitchTests`（2 项）钉住主题选择器、
  amber 覆盖与 `applyUiTheme`；相关 6 个模块 379 项通过；套件 4997 项 / 227 模块。
- **交付**：热修包 1.29.37（requires **1.29.36**，含 `static/{ft710.css,ft710_ui.js,index.html,sw.js}`）
  与整包。

## [镜像线 v1.29.36 · FP121] — 2026-12-25 — Instrument Blue：Web 主控制页换肤 + 服务端下发 `power_max_w`（供 S 表 PO 刻度）

- **改动**（借鉴 [710 Console](https://710console.co.uk/) 的仪表风格，不照搬资产/文案）：
  - **Web 主控制页换肤**（`static/ft710.css` / `index.html` / `ft710_ui.js` / `manifest.json`）：
    近黑底 `#030304`、冷蓝强调 `#3d8bff`、红 `#e8392e`、冷蓝读数 `#a6c8ff`，圆角收紧，
    频率数字冷蓝 + 辉光，S 表 canvas 渐变改「S 区蓝 / +dB 区红」、FFT 迹线 `#6eaaff`；
    只换颜色与字体栈（`'IBM Plex Mono'` 优先、不下载字体），DOM/结构与其它页面
    （`listen`/`settings`/`sdr`/`ft8`）不变；缓存戳 `ft710.css?v=30`、`ft710_ui.js?v=61`、
    `sw.js mrrc-v74`。
  - **服务端能力 `power_max_w`**（`backends/base.py` 的 `RadioCapabilities` 新增字段，随
    `to_dict()` 下发）：FT-710 100、IC-705 10、IC-7300/MK2/7610 100、IC-7760 200、FTDX101MP 200、
    G90 20、G7250 100、Kenwood/Flex/SunSDR 100；纯增量字段，老客户端忽略、老服务端回退 100。
    供 Android S 表下弧 PO 刻度按机型满度自适应。
  - Android 端对应改动（S 表弧表双刻度 + 频谱 710 Console 式 panadapter）随 Android **v1.1.48**
    发布，不在此热修包内。
- **测试**：`tests/test_power_max_capability.py` 8 项 + 相关后端/Web 测试通过；套件 4995 项 / 227 模块；
  Android 门槛 `./gradlew test assembleDebug lintDebug assembleCar` 全绿。设计
  `docs/superpowers/specs/2026-12-25-instrument-blue-ui-design.md`。
- **交付**：热修包 1.29.36（requires 1.29.31，含 `static/{ft710.css,ft710_ui.js,index.html,manifest.json,sw.js}`
  与 `backends/{base,ft710/backend,ic7300/backend,yaesu/backend,kenwood/backend,flex/backend,sunsdr/backend}.py`）
  与整包。

## [镜像线 v1.29.35 · FP120] — 2026-12-24 — 刷 Watch：移除已废弃的 `tls_cert` NVS 键，修 6208 B fullchain 超 4000 B 上限

- **现场（BG2HCO，2026-12-24）**：盒子网页刷 Watch 固件报
  `没有开始: NVS string value for 'tls_cert' is 6208 bytes (limit 4000)`。
- **根因**：Watch 1.0.0 固件早已移除服务器证书配置（`3c24b36 net: no server certificate in
  the configuration`：设置页、NVS、配置结构与 Kconfig 都没有 `tls_cert`），但盒子侧
  `watch_flash.py` 还把它当作必填 NVS 字符串并读取本机 fullchain。BG2HCO 使用每实例
  Let's Encrypt fullchain（6207 B + NUL = 6208 B），超过 NVS 单字符串 4000 B 上限；旧的自签
  证书太小所以从未暴露。
- **修复**：`watch_flash.STRING_KEYS` 去掉 `tls_cert`；`fill_server_defaults()` 只补
  `srv_pass`（`cert_path` / `reader` 作为被忽略的参数保留，兼容旧的 server.py 调用形状）；
  `/api/watch/flash` 不再读本机证书。已直接热补丁并重启 BG2HCO 的 `watch_flash.py` 验证
  NVS 镜像生成成功（16384 B，键无 `tls_cert`）。
- **测试**：`tests/test_watch_flash.py` 新增「不含 tls_cert」「6207 B 证书不参与 NVS」
  「旧调用形状仍可用」；`test_watch_flash` / `test_passport_flash` / `test_ws_terminal` 共
  139 项通过；套件 4987→4988 项（226 模块不变）。
- **交付**：热修包 1.29.35（requires 1.29.31，含 `watch_flash.py` / `server.py`）与整包。

## [镜像线 v1.29.34 · FP119] — 2026-12-24 — /WSterminal 精简 fullState：修 ESP32 终端（AI Passport）反复重连

- **现场（MRRC-BG1SB / w103d.vlsc.net，AI Passport）**：终端每约 1.5 s 建连 → 发
  `spectrumCaps high` / `audioCaps pcm16` → 10–50 ms 后断开，循环数小时；每约 13 s 重新登录
  （固件 `net_task` 的 `no control link` 分支）。设备本身正常，不是 Wi-Fi 或账号问题。
- **根因**：Passport/Watch 的 `CONFIG_MBEDTLS_SSL_IN_CONTENT_LEN` 与固件 `WS_FRAME_MAX` 都是
  **6144 B**（按 fullState 约 5.6 KB 设定）。2026-12-14 SWR SCAN 把 101 点 `swrScan` 快照
  （约 4.8 KB）并入浏览器 fullState 后，整份 fullState 涨到 **10.6 KB**。首条 TLS 记录超过
  6144 B，mbedTLS 返回 `-0x7100`、WebSocket 随即断开并重连（与设计文档 §9.3① 同一故障形状）。
- **修复**：`/WSterminal` 改发精简 fullState（只含 `data` / `modes` / `memChannels`，实测约
  1.9 KB）；`/WSradio` 浏览器的完整 fullState 不变；浏览器专用的 `swrScan` / `cwDecode` 广播
  跳过终端 socket。已同步打到现场 `w103d.vlsc.net` 进程。
- **测试**：`tests/test_ws_terminal.py` 新增「精简 fullState < 6144 B」「浏览器面板广播跳过终端」
  回归；`test_ws_terminal` / `test_swr_scan_server` / `test_server_ws_protocol` 共 237 项通过；
  套件 4985→4987 项（模块数 226 不变）。
- **交付**：热修包 1.29.34（requires 1.29.31，仅 `server.py`）与整包；桌面线 1.29.32 不受影响。

## [镜像线 v1.29.33 · FP118] — 2026-12-22 — P2P 上报超时保留上次直连 URL（丢包容错）

- **背景（bg2hco 现场）**：Hub↔盒子路径实测 50–70% 丢包，`/p2p/report` 单次 25 s 超时会失败；
  旧 `p2p_agent.py` 在异常分支把快照置为 `pending/urls=[]`，一次超时就让 `/api/p2p` 丢掉已可用的直连 URL。
- **修复**：上报失败保留上一次已验证的 `state/urls`，只更新 `reason=上报失败：…`；无 URL 时才回 pending。
  配合 Hub 控制面 V0.48（探测/上报宽限 300 s）让丢包期间的直连发现稳定，客户端直连真失败仍立即回落中转。
- **测试**：`tests/test_p2p_agent.py` 27 项通过（新增 `test_transient_report_failure_keeps_last_direct_url`）。
- **交付**：热修包 1.29.33（requires 1.29.31）只含 `p2p_agent.py`；桌面线 1.29.32 已是独立版本，盒子线顺延到 1.29.33。

## [v1.29.32] — 2026-12-22 — 桌面安装包与盒子镜像全面更新：追平镜像线 1.29.31 · FP117

- **桌面安装包全量追平**：Windows / macOS 自 v1.29.15 后首次重建，收进镜像线 1.29.16–1.29.31
  （FP102–FP117）以及期间的全部客户端/服务端更新。W103D 与树莓派镜像同步重切到盒子线
  **1.29.31**，三端代码同源。
- **P2P 直连（AD-046）**：盒子侧新增 `p2p_nat.py`/`p2p_agent.py`（UPnP IGD 端口映射 + 公网 IPv6
  枚举、每实例 LE 证书、`GET /api/p2p`、`MRRC_P2P_STATIC_IPV4`；`MRRC_P2P=0` 可关），Linux 盒子
  镜像改绑 `::` 双栈；网页 WS 支持 `mrrc-token.<token>` 子协议并以 `p2p_transport.js` 直连优先、
  失败即时回落 Hub 中转；Android 1.1.47 与 iOS 同步接入直连发现与回落（Android 手机/车机版已发布）。
- **IC-7610 / IC-705 现场修复**：IC-7610 串口打开即释放 DTR/RTS，修掉「接上就发射」；IC-705 补齐
  NB/NR 电平读写与轮询、AGC-T 仅按能力显示并干净拒绝、FT8 切换不再因广播失败误报 500、FT8 引擎
  自愈启动并在失败时显示 reason/detail。两款仍为实验机型，默认发射门禁不变。
- **SunSDR2 DX**：MCU 97 当前厂商 boot + 1210 B `0x0041` 语音 TX 帧（真机 CQ 实测峰值 7.07 W、
  零丢帧）、ExpertSDR3 2.0.2 TCI、SSB 前清 CW 键控、独立 100 ms PTT 重试与实时前向功率；
  接收扩展 FM 88–108 MHz/WFM、Air 108–137 MHz/AM、2m 144–146 MHz/NFM，WFM 默认 384 kHz、
  高带宽音频滤波移到 48 kHz 域并改用 `scipy.fft`，NR/AN 初始化移出事件循环并真正接入音频处理，
  SPAN 使用真实采样率表、拒绝不假成功。
- **新机型与更多电台**：Kenwood TS-590S / TS-450SAT（profile 驱动共享 ASCII-CAT 核，S 表合成
  瀑布，TX 默认门禁）；协谷 G90 按 Hamlib 与官方扩展手册收尾（四个 SSB 档、地址探测、旧固件
  回落、功率表与 toggle 天调、输入源说明）；FlexRadio SmartSDR 与 SCU-LAN10 继续保留。
- **新功能**：远端 SWR SCAN（101 点、30 s 上限、TX1 载波、逐点重试与安全恢复）与服务器端 CW
  解码；ATR-1000 按厂商协议重做（长度白名单、METER `/10`、RELAY 偏移、PING 保活、调谐会话、
  频率拖尾防抖与学习门）；音频设备丢失后空设备表不再 SEGV、设备回来可自动恢复。
- **测试与产物**：macOS / Windows 全量 unittest 通过（Windows 构建机含平台 skip），两端各做
  洁净室真跑、第二实例与符号走查；W103D / 树莓派镜像按四步验证（代码身份、装机内容、D-11、
  arm64 chroot 真跑）验收。绑定登录仍走 HTTPS，未验证机型发射门禁、PTT 释放安全链不变；
  macOS 仍为 ad-hoc 签名，首次打开需右键 → 打开。

## [镜像线 v1.29.31 · FP117] — 2026-12-22 — P2P 直连：客户端登录后自动发现并优先直连盒子，失败即时回落中转

- **P2P 直连（AD-046）**：新增 `p2p_nat.py`（UPnP IGD SSDP/SOAP 端口映射、默认网关单播 M-SEARCH、公网 IPv6 枚举）与 `p2p_agent.py`（CSR/证书校验与原子安装、启动即跑首轮、30 s 上报、支持 `MRRC_P2P_STATIC_IPV4` 上报 `ipv4_static` 候选）；`server.py` 新增登录后可见的 `GET /api/p2p` 并接线 agent；`cloud_hub.py` 新增 `p2p_report`/`p2p_cert`；Linux 盒子镜像改绑 `::` 双栈监听以接受公网 IPv6 直连；`MRRC_P2P=0` 可关。门户与 frpc 中转保持不动，任何一步失败客户端立即回落入口。
- **网页客户端**：WS 鉴权支持 `Sec-WebSocket-Protocol: mrrc-token.<token>` 子协议（令牌不进 URL），新增 `static/modules/p2p_transport.js`（`MRRCP2P.open`：直连优先、3 s 超时/失败立即回落入口、60 s 冷却、业务关闭码不触发冷却），主界面、`/listen`、ATR-1000 全部实时通道接入；缓存戳 `p2p_transport.js?v=2` 等同步。
- **Android / iOS 客户端**：Android 新增 `P2PDiscovery` 与 `ConnectionManager.startWithP2P`（Bearer `/api/p2p`、3 s 探活、直连 WS 用 Bearer 头、失败 4 s 回落入口并冷却，诊断行新增 `P2P:`）；iOS 同步 `ConnectionManager.discoverP2P` + `P2PSelector` 登录后先发现再连接、失败回落。原生客户端需安装对应新包（Android 1.1.47 / iOS 随下版）。
- **真机验收**：`ba4eg`（W103D）与 `bg2hco` 两台实例经 Hub 签发每实例 LE 证书后，`GET /api/p2p` 返回 `state=direct`；ba4eg 浏览器 5 路 WS 实测直连盒子 `:8888`，bg2hco 以 `ipv4_static` 手动映射直连通过 Hub 探测。
- **测试**：P2P 相关 278 项通过（盒子侧 / WS 鉴权 / 网页契约 / 协议守卫）；Hub 控制面 63 项通过；Android JVM 单测全绿。

## [镜像线 v1.29.30 · FP116] — 2026-12-22 — IC-7610「接上就发射」修复、IC-705 现场反馈与 SunSDR WFM 384 kHz

- **IC-7610 接上就发射**：根因是 pyserial 打开串口即拉高 DTR/RTS，电台菜单
  `USB SEND=RTS`（或 USB Keying=DTR/RTS）只看线电平就发射；完整连接/同步/频谱
  抓帧里没有任何 TX 命令。新增 `serial_lines.release_modem_lines()`，所有串口
  打开后立刻释放 DTR/RTS（`rtscts` 时保留 RTS）：CI-V/CAT 控制器、macOS/Linux
  首启探测与 `_diag_ic7300_scope.py`。新增 12 项回归（含变异验证）。
- **IC-705**：NB/NR 电平补读回（`14 12`/`14 06`），AGC-T 只在带该能力的机型显示
  且服务端干净拒绝，FT8 切换不再因广播失败报 500、引擎停掉时自愈启动并在失败时
  显示 reason/detail。
- **SunSDR2 DX**：WFM 默认切 384 kHz（768 kHz 仍可选）；`_FirFilter` 改用
  `scipy.fft`、WFM 信道滤波器 complex64，768 kHz 该段约 1.69→1.02 ms/块。
- **测试**：新增/相关 328 项通过；完整 unittest 4948 项中 6 项既有且无关失败
  （知识库未重生成、打包排除表、站点答复页本地 URL、定时抖动）。

## [镜像线 v1.29.29 · FP115] — 2026-12-19 — SunSDR2 DX：高带宽音频滤波移到 48 kHz 域

- **高带宽降载**：AM/NFM/WFM 先重采样到 48 kHz，再做音频 FIR；不再让滤波器 taps
  随 IQ 带宽膨胀。WFM 在 768 kHz 下由 1025 taps 降为 65 taps。
- **零 IF 快路径**：SEC 当前 IF=0 时跳过相位旋转与 `exp()`；空重采样块直接返回，
  不进入 SciPy `lfilter`。
- **W103D 实测**：同机旧/新进程 WFM 768 kHz 约 14.05→4.22 ms/块，降载约 70%；
  实际服务还需叠加频谱、Opus 与网络负载，部署后复核。
- **测试**：SunSDR 相关 271 项 + 3 子测试通过；完整 unittest 4911 项仅有 5 个既有非
  SunSDR 失败。

## [镜像线 v1.29.28 · FP114] — 2026-12-19 — SunSDR2 DX：SPAN 使用真实采样率表，拒绝不再假成功

- **SPAN 修复**：`lan_iq` 与 `civ27` 都按后端能力表重建下拉，SunSDR 正确显示
  48/96/192/384/768 kHz；不再把 FT-710 的 3–9 索引误用于 SunSDR 的 0–4。
- **失败不更新界面**：后端拒绝或当前状态不允许换档时，页面显示错误并保持原值，
  不再出现“看似切换、实际未动”。
- **W103D 负载**：768 kHz 现场 RX 循环约 4 Hz、tick 最高 577 ms；现在可以正确降到
  384/192 kHz。WFM 进入时自动使用 768 kHz 的行为不变。
- **缓存**：`ft710_ui.js?v=59`、`mrrc-v71`，避免浏览器继续使用旧 SPAN 逻辑。
- **测试**：SPAN/缓存/协议相关 395 项通过；完整 unittest 4909 项仅有 5 个既有非
  SunSDR 失败。实际降档与降载待部署后复核。

## [镜像线 v1.29.27 · FP113] — 2026-12-19 — SunSDR2 DX：RX/WDSP 卡顿修复与 VHF/FM 接收扩展

- **RX/WDSP**：NR/AN 首次初始化移到工作线程，消除 W103D 实测约 1 秒的事件循环停顿；
  解调/AGC 后真正调用 WDSP 音频处理器，仅在 NR/AN 开启时运行，异常回落 Python。
- **新增波段**：FM 88–108 MHz / WFM（默认 100.000 MHz）、Air 108–137 MHz / AM
  （默认 123.450 MHz）、2m 144–146 MHz / NFM（默认 145.500 MHz）；WFM 自动切 768 kHz。
- **采样率守卫**：区分 SEC 常驻心跳与真实发射，不再让 `tx_active` 永久误挡 RX 换档；
  真正 PTT 与 legacy 活动 TX 仍拒绝。
- **操作提示**：现场 RX +13 dB 已造成大量削顶；先在 ☰「音频电平」降低 RX dB，再评价 NR。
- **测试**：SunSDR 相关 269 项 + 3 子测试、VHF/WS 协议 145 项通过；完整 unittest
  4907 项仅有 5 个既有非 SunSDR 失败。广播与 2m 实际接收待部署后验收。

## [镜像线 v1.29.26 · FP112] — 2026-12-19 — SunSDR2 DX：修复 MCU 97 语音 TX 帧格式与 ExpertSDR3 2.0.2 适配

- **SSB/CQ 语音恢复正常**：当前 `cell` 会话的 `0x0041` 改为 1210 B（800 B 高 16位
  int16 I/Q + 400 B 零附加区）；不再把内部 24-bit 字节原样上线。内部 DSP、legacy 路径与
  原始诊断回放不变。
- **真机验收**：7.050 MHz LSB、20% 驱动，正式生产路径播放 CQ 测得前向最高 1.01 W、
  峰值 8.08 W；多次完整播放均正常松键，监听端确认语音工作正常。
- **SEC 控制同步**：保留操作员 RF Power、启动采样率索引和首次 TX 会话复位；PTT 使用
  独立可取消的 100 ms 确认重试，运行时调谐统一走 SEC 封装；低功率下功率表可回退峰值。
- **ExpertSDR3 2.0.2 TCI**：hello 同时接受 `start;` 与当前 `ready;` 结束符，每次读取有超时。
- **测试**：SunSDR 相关 257 项 + 3 子测试通过；新 TX 字节回归先红后绿。完整 unittest
  4903 项中的 5 个既有且无关的失败位于非 SunSDR 范围，本次没有新增失败。

## [镜像线 v1.29.25 · FP111] — 2026-12-16 — 协谷 G90 收尾：四个 SSB 档、地址/回落/功率表按手册校对

G90 机型本身在 FP110 已随源码包上车（`g90` 注册、画像、后端、`0x26` 与衰减器开关
两个 wire form）。这一包是拿 Hamlib 源码 + 官方扩展手册（v1.0.0）逐条校对后补的偏差：

- **USB/LSB 与 USB-D/LSB-D 四个模式都能选**：原先 `ssb_data_mode` 让每次设 SSB 都带
  data 位，等于把普通 USB/LSB 从界面里删掉（面板永远 U-D/L-D、手咪档不可达）。
  现在 data 档用伪寄存器 `MODE_DATA_FLAG|reg`，设模式拆回 `<mode> <data>` 发 `26`、
  读回走 `26 00` 再合回去（`04` 对两种回同一码），两种读回帧形都认；换波段默认落 `-D` 档。
- **发射音频的入口由电台 Input 设置决定**（面板 `FUNC`→`POW`：Mic/Line，CAT 里没有
  这条命令）；data 模式在固件 1.80+ 自动切 Line 并屏蔽手咪，**1.79b03 及更早不自动切**；
  普通 USB/LSB 在 Input=Line 时同样能发电脑音频。切到普通 SSB 时日志警告一次。
- **CI-V 地址候选 +`0xA4`**（官方扩展手册前导码 `FE FE A4 00`）→ `0x70 → 0x88 → 0xA4`。
- **老固件回落发 `06` 不是 `01`**（手册：「06 preferred over 01 as it updates the
  displayed mode on the radio」；Icom 家族仍发 01，字节不变）。
- **功率表 `15 11` 恒回 255/000**（手册原话）→ 不再读 PWR/ALC/COMP，只留 SWR；
  `mic_gain`（`14 0B`，手册「其余恒回 255」）从慢轮询删掉 —— 否则 PWR 会被钉在 20.0 W。
- **ATU 写命令是 toggle**（手册：「Should only be issued after ATU state is checked as
  being on, otherwise this will toggle the state」）→ `set_tune(False)`/`set_tuner(0)` 先读
  `1C 01` 再决定写不写；原先 ATU 已关时收尾那一发 `00` 会把它打开。
- **空 `transceive_item` 真的不发 `1A 05`**：`CivModelProfile.transceive_cmd` 曾拼出
  `1A 05 01`，G7250 与 G90 每次连接都在写一条没人发布过的负载；现在空项返回 `b""`。
- **无频谱机型不再继承 IC-7300 的 `scope_spans`/`scope_speeds`**（改 `{}`/`()`，与 FT-891 一致）。

测试：`tests/test_xiegu_g90.py` 40 项（含 7 项离线模拟电台整链路）；全量 `unittest` 4797。

## [镜像线 v1.29.24 · FP110] — 2026-12-15 — SWR SCAN：每点功率读数重试（修曲线断点）

- **现场**（盒子 MRRC-BG1SB，FP109，13:36 三连扫）：扫描已能走完 101 点（~27.8 s，
  TX1 载波正常，中心附近 SWR 1.02），但 `message=ERR NO PWR`，101 点里 10 个断点
  （6790 / 7050 / 7170 / 7180 / 7270 / 7380 / 7420 / 7430 / 7500 / 7530 kHz）——
  位置随机、两旁曲线平滑（SWR 1.02 处也断），点间隔仍 0.26–0.28 s（不是超时）。
- **原因**：FT-710 的 TX 表计内部按 ~100 ms 节拍更新；`KEY_HOLD_S=0.08` 后单次
  读 `RM5` 有时仍拿到发射前的 0 —— 旧码把 `RM5 < MIN_POWER_RAW=30` 当无功率 → 空洞。
- **修复**（`swr_scan.py`）：载波保持期间最多 `READ_ATTEMPTS=3` 次、间隔
  `READ_RETRY_GAP_S=0.04` 读 `RM5`，低于功率门槛就重读（同一次按键内，不额外起振）；
  功率合格后才读 `RM6`（无响应同样可重试）。`MAX_SECONDS` 30→35 s 给重试留余量
  （干净扫描 ~28 s）。仍低于门槛的点照旧留空并标 `ERR NO PWR`。
- **测试**：新增 2 例（瞬时低读数重试后不留空洞且不多按键；持续低于门槛的点只读
  `READ_ATTEMPTS` 次）；`test_swr_scan.py` 21 例 + `test_swr_scan_server.py` 11 例绿。

## [镜像线 v1.29.23 · FP109] — 2026-12-14 — SWR SCAN：载波改用 TX1（TX2 在 FT-710 上不发射），时序压进 30 s

- **现场**（盒子 MRRC-BG1SB，FP108，22:14 首次扫描）：`SWR scan finished: status=error
  message=ERR TIME points=75 min=None` —— 75 点、0 个有效 SWR。日志里只有
  `AC000 / MD03 / PC005 / FA…`，**没有射频**：TUNE 路径用的 `TX2` 在 FT-710 CAT
  手册里是 `2: RADIO TX ON, CAT TX OFF (Answer)` —— 只读回答值，写它不键控发射；
  同时 0.395 s/点（sleeps 0.24 + CAT 写/查询节拍 ~0.15）把 101 点撑不进 30 s。
- **真机探针**（同一盒子，经 Cloud Hub `/WSradio`）：CW-U + 5 W + 7.05 MHz 下
  `TX1`（CAT TX on，即 PTT 命令）确实起载波 —— 状态推送 `power_meter=47`
  （RM5，≈7 W）、松键归零；与 mod 手册「切 CW，发射一小段低功率 CW 载波」一致。
- **修复**（`swr_scan.py`）：载波从 `set_tune`（TX2/TX0）改为 `set_ptt`
  （TX1/TX0，CW 模式下 = 等幅载波）；`_restore` 的「TX 还在发」复查与 finally
  释放改 `set_ptt(False)`。单点时序 `SETTLE_S` 0.05→0.015、`KEY_HOLD_S`
  0.15→0.08、`UNKEY_GAP_S` 0.04→0.02 → 101 点约 25 s（旧配置实测 0.395 s/点）。
- **测试**：`test_swr_scan.py` FakeRig 改 `set_ptt`（`ptt_on` 断言）、
  `test_swr_scan_server.py` 的 `_FakeCat.set_ptt` 记状态；30 例全绿。

## [镜像线 v1.29.22 · FP108] — 2026-12-14 — 远端 SWR SCAN 与 CW 解码：SQ9PD Mod V3.1 的两个核心新功能

- **SWR SCAN（远端天线扫频）**：☰ 菜单 → 瀑布上方覆盖面板。以活动 VFO 为中心
  （SPLIT 时取 TX VFO）**101 点**扫频：BW 50k / 100k / 500k / 1M / BAND（波段外
  退 1M）、PWR 5 / 10 / 20 W（跨 41.5 MHz 功率组重设）、TUNER THRU / ON；
  每点短促 **TX2** 载波读 `RM6` SWR（并读 `RM5` 判无功率），画曲线（1 / 1.5 / 2 /
  3 / 5 刻度，<2 绿、2–3 橙、>3 红），标题行进度与最小 SWR，游标跟随当前频率。
  30 s 上限；结束按「先等 TX 停 → 模式 → 频率 → 功率 → 天调 → CLAR」恢复；
  扫描期间拒绝 PTT/TUNE/CQ（「SWR 扫描进行中」），调频/切模式/切 VFO/SPLIT/
  记忆回放/改功率会中止扫描（`ERR TUNE`），发起人断线或外部发射也中止并恢复。
- **CW 解码（RX 音频 → 文本）**：☰ 菜单 → 瀑布下方文本窗。48 kHz RX 音频混频到
  CW 音调（启用时读 `KP`，300+10n Hz，缺省 700）→ 4 kHz 包络 → 自适应阈值
  （**DEC LVL 1–9**）→ 键控计时 → 摩尔斯（A–Z、0–9、标点，SK→`*`，未知 `#`），
  WPM 由最短元素自适应；面板显示 TONE Hz / WPM / 文本（末尾自动滚动），CLR / OFF。
  **仅 CW-U/CW-L 可用**（模式切走自动关），监听角色可开关（纯接收）；解码器计入
  RX 环的音频消费者（没有浏览器也在喂）。
- **代码**：新模块 `swr_scan.py`（纯逻辑状态机：注入 rig / clock / sleep）与
  `cw_decoder.py`（纯 NumPy）；`server.py` 新增 `swrScan` / `cwDecode` 消息、全量
  状态字段、冲突门与 RX 环喂音频；`poll_scheduler.begin_exclusive()/end_exclusive()`
  在扫描期间暂停全部轮询；`RadioCapabilities.has_swr_scan` 只在 FT-710 为真。
- **测试**：`test_cw_decoder.py`（10）、`test_swr_scan.py`（19）、
  `test_swr_scan_server.py`（9）、`test_cw_decode_server.py`（10）；静态资源版本
  47/57/28/v69 → 48/58/29/v70 并更新钉值；套件 4783 / 215 模块。

## [镜像线 v1.29.21 · FP107] — 2026-12-14 — 音频设备丢失：打崩进程的空设备表被挡住，设备回来自己能恢复

- **现场**（盒子 `MRRC-BG1SB`，包 `20261214-201622-835d`，1.29.20）：「小米遥控器
  PTT/语音不太正常」——日志里没有任何遥控器错误，真正的原因是服务端**没有音频
  设备**：每次 PTT 都是 `No audio output device found for TX` → `PTT: TX audio
  stream failed — unkeying radio`（30 次）；遥控器取麦一直在正常出帧
  （`Microphone PCM client connected … frames=117 peak=32768`）。
- **时间线**：19:21:32 FT-710 整条 USB 掉线（声卡 + CAT + FT4222），RX stall 看门狗
  19:21:35 触发 `restart_rx()` → ALSA −9993 → `_reinit_pyaudio()` 枚举到 **0 个设备**
  → 旧代码仍带着失效的 `dev=0` 去 `pa.open()` → 原生崩溃（systemd：`Main process
  exited, code=killed, status=11/SEGV`）→ 19:21:41 被 `Restart=on-failure` 拉起；
  重启时电台 USB 还没回来（`No audio input device found`，PortAudio 设备表 = 0），
  19:22:23 电台 USB 回来了（CAT/FT4222 恢复）但 PyAudio 的设备表是 `Pa_Initialize`
  时的快照，**此后再无任何枚举** → 直到 19:55 手动重启才恢复（19:56 语音
  `written=147 peak=100%` 正常）。
- **崩溃守卫**（`audio_handler._start_rx_locked` / `start_tx` 的 re-init 重试）：
  `_reinit_pyaudio()` 后先确认设备仍在（新的 `_device_index_valid()`：下标存在且
  方向匹配）才重试 open；设备表为空/原下标消失就直接记
  `Audio device [N] is gone after PortAudio re-init … RX stays down until a device
  appears` 并返回失败，不再拿旧下标去打 PortAudio。
- **设备回来自愈**：`AudioHandler._reinit_pyaudio_throttled()`（≥5 s 一次）+
  `maybe_recover_audio()`；`start_tx()` 找不到设备时做一次限频重枚举再找；RX 循环
  在 RX 掉线时每 `RX_RECOVER_INTERVAL_S`（10 s，`asyncio.to_thread`，不堵事件
  循环）调 `maybe_recover_audio()`，设备回来就 `start_rx()`（日志 `Audio device
  recovered after USB re-enumeration — RX capture restarted`）。
- **修掉假警报**：`TX session carried almost no audio: frames=0 … (microphone
  silent?)` 的判据用 `st.get("frames", 0) < 10`，而 `AudioHandler.tx_stats()` 根本
  没有 `frames` 这个键 —— 于是**每一次**发射都打这条假警报（包括远端麦克风
  `written=147 peak=100%` 的正常会话，19:52–19:55 的 30 条假警报把真正的失败
  盖住了）。现在按真正到 DAC 的 `written` 或上行帧数判定，打印
  `uplink_frames=/written=/peak=`。
- **测试**：`test_audio.py` 新增 `AudioDeviceGoneRecoveryTests`（6）+
  `RxDownRecoveryLoopTests`（1），`test_server_ws_protocol.py` 的
  `TXSessionRecordingTests` 增 2 例；套件 4735（211 模块）。

## [Unreleased] — 2026-12-12 — 协谷 G90：data 模式与开关型衰减器，两个 wire form

- **新机型 `g90`**（协谷 G90，20 W HF，内置天调）。没有真机，按 G7250 那一轮的
  离线规格路线落地：`verified=False`、发射默认闸门关、每张表标证据等级。
- **这台机器的 USB 只跑 CAT，没有声卡**，音频走 ACC/IO 口上的独立声卡。更要紧的是
  **它只在 data 模式（USB-D/LSB-D）下才把 ACC LINE IN 当发射输入、并屏蔽手咪** ——
  普通 USB 模式下电脑送去的音频根本不发射，症状是「有载波、没声音」。所以本机型
  设模式走 `26 <vfo> <mode> <data> <filter>`，网页显示 `USB`，电台面板显示 `USB-D`。
- **两个 wire form 写进画像，不写成分支**：`att_is_on_off`（G90 的 `0x11` 是开关，
  `11 01`/`11 00`；发 dB 值不会被拒，只会被当成另一个意思）与
  `mode_set_with_data`/`ssb_data_mode`。默认值逐字节保持旧行为，另加一条回归钉子
  钉住「另外 9 个 CI-V 机型一个字节不变」。
- **固件 v1.8 之前没有 `0x25/0x26`**：连接时读一次 `26 00` 探明（写命令是
  fire-and-forget，被拒不会出现在返回值里），没有就回落 `01` 并只警告一次，明说
  这台固件上发射音频不可能通。
- **没有 `0x27` 频谱**：`scope_type="none"`，瀑布用 S 表合成；`noise_reduction` 与
  `scope_on` 从轮询表里删掉 —— 这台机器没有这两条命令，留着就是每 2 秒一条 ERROR。
- **别照抄的地方**：19200 固定、超时 1.0 s（Hamlib `g90_caps.timeout`，这台固件首读
  模式要 4–5 秒）、S 表用 Hamlib 的 X108G 14 点曲线而不是 IC-7300 那条、
  `has_vfo_b`/`has_split` 报 False（底层 `0x25`/`0x0F` 只有 v1.8+ 且未验）。
- 地址探测抽成 `backends/xiegu/base.py` 的 `AddressDiscoveryMixin`，G7250 一并改用；
  候选表与查询超时成为画像字段。
- 接入说明 `docs/G90_USER_GUIDE.md`（CAT 在显示屏单元那个 IO 口、必须 data 模式、
  外接声卡、首次上车检查清单）；真机入口 `python _diag_civ.py --model g90 --port …`。

## [镜像线 v1.29.20 · FP106] — 2026-12-13 — ATR-1000：按厂商协议把线缆层与调谐会话做对

- **三处语义错误**，由新模块 `atr_frames.py` 的纯函数单测与真机数据共同钉住：
  - `METER` 功率是 `u16/10`（十分之一瓦）。旧解码当瓦特用，两个功率门限
    （`LEARN_MIN_POWER`、`SWR_RETUNE_MIN_POWER`）整体错十倍。真机实测
    `fw v2.26.alpha6`：一次 90–100 W 发射 `raw 970–999` → **97.0–99.9 W**，
    旧代码会显示 999 W。
  - `RELAY` 的 L/C 在帧偏移 6/8，旧解码读 7/9（晚一字节），`ind_uh`/`cap_pf`
    一直是噪声。真机帧 `ff 05 07 00 04 32 28 00 f4 01` = 0.40 µH / 500 pF，
    旧读法得 624.64 µH / None。
  - `0x03` 是 `TUNE_BYPASS`（是否入路），不是「调谐中」——协议里没有进度字段
    （整场 `in_line=None`，固件从不上报该位）。旧实现把它当进度，才不得不叠
    「继电器静止 5 s」「同参数确认 1.5 s」「TX 结束清除」三重启发式，而学习门
    与自动重调谐都被那个卡住的位挡掉。
- **调谐改成会话**：写 `TUNE_MODE` 时开，继电器**动过**后静止 1.5 s 关，从未动过
  3 s 关，45 s 兜底；收尾仍走既有的 SWR 比较与回滚，回滚新增**设备回读确认**。
  直通状态下拒绝手动 TUNE，不再把载波发进继电器已离线的天调。
- **少打扰天调**：保活从 `SYNC`（回 7 帧 ≈142 B）换成 `PING`（3 B ↔ 3 B），
  SYNC 只留连接/重连与 10 min 慢同步；频率联动改拖尾防抖 0.4 s —— VFO 转一圈
  只写一次继电器，而继电器是唯一会机械磨损的命令；状态推送在源头合并到 ≤5 Hz；
  重连指数退避 5→30 s，两次 PING 无应答即重连（ESP32 半开 TCP 不会自己关）。
- **旧测试夹具本身不合规**：`FF 02 07 00 + <H + <H` 是 8 字节却写 LEN=7，而文档
  白名单只允许 10/12/14 —— 能通过是因为解码器什么都不校验（半帧会被读成一个
  貌似合理的数值）。
- **现场自检** `_diag_atr1000.py`：连一次给出固件/机型、`RELAY` 新旧两种偏移读法、
  被白名单拒掉的帧、`PING` 往返，以及功率单位判决（排除 SYNC 突发里那条
  `fwd_adc=0x7FF` 的未测量占位帧）。**从不键控电台**。

## [镜像线 v1.29.19 · FP105] — 2026-12-12 — 遥控器语音：capture 兜底、单实例锁、服务器让位

- **capture 兜底（`0C 01`）的判据错了**：原来是「这次会话来过帧没有」，而那支仿制
  遥控器每秒会漏一两个孤立的帧，于是兜底永远认为「已经在出音频」，`0C 01` 一次都没
  发出去——深探针实测：**capture 模式 62 帧/秒、playback 模式一帧没有**。现在按
  「帧数够不够撑起一次说话」（`PTT_KEY_FRAMES`）判断。
- **单实例锁搬出 `/run/mrrc`**：那是 `mrrc-modern` 的 `RuntimeDirectory=`，服务器一
  重启 systemd 就把整个目录删掉重建，锁文件变成「已删除的 inode」（`lsof` 现场：
  `remote-mic.lock (deleted)`）——持有者以为自己锁着，新进程却会另建文件，单实例
  保证失效、两个 ATVV 客户端同时连。现在放在应用数据目录，只随开机清空。
- **服务器让位**：`mrrc-modern` 自带的 supervisor 在 `mrrc-remote-mic.service` 活着
  时主动退出子进程、交出锁（此前它攥着锁不放，unit 永远在等，"改了配置却不生效"）。
- 这三条与 1.29.18 的限流/单帧不键控合起来，才是一支语音遥控器在盒子上完整工作的
  最低要求。

## [镜像线 v1.29.18 · FP104] — 2026-12-12 — 遥控器语音：会话限流与「单帧不键控」

- **会话限流**：`MAX_SESSIONS_PER_S`（默认 5）。谷歌那支遥控器在坏状态下会以
  **每分钟 4096 次**的频率反复开语音会话（全是 0 帧），限流让这种风暴只在它自己身上
  表现为「没声音」，不再把服务器刷成一片 `Microphone PCM client connected/closed`。
- **单帧不键控**：`PTT_KEY_FRAMES`（默认 3，≈48 ms）。旧逻辑收到**第一帧**音频就
  `PTT on`，而那支遥控器每秒会漏一两个孤立的帧——现场日志里电台每两秒被键一下
  （`PTT on … off … on`）。现在连续 3 帧才算「真的在说话」。
- **1.29.17 → 1.29.18 的差别只有这两条**（1.29.17 的包在这两条写出来之前就打好了，
  所以没有覆盖它）。

## [镜像线 v1.29.17 · FP103] — 2026-12-12 — 多遥控器：每支一张表、状态互不影响、PTT 引用计数

- **架构**：`docs/superpowers/specs/2026-12-12-multi-remote-architecture-design.md`
  （设备是独立 actor / 电台是唯一共享真相 / 合成在盒子侧）。
- **第 1 步（隔离）**：`Controller` 拆成共享的 **`RadioView`**（频率、模式、音量、RX 电平、
  波段表、频道表 —— 全部来自服务器回读）+ **每支遥控器私有的 `Controller`**（步进档位、
  VFO/频道模式、数字输入缓冲、按下记忆、CQ 中止窗口）。`LocalCtl.session_for(remote)`
  懒创建，一支按「菜单」不再改变另一支 ▲▼ 的行为。键位表从「按型号」扩到
  **型号 + 蓝牙地址**两级覆盖（地址优先，同型号两支可各配各的），并支持 `null`
  显式取消动作（`{"u:0xc019e": null}` = 电源键禁止发射）。
- **第 2 步（PTT 不再互锁）**：`LocalCtl.arbitrate_ptt()` 是**引用计数**——第一个按下的
  发 `ptt:true`，最后一支松手才发 `ptt:false`；中间的只是在集合里加减。一支遥控器断开
  （走远/没电/被拔）只 `release_source()` 掉它自己那一票。服务器的「持键客户端才能释放」
  规则**不动**（那是给网页端的），盒子在它眼里始终是同一个客户端。
- **配对的血泪教训（真机）**：`bluetoothctl remove <addr>` **不够**——控制器里存的链路
  密钥还在，之后每次连接都用旧密钥、远端直接 `br-connection-canceled`。必须
  `systemctl stop bluetooth` → `rm -rf /var/lib/bluetooth/<适配器>/` → 起服务，让
  **控制器**也清掉。两支遥控器各因此卡了一个多小时。谷歌那支的组合键是
  「**返回 + 首页** 5 秒」（移动那支才是「OK + 返回」），且必须在它广播的窗口内配对。
- **端到端验收（2026-12-12 09:06，盒子 217）**：谷歌遥控器按键 `0xc0042/43` 直接调频；
  语音走 ATVV 会话——首帧到达 0.34 s 时 `PTT on`，松手 0.5 s 后 `PTT off`，`tx=false` 归位；
  取麦 `MRRC_REMOTE_MAC=15:F2:20:26:53:34`，会话 PTT 由 `MRRC_REMOTE_MIC_PTT=1` 打开。
  同一时刻小米那支仍在读（`event3 MI RC`），两支并存互不影响。
- **按压式 PTT 的两条服务端修复（同一天现场）**：① 本机控制面（`_LocalControlClient`）
  发出的 `ptt:false` **永远有效**——这条 socket 会因重启/超时重连，重连后是**新对象**，
  「只有持键客户端能释放」会把它的释放当成别人的命令丢掉，电台就一直发射；
  ② 400 ms **防抖闸门不再管路遥控器**：那道闸是给浏览器 PTT 看门狗写的，物理遥控器
  一次 34 ms 的点按就是一次真的发射（日志原文 `PTT release 34 ms after key-up
  ignored (client watchdog)`，电台连着 16 秒不停）。守卫：
  `test_server_ws_protocol.py` 新增「本机控制面永远可释放」「点按不算看门狗」两例。
- **空语音会话不再开 PCM**：`remote_mic` 以前在**每次**会话建立时就去连
  `/run/mrrc/mic.pcm`，而谷歌那支遥控器会以**每分钟 4096 次**的频率反复开会话
  （全部 0 帧）——服务器两分钟被灌了 1019 次 `Microphone PCM client connected/closed`
  和 2 MB 日志。现在 sink 在**第一帧音频到达时**才打开，空会话零成本。
  （核实过：那段日志里事件循环滞后/RX 静顿告警都是 0，所以它只影响语音这条路和日志量。）
- **测试**：`test_local_ctl.py` **107 例**（新增私有状态隔离 5、地址级覆盖 3、session
  复用 1、PTT 引用计数 4、IPC 2）；`test_remote_mic.py` **17 例**；
  `test_server_ws_protocol.py` **121 例**。

## [Unreleased] — 2026-12-11 — 谷歌遥控器的语音：会话即 PTT，声音进发射链路

- **现象**：换上 Chromecast with Google TV 遥控器后，按语音键有时电台发射、有时没有，
  而且**一点声音都没有**（静音载波）。
- **根因一（把会话当成了按键）**：这支遥控器的语音键**并不总是发 HID 按键事件**，它真正
  做的是**开一个 ATVV 语音会话**（`04 03 02 <id>`，reason `0x03` = 物理按下）。
  所以「PTT 绑在哪一个键上」这个问题本身问错了——**会话开始就是 PTT**。现在
  `remote_mic.py` 在会话建立时向 `localctl` 的 socket 发 `ptt:true`、结束时发 `ptt:false`，
  链路断开时兜底松开；本机自己开麦的应答（reason `0x00`）不键控，避免误发射。
- **根因二（按 caps 的帧长切帧，永远切不满）**：这支遥控器在 CAPS_RESP 里报
  `frame=0xF7`（247），实际每条音频通知是 **128 字节**；`remote_mic.py` 按 247 攒缓冲，
  于是 4402 帧、10744 条会话请求全部丢掉，`frames=0`。现在**按通知解码**（ADPCM 的预测器
  状态跨帧连续，与定长切帧结果一致），不再依赖那个字段。
- **根因三（探针自己把开麦打成死循环）**：ATVV 的 `MIC_OPEN` 是**每条会话一次**；早期
  探针对每条 `0x04` 都回一次 `0C 00`，遥控器于是每秒上百次重发会话请求、从不出音频。
  现在只回一次，并补上 remote-buddy #409 记录的**新固件兜底**：`0C 00` 1.2 秒无音频时
  再发一次 `0C 01`（capture 模式），对已经工作的固件一个字节都不变。
- **验收（盒子 217 真机）**：`0C 00` 打开后 `AUDIO_START 04 00 02 00`，音频 64 帧/秒 ×
  128 B（16 kHz IMA ADPCM）；录制 12.5 s 解码后 RMS 1000–4500、峰值 32768（人声，非静音）；
  按下语音键 → `PTT on` → 5.4 s / 256 帧 → 松手 `PTT off`，服务器在 `/run/mrrc/mic.pcm`
  上监听并把 PCM 喂进发射链路。`tests/test_remote_mic.py` 新增「按通知解码（caps 帧长撒谎）」
  与「会话驱动 PTT（物理按下键控 / 本机开麦不键控 / 老固件 0x08 也键控）」共 6 例，13 例全绿。
- **部署注意**：`MRRC_REMOTE_MAC` 决定取哪一支遥控器的麦（盒子 217 上写进了
  `env/mrrc.env`，指向 `15:F2:20:26:53:34`）；声音与按键可以由**两支不同的遥控器**分别提供，
  但 ATVV 只允许一个客户端。

## [Unreleased] — 2026-12-11 — 遥控器：多支并行读取 + 每支遥控器一张表（谷歌 Chromecast + 小米同场）

- **现象**：盒子 217 上同时配了 Chromecast with Google TV 遥控器和小米遥控器 2，谷歌
  这支「有时灵有时不灵」——按下没反应，过一阵又能按一下。
- **根因一（谁醒着读谁）**：`local_ctl` 在名字不匹配时只读 `/proc/bus/input/devices`
  里**第一个** `Bus=0005` 且有 `EV_KEY` 的节点。BLE 遥控器空闲断链、按键再连，bluez
  随之拆掉并重建 HID 节点；每次重建后重扫都可能落到另一支上。现场日志：
  `18:40:16 reading /dev/input/event3`（谷歌，按键有效）→ `18:42:04 reading
  /dev/input/event6`（小米），此后谷歌全部失效。现在 `find_devices()` 返回**所有**
  应读节点，`_pump()` 每个节点一个 reader、每 2 秒重扫，节点消失只收掉它自己的
  reader——两支（以及将来第三、第四支）同时可用，谁按谁生效。名字命中
  （`MRRC_LOCALCTL_MATCH`）仍然优先且只返回命中项（配了遥控器的盒子不该被配对的
  蓝牙键盘调频）；空 match 视为没有名字偏好——旧写法 `"" in block` 恒真，会把 USB
  声卡那个幽灵键盘节点也读进来。
- **根因二（键位表只认识键盘页）**：谷歌这支的**方向键在消费页**
  （`0xc0042`–`0xc0045`），而表里只有移动/小米用的键盘页 `0x7004f`–`0x70052`，
  因此确定/返回/首页/音量可用、四个方向键全哑。
- **两个键的标签被“按的顺序”带偏，靠 hidraw 原始报告才纠正**：`0xc019e` 是
  **电源**，却被当成语音映射成了 PTT——等于**按电源就发射**；真正的语音键是
  `0xc0189`（原始报告 `02 89 01`）。之所以会错，是因为这支遥控器**短按语音不发
  任何 HID 报告**（它在等厂商语音通道），按住约 2–3 秒才发一次，于是“第几个键
  有反应”这个观察会稳定地指向错的那个键。现在：语音 → PTT、电源 → 无动作。
- **每支遥控器一张表**：键位按 HID `vendor:product` 选表（`PROFILE_KEYMAPS`），
  谷歌 `18d1:9450`：方向键调频/步进、确定 = 提交数字或回 7.050 LSB、返回 = 清输入、
  **首页与 Netflix = VFO/频道**（这支没有菜单键，不补出口一旦进了频道模式就出不来）、
  YouTube = 模式循环、语音 = PTT、电源 = 无动作。小米 `2717:32b8` 维持原表（主页
  仍是一键 CQ）。JSON 覆盖文件支持**扁平**（对所有遥控器生效）与**按型号**两种写法。
  自动重复/松开只有键码、没有 `MSC_SCAN`，因此 reader 按遥控器记住“键码 → 扫描码”，
  否则长按首页会掉进共享的 `k:172 → home` 又变成发射。
- **验收**：盒子 217（1.29.16）用 `hidraw` 原始报告 + evdev 双通道逐键实测；日志现在
  每条认出来的键都带节点名（`[event4 Chromecast Remote Keyboard]`），两支不再混。
  `test_local_ctl.py` 94 例全绿（新增 `find_devices` 五例、`candidates()`、`device_name()`、
  双 FIFO 端到端双表用例、分型号键位表、按下记忆按遥控器隔离、`qsy` 动作）。

## [Unreleased] — 2026-12-11 — SunSDR：SSB 网络发射从“内部载波”变为真实音频驱动

- **根因一（解密打印偏移）**：内层帧头是 18 字节，旧解密工具却从 `plain[8:]` 打印“载荷”，
  把序号/CRC 的 10 个零误当成命令体，进而把厂商真实的 **1 字节标量、8 字节频率、20 字节
  `0x0031`** 错加成 11/20/30 字节并被设备以状态 `-4` 拒绝。工具改为从 `plain[18:]` 输出，
  引擎与厂商 boot 全部恢复真实载荷长度。
- **根因二（TX 样本格式）**：当前厂商 `cell` 的 2597 个 `0x0041` 请求/回复对全部是
  **1210 字节、1200 字节 24-bit I/Q 载荷**，不是旧抓包里的 810 字节 int16。回复现在保留
  调制器的 24-bit 样本、原样回显 4 字节序号；诊断回放也按 1200 字节分片。
- **根因三（跨会话 CW 键控）**：旧诊断曾用 `0x0032=1` 制造 CW 载波，该状态跨会话残留，
  所以即使网络 IQ 正确，静音 PTT 也仍输出约 80 W。现在 SSB 每次按键都先发 `0x0032=0`；
  已验收的厂商 boot 成为 SEC 默认，`MRRC_SUNSDR_VENDOR_BOOT=0` 仅用于回退旧模板。
- **真机验收（默认配置、无临时 env）**：静音 PTT **0 W**；随后 CQ 峰值 **84 W**、
  均值 **79.8 W**、SWR 约 **1.58**，松键归零；再次 CQ 可正常发射。SEC 34 项回归通过。
  这证明 SSB 音频驱动与连续 PTT，不等同于完成全机型主观音质、FT8 或 AM/FM/CW 验收，
  `MRRC_ALLOW_UNVERIFIED_TX` 门禁保持不变。

## [Unreleased] — 2026-12-10 — 一条配置警告打死了整条瀑布（盒子线）

- **现象**：用户报「没有瀑布图了？」。诊断包 `20261210-081114-7799`（FT-710 / W103D / 1.29.14）
  里 1472 条 `scope_pipe: bad frame length 1466004078`，`scope_pipe` 每 1.1 秒被拉起又死掉，
  86 秒重启 66 次，频谱退回 S 表合成。CAT / 音频 / TX / ATR-1000 全部正常。
- **根因**：那串「垃圾长度」是**文字**。把 23 个 u32 按小端逐 4 字节翻回来，正好是
  `Warning: MRRC_SUNSDR_SAMPLE_RATE must be one of (39062, 78125, 156250, 312500) — using 78125`
  —— 92 字节，一个字都不差。箱子 env 里留着 SunSDR 的 `96000`（12-07 之前的树认它，
  08:08:44 用源码包「升级」装回的 1.29.14 不认），`config.py` 的白名单警告走 `print()` → **stdout**，
  而 `scope_pipe` 的 stdout 就是 `4 字节 BE 长度 + 载荷` 的帧通道。父进程读到 `Warn` 当帧长、
  `ing:` 当载荷，同步一丢就 `break` 出循环，`finally` 里 `terminate_process_tree_sync()` 把子进程杀掉，
  1 秒后再拉起 —— 同样的警告再来一次。
- **修复**（三处，都可热修）：
  ① `scope_pipe.py` 启动时 `os.dup(1)` 留作帧通道、`os.dup2(2, 1)` 把 fd 1 指向 stderr ——
  此后**任何** import 链里的 `print()` 只进日志，帧通道只走帧（`_write_frames()`，头+载荷一次写完）；
  ② `backends/ft710/__init__.py` 改 PEP 562 惰性，`python -m backends.ft710.scope_pipe` 不再拖进
  pyserial/numpy/config（盒子上省 0.4 s，也少一条会往帧通道打印的 import 链）；
  ③ `config.py` 的环境变量警告一律 `sys.stderr`。
- **可诊断性**：`scope_producer` 遇到不合法头部不再只打一个数字，`_describe_header()` 把那 4 个字节
  按文本渲染（`5761726e = 'Warn' (text, not a frame length …)`）后**立刻 break**（二进制流无法靠
  跳字节重新同步，旧的 `continue` 只是在 4 字节一步地读垃圾）；子进程 stderr 里像故障的行从 DEBUG
  提到 WARNING（此前管道死因在包里一个字都没有）。
- **支持链顺带两处**：`support_bundle` 的密钥白名单加入 `MRRC_SUNSDR_*` / `MRRC_FLEX_*` /
  `MRRC_WDSP`（地址与采样率不是秘密，缺了它们读者无法区分「没配」与「被白名单丢掉」——
  这份包里正是如此）；`summary.txt` 的崩溃判据改为「traceback 前一行是不是一条日志记录」，
  `logger.exception()` 的 7227 条重试不再被读成崩溃（旧文案「按崩溃排查」而进程从未退出，
  真正的缺陷就在三行之外）。
- **守卫**：`tests/test_scope_pipe_channel.py`（毒化 env 拉起子进程：config 与整条 import 链的
  stdout 必须为空、`_FRAME_FD != 1` 且帧仍然写得到父进程、惰性 import、文本头部只报一条 desync）；
  `tests/test_support_bundle.py` 新增白名单与崩溃判据用例。
- **现场恢复**：删掉 / 改掉 env 里的 `MRRC_SUNSDR_SAMPLE_RATE`（FT-710 用不到）即恢复；
  热修投递上述三处后，同类污染只会变成日志里的一行警告。

## [Unreleased] — 2026-12-09 — SunSDR：调频/换波段终于真的落到硬件

- **根因**：厂商把调频命令当**明文 18 字节内层帧**直接写 UDP（`writeRetry<Cmd<u64>>` 里
  `+0x44 magic+cmd` / `+0x48 len` / `+0x4a arg` / `+0x4e 0` / `+0x52 CRC32` / `+0x56 载荷`），
  **不套 SEC 的 `0x0002` AEAD 信封**。我们一直套着发 —— 设备对信封 ACK，但命令不执行，
  于是「频率在界面上变了、电台没换频、瀑布不动、继电器不响」。
- **修复**：`engine.set_frequency` 改发明文 `0x0005`（RX 频率）+ `0x000F`（VFO），载荷 `freq × 10`，
  `_if_offset` 归零（LO = VFO）；不再等 SEC ACK。
- **真机判据**：同一会话逐波段噪声底单调下降（80m 82.6 → 20m 73.8 → 10m 57.7 → 6m 43.5），
  切 1.000 MHz（AM 广播段）与 7.050 MHz 频谱统计完全不同。SunSDR 测试 287 项全绿。
- 证据与反编译记录：`docs/sunsdr2dx-2.0.2-code-findings.md`（含命令号表：`0x0005` 来自
  `HardwareSunSDR2dx::setRxFrequency`；老协议表在 2.0.2 里依然成立）。

## [Unreleased] — 2026-12-09 — SunSDR：电台地址会变，靠「发现 + MAC」把它找回来

- **起因（2026-12-09 现场）**：同一台 SunSDR2 DX 一个下午换了三个地址（`192.168.16.200` → `192.168.1.52` → `192.168.1.53`，DHCP）。每换一次，后端都只报 `cannot resolve device host`，读起来像电台坏了；实际机器好好的，只是地址不对。
- **新增 `backends/sunsdr/discovery.py`**（stdlib，全部 I/O 走可注入 runner）：
  ① 厂家发现探测 `32 FF 00 1A …`（24 B，广播 UDP 50001，抓包原样保存）→ 电台回 24 B，带序列号与自身 IPv4；
  ② **按 MAC 查 ARP**：向本网段每个地址发一个 UDP 包把 ARP 表填满，再读 `arp -an`（macOS）/`/proc/net/arp`（Linux），按 MAC 认人 —— 已经连着别的客户端的电台不会回应发现，但仍会回 ARP。
- **配置**：`MRRC_SUNSDR_HOST=auto`（或留空）即启用；`MRRC_SUNSDR_MAC=00:ee:00:00:4e:6e` 给 MAC 回退；`MRRC_SUNSDR_SERIAL`（十六进制）在一网段有两台 DX 时指定认哪台。
- **实测**：本机同网段，`discover()` 通过广播拿到 `192.168.1.53 / serial 4E6E`，后端日志 `discovered device at 192.168.1.53 (via discovery, serial 4E6E)` 后正常起流（96 kHz）。`tests/test_sunsdr_discovery.py` 17 例（探测帧字节、应答解析、两种 ARP 表格式、MAC 归一化、序列号过滤、回退顺序）。

## [Unreleased] — 2026-12-07 — SunSDR MCU 97：修复 SEC 起流后的运行时调谐

- **MCU 97 / ExpertSDR3 2.0 的 SEC 接收调谐已打通**：启动模板补回 `HW_INIT` 前 30 条 `0x0029` 初始化轮询（10 ms 节奏），旧 21 帧模板虽有 IQ/频谱/音频，却会让后续控制命令全部没有 ACK。
- **运行时改为逐条 `exchange`**：每发一条都等对应 ACK，失败返回 False，不再无等待连发并乐观更新频率。窗口内按 `IF = LO − VFO` 只发 `0x000F`、保持 LO 不动；超出窗口才迁移 LO。密封数据外层 `arg=2`，稳态不再发送周期轮询或旧式明文心跳。
- **证据与验收**：本机 ExpertSDR3 2.0.2 通过 TCI `vfo:0,0,<Hz>;` 完成同波段与跨波段抓包，反编译确认官方使用 `Cmd::exchange`；生产 `set_frequency()` 连续五次调谐全部收到 ACK，窗口内 LO 保持 7.074 MHz、IF 依次为 +24/0/−26/+44/0 kHz，频谱同步移动，未做 PTT/TX。SunSDR 相关测试 297 项及 3 个子测试通过，SEC 专项 23 例；7.074→14.270→21.074→7.074 MHz 跨波段命令路径按官方 LO=VFO+24.1 kHz 对齐，但切换后的真实瀑布/外部信号接收仍待现场复核。频谱与解调共用配置的 IF，旧固件默认 30.5 kHz 不变。
- 配置仍为 `MRRC_SUNSDR_SEC=1`、`MRRC_SUNSDR_SAMPLE_RATE=96000`、`MRRC_SUNSDR_IF_OFFSET=0`；发射门禁不变。详见 `docs/sunsdr2dx-protocol.md` §11。

## [v1.29.15] — 2026-12-04 — 桌面安装包重建：追平镜像线 FP48–FP101

- **桌面安装包自 v1.28.60 后首次重建**，把镜像线 1.28.61–1.29.14（FP48–FP101）的全部修复
  统一进 Windows / macOS 安装包。这段跨度里有 51 个修复包，下面只列桌面用户会碰到的那部分；
  盒子专属的部分（Passport/Watch 代刷、蓝牙遥控器、双隧道分流）同版进入代码，但桌面端不暴露入口。
- **两个新机型入口**。`MRRC_RADIO_MODEL` 多了 `flex`（FlexRadio SmartSDR 6400/6600/6700：
  发现 → 握手 → pan/slice → VITA-49 频谱与音频）与 SCU-LAN10 网络传输
  （Yaesu FTDX101D/MP、FTDX10、FT-710 用一根网线出 CAT + 瀑布 + 接收音频，`MRRC_SCU_LAN=1`）。
  FlexRadio **接收天线是 slice 上的 `rxant` 而不是 `ant`**：后者被电台静默接受并忽略，
  这正是 1.28.69–1.28.76 期间「有声音、瀑布没信号」的原因。
- **发射安全**：PTT 活性闸门不再只认 `txhb` —— 持键 socket 的上行音频帧也算活着
  （一条 congested 链路上心跳才是先丢的那个包，现场表现是「按键 5 秒后自己放开」）；
  同时补上 PTT 自释放守卫。这两条对桌面端尤其重要：桌面端的麦克风上行是持续流。
- **频谱/瀑布**：亮度窗口与噪底两级提亮；横轴跟着 panadapter 而不是假定 VFO 在正中；
  CI-V 标定的真因是 **16 字节子头 + 分段末尾的零终止符**；滚动与帧率解耦，且画布行数
  才是「看着慢」的真因；瀑布方向改为从上到下。
- **滤波器**：`SH` 的末两位是**带宽级数**，不是槽号 —— 之前选窄档会选到「没了」的那一档。
- **音频**：RX 循环改为按墙钟推进（不再按「读了几块」），积压有了单行自证的形状；
  削掉两处阻塞在事件循环里的活；丢帧位置可数（盒子丢的 / 链路丢的），播放缓冲可见。
- **`/WSterminal` 与 `/terminal`**：单连接端点（一条 WebSocket 听、发、看瀑布）；
  终端 socket 的媒体改走有界队列（慢消费者丢帧而不丢 socket），终端真正只有 PCM48/PCM16
  两个选项；/terminal 的瀑布补上主界面那套配色与窗函数。
- **稳定性**：客户端集合上的广播在 `await` 期间被另一条协程改动，会从连接路径冒出去打死
  新 socket、从 scope 回调冒出去杀掉 scope 子进程（现场 143 次、瀑布冻结 1–2 秒）；
  七个广播函数改为迭代快照，连接路径的广播另包 try/except，并用 AST 钉住。
  另修「保存新机型不生效」：重启定时器被 `AttributeError` 吃掉，`/api/setup` 回 200、env 写对、
  进程继续跑旧机型。
- **另一个只有「打出来的包」才会暴露的缺陷**：`backends.create_backend()` 用
  `importlib.import_module(<字符串>)` 解析机型键，PyInstaller 的静态分析看不见它 ——
  于是 **FlexRadio 后端整族（8 个模块）根本没进 1.29.15 的第一个候选包**：源码树一切正常、
  设置页也列得出机型，只有真正连接时报错。现在 spec 把 `backends/**` 全部 53 个模块显式列出，
  `tests/test_windows_packaging_files.py` 用**集合相等**钉住它（旧的按机型断言只覆盖了
  「有人记得写测试」的那几族，正是它放过了 flex）。两个平台的安装包因此各重建了一次。
- **桌面安装包的边界**（与上一版相同）：macOS 仍是 ad-hoc 签名，首次打开请右键 → 打开；
  SDRplay 与盒子运行期配置不在桌面包里。产物大小与 SHA-256 见下方发布记录。

## [镜像线 v1.29.16 · FP102] — 2026-12-10 — 一条配置警告打死了整条瀑布

交付：`mrrc-modern-src-1.29.16.tar.gz`，**8,595,262 B**，
SHA-256 `10e459412ad3c4fd7b3b19e7299e1731365db1a518ba7c4ef618a4472eae9018`。

现场（`20261210-081114-7799`，FT-710 / W103D，08:11 上报「没有瀑布图了？」）：
`scope_pipe` 每 1.1 秒被杀一次（86 秒 66 次），1472 条 `bad frame length`；把那些
「长度」按小端读出来，是 `Warning: MRRC_SUNSDR_SAMPLE_RATE must be one of (39062,
78125, 156250, 312500) — using 78125` —— 一条由 `config.py` 在 import 时打到
**stdout** 的警告，而 stdout 是 `4 字节 BE 长度 + 载荷` 的频谱帧通道。父进程读到
`Warn` 当帧长、`ing:` 当载荷，同步一丢就 break，`finally` 里杀掉子进程再拉起。

修法（三处，都可热修）：`scope_pipe` 启动先 `os.dup(1)` 留作帧通道、
`os.dup2(2, 1)` 把 fd 1 指向 stderr —— 此后**任何** import 链里的 `print()`
只进日志；`backends/ft710/__init__.py` 改 PEP 562 惰性（`-m` 起管道不再拖进
pyserial/numpy/config）；`config.py` 的环境变量警告一律 `sys.stderr`。
可诊断性：`scope_producer` 把不合法头部按文本渲染（`5761726e = 'Warn' (text, not
a frame length…)`）后立即 break，子进程 stderr 的故障行从 DEBUG 提到 WARNING。
支持链顺带两处：`support_bundle` 白名单补 `MRRC_SUNSDR_*`/`MRRC_FLEX_*`/`MRRC_WDSP`
（这份包本来就看不到那个惹祸的键），`summary.txt` 改为按「traceback 前一行是不是
一条日志记录」区分未捕获与 `logger.exception` 重试（此前 7227 条重试被读成崩溃）。
全量 4580 项；唯一未处理的是升级通道本身的一次降级：源码包更新把比 `version.txt`
更新的 `config.py` 覆盖回旧版，页面上却叫「立即升级」——本次事故的真正起点。

## [镜像线 v1.29.14 · FP101] — 2026-12-03 — 网页刷 Watch 从来刷不动：页面不发那个字段

现场（BG2HCO 的盒子，2026-12-02 的日志）：`/watch` 页面上点「开始刷写」，每一条都是

```
POST /api/watch/flash HTTP/1.1" 400 Bad Request      ← 十余次，12:41–13:39
```

而当天唯一成功的一条来自**手搓请求**，不是页面。根因是一条谁都没接上的链：

```js
// static/watch.js 的 payload —— 没有 tls_cert
{ port, version, ssid, pass, host, srv_port, srv_pass, mic_gain_db, volume, backlight }
```

```python
# server.py: values 按 STRING_KEYS 取，tls_cert 取到空串
values = {key: str(body.get(key) or "") for key in watch_flash.STRING_KEYS}
watch_flash.build_nvs_image(values)      # _validated(): tls_cert must be a PEM → 400
```

`tls_cert` 被 `_validated()` 列成**必需**键，页面却从来没发过它，于是**从网页刷
Watch 一次都不可能成功**——`watch_flash.py` 从发布起就是这个形状（盒子与仓库 md5 一致）。

服务端补，而不是改页面：盒子自己就知道该钉哪一张证书（它正在用的那张），页面无从得知。

- 新增 `watch_flash.fill_server_defaults(values, cert_path=..., web_password=...)`：
  `srv_pass` / `tls_cert` 缺失时由服务端填上（证书读 `config.SSL_CERTFILE`）；
- `/api/watch/flash` 调它；读不到证书时回 500 并点名路径，而不是一句笼统的 400；
- 页面无需改动，浏览器刷新即可。

`tests/test_watch_flash.py` 9 项（+3：补值后真能生成镜像、显式值不被覆盖、证书读不到时抛错）。
现场复核：修后拿假端口请求，返回从 `tls_cert must be a PEM certificate` 变成
`那个串口不在可选列表里`——即已越过证书这一关。

## [镜像线 v1.29.13 · FP100] — 2026-12-01 — 断流不是下载成功：更新包会续传

现场（BG2HCO 的盒子，2026-12-01）：版本卡在 1.29.4 二十小时，更新目录里躺着

```
package-1.29.10.tar.gz      0 字节
package-1.29.12.tar.gz  1,048,576 字节   ← 正好 1 MiB
package-1.29.1.tar.gz       0 字节
package-1.29.5.tar.gz       0 字节
```

而唯一完整的那份（1.29.4）就是它现在跑的版本。根因在 `box_update.download()`：

```python
while True:
    block = response.read(1 << 20)
    if not block:
        break          # ← 对端断开也走到这里，然后 return written
```

「读不到更多字节」被当成「下载完成」：短文件照收，校验失败，页面只说「升级失败」，
而且**没有任何重试**——家宽上抖一次就得人工再点一次，基本必然失败。

- 给了清单里的 `size` 就必须收满，收不满算失败；
- 失败从已收到处用 `Range:` 续传，最多 5 轮（服务端不认 Range 就从头写，绝不拼两段）；
- 错误信息带上「只收到 X/Y 字节（连接中断）」，不再是一句笼统的失败。

`tests/test_box_update.py` 53 项（+3：短包不算成功、从断点续传、服务端忽略 Range 时重来）。

## [镜像线 v1.29.12 · FP99] — 2026-12-01 — 副节点入口在重启后仍然可见（1.29.11 的补丁）

1.29.11 把副节点的入口写进了 env（`MRRC_CLOUD_ENTRY_<NODE>`），但读它的
`_cloud_settings()` 只认一张**固定**的键清单 —— 新键被过滤掉，表现是重启后
「云端接入」里副节点那一行只剩节点名、没有地址。

- `_cloud_settings()` 除固定清单外，再按前缀收 `MRRC_CLOUD_ENTRY_*`。
- 现场复核：重启后 `/api/cloud/state` → `secondaries.ham.entry =
  https://bg1sb.mrrc6.vlsc.net:1396/`，`state = running`。

## [镜像线 v1.29.11 · FP98] — 2026-12-01 — 「云端接入」窗口里能看见第二条入口

双隧道（1.29.9）之后，实例其实同时挂着 hub 与 ham 两条入口，但网页的 ☰ →「云端接入」
只显示 `entry`（主节点），副节点在界面上完全不可见——用户会以为分流没生效。

- `/api/cloud/state` 的 `secondaries` 带上每个副节点的 `entry`；
- 「云端接入」对话框在主入口下面逐条列出副节点：入口链接 + 连接状态（失败时显示原因）；
- 副节点的入口写回 env（`MRRC_CLOUD_ENTRY_<NODE>`），这样重启后从配置重建副隧道时
  界面仍然知道地址（那一刻没有门户回包可读）；
- `modules/cloud_hub.js` v3 → v4（`sw.js` 预缓存与内容哈希同步）。

## [镜像线 v1.29.10 · FP97] — 2026-12-01 — 双隧道的开机恢复（1.29.9 的补丁）

1.29.9 把副隧道起在 `_cloud_sync_secondaries()` 里，那份状态**活在进程内存里**：
重启之后副隧道不会再起，而 `frpc-<label>-<node>.toml` 还在磁盘上——入口在副节点那边
503，门户里这台却写着「在服务」。这类"重启后静默少一条链路"正是最难查的形状。

- 开机时 `_cloud_secondaries_from_disk()` 从 `frpc-<label>-*.toml` 重建副节点列表
  （`serverAddr` 从文件里读，门户不在场也知道连哪），再走同一道 IPv6 闸 + 冷却启动。
- 仍然不认识的节点/没有 IPv6 的机器：安静跳过，不在日志里刷。

现场验证（bg1sb，ham 节点）：重启后 `frpc-bg1sb.toml` 与 `frpc-bg1sb-ham.toml` 两个进程都在，
`/api/cloud/state` 的 `secondaries.ham.state = running`；两条入口都是真身——
`https://bg1sb.mrrc.vlsc.net/` 与 `https://bg1sb.mrrc6.vlsc.net:1396/` 均 302 且证书校验通过。

## [镜像线 v1.29.9 · FP96] — 2026-12-01 — 双隧道：主节点兜底，副节点分流

一个实例可以同时挂在**多台**隧道节点上：hub 那条照旧（兜底、大多数人的入口），
ham 那条只在**本机 IPv6 真的通**时才起。要求来自现场：「两个隧道都连，如果 IPv6 有的话，
没有别重复失败造成不必要的压力」。

- `ssl_bootstrap.sign_for()` 接受名字列表：CN = 主节点入口名，SAN 含**所有**节点名。
  两个边缘各按自己的名字校验上游证书（nginx `proxy_ssl_name`），只签一个的话另一边必 502。
- `cloud_hub.connect()` 按门户回包里的 `nodes` 列表为每个节点写一份 frpc 配置；
  副节点的配置带 `loginFailExit = true`（连不上就退出，frpc 自己不再无限重试）。
- `server.py` 的副隧道由三道上闸控制：已在跑就跳过 → 冷却期内（30 分钟）不重试 →
  **`cloud_hub.ipv6_reachable()` 连通才起**。不通就记一行日志进冷却，安静待着；
  `/api/cloud/state` 的 `secondaries` 里能看见每个副节点的状态与原因。
- 门户 `/status` 回 `nodes` 列表，注册表用 `node=hub,ham` 表示双挂；生成器把同一行
  写进两个节点的 map（各按自己的域校验）。

兼容性：老门户没有 `nodes` 键 ⇒ 单节点，一张证书一个名字，行为与 1.29.8 逐字节一致。

## [镜像线 v1.29.8 · FP95] — 2026-12-01 — 入口带端口时不能被丢掉（1.29.7 的补丁）

家宽节点的入口不是 443：国内运营商封入站 443，`ham.vlsc.net` 实测 443 从公网连不上、
换 1396 立刻通。于是门户回的 `entry` 形如 `https://bg1sb.mrrc6.vlsc.net:1396/`。

1.29.7 把证书名改成了"取 entry 的主机名"，但 `connect()` 返回给界面的 `entry` 仍然是用
`f"https://{fqdn}/"` 拼的 —— 而 `fqdn` 是主机名（证书里本来就没有端口）。结果界面显示
的入口少了 `:1396`，点开就是打不开的地址。

- 回包里有 `entry` 就**原样回传**；没有才用 `fqdn` 拼（老门户行为不变）。
- 证书名仍然取主机名（`urlsplit().hostname` 掉端口），这一条由测试钉住。

`tests/test_cloud_hub.py` 48 项（把"入口带端口"这条形状写进了新节点的用例）。

## [镜像线 v1.29.7 · FP94] — 2026-12-01 — 实例可以落在第二台隧道节点上

云端加了第二个隧道节点（`ham.vlsc.net`，家宽千兆、只有公网 IPv6）：它的实例入口是
`<label>.mrrc6.vlsc.net`，隧道控制口是 `tunnel6.mrrc.vlsc.net`。实例侧原来把这些名字
**写死在自己身上**：

```python
fqdn = f"{label}.mrrc.vlsc.net"                     # 入口名
frpc_config_text(..., hub_host="tunnel.mrrc.vlsc.net")   # 隧道主机
```

于是把某个实例分配到 ham 时，它会拿 hub 的名字签证书、连 hub 的 frps：门户按 `*.mrrc6`
校验 ⇒ 400「证书名字不符」，而现场看到的是「入口一直连不上」，两条日志都干净。

- `cloud_hub.connect()` 改用门户 `/status` 回包里的 `entry` 与 `tunnel_host`（这两个键
  portal 一直有 `entry`，`tunnel_host` 是新加的）。缺键时**逐字节回落到原来的写死值** ——
  老门户 + 新实例必须还能连。
- 新 env 键 `MRRC_CLOUD_NODE` / `MRRC_CLOUD_TUNNEL`：只读展示与排障用，不改变任何既有键的语义。
- 坏 URL 不抛异常也不签错证书：入口名解析不出来就回落 `<label>.mrrc.vlsc.net`。
- 回包是**超集**：老实例忽略新键，行为不变（两侧各一个测试钉住）。

验证：`tests/test_cloud_hub.py` 48 项（+3：按回包走新节点、老回包保持旧行为、坏 URL 回落）；
真机在 `bg1sb` 上手工验证过 ham 节点全链路（LE 通配证书校验通过、登录 200、`/api/health` healthy）。

## [镜像线 v1.29.6 · FP93] — 2026-12-01 — 瀑布方向改成「从上到下」

看瀑布的习惯是**新数据在最上面、历史往下流**（SDR#/SmartSDR 的方向），而这个界面一直是
新行画在最底部、整屏往上滚。`listen` 与 `sdr` 两个页面本来就是「新行在顶部」——所以这次
是把主界面拉回一致，不是新增一个开关。

- `static/ft710_ui.js`：滚动方向反过来（`drawImage` 的源矩形与目标矩形对调），新行画在 `y=0`；
  自绘同一画布仍然安全（浏览器会快照源），与改前同一种写法。
- `static/terminal.js`：`/terminal` 参考页同步。产品规矩是两个页面**同方向**（改前那条测试
  的原话就是「与 ft710_ui.js 同方向」），只翻一边会让同一份帧在两个页面上跑反方向。
- `?v=`：`ft710_ui.js` 52→53、`terminal.js` 5→6，`sw.js` 的预缓存清单同步——不 bump 的话
  浏览器会用 1 小时缓存里的旧 JS，改动静默失效。
- 测试：`test_ws_terminal`（方向断言改名并改为新方向）、`test_server_ws_protocol`
  （`CACHED_ASSETS` 的版本号与**内容哈希**一起更新）、`test_spectrum_profile_server`。

验证：`python -m unittest discover -s tests` 全绿；真机（ham.vlsc.net 上的 FT-710）实测
`/WSspectrum` 每 3 秒 30–35 帧 × 1701 B，画面方向自上而下。

# Changelog

All notable changes to the MRRC Web Control project.

## [镜像线 v1.29.5 · FP92] — 2026-11-30 — 静噪滑块的方向一直是反的

一位操作员报「调了 SQL 之后声音特别小」，排查到最后发现是**两件事叠在一起**：
电台的 `RF/SQL VR` 菜单被切成了 `SQL(FM only)`（旋钮从管增益变成管静噪），
而我们的滑块又把静噪值原样发下去 —— **两边都朝"更安静"的方向按了两次**。

### 电台侧：`SQ` 是倒数，不是正数

在一台 FT-710 上实测（`RF/SQL VR = SQL(FM only)`，7.230 MHz LSB）：

| 发到电台 | 收到的音频 |
| --- | --- |
| `SQ0100` | 121/121 帧，peak 32768 |
| `SQ0050` | 124/124 帧 |
| `SQ0000` | **1/121 帧**（静音） |

**`SQ0000` 是门限最高（切掉一切），`SQ0100` 才是最松。** 而我们的滑块文案写的是
「0 = 常开，越大越静」，映射也是直通 —— 于是"往左拖关掉静噪"这个动作，实际是把它
拧到最严。操作员看到一个静音的电台，而 S 表满格；看门狗也没报警，因为 `server.py`
只在 `squelch_open` 为真时才喊"USB 音频可能卡死"，而这正是用户自己设的静噪。

现在 `set_squelch()` 取补（UI 0 → `SQ0100`），轮询解析同样取补，滑块方向与文案一致。
`tests/test_cat_controller.py::SquelchPolarityTests` 用三条断言钉住方向 —— 这个后端里
每一个别的 CAT 命令都是直通，唯独它有极性，所以"顺手简化映射"的改动必须撞到这堵墙。

### 另一半：静噪参不参与，由电台的菜单决定

`OPERATION SETTING → GENERAL → RF/SQL VR` 有三个选项，它决定 `[RF GAIN/SQL]`
旋钮控制什么：

| 设置 | 旋钮 | 静噪是否参与接收 |
| --- | --- | --- |
| `RF`（默认） | RF 增益 | **否** —— `SQ0000` 与 `SQ0100` 都是 112-121/121 帧有声 |
| `SQL` / `SQL(FM only)` | 静噪门限 | **是**，且 `000` 最严 |

`FM only` **不是"只在 FM 生效"** —— 实测 LSB 下 `SQ0000` 照样静音，它只影响
BUSY 指示灯的点亮条件（手册那条脚注）与旋钮可调的模式范围。所以这个设置一旦切到
`SQL*`，SSB 也会被静噪接管；想恢复就把菜单改回 `RF`。

滑块的提示文字现在写明「仅在 RF/SQL VR 设为 SQL 时生效」。

### 顺带

- `ft710_ui.js` 的缓存版本 51 → 52（`sw.js` 与 `index.html` 同步，三处测试的 pin 跟着更新）。
- `website/answers/` 里 support autopilot 自动提交的那条答复又写了 `http://127.0.0.1:8888`，
  按 v1.24.5 起的 TLS-only 改成 `https://`。

## [镜像线 v1.29.4 · FP91] — 2026-11-30 — 音频循环按墙钟走；电台的静默终于能被指认

一个"两边都卡顿"的投诉，最后落到三层完全不同的问题上：节拍器用相对休眠在漏时间、
预算换算让欠账永远还不清、设备一次交出的音频粒度比循环大五倍。三层都修完之后，
90 秒 PCM48 探针从 1.05–1.11x（超发，丢帧）与 0.93x（欠发，饿死客户端的抖动缓冲）
变成 **1.001x**，`RX loop shape` 稳定在 `50.0 ticks/s, 20 ms of audio per tick`。

### 节拍器：`interval - work` 假设 sleep 会长得像请求

`_audio_rx_loop` 原来按"这一拍干了多少活，剩下的睡掉"来定拍。盒子上一个 20 ms 的
async sleep 实测要 20.6 ms，于是循环稳定跑在 **47.9 ticks/s**，每秒丢 29 ms 音频。
为排除"盒子跑不动"，在同一台机器上跑了只有 sleep 的最小循环：

| 事件循环 | 速率 | sleep 超时 p50 / p99 |
| --- | --- | --- |
| asyncio 默认 | **50.00 ticks/s** | 0.73 ms / 1.24 ms |
| uvloop | **50.20 ticks/s** | 0.18 ms / 0.67 ms |

调度器从来不是问题，是相对休眠在漏。改成累积 `_next_tick += interval`：慢一拍从下一拍
借时间，只有落后超过 0.5 s（idle / 发射之后）才重锚，避免追赶式爆发。

### 预算：`round(20ms / 20ms)` 等于一块也不多给

上一版用墙钟预算压住超发（1.05x → 0.97x），但换算写成 `round(budget / block)`：
20 ms 的欠账四舍五入回 **1 块**，正是每拍无论如何都要取的那一块，于是一个每拍
短 0.9 ms 的循环永远还不清，稳定在 0.93x。改成 `1 + int(budget / block)` ——
预算是**额外**的块数，仍受 `RX_DRAIN_MAX_CHUNKS` 封顶。

### 粒度：设备一次交出 80 ms，循环就按 80 ms 发

`read_rx_chunk()` 一次最多返回四块，于是"帧"的大小变成设备缓冲里恰好有多少：
90 秒 PCM48 被拆成 **898 帧 × 100 ms**，而不是约 4500 帧 × 20 ms —— 即使节拍器
已经修好，传输粒度依然是粗的。现在一次只交一块，由 `_drain_rx_chunks(budget_s=)`
按欠账决定迟到的那一拍可以多取几块，快慢两侧因此都能落地。

### P0：在已经 terminate 的 PortAudio 上下文上开流

2026-11-29 08:13:35 现场 `status=11/SEGV`，没有 traceback：电台 USB hub 掉线后
RX stall 看门狗的 `restart_rx()` 与开流失败路径相遇，`start_rx()` 在 `_reinit_pyaudio()`
已经「终止 → 重建」的上下文上调 `Pa_OpenStream`。现在整条路径在 `_stream_lock()` 下，
`read_rx_chunk()` 以非阻塞方式取同一把锁，重建期间的读返回 None 而不是碰一个
正在被关闭的流。

### 电台的静默：一条写命令就能把它推进去，且它自己不出来

用户报"网页版声音特别小、几次重启无效"。逐层排除后：绕过服务端直接 `arecord`
录到的是 `peak=38 (0.12% FS)`，USB 声卡本身就没音频；电台报 `AG0128`、
`TX0`、而 `SM0255` 满格。把 RF Gain 从 0 到 255 全扫、关静噪、开 ATT、开 PREAMP、
每 400 ms 连发保活 —— **每个值都只有 200–250 ms 声音**，之后归于静默。断电复位电台
才恢复。结论：**某条 CAT 写命令把电台推进了"音频关闭"状态，而电台自己保持了它**
（所以停掉服务、不再发任何命令，依然是静的）。

因此 `send_set_command()` 现在记录每一条操作者命令（`CAT set: <cmd>`）。轮询走
`send_command()` 不经过这里，所以日志里只有人真正动过的东西 —— 下一次同样的现场，
最后几行就是元凶。

### 其余随本次下发

- **启动后 `gc.freeze()`**：把导入期对象图移出分代 GC 的扫描集。30 Hz 状态广播
  每次扫全堆，gen-2 回收在音频 tick 直方图上表现为多毫秒停顿。
- **PTT 释放守卫**（`_honours_own_release`）：终端在一个 socket 上同时发控制与音频，
  200 ms 内按键再释放时，释放可能落在 400 ms 反弹窗口里被记成"客户端看门狗"，
  载波一直挂到 5 秒 TX 活性看门狗才收 —— 操作员看到的是"PTT 松不开"。现在只有
  真正证明过自己在发射的会话（声明过 `txhb`，或发过上行音频帧）才享有这条守卫，
  一个重发陈旧 `ptt:false` 的标签页仍然被拦。
- **终端丢帧计价**：被挤掉的是 `[channel][tag][body]`，旧代码把 channel 字节当成
  标签去读，把一帧 20 ms 的 PCM16 记成约 6 ms（`dropped 9.4 s` 实际约 30 s）。
- **SunSDR RX 解调**：频域 FIR（预计算抽头 FFT 的 overlap-add，输出与 `lfilter`
  逐位可比）与 IQ 缓冲预分配，替掉 scipy 复杂抽头路径里 `np.convolve` +
  逐片 Python 循环的热点。

## [镜像线 v1.29.1 · FP88] — 2026-11-27 — `/passport` 在真板子上跑通：一个假失败、一个起不来、一个拨错端口

FP87 把 esptool 带进了树里，但那天在 `192.168.0.104` 用一块真实的 MRRC-Passport
（ESP32-C3，8 MB XMC）刷了七次才让它亮起来。三个缺陷互不相干，每个都只在**真设备**上出现。

### 刷写成功，页面说失败：`read_flash … -` 的负载根本没送达

`read_flash` 回读那步用的是 `-`（写 stdout），代码里注释写着「the region to stdout unchanged」。
esptool 4.14 不是这样：它把 INFO 日志写 stdout，而**二进制负载在管道下收不到**。实测同一块板子：

| 写法 | stdout | 拿到的镜像 |
| --- | --- | --- |
| `read_flash … -` | 563 字节日志 | **0 字节**（`rc=0`，静默） |
| `read_flash … <文件>` | 563 字节日志 | **24576 字节** |

于是校验拿不到数据、把一块已经写好的板子判成失败（`read-back delivered 91 of 24576 bytes`），
而两次 `write_flash --verify` 其实都通过了哈希校验。改成读工作区里的 `readback.bin`，短读再重试一次；
写 NVS 那步补 `--after no_reset`（与写固件一致，中途不再硬复位、不再重建 USB 设备）。

### 8 MB 的板子被压成 4 MB，bootloader 拒绝分区表 → 无限重启

`Build.flash_size` 的默认值是 `"4MB"`，而 `firmware.json` 不带 `flashSize`，于是每次刷写都把
`--flash_size 4MB` 交给 esptool —— 它**改写引导头里的容量字段**。这块板的分区表把 `0x7f0000`
划给 factory，boot 第二阶段直接拒绝：

```
E flash_parts: partition 2 invalid - offset 0x10000 size 0x7f0000 exceeds flash chip size 0x400000
E boot: Failed to verify partition table
E boot: load partition table error!
```

串口上看到的就是「刷完什么都没发生」——USB 设备在、端口在、程序永远到不了 `app_main`。固件侧本来
就是 8 MB（`CONFIG_ESPTOOLPY_FLASHSIZE="8MB"`），错在刷机侧单方覆盖。默认值改为 **`detect`**：
问芯片，4 MB / 8 MB 两种硬件都对。

### 终端一直 `login failed`：端口是 NVS 里独立的一个 i32 键

固件把端口单独存着，不解析地址里的 `:`：

```c
main/mrrc_cfg.c:57  if (nvs_get_i32(h, "port", &p) == ESP_OK && p > 0 && p < 65536) s_cfg.port = p;
main/Kconfig.projbuild:35  config MRRC_SERVER_PORT / default 443
```

刷机程序只写 `ssid/pass/host/srv_pass`，从不写 `port`，于是设备退回编译期的 **443**；盒子在
`8888` 上服务，连接被 RST（`esp-tls: delayed connect error: Connection reset by peer`），串口停在
`login failed, retry in 30s`，页面一路显示 done。给 `192.168.0.104:8888` 这种写法的地址也不行 ——
固件会拼出 `https://192.168.0.104:8888:443/...` 并死在自己的 URL 解析器里。

现在 `port` 是配置的一部分：页面多一格「端口」（预填本机监听端口），payload 里走 `srv_port`
（`port` 已经是串口路径），NVS 里写成 **`NVS_TYPE_I32 = 0x14`** 的整数键。类型码是这次最容易错的地方：
写成 `0x11`（那是 I8）时 `nvs_get_i32` 直接失败，固件**静默**退回 443，页面照样报成功 —— 是
`tcpdump` 看到它还在拨 443 才发现的。

验收（同一块板、同一台盒子，走页面那条 `/api/passport/flash`）：`job: done true`，`tcpdump`
从 `:443` 变成 `:8888`，串口 `net: logged in` → `wss://192.168.0.104:8888/WSterminal connected`
→ `memChannels: 6 slots, 4 usable` → `audio profile pcm16 accepted (16000 Hz)`。

### 相关：回读校验现在能证明端口也写进去了

`parse_nvs_image` 只认 U8 与 STR，i32 会被静默跳过——那会让「端口写了没有」变成不可验证。
现在它读 i32，`run_flash` 把 `port` 一起比对，回读文件（`passport/work/readback.bin`）可留证。

## [镜像线 v1.29.0 · FP87] — 2026-11-27 — 刷机工具随包走，以及三处「看起来能用其实会出事」

2026-11-25 的 `/passport`（盒子代刷 Passport，AD-043）代码是对的，但在**真实盒子上一条也走不通**。
这一天在 `192.168.1.217`（1.28.99，FT-710，手持端走公网 IPv6）把它跑通，并修掉沿途的三个缺陷。

### 刷机工具跟着代码走（这条让它不再依赖 pip 与网络）

`/passport` 之前对着一台**靠搬文件升级上来**的盒子只会说「本机没有 esptool」：`esptool` 是 Python
包，而热修只搬文件。结果就是这条功能在**最需要它的那类盒子上**是死的。

现在 `vendor/esptool/` 是 esptool 4.14 加它自己的依赖（`bitstring` / `bitarray` / `tibs` /
`ecdsa` / `intelhex` / `reedsolo` / `six` / `argcomplete`，含 aarch64 的 `.so`）铺成的一个普通目录，
`stage-tree.sh` 不排除 `vendor/`，所以它跟着同一条更新通道走。接线在
`passport_flash.esptool_bundle_dir()` / `esptool_env()`：后者把 bundle 以 `PYTHONPATH` 交给
`python -m esptool` **子进程**——往本进程 `sys.path` 追加只会让可用性检查说「有」，而真正刷写仍然
`No module named esptool`。

验收（同一台盒子，**把 pip 装的 esptool 卸载**之后）：`PYTHONPATH=vendor/esptool python -m esptool
version` → `esptool.py v4.14.0`，`/api/passport/state` → `esptool: true`。压缩 1.3 MB / 展开 5.2 MB。
PyInstaller 的 `datas` 是白名单，桌面安装包不带它（里面是 Linux 的 `.so`，桌面也没有 Passport 插在
USB 口上）。

### 电台的第二个串口曾被列成 Passport 候选

FT-710 的 CP2105 从**一颗芯片**暴露两个 tty：`if00` 是 CAT（`cat.port` 指的那个），`if01` 是 scope。
`candidate_ports()` 只按**路径**排除，于是 `/api/passport/state` 把 `/dev/ttyUSB1` 摆进了候选 ——
点一下就是把 1.7 MB 写进电台的 USB 桥。现在按 by-id 的设备身份（`usb_device_key()`）分组，整颗芯片
一起挡。修前 `ports: [{'path': '/dev/ttyUSB1', 'kind': 'usb'}]`，修后 `ports: []`（没插板子时）。

### SSID 预填在中文 locale 下永远是空的

页面承诺「SSID 预填这台盒子正连着的那个网络」，实现里判断的是 `line.startswith("yes:")`，而
`nmcli -t -f active,ssid dev wifi` 在 zh_CN 盒子上输出 `是:CMCC-cnham`。同时它先调用的
`net_wifi.active_wifi_ssid()` **根本不存在**（异常被吞掉）。修法两处：`subprocess_runner` 统一
`LC_ALL=C`（一次修好所有 nmcli 解析），并新增 `net_wifi.active_wifi_ssid()`（两种拼写都认）。
验收：`suggest.ssid` 从 `""` 变成 `CMCC-cnham`。

### 频率被轮询打回（`poll_scheduler`）

706 次频率变化里有 5 次被 IF 轮询把旧值广播回去，操作员看到数字闪一下再回来。**根因不是 skip
窗口过期**（现场日志 2026-11-26 10:31:38：set 完成 7051000 之后 332 ms，窗口仍在有效期内）：

```
38.588  vfo_a_freq 7050000 -> 7051000  [ws_terminal]
38.920  vfo_a_freq 7051000 -> 7050000  [poll _poll_if]
```

`_poll_if` 读完 `FA` 之后还要读 `MD0`/`SM0`，而这两个查询排在操作员排队的 set 后面等串口锁；
`FA` 的旧值在 skip 生效**之前**就已经通过读取时刻的两道守卫写进了 `changes`，332 ms 后才被应用。
修法：记录 `FA` 被读取的时刻，`state.update()` 之前若发现 `skip_next_poll("if")` 是在那**之后**
才 armed 的，就把 `vfo_a_freq` 从这批里摘掉（`mode`/`s_meter` 照常应用）。按读取时刻比对而不是
按剩余窗口，窗口已过期也照样命中，而读取发生在设置之后的正常轮询不受影响。回归测试
`tests/test_poll_scheduler.py::StaleFrequencyReadTests`。

### Passport 固件 1.3.2

`downloads/passport/firmware.json` 多了一条 1.3.2（1,720,320 B，sha256 2209ed85…）：
**发射后频谱档位不再永久降到 low**（松键立刻恢复；旧逻辑恢复的是按键那一下刚改成 low 的
那个变量，现场实测要等两分半才被看门狗升回来），以及**长按 UP 3 秒重新打开配网热点**
（以前只有完全没配置的板子能进配网页，Wi-Fi 填错只能擦 flash）。

它走自己的目录，不进 `latest.json` —— 那条是升级通道，一条坏记录能让一整版盒子升不了级。
镜像由 `dev_tools/make_passport_firmware.py` 从 `v1.3.2` 的干净构建铺出（镜像内的版本戳
是 `v1.3.2`，不带 `-dirty`）。

### 网页

`website/passport-flash.html` + `zh/passport-flash.html`：**插上就刷** —— 四步操作、
五步刷写契约（芯片识别 / 合并镜像@0x0 / NVS@0x9000 / 回读比对 / 复位）、三条边界
（口令不进页面与日志、电台整颗 USB 设备排除、错芯片先停）与排障表。从
`passport-terminal.html` 的中英文版面挂入。

### 文档

`docs/passport_flash.md` + `docs/passport_flash.zh_CN.md`（操作指南：五步刷写契约、验收清单、
排障表、四条安全边界），已登记 `docs/DOCUMENT_INDEX.md`。

### 测试

4505 个，1 个预存失败（`website/answers/index.html` 里的明文 `http://127.0.0.1:8888`，HEAD 里本来就有）。

## [镜像线 v1.28.99 · FP86] — 2026-11-25 — 盒子代刷 MRRC-Passport：把「三个屏幕的手输」变成一次点按

一台刚出厂的 Passport 什么配置都没有：用户得先连它自己开的热点（iOS 还会警告"本网络无法上网"），
再在手机小键盘上敲 Wi-Fi 名、Wi-Fi 口令、盒子地址、盒子口令。**盒子本来就知道这一切**，而且它是现场唯一
既有 USB 口又常驻的计算机 —— 所以设备插到盒子上，在 `/passport` 点一次，固件与配网一起写进去。

### 新增

- **`/passport` 页面**（`static/passport.html` + `passport.js`）：选固件、选设备、填四个值、点开始；
  刷写期间 1 s 轮询进度，`esptool` 的输出原样显示。listen / sdr 会话 403。
- **`GET /api/passport/state`**：本机有没有 `esptool`、候选串口（**电台自己的端口永不入列**）、
  SSID 预填（盒子当前所在的网络）、地址预填（当前请求的 host）、固件目录与上次的 job。
  **不含任何口令** —— Wi-Fi 口令 `nmcli` 不给非 root 读，页面要求手输一次；盒子网页口令留空即由
  服务端取自己的 `WEB_PASSWORD`，从不出现在响应里。
- **`POST /api/passport/firmware` / `download` / `flash`**：拉目录、预先下载并按 SHA-256 校验、
  开始刷写（模块锁，同时只允许一次，第二次 `409`）。
- **`passport_flash.py`**：NVS 编码 + 解析、固件目录校验、串口枚举、刷写计划与执行。
  NVS 镜像与 ESP-IDF 官方生成器**逐字节相等**（测试钉死 SHA-256）；`0x00`…不再赘述。
- **`dev_tools/make_passport_firmware.py`**：从 ESP-IDF 的 `build/flash_args` 铺出合并镜像
  （bootloader@0x0 / 分区表@0x8000 / app@0x10000，其余 `0xFF`，4 KB 对齐），更新
  `downloads/passport/firmware.json`。默认拒绝 `-dirty` 构建。
- **`requirements.txt` += `esptool>=4.7,<5`**（`python -m esptool`，venv 与 systemd 都适用）。

### 为什么必须重出镜像（这一条热修投递不了）

`esptool` 是**包**，而补丁只搬文件。所以 1.28.99 的镜像里才会真的带着它；在更早的盒子上打开
`/passport`，页面会说「本机没有 esptool —— 这条功能需要 1.28.99 及以后的镜像」，而不是假装在刷。

### 为什么不塞进 `latest.json`

那是**升级通道**：`upgrade_core.parse_manifest` 读它，一条坏记录能让一整版盒子升不了级。
烧固件是另一条链路、另一群用户、另一套失败模式，混在一个文件里等于让一次固件发布有了让盒子变砖的权限。

### 代价（必须知道）

- 这条功能**热修投递不了**（补丁只搬文件，不装包）。没有 `esptool` 的盒子在页面上得到 `501`
  与一句能行动的话，而不是静默失败。
- W103D 只有两个 USB 口，都被 FT-710 占着 —— 页面顶部写着「刷之前拔掉电台线」。插回去会自动恢复。
- 真机验收未做：一块 Passport + 一台盒子，刷完拔线、插 USB 电源，看它自己连上 Wi-Fi 并在盒子里
  显示为一个终端会话。

## [镜像线 v1.28.98 · FP85] — 2026-11-25 — 现场那十一处：终端队列保最新、PTT 自释放守卫、GC 停顿

这一版把 2026-11-23/24 在盒子 `192.168.1.217` 上**手工打、当场验过**的十一个问题
收回仓库（`patches/` 里那两份补丁的来历与读数），每条都带现场测量。

**终端下行（手持端 / `/terminal`）**

- **队列溢出改为「保最新」**：旧实现满队列时拒绝**最新**那一帧、留下最多 64 格
  （1.28 s）最老的音频。实测一条 1430 s 的蜂窝链路：终端只拿到 48.2 帧/秒（电台产
  50），3.7 % 丢失，而队列从不变短 —— 操作员听到的是**越来越旧的历史**。现在溢出丢
  **最旧**的一格，并且**频谱绝不为音频让路**（瀑布可重复、语音不可重复；同一个队列、
  同一条 TCP）。被挤掉的那一帧照旧计入丢帧（帧数 + 毫秒）。
- **频谱也对持键 socket 停发**：AD-040 只闸住了音频，瀑布照发，而它们同样跑在承载
  32 KB/s 上行的那条 TCP 上。实测：`Terminal client disconnected during TX! Forcing RX.`
  正好落在频谱换档那一刻，会话记录都没留下。

**发射（PTT）**

- **弹跳守卫**：持键 socket 在自己按键后 **400 ms 内**发出的释放是浏览器 watchdog
  在重发过期状态（开着标签页时每次发射都在 0.1 s / `frames=5` 结束），现在忽略、写
  WARNING，并把权威的 `tx_status:1` 回给发送方让它复位。看门狗（5 s / 15 s）与
  `MRRC_PTT_MAX_TX_SECONDS` 仍覆盖真正卡住的载波。
- **按键时广播 keyer**：`radio.update(tx_status=1)` 会随脏字段广播出去，但别的标签页的
  watchdog 只认自己的本地状态 —— 现在按键时直接给**其他**控制面 socket 推一帧
  `{"fields":{"tx_status":1},"ptt_keyed_by_other":true}`，与「外人释放」那条路径同一份
  帧，客户端不必学第二套词。
- **每次按键一行 `TX session`**：释放路径一次发射会被调多次（设备释放 + 看门狗 + 清理），
  17.7 s 的一次发射打出了三行一模一样的 `frames=884`，任何从日志数会话的结论都是错的。
  改为**按键序列号**去重（时间窗试过，6 s 后的同一次发射会漏）。
- **释放路径不能抛**：2026-11-23 那个块里一个 `NameError`（缺 `global` 声明）让电台
  **卡在发射 15.2 s**，直到活性闸门强制 RX。释放是唯一「抛异常即安全事件」的路径
  （SDD ch15 §15.3），统计与日志整块包了 `try/except`，`set_ptt(False)` 必达。
- **没送出声的发射单独说一句**：`frames=0 peak=0%` 与一次正常发射在日志里长得一样。
  少于 10 帧（200 ms）时额外一行 `TX session carried almost no audio: frames=N peak=P%`。
- **0 dB 增益下的削波监控**：`apply_gain()` 在 0 dB 走恒等路径、`clipped` 恒为 0，
  `ClipMonitor` 又拒绝在 `gain_db <= 0` 时告警 —— 于是满量程的发射在日志里**静默**。
  现在按峰值判断：`peak` 顶到 32767 且没有软件增益 → 报「没有余量了，去降源，不是降盒子」。

**事件循环（远端"偶尔卡一下"）**

- **permessage-deflate 关掉**：py-spy（25 s / 880 样本）显示 `PerMessageDeflate.encode`
  占 1.9 %，而我们的载荷是 20 ms 音频帧与频谱块，两者都不可压缩。
- **Opus 编码移出事件循环**：同一份 profile 里 `RxOpusEncoder.push` 占 **9.1 %**。
  编码器有状态，但 RX 循环是它唯一调用者，并且下一个 tick 之前就 await 完了 ——
  所以 `asyncio.to_thread` 是安全的，不用加锁。
- **那 200 ms 的停顿是 gen2 GC**：探针按时间戳相关性证明（`GC pause 148 ms (gen 2)`
  之后 37 ms 就是 `Event loop stall 200 ms`），每次停顿恰好吃掉约 10 帧音频。现在
  超过 50 ms 的回收会自己写一行 `GC pause`，并在 app 建好后 `gc.freeze()` +
  `gc.set_threshold(2000, 20, 20)`。

**发布与守卫**：`patches/` 不再进镜像（开发材料，`stage-tree.sh` 唯一清单里加一条）；
测试 4453 → **4465**；防守卫随实现更新（`_terminal_offer` 的新契约、0 dB 削波判据、
弹跳窗口下"真的松手"要越过 400 ms、源码守卫改认 `to_thread` 形态）。

**边界**：本条**不改** `TERMINAL_QUEUE_FRAMES`（仍 64）与 `MRRC_RX_BUFFER_MS`（仍 100）；
「按键时 flush 该 socket 队列」仍未做（本版只是不再把最老的音频塞给设备）。

## [镜像线 v1.28.97 · FP84] — 2026-11-23 — 手持端 RX 卡顿：先把「盒子超发」这个罪名摘掉，再把两个「卡住」分开

现场是 `/WSterminal` 的 ESP32 手持端听音卡顿。这一版不改投递策略，只做三件事：**证伪一个
误诊、把两个分不开的数分开、把一直不可见的投递形状变成一行日志。**

**一、盒子没有超发（把 2026-11-20 的结论撤回）。** 把 `192.168.1.217` 上 11-19 → 11-23 的
418 个终端会话汇总（9,298,147 帧）：**411 个会话的产出就是 50.0 帧/秒**，其余几条是发射期间
停发造成的偏低 —— pcm16 一帧恒 20 ms，服务端不可能发出 1.58 倍的音频。11-20 那个「68–84
帧/秒」是设备端**两个 websocket handle** 各收一份（`mrrc-touch` 的 `d0d26d1` 修掉了，比那次
测量晚 6 分钟），设备侧修好后自测 **19.2–20.7 ms = 48–52 帧/秒**。于是新增一条
`Terminal audio over-rate`：**它要是响了，那就是新 bug**。

**二、每会话音频按毫秒计量。** `audio_profile.frame_duration_ms()` 把一帧（`tag+body`）换算成
音频毫秒；`_TerminalMailbox` 记 `audio_ms` / `audio_drop_ms`，断开时那一行现在长这样：

```
230s, audio 11800 frames (51.3/s, 236.0s of audio = 1.58x realtime) dropped 0 (0.0s), …
```

帧/秒在三个档位下含义不同（PCM16 恒 20 ms、PCM48 一帧可含 N 个 20 ms 块、Opus 变字节不变
时长），只有时长可比。

**三、pump 的两个「卡住」分开记。** `max pump stall` 以前只统计**已完成**的写 —— 一次永远
不返回的写根本不进账，于是一条被对端晾住的 socket（丢 40–96%）和一个健康 socket 在日志里
一模一样（418 个会话里，丢得最狠的那些 stall 全是 0–2 ms）。现在：

- `stalled_ms` 在 `finally` 里结算，会话结束时被 cancel 的那次写也进账；
- 新增 `queue_wait_ms`：帧**在队列里等了多久**（队列条目带入队时间戳），这是「pump 被饿」
  的证据。

**四、`RX loop shape` 每 60 s 一行。** 在一条健康的 LAN 客户端上量到盒子**每 ~100 ms 突发送
5 帧**、平均仍是 50 帧/秒：`MRRC_RX_BUFFER_MS` 的 100 ms 宿主缓冲 + `read_rx_chunk()` 一次要
4 块，把整条投递路径量化成了读的粒度。所有计数器都是平均，所以这个失真在日志里一个字都没
有 —— 这一次是靠客户端在节点上量到达节奏才发现的。现在它自己会说：

```
RX loop shape: 50.0 ticks/s, 20 ms of audio per tick (real-time), read 1.2 ms avg / 8 max
RX loop shape: 10.0 ticks/s, 100 ms of audio per tick (QUANTIZED burst), read 80.0 ms avg / 95 max
```

**测试 4415 → 4449**（`FrameDurationTests` 8、`TerminalAudioRateTests` 6、`TerminalMailboxTests`
+2、`TerminalPumpInstrumentationTests` 3、`LoopShapeTests` 5、`KeyedTerminalDownlinkTests` 5 及其
它）；全量 **4449 例 / 200 模块 · OK（8 skipped）**。

**热修范围**：`server.py` + `audio_profile.py`（盒子必须一起换的两个文件，后者提供前者的
时长换算）。AD-040（持键 socket 停发下行音频）随这次一并发出去 —— 盒子 `.217` 上那份 10 行
手工补丁被正式版本覆盖，内容一致。

**边界**：这一版**不**改丢帧策略、不调队列深度、不动 `MRRC_RX_BUFFER_MS`。100 ms 量化本身
的修法（按时间节流而不是按块数读）要等下一次现场数据确认它是不是卡顿主因。

## [镜像线 v1.28.96 · FP83] — 2026-11-19 — PTT 按键 5 秒后自己放开：活性闸门只认 `txhb`，不认已经在送的音频

现场（`192.168.1.217`，1.28.95，盒子已挂 Cloud Hub BA4EG，`MRRC_REMOTE_SESSION_TX_HEARTBEAT_S=5`）：
按住 BOOT 发射，**PTT 每隔几秒自己放开**。同一条链路上的诊断把它归到「服务端把 numpy 增益和
soxr 重采样压在事件循环里，pong 迟到 25 秒，客户端 ping 超时断链」，并把固件的
`ping_interval/pingpong_timeout` 从 15/25 改成 30/90。

**实测否证**（在那台盒子本身、用 `/opt/mrrc_modern/venv` 跑生产代码，20 ms 一块 PCM16）：
`apply_gain +12 dB` 86 µs、`soxr 16k→44.1k` 244 µs、peak 24 µs ⇒ **355 µs/帧 = 一个 tick 的
1.8%**，即每秒 17.7 ms CPU。服务端自带的 `_event_loop_lag_probe()`（阈值 100 ms）当天最大值
**280 ms**。要靠它推迟 25 秒需要把负载放大一万倍。

真因：`_tx_liveness_watchdog()` 只把 `txhb` 文本帧与 key-up 当作活着的证据，**上行音频帧
一律不刷新时钟**。那台盒子这条闸当天响了 **7 次**，每次都在 key-up 之后 **5.0–9.4 秒**：

```
00:56:45.775 → 00:56:50.987   PTT safety: no session heartbeat for 5.2s …
09:25:48.096 → 09:25:53.177   5.1s
10:20:29.406 → 10:20:34.577   5.2s
10:25:00.256 → 10:25:05.285   5.1s
17:42:16.332 → 17:42:21.341   5.1s
17:47:59.055 → 17:48:08.461   5.1s
```

而 `txhb` 与 50 帧/秒 PCM **共用一条 TLS socket**：`esp_websocket_client_send_text(…, 200 ms)`
等锁超时就**静默丢弃**（`mrrc-touch/main/mrrc_link.c:419` 返回值未检查）。拥塞时丢的正是心跳，
而设备其实一直在送音频——10:20:29 那次 5 秒里到了 `frames=40`。

改法（本版唯一的功能改动，`server.py`）：`_feed_tx_uplink_frame()` 在 owner 仲裁之后一行——

```python
if ws is _ptt_key_ws and ws in _tx_hb_capable:
    _tx_hb_last[ws] = time.monotonic()
```

「正在送音频」就是活着。闸门要抓的那个失败（NAT 掉表、换 Wi-Fi、静默丢包）**音频和心跳
同时没有**，照样 5 秒释放。三条负例原封不动：只认**持键那个 socket**（同会话 takeover 的
另一条 socket 不能替死掉的 keyer 续命）、送音频**永不声明能力**（没发过 `txhb` 的旧客户端
仍然完全不被门控）、停止送音频后仍按原规则释放。

测试 4409 → **4415**（`tests/test_tx_liveness.py` 24 → 30：`UplinkLivenessTests` 5 项 +
源码守卫 1 项）。**先红后绿已验**：把那行改成 `if False:` 恰好 3 项变红。全量
**4415 例 / 200 模块**。

边界：设备侧的 `ping_interval/pingpong_timeout` 30/90 **不能**修本症状（5 秒闸根本没变），
而且把设备「以为自己在发射」的窗口从 25 秒拉到 90 秒；`MRRC_PTT_MAX_TX_SECONDS=120` 会让
「按住 2 分钟」的验收实验必然在 120 秒被放开，验证应压在 60–90 秒。

## [镜像线 v1.28.95 · FP82] — 2026-11-17 — 每次连/断都在杀一个 socket 和一次瀑布：客户端集合被 `await` 迭代

现场：`/WSterminal` 的 16K PCM 终端**每次访问都中断**。

取证（`192.168.1.217`，1.28.94，`/opt/mrrc_modern/logs/server-stdout.log`）：

- `RuntimeError: Set changed size during iteration` **143 次**，落在两条完全不同的路上：
  - **81 次**从 `scope_producer` 的读循环冒出来（`scope_pipe read error: Set changed size …`）
    → 子进程被 terminate、**瀑布冻结 1–2 s** 再重启；每一条前面紧挨着一行客户端连/断；
  - **50 次**在 `server.py:2102`（`_broadcast_client_count` 的迭代行）→ 从**连接路径**抛出，
    刚连上的 socket 当场死。
- 幽灵：`20:50:09 / 20:51:11 / 20:52:13` 三次 `Terminal client connected (30→31→32 total)`
  中间**零** disconnected —— 死掉的 socket 一条都没被清理。

根因：七个广播函数写成 `for ws in <活集合>: await ws.send_text(...)`。`await` 让出事件循环，
另一条协程的 `add`/`discard` 就让迭代器失效。两条后果都不是噪音：

1. `_on_scope_frame`（帧回调，最高 30 Hz）→ `_broadcast_state()` → 异常冒进 `scope_producer`
   的读循环 → **scope 子进程被杀**；
2. `ws_terminal` / `ws_radio` 的 `await _broadcast_client_count()` 在 `try` **之前**：handler 抛出，
   而六处登记（`ctrl_clients` / `_terminal_ws` / `audio_rx_clients` / `_terminal_out` / mailbox /
   `audio_tx_clients`）都已完成、`finally` 一次没跑 → **幽灵 socket** 永久留在集合里，继续被
   20 ms 的音频扇出喂满队列，每帧计一次 drop。

于是形成正反馈：幽灵越多 → 每次广播 await 的窗口越长 → 碰撞概率越高 → 更多幽灵。
干净会话（重启后只有 1 个 socket）是 `230s, audio 8243 (35.8/s) dropped 116`；
带幽灵那几段是 `audio 967 (10.2/s) dropped 3767`、`audio 2065 (2.1/s) dropped 48105`。
**16K PCM 本身是好的** —— 它只是那个不停重连、并且连上就拉起 scope pipe 的客户端，
所以每次访问都同时命中「改集合」和「重启刚被杀掉的 pipe」。

改法：

- 七处迭代改快照 `list(...)`（`_broadcast_state` / `_broadcast_client_count` /
  `_broadcast_audio_levels` / `_broadcast_mem_channels` / `_broadcast_atr` /
  `_tx_liveness_watchdog` / `_max_tx_watchdog`），与既有的 `_broadcast_rx_source`、
  `_broadcast_recording_state` 同一写法；
- 连接路径的 `await _broadcast_client_count()` 包 try/except —— 一条发给**别人**的推送
  不该决定这个 socket 的生死；
- `ws_terminal` 的整段登记收进 `try`（`pump` 以 `None` 起手），任何异常都走同一处清理。

测试 +6（`ClientRegistryRaceTests` 5：四个广播在迭代过程中被 add/discard 不得抛、广播失败
不连坐新 socket 也不漏登记；`ClientSetIterationGuardTests` 1：AST 守卫，客户端集合上带
`await` 的循环必须迭代快照 —— 这是同一条缺陷第 7 次出现，靠人记得写 `list()` 不算防护）。
全量 **4407 例 / 200 模块**。

## [镜像线 v1.28.94 · FP81] — 2026-11-17 — 「正常声音变成卡顿」：先把丢帧的位置数出来，并让播放缓冲可见

现场：`/terminal` 的接收音频**先是正常的，过一会儿变卡顿**。

先量了一遍这条链（本机、同一份代码、无电台）：`/WSterminal` 的下行音频
**49.1 帧/秒、最大间隔 47 ms** —— 投递本身不慢。所以「变卡顿」是**中途开始丢帧**。

从电台到耳朵，一帧音频会经过四段，只有第一段是我们的：

| 段 | 谁能看见 | 现在的数 |
| --- | --- | --- |
| 盒子上的每会话队列（FP77 引入） | 服务端 | **新增**：入队/丢弃/pump 最大阻塞 |
| TCP/Wi-Fi | 两端都看不见 | 体现在下一段的空洞里 |
| 浏览器 Opus 解码 | 页面 | `drop a`（已有） |
| worklet 抖动缓冲 | 页面 | **新增**：`buf <ms>` 水位 |

**为什么一帧丢失会听起来像「卡顿」而不只是「少一帧」**：`rx_worklet_processor.js`
在欠载后会重新蓄 `recoveryMs`（本页设 250 ms）的垫子 —— 一次空洞能让耳朵听到
四分之一秒的静音，而且每次都要重新蓄，于是「偶尔丢帧」变成「反复打嗝」。

改动（只加观测，不改投递策略 —— 还没证据指哪一段之前不瞎调）：

- 服务端：每个终端会话一个 `_TerminalMailbox`，记 `audio 入队/丢弃`、
  `spectrum 入队/丢弃`、`pump 最大阻塞`；断开时**只有真出过问题**才打一行
  `Terminal media losses: …`（进支持包，一眼分清「盒子丢的」还是「链路/浏览器丢的」）。
- 页面：读 worklet 每 ~2 s 的 `stats`，状态条显示 `buf 320ms`。它持续下降
  就是「进来的比播出去的少」——那才是卡顿的直接证据。

`terminal.js?v=5`。测试 +5（每会话计数、汇总文案、页面消费 stats 并渲染水位）。

## [镜像线 v1.28.93 · FP80] — 2026-11-17 — /WSterminal 的 ESP32 终端真正只有 PCM48/PCM16 两个选项

现场问题：「/WSterminal 是给 ESP32 小内存终端用的，没有 Opus 选项，只有 PCM48 或
PCM16」——但此前 **PCM48 只有一半能用**：TX 上行 `0x00` 走默认 48 kHz 是好的，RX 却
没有按 socket 选格式，只要服务端 libopus 可用，终端收到的就是 Opus48，ESP32 解不了；
PCM16 的 `audioCaps` 在终端上根本不应答（文本分流只接 `spectrumCaps`），TX 方向也不
登记，单模固件等不到确认就不敢按键。

- **终端双档位协商**（`audio_profile.parse_terminal_caps` + `server._terminal_audio_caps`）：
  `{"type":"audioCaps","profile":"pcm48"}` 或 `"pcm16"`，**一次声明同时登记该 socket 的
  RX 与 TX、只回一次应答**（按方向各答一次会双 ack，等单条 ack 的固件会当协议错误）。
  应答带 rate/channels/format/frameMs；未知档位答 `unknown-profile`，PCM16 无可用 TX 路
  答 `pcm16-tx-unsupported`；listen socket 只登记 RX。专用 `/WSaudioRX`/`/WSaudioTX`
  仍只认 `pcm16`，旧端点一个字节没放宽。
- **RX 扇出分三组**：PCM16（共享 soxr LQ 48→16，每 tick 一次）、**PCM48（`0x00` + 增益后
  裸块，与 libopus 是否可用无关**——无 Opus 终端声明 pcm48 要换来的就是这条保证）、
  legacy（未声明 socket 逐字节不变，浏览器参考页 `/terminal` 因此一行不用改）。
- **TX 不变**：`0x00` 默认 48 kHz、`0x02` `input_rate=16000`，共用 `_feed_tx_uplink_frame`；
  PCM16 转换失败 force-RX 不关 socket，释放永不读 profile。
- **断连清理**：`_terminal_disconnect` 在第一个 await 之前丢弃两个 per-socket profile 并
  退役空闲的 PCM16 共享转换器——清理被取消打断也不留 ghost（与 `ws_audio_tx` 同规则）。

固件契约：ESP32 连上后**必须先声明** `pcm48` 或 `pcm16` 再收/发音频；不声明维持 legacy
Opus48（兼容参考页的刻意选择）。真机/固件验收仍待（离线测试不能替代）。

测试 +18：协商 7（含 listen 只 RX、ghost 声明、重声明）、扇出 4（驱动真实
`_audio_rx_loop`，钉住「pcm48 组在 libopus 可用时也绝不发 Opus」）、TX 3、清理 3、
整条 socket 端到端 1。全量 **4396 例 / 200 模块**（含 FP79 的 +7）。

## [镜像线 v1.28.92 · FP79] — 2026-11-17 — 遥控器频道模式轮不完 6 个频道

现场：「储存的频率频道现在遥控器为啥不能轮转覆盖 6 个了」。两个独立原因：

**① 游标是「离当前频率最近的频道」**（`local_ctl.Controller.channel_index`）。
两个频道撞在同一个频点上（7.050 LSB 存两次很常见）时，最近者永远是**排在前面的
那个** —— ▲▼ 在那两条之间来回，实测 `[1, 2, 3, 1, 2, 3]`，后三条永远轮不到。
改为记住上一次回放的槽（`channel_slot`，`channels` 里的下标，不是服务端槽号）：
只要频率还停在那条频点上就用它；手拧旋钮 / 网页回放别处 / 直接输频时自然失效，
退回「最近」。

**② 频道表只在连接时下发一次**。守护进程保持一条长连接，于是网页上刚存的第 6
个频道要等那台盒子重连才轮得到。服务端现在记住在线的 localctl 连接
（`_local_control_writers`），保存频道后主动推一行 `state`；守护进程的读取改成
「没有 `ok` 的 `state` 行就吸收掉、继续读」—— 否则推送会占掉下一条命令的回复位，
回复流整体错位一格（下一条的 `ok:false` 会算到上一条头上，陈旧 `freq` 还会把游标
拨回去）。

`mrrc_update.sh` 本来就有 `try-restart mrrc-localctl`，所以更新完守护进程就会用新
代码（这条是 2026-11-14 为同样的原因加的）。

测试 +7：同频 6 条必须全部轮到、网页回放后游标跟随、手拧后回退最近；服务端保存后
推给在线连接、断开后 writer 集合清空；守护进程吸收推送且回复不错位。

**同版还带上已合并的 AD-038 PCM16 档位**（`audio_profile.py`、`audio_resample.py`、
`opus_rx.py`、`audio_handler.py` 与四个网络后端的音频适配器）：按音频 socket 协商
`{"type":"audioCaps","profile":"pcm16"}`，`0x02` 标签走 16 kHz 单声道；未声明的
socket 保持 PCM48/Opus48 逐字节不变。热修包因此从 10 KB 级涨到 196 KB —— PCM16
的代码就在这些文件里，只带 `server.py` 会让盒子上的树自相矛盾（FP73 的教训）。

## [镜像线 v1.28.91 · FP78] — 2026-11-17 — /terminal 的瀑布根本没有主界面那套配色与窗函数

现场第三次：同一台电台、同一份数据、同一个帧率，主界面的瀑布「在流」，`/terminal`
的「差距不小」。不再猜，离线把两条渲染管线画出来对比（同一组合成频谱 + 载波）：

```
左（本页）：噪底 RGB(30,0,0) —— 屏幕上几乎全黑
右（主界面）：噪底亮蓝/青，载波黄红 —— 一眼能看出在动
```

根因两条，都在渲染侧：

1. **没有 floor/ceil 窗**。主界面把 `[5, 220]` 线性映射到 0..1，噪底因此落在
   调色板的 0.10–0.35（蓝→青），载波落在 0.6–0.9（黄→红）。本页直接拿 0..255
   的原始字节去索引一条暗琥珀色表，噪底 RGB(30,0,0) —— 有帧也看不见动。
2. **没有跨宽度的线性插值**，而且新行画在顶部、向上滚；主界面是插值到画布宽度、
   新行画在底部向上滚。

改：把主界面的渲染原样搬过来 —— `jet` 调色板、`SCOPE_FLOOR/CEIL = 5/220`、
按画布宽度线性插值、新行在底部（`drawImage(canvas, 0,1, w,h-1, 0,0, w,h-1)`）；
FFT 曲线同样套窗口（2× 幅度 + `#06b6d4` 描边）。`terminal.js?v=4`。

守卫：`TerminalPageWaterfallRateTests` 扩到 6 条 —— 80 行、向上滚 + 底部新行、
jet + 窗口常量、FFT 与主界面同款、自愈、`?v=` 升位。

## [镜像线 v1.28.90 · FP77] — 2026-11-17 — 终端 socket 的媒体改走有界队列：上一版的「丢帧」是假的

FP73 给 `/WSterminal` 定的规则是「媒体拥塞时丢帧、不驱逐会话」，实现方式是
`asyncio.wait_for(ws.send_bytes(...), 0.012)`。**这个丢帧根本不存在**：

```python
# websockets 的 send 实现
async def write_frame(...):
    self.write_frame_sync(fin, opcode, data)   # 整帧已经写进 transport
    await self.drain()                         # 这里才可能等
```

`wait_for` 到点时帧早已在缓冲区里，它只是**不再等**。于是：

1. 拥塞的终端不是「丢帧」，是把帧堆进 transport 缓冲（涨到高水位才真阻塞）；
2. 而频谱扇出 `_spectrum_fanout()` **没有超时**，等那条 socket 的 `drain()` 一堵，
   整个 30 Hz 广播循环跟着停 —— 卡的是**所有**客户端，包括浏览器。

也就是把「一个慢客户端只死自己」变成了「一个终端拖垮所有人的瀑布」。这正是
「频谱塞进这条 WS 不对」的实测依据：不是通道选错了，是这条通道上**不该有第二个
会阻塞的写者**。

改法照 `/WSsdr` 的先例：每条终端 socket 一个 **有界出站队列**（64 帧）+ **唯一的
pump 任务**写；两处扇出只 `put_nowait()`，满队列才计数丢弃（`_terminal_drops`）。
扇出从此不 await 终端，纯媒体 socket 的 12 ms 超时语义原样保留。

顺带：`_spectrum_fanout()` 改为遍历 `spectrum_clients` 的**快照** —— 终端是在
接收循环里把自己加进这个集合的，边迭代边改会抛 `Set changed size during iteration`，
后果是那一 tick 对所有客户端都丢了。

测试：队列前缀/满队列丢弃/pump 顺序与异常、两条路帧数一致、纯媒体 socket 仍被驱逐。
打包侧两条守卫同步（冻结的排除表补上 11-17 那三条规则；助手知识库重新生成）。

## [镜像线 v1.28.89 · FP76] — 2026-11-17 — 瀑布「看着慢」的真因是画布 320 行，不是帧率（FP75 撤回）

FP75 把同一帧重复画 3 行、凑到 15 行/秒。上机后一句话点破：**「瀑布图原来就很快啊」** ——
同一个电台、同一份 5.3 帧/秒，主界面的瀑布是在流的。差别只在画布内部行数：

| | 画布行数 | 每秒移动的屏幕像素 | 一屏刷完 |
| --- | --- | --- | --- |
| 主界面（desktop 默认） | **80** | 帧率 × (CSS 高度 / 80) | ~15 s |
| 主界面（手机档） | 45 | 同上 | ~8.5 s |
| 本页 FP73–FP75 | **320** | 1/4 于主界面 | ~60 s |

`ft710_ui.js` 的 `_getWfHeight()` 就是这个答案：画布内部只有 80 行，再由 CSS 撑到
显示高度 —— 每一行占几像素，滚动自然就快。**行数做大 = 画面变细腻但时间轴被拉长**，
看起来就是「卡住」。所以 FP75 的复制行是错的方向（不仅没解决，还把每一帧撑成 3 行像素、
时间轴失真）：撤回。

改：`WF_ROWS = 80`（与主界面 desktop 一致），一帧一行，`<canvas height="80">` 由 CSS
拉到剩余高度，去掉 `image-rendering: pixelated`（主界面也是平滑拉伸）；`initCanvas()`
在 HTML 属性与常量不一致时自愈，免得两处漂开后速度又悄悄差几倍。`terminal.js?v=3`。

守卫改成钉住这条几何契约：行数 80、一帧一行、**不得**出现行复制、自愈、`?v=` 升位。

## [镜像线 v1.28.88 · FP75] — 2026-11-17 — 瀑布不再「一顿一顿地走」：滚动与帧率解耦

现场：`/terminal` 的瀑布每秒只前进 5.3 行（= 电台扫描帧率），看着是逐格跳，不是在流。

**帧率不能靠重发字节去凑**：5.3 帧/秒是电台扫描的物理节奏，把同一帧发三遍既白花上行，
又让时间轴说谎。改在显示侧 —— 一帧到达时按「距上一帧的间隔」决定这一帧占几行：

```
rows = clamp(round(Δt × 15 行/秒), 1, 6)
```

5.3 帧/秒 → 每帧 3 行 → 15.9 行/秒；11 帧/秒（FT-710 的实测扫描率）→ 每帧 1 行 →
11 行/秒，一帧都不重复。上限 6 行是给「切走标签页再回来」用的：Δ 可能是 30 s，
不封顶会一次刷掉半个屏。

顺带 `terminal.js?v=1 → v=2`：`/terminal` 不在 SW 预缓存里，但 JS 走 1 小时
`Cache-Control`，不换键的话浏览器会拿着旧文件一小时（HTML 每次重新校验，所以它先到）。

守卫：`TerminalPageWaterfallRateTests` 四条（目标 15 行/秒、按行数滚动而不是写死 1 行、
同一行按行数重复、Δ 封顶）。

## [镜像线 v1.28.87 · FP74] — 2026-11-17 — /terminal 的麦克风一帧都没发出去（FP73 当场修补）

FP73 上机后第一条反馈：**PTT 键上了（`tx_status=1`），但服务端收不到任何上行音频**。

根因在参考页，不在端点（服务端那段当场验过：owner socket 的 `0x01` 帧确实进
`_feed_tx_from_uplink`，非 owner 会被丢弃并计数）。`OpusEncoder.encode_float()`
返回的是 **`ArrayBuffer`**，不是 typed array，而 `sendTxPacket()` 按数组写法取长度：

```js
const body = new Uint8Array(1 + 1 + packet.length);   // ArrayBuffer.length === undefined
body.set(packet, 2);                                  // RangeError: offset is out of bounds
```

目标缓冲因此是 0 字节，`set()` 当场抛错，被 `catch { counts.dropTx += 1 }` 吞掉 ——
每 20 ms 一帧、全部丢弃、页面一声不吭。改：按 `ArrayBuffer` 取出字节再叠通道/编码
标签，空包直接跳过；编码或发送失败在状态条上点名一次（不再只加计数）。

守卫：`tests/test_ws_terminal.py::TerminalPageTxWiringTests` 三条 —— 必须按
`ArrayBuffer` 包装、帧头必须是通道 + 编码标签、失败必须可见。

## [镜像线 v1.28.86 · FP73] — 2026-11-17 — 单连接端点 `/WSterminal`：一条 WebSocket 听、发、看瀑布

ESP32 级客户端最贵的是 TLS 会话（实测 16 KB/条）和最大连续块（9–10 KB），而原协议
要求控制、下行、上行、频谱各开一条：按一次 PTT 就要拆一条、重新握手一条、再等 200 ms
settle —— 内存峰值、首个音节丢失和 TX owner 竞态都长在这条缝里。新增 `/WSterminal`：

- 文本帧仍是 `/WSradio` 的 JSON（`_handle_ws_message` 原样复用），二进制帧是
  **1 字节通道 + 旧端点载荷逐字节**：`0x00` 下行音频、`0x01` 上行音频、`0x02` 频谱。
- 频谱按需订阅：收到合法 `spectrumCaps` 才进 `spectrum_clients` 并启动产线；只要控制的
  终端不会让 scope 空转。
- **媒体拥塞丢帧不丢 socket**：同一 socket 还背着控制与 PTT 安全链，所以 12 ms 发送超时
  对它只计 `_terminal_drops`；纯媒体 socket 保持原有的驱逐行为。
- listen 会话可控频与收听、从不注册上行；SDR token 拒绝。断开清四张表，keyer 与 uplink
  owner 同时命中时强制 RX **恰好一次**。TX 解码抽成 `_feed_tx_uplink_frame`，两条端点共用。
- `/terminal` 是自包含参考客户端（频率/模式 + 调谐、S 表、瀑布、AF、PTT/麦克风、状态条），
  刻意不进 ☰ 菜单与 Service Worker 预缓存 —— 它是参考实现与验收载体，不是产品界面。

旧四条端点、浏览器、iOS/Android 客户端零改动；`session_metrics` 多一个 `terminal` 种类，
字节仍记在 `audio_rx`/`spectrum` 上。测试新增 32 项（`tests/test_ws_terminal.py`）。

## [镜像线 v1.28.85 · FP72] — 2026-11-16 — 还剩的卡顿：削波 + 两处阻塞在事件循环里的活

FP66 把音频节拍修回实时后，操作员仍报卡顿。真机上分成两个独立原因：

### 1. 盒子 RX 电平被拉到 +30 dB，**三分之一的样本在削波**

`/api/audio/levels` 读到 `rx_db = +30`，日志：

```
audio levels: RX gain +30 dB is clipping the signal (415/960 samples in the last block;
totals 4,309,110 / 12,729,600)
```

**34% 的样本被削顶** —— 听感是破音、发闷、像断续，而不是网络卡。已把该机拉回 0 dB。
（这是操作员为了「听清」把滑块推到底造成的；AD-032 的 `rx_db` 是盒子级增益，
与每个浏览器的 🔊 boost 是相乘关系，两个都推高就会这样。）

### 2. `Event loop stall` 106–1097 ms，约每 10 分钟一次

把日志上下文拉出来，两次停顿都紧挨着这两处**在事件循环里做的阻塞活**：

- `mrrc.remotemic` 每 5 秒新建一条 **系统 D-Bus 连接** + `GetManagedObjects` 找蓝牙遥控器；
- `GET /api/devices` 直接在循环里初始化 PortAudio、枚举 ALSA/JACK（日志里那串
  ALSA/JACK 警告就是它）。

改：D-Bus 探测进 `asyncio.to_thread(_probe_remote, ...)`（自己的短命 loop，慢的总线只拖累
这次探测），重试间隔 5 s → 15 s；`/api/devices` 也进 `asyncio.to_thread`。

守卫：`tests/test_event_loop_blocking.py`（两处必须走 to_thread、重试不得回到 5 秒风暴）。

## [镜像线 v1.28.84 · FP71] — 2026-11-16 — 切回「混合」必须回 MAIN（FP70 的当场修补）

FP70 上机后立刻发现的收尾问题：`sub → both` 时 `VS` 没有回到 A，于是按钮写着「MIX」、
页面上却是 SUB 的频率。混合是旧行为、控制面就是 MAIN，所以：

- `both` / `main` 一律发 `VS0`（回 VFO-A），`sub` 发 `VS1`；
- **启动那次不动 `VS`**（`sync_vfo=False`）：盒子重启不该改写客户电台自己选的接收路。

守卫：`test_mixing_goes_back_to_vfo_a`、`test_startup_does_not_rewrite_the_customers_receiver`。

## [镜像线 v1.28.83 · FP70] — 2026-11-16 — 双接收收尾：频率跟着走 + 主界面轮转按钮

FP69 让「听哪一路」生效了，但留下两处不顺手：选了 SUB 之后 S 表/滤波器/模式都是 SUB 的，
**频率那一栏还是 MAIN 的**；而且只能去 `/settings` 里改。这一版补齐：

- **频率跟着走**：MAIN ↔ VFO-A、SUB ↔ VFO-B，所以切换时一起发 `VS0`/`VS1`。电台的
  `active_vfo` 一变，界面上的大频率、波段名、点击调谐就都落在你正在听的那一路上
  （之前会出现「S 表是 SUB、频率是 MAIN」的半截状态）。选「混合」时不动 `VS`。
- **主界面轮转按钮**：快捷行新增 `MIX → MAIN → SUB → MIX` 的按钮（`btn-rx`），
  状态由服务端 `rxSource` 推送，另一台设备或设置页改了它也跟着变；这台后端没有第二路
  （声卡机型）时按钮自动隐藏。
- 设置页的「听哪一路」选择器保留，两个入口写同一份 `MRRC_RX_SOURCE`。
- 静态资源 bump：`ft710_ui.js?v=50`、`ft710_main.js?v=47`、`sw.js CACHE=mrrc-v68`（含内容哈希 pin）。

守卫：`RxSourceApplyTests`（SUB → `VS1` + P1=1；MAIN → `VS0`；混合不动 VS；未知值回落；
声卡机型返回空）、`RxSourceContractTests`（按钮/轮转/服务端字段与推送/设置页四处齐全）。

## [镜像线 v1.28.82 · FP69] — 2026-11-16 — 双接收：选一路来听，别再混在一起

操作员先说「滤波器没起到作用」，再指出根子在**两路接收**。真机量出来的事实：

| 读数（同一时刻） | MAIN（P1=0） | SUB（P1=1） |
| --- | --- | --- |
| 频率 / 模式 | `FA` 14.270000 AM | `FB` 7.068000 LSB |
| 滤波级数 | `SH0` 13 | `SH1` 17 |
| S 表 | `SM0` 097（S6） | `SM1` **161（S9+1）** |

**单位把两路当立体声发**：抓原始 body 算左右声道，`corr(L,R) = −0.06`（两个互不相关的
信号）；把两路调到同频同模式后，单独收窄 MAIN 只有 **L** 变、收窄 SUB 只有 **R** 变 ——
所以 **L = MAIN、R = SUB**。而服务端一直做 L+R **求和**，滤波器只写 `SH0`：
混在里面的 SUB 一点没变，听感就是"按了没反应"。

### 改法：一个设置 + 控制面跟随

- **听哪一路**成为盒子级设置 `MRRC_RX_SOURCE` = `both` / `main` / `sub`（默认 `both`，
  即旧行为，别的盒子不受影响）。切到 `main`/`sub` 时音频**只取那一个声道**，不再混音。
- **控制面跟着走**：`MD` / `SH` / `SM` / `AG` 的 P1 由选择决定（`main`→0、`sub`→1），
  于是滤波器、S 表、模式作用在**你正在听的那一路**上。单接收机型（FTDX10/FT-891/FT-991A）
  忽略这个选择，字节不变。
- 切换立即生效（`POST /api/box/scu-lan/rx-source`），并落盘到 `env/mrrc.env`；
  切换时丢掉上一条路子留下的一半秒缓冲，避免串音。UI 在 `/settings` 的
  「SCU-LAN10 网络接入」卡里（`sculan-rx-source`）。

守卫：`RxSourceTests`（`both` 取均值、`main` 取左、`sub` 取右、未知值被拒、
切换清缓冲）、`ReceiverFollowTests`（默认 P1=0；选 SUB 后 `SH1013`/`MD12`；
单接收机型忽略选择）、`test_every_family_model_still_sends_sh00` 保持一条 `SH00NN`。

## [镜像线 v1.28.81 · FP68] — 2026-11-16 — 滤波器「没了」：SH 的末两位是带宽级数，不是槽号

操作员报「滤波器咋没了」（FTDX101MP，7.050 LSB）。真机一读就清楚：`SH0;` 的回答是
**`SH0020`**，而我们把末两位当成「槽位号」去查一张只有 3–4 项的 Hamlib `.filters` 表 ——
`filter_width` = 20 查不到 → `filter_hz` = **null** → 前端 `getFilterLabel` 拿不到 Hz，
按钮就显示成 `--`，± 也只在三个对不上的码之间跳。

### 模型改对

- FTDX101 的 CAT 手册写的是 `SH P1 P2 P3P3;`，**P3 是 00–21 的 IF 宽度级数**（面板 WIDTH 连续可调），
  电台回的正是级数。现在按**级数阶梯**建模：SSB 23 级 300…4000 Hz（默认 3000 = 第 20 级，
  与手册一致，真机实测 `SH0` 在 LSB/USB 回 20），CW/RTTY/PSK/DATA 21 级 50…4000 Hz（默认 500 = 第 10 级）。
  阶梯就是前端一直画的那两条（`ft710_ui.js` 的兜底表），现在由服务端权威下发。
- **固定带宽模式不再混进阶梯**：AM 9000 / AM-N 6000 / FM 16000 / FM-N 9000 是手册写的固定值，
  但电台照样回一个级数。以前把它们并进 `voice` 会让同一个级号被后来的值覆盖 —— 实测 SSB 第 20 级
  （3000 Hz）被标成 **9.0k**。现在作为 `filterTables.fixed = {mode: hz}` 单独下发，前端 `getFilterLabel`
  与 `getNextFilter` 优先用它（固定模式按 ± 不再乱发级数）。
- `provenance` 里换掉 Hamlib 的槽位描述，写明手册 + 真机交叉验证。

### 现场验收（重启后从公网 API 读）

- `/api/status`：`mode LSB | filter_width 20 | filter_hz **3000**`（原为 null）
- `fullState.filterTables`：`voice` 23 项、`narrow` 21 项、`fixed` 含 AM/FM 等
- 静态资源手工 bump：`ft710_ui.js?v=49`、`sw.js CACHE=mrrc-v67`（含内容哈希 pin）

守卫：`FamilyFilterStepTests`（SSB 第 20 级=3000、CW 第 10 级=500、固定模式每一级都是固定值）、
`FilterTableShapeTests`（`voice` 里不得混入 9000/16000、第 20 级必须是 3000）、
`STATE`/前端 pin 用例随 bump 更新。

## [镜像线 v1.28.80 · FP67] — 2026-11-16 — 频谱标定的真因：16 字节子头 + 分段末尾的零终止符

操作员："频谱频率及标定是否对的？宽度…再仔细查查。" —— 查下去发现**两个真 bug**，
而且它们从第一天就在：

**① FFT 子头是 16 字节，不是 10/12。** 实测（FLEX-6600 v4.3.16.42034）：

```
包A: start_bin=0    num_bins=670  bin_size=2  total_bins=850  frame=N
包B: start_bin=670  num_bins=180  bin_size=2  total_bins=850  frame=N
                 670 + 180 = 850 = x_pixels
```

解析器只试 `(12, 10)` → 全部失败 → 落回"整包当一帧" → **每一帧的所有分段都被写到偏移 0
上互相覆盖**，而子头的 16 个字节被当成 bin 画了出来。所以过去的"频谱"其实只是**最后一段
（180 桶 = 右边 21% 的跨度）被拉伸到全宽**，左缘那两簇"幽灵信号"就是子头字节（值小 ⇒ 亮）。
FP62 那次给边缘写"抹平"补丁，盖住的正是这个症状（该补丁已撤）。

**② 每个分段的末尾带 2 个零 bin（终止符）。** bin 668/669 与 848/849 恒为 0，像素 0 在这套
映射里等于"最强" → 两条固定在谱线两端的假满标。新增 `vita.fill_short_zero_runs()`
（短零串按两侧线性插值、贴边保持相邻值），并拒绝宽度对不上的**粗行**（配置刚下发时电台会推
`total_bins=50` 的行，混进组装器会让画面在粗细之间跳）。

真机标定结果（全部自证，不需要信号源）：

| 检查 | 方法 | 结果 |
| --- | --- | --- |
| **绝对频率** | 10 kHz 跨度下对 5 kHz 栅格上的广播载波 | 9.61999 / 11.67999 MHz，**偏差 −6 Hz（0.5 桶）** |
| **跨跨度一致** | 同一批载波在 50/100/500 kHz 换算 | 最大偏差 **0.44 / 0.35 kHz** |
| **跨度与宽度** | pan 完整状态（回读） | `x_pixels=850 y_pixels=256 bandwidth=0.100000`，与请求一致 |
| **分段拼接** | 接缝处相邻差 vs 全帧 | **0–1 UI** vs 中位 0.8–1.0 ⇒ 无错位 |
| **载波宽度** | −6 dB 占用带宽 | 0.24 kHz（4 桶）单峰，非抹痕 |
| **dBm 标定** | 安静频点 S 表(2.4 kHz) − 10log10(2400/bin) | 10 kHz 跨度 **−0.7…+2.1 dB**；100/500 kHz 读低 5–6 dB（S 表自身在低电平处夹顶：两点读数同为 −93.4 dBm，而每桶噪底差 10 dB） |
| **噪底随跨度** | 10k → 100k → 500k 每桶电平 | 100k→500k **+6.1 dB**（理论 +7.0）；10k→100k **+5.3 dB**（理论 +10，电台侧加窗/最短 FFT 长度所致，不是我们的算术） |

顺带补齐一件从未被看见的事：`session._handshake()` 在 `ensure_pan()`**之前**订阅，所以我们从来
没收到过自己 pan 的**完整状态**（只有增量 delta）—— 现在连上后重订阅一次
（`_refresh_object_status()`），`x_pixels / y_pixels / bandwidth / 孔径 / ant_list` 都是电台的话。

- 守卫：`test_a_segmented_frame_lands_at_its_start_bin`（670+180 按 start_bin 落位）、
  `SegmentHoleTests`（零终止符插值、长洞与贴边规则）
- 本地 4180 用例全绿

热修段 `requires 1.28.79`，2 个文件（`backends/flex/engine.py`、`backends/flex/vita.py`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.80.tar.gz`，24,167,980 字节，SHA-256 `416c7eb502936a807795bea0e673c7cd9240109975f322e64fba7a6589d0096c`
- **热修**：`mrrc-modern-patch-1.28.80.tar.gz`，23,956 字节，SHA-256 `38663430c8d07f2a1ae296361874fa14948753c85e5d523956d691cbbfcbe5a9`，`requires: 1.28.79`
- 文档：`docs/flexradio-architecture.md` §3.4b（载荷结构 + 标定自证表）

## [镜像线 v1.28.79 · FP66] — 2026-11-16 — 手机远程听音卡顿：RX 音频循环的节拍与积压

操作员报「远程手机访问声音有些卡顿」。在盒子侧量出来的是一条**结构性**缺陷，不是网络、
也不是算力（CPU 26%、负载 0.3/核）：

| 事实 | 数值 |
| --- | --- |
| 单元产出 | 100 body/s → **50 个 20 ms 块/秒** |
| 客户端实收（经公网入口） | **37.9 帧/秒**，中位间隔 34.9 ms，30 秒内 100 次 >45 ms 的空洞 |
| 循环周期 | `work + sleep(20ms)`（work 含 `await` 的 WebSocket 写）→ 实测 **26.3 ms** |
| 后果 | 每秒产出 50、送出 38 → **24% 音频被丢**，且是成块丢（听感为断续） |

两处成因一起修：

- **节拍按墙钟**：尾部 `sleep(interval)` 改成 `sleep(interval - 已用时)`。原来是「干完活再
  固定睡 20 ms」，于是周期 = work + 20 ms，永远比实时慢；work 越大越慢。
- **每 tick 追平积压**：新增 `_drain_rx_chunks`（上限 4 块 ≈ 80 ms，与声卡路径
  `read_rx_chunk` 早已写明的 4 块契约一致）。网络适配器（SCU-LAN10 / G7250）的
  `read_rx_chunk` 一次只给一块、**且读时把队列裁到 5 块**，所以「一 tick 一块」在
  循环变慢时直接把积压扔掉。合并下发是安全的：Opus、录音、FT8 tap、本地喇叭
  都是字节流，各自会重新分块。

守卫 `tests/test_audio_rx_pacing.py`：追平上限不得超过 100 ms（否则等于又加一层延迟）、
循环不得回退成固定尾部 sleep、必须经由 `_drain_rx_chunks` 读取。

## [镜像线 v1.28.78 · FP65] — 2026-11-16 — SCU-LAN10 真机：有瀑布没声音（启动期死锁）

FTDX101MP + SCU-LAN10 的第一次真机（BG7ZHS）暴露出的缺陷，**全部是静默的**——没有一条
能靠日志看出来，只能靠计数器与自行订阅去证。

### 音频

- **没有声音的真因是启动期死锁，不是编解码。** `server.py` 把 `audio.start_rx` 丢进工作线程，
  随后**在事件循环线程上**阻塞等它（这段是给「open 会慢」的声卡写的）；而网络音频适配器的
  `start_rx` 在会话尚未连上时会 `run_coroutine_threadsafe(...).result()` 去等**同一个循环**。
  两边互等 8 秒 → `Audio RX init timed out (8s)` → `_audio_ok=False` → `_audio_rx_loop`
  **从未被创建**。现场表现：瀑布正常、CAT 正常、`/api/health` 的 `audio_available: true`，
  而 `audio_rx` 上行 0 字节、`/api/audio/levels` 的 `rx.samples` 为 0、订阅 `/WSaudioRX` 六秒 0 帧。
- 修：`ScuLanAudioHandler.start_rx` 与 `IcomNetAudioHandler.start_rx` 只把「确保会话起来」
  发出去就返回（`_ensure_session()`），**永不等循环**，也不再因等待失败把 `_rx_running` 打回
  False；`ScuLanClient.start()` 加 `_starting` 闩（CAT 与音频适配器在同一启动里各调一次，
  第一次要 `await` 四次 `create_datagram_endpoint` 之后才有 `_tasks` 可见，只看任务表的第二个
  调用会绑第二套 socket 并覆盖 `_sockets`）；`server.py` 改成
  `await asyncio.wait_for(asyncio.wrap_future(_audio_fut), 8)`，循环不再被阻塞。
- 修完后同一台机器实测：Opus 帧连续输出，`RX audio broadcast active: Opus, 1 clients, peak=9.7%`。

### SCU-LAN10 会话

- **序号计数器属于「发送端口」，不属于报头 `b2` 里的通道号**（`b2` 指的是正在被配置的**下一个**
  通道）。两条走 CTRL 的 setup 包因此吃掉了 CAT/AUDIO/SCOPE 的 `seq 1`，三个 port-init 以
  `seq 2` 发出被单位静默丢弃；而 CTRL 上的 auth 与 keepalive ack 让链路一直「活着」——
  盒子报「已连接、reconnects: 0」，电台一条数据都没给（`cat_frames`/`scope_packets`/
  `audio_packets` 全 0，瀑布 6 分钟只发出 1 帧）。修：按发送端口计数，post-auth CTRL 从 `07`
  继续，每个 data 端口的第一包（port-init）就是该端口的 `01`。
- **方向位**：单位发出的每个报文都置 `0x80`，所以数据是 `MSG_ACK_DATA`(0x87) 而不是客户端的
  `MSG_DATA`(0x07)。`_dispatch` 用 `!= MSG_DATA` 判定，把每一条 CAT 回帧、每个音频体、
  每一幅扫描都送进 `_on_ack` 丢掉；而未识别的 ack 只写一行 DEBUG —— 日志里一个字都没有。
- 真机实测（同一台 FTDX101MP）：`ID0682;`、CAT 往返中位 **9 ms**、频谱 **25.0/s**（4096 B，
  边界标记 bin 1700）、音频 **100.0/s**（640 B = 160 立体声帧 = 16 kHz 10 ms）、`malformed 0`。

### 仍未修（本包不含）

- **频谱频率轴**：设计记录 §15 记录了逐字节证据 —— 每个 850 字节槽是「610 bin 真实扫描 +
  240 bin 补白（逐字节副本）」，两个槽是 MAIN/SUB，边界标记在 1700；实测 256.4 Hz/bin
  （VFO +10k → 39 bin、+20k → 78 bin），而调准在强台上的载频稳定落在 bin 268 而非中心 425。
  修它需要一次「屏幕对照」定案真实 bin 宽与中心，**没有把未闭合的推断写进轴**。

### 守卫

- `tests/test_scu_lan_scope_audio.py::StartupDeadlockTests`（含照 lifespan 形状复现的死锁、
  以及「第二次 start 不得绑第二套 socket」）、逐端口序号、方向位路由；本地 4170 用例全绿。

热修段 `requires 1.28.77`，4 个文件（`backends/yaesu/scu_lan/{client,audio}.py`、
`backends/icom_net/audio.py`、`server.py`）。

## [镜像线 v1.28.77 · FP64] — 2026-11-16 — 文档与网站同步：FlexRadio 对象模型

把 2026-11-16 真机上量到的每条结论写进文档与网站（不改代码）：

- **新增** `docs/flexradio-architecture.md`：radio → SCU → panadapter → slice → stream
  的对象层次、命令语法与三种"假成功"、状态按对象 id 分槽的必要性、天线作用域、
  孔径归属，以及 **用 S 表交叉校验频谱标定** 的方法（实测 −122.5 vs −122.7 dBm）。
- **修正** `docs/flexradio-antenna-protocol.md` 里那条错误结论：原文把 `ant=` 当成唯一
  的问题，实际上 **`slice s <n>`（少 `set`）本身就是假命令**，被静默接受且不执行；
  全篇命令形式统一为 `slice set <n> k=v`。
- **SDD**：`SDD/08` 新增 **AD-037**（FlexRadio 的对象归属：pan 跟着 slice 走、状态按对象 id
  分槽、孔径回读、字节域 0..255、设置写进 systemd 真正读的文件），并修正 AD-036 里
  `slice s` 的写法与后果；`SDD/14` 同步一行；网站 `sdd.html` / `zh/sdd.html` 加 AD-037 标签。
- **网站** `website/flex.html`：新增「1.1 它其实是一台有对象数据库的电台」（SCU / pan / slice /
  stream 四者的归属与各自踩过的坑）、能力表补「接收天线选择」、排障表补三条真机症状
  （**有声音但瀑布没信号 → 先看天线**；切了模式没反应 → 1.28.76 及之前的 `slice s`；
  重启后天线变回去 → 电台不保留 `rxant`）。
- `AGENTS.md` 把「`slice set <n>` 是唯一正确形式」提升为 flex 行的铁律。
- **站点** `website/sdd/08-architecture-decisions.html` 补上此前缺失的 AD-035/036/037（该页
  一直停在 AD-033），并连同 `flex.html`、`sdd.html`、`zh/sdd.html` 一起发布到
  <www.vlsc.net/mrrc_modern/>（逐页 scp + 线上 md5 复核）。

本地 4167 用例全绿，`release_check.py` 35 项全通过。

## [镜像线 v1.28.77 · FP64] — 2026-11-16 — 「声音有、频谱没信号」的真因：天线、pan 归属、一个拼写错误

操作员报「频谱还是看不到信号…声音都有」。这是**一串**缺陷叠加，真机上一条条量出来的：

**① `slice s <n>` —— 少三个字母，整条控制面静默失效。**
`_slice_set()` 拼的是 `slice s <n> key=value`，正确形式是 `slice set <n> …`。SmartSDR 对
**对象名不认识**的命令是"接受并忽略"，于是经这条路的一切 —— 模式、滤波、音频电平、
RF Gain、AGC-T、NB/NR/ANF、rxant/txant —— **从来没到达电台**。现场后果：操作员的
天线在 **ANT2**，而 slice 一直停在 **ANT1**（空口）上，所以"有声音"其实是失去天线后的
底噪；"LSB 声音弱"是模式根本没切过去；"AGC-T 调了没反应"同理。实测换到 ANT2 后：
S 表 −109.9 → **−91.1 dBm（+19 dB）**，瀑布噪底 36.6 → 80.1、最亮桶 45 → **235**。
测试里曾把 `slice s 0 rxant=ANT2` 钉成期望值（把 bug 钉住了），现改为 `slice set`，
并加守卫禁止再出现 `slice s`。

**② 频谱渲染的是**另一块**pan。** `_update_pan()` 不分对象地写 `bandwidth_hz` /
`pan_center_hz` / 孔径，而我们订阅的是 `sub pan all` —— 同机 SmartSDR 的 pan 状态一直在
覆盖我们的（实测 3 ms 内 −140/−50 与 −135/−40 来回跳）。更糟的是显示挂在
`display panafall create` 新建的 pan 上，而我们的 slice 还挂在**上一轮**创建的那块 pan 上：
一块没有 slice 的 pan 照样送 FFT，但那是没有射频输入的底噪（换任何天线都是 0.05 dB 的
变化）。现在：`_update_pan` 只认自己的 pan；**pan 跟着 slice 走** —— 连上先看我们的 slice
在哪块 pan 上，在那儿就地取用（`_slice_pan()`），必要时把显示搬过去。

**③ 孔径是电台的，不是我们的。** 像素→dBm 一直用"我们请求的" min/max，从不回读；电台实际
用 −135..−40（我们请求 −140/−50）。现在回读并记录（首次还打印原始 pan 状态），映射直接用
电台的量化（窗口 == 孔径 ⇒ `255 − pixel`）。同时修掉上一版引入的错误：`ypixels` 是 pan
**窗口高度**（实测回报 100，而 FFT 字节跑到 228），不是像素量程 —— 字节域恒为 0..255；
超量程的个别桶（偶见 543/888/905）钳到 255 并计数，否则会被折成假中灰。

**④ 保存的设置写进了没人读的文件。** `_config_file_path()` 找不到 `MRRC_CONFIG_FILE` 就退回
`<runtime>/mrrc_modern.env`，而盒子上 systemd 读的是 `env/mrrc.env` —— 保存成功、重启丢失
（"未验证机型的发射"开关同样中招）。现在优先用已存在的 `env/mrrc.env`。

**⑤ 电台不保留 slice 的天线。** 每次重连它把 slice 的 `rxant` 复原成默认口（现场就是空着的
ANT1）。界面上的选择现在记进 `MRRC_FLEX_RX_ANT`，`_restore_antenna()` 在连上之后重新施加。

- 守卫：`test_another_clients_pan_never_touches_our_axis_or_aperture`（别人的 pan 不得改中心/
  带宽/孔径）、`SliceCommandFormTests`（禁止 `slice s`，engine 与 backend 两侧都查）、
  边缘伪影抹平与亮度用例（FP62）、轴跟随 pan 契约（FP63）
- 本地 4167 用例全绿
- 真机验证（FLEX-6600 4.3.16.42034）：天线 ANT1→ANT2 的 S 表与瀑布同时跳变；重启后天线
  自动恢复；`pan 0x40000000` 与 slice 0 同址

热修段 `requires 1.28.76`。

### 交付

- **整包**：`mrrc-modern-src-1.28.77.tar.gz`，24,164,202 字节，SHA-256 `f43f56f9a8f41336eb7d18422d88858fbcc1eada9eeb399e5b7efa835d2c16b4`
- **热修**：`mrrc-modern-patch-1.28.77.tar.gz`，172,332 字节，SHA-256 `ed3c3ec3ec580df7be4fef6cbf8fea12f622a9c5ee57b2da8e568a580491406d`，`requires: 1.28.76`
- **架构文档**：`docs/flexradio-architecture.md`（对象模型与本次全部真机结论）

## [镜像线 v1.28.76 · FP63] — 2026-11-16 — 频谱/瀑布的横轴要跟着 pan，不能假定 VFO 在正中

操作员："你的频谱和瀑布图是不是也得跟着 Pan 来啊？" —— **是，而前端一直假定 VFO 居中。**

`static/ft710_ui.js` 里写着这个假设（它本来是为 FT-710 的 `EX040200` CENTER 模式写的）：

```js
// the server always runs CENTER mode (EX040200), so the VFO frequency is the
// scope centre … no dependency on the scope frame's scope_start_freq
const vfoX = w / 2;          // ← 红线永远画在正中
const f = vfoFreq - spanHz/2 + x/rect.width*spanHz;   // ← 点击按 VFO 居中换算
```

**FlexRadio 的 panadapter 是电台侧的独立对象**，三种情况都会让它不在 VFO 中心：
① 点瀑布里的信号时 `autopan=0`（刻意的：不把瀑布拖走）；② 另一个客户端移动 pan；
③ 电台把请求的带宽夹住。此时刻度、VFO 红线、点击调谐**全部整条错位** —— 声音在这里、
画面在那儿。

改法：前端统一到一个 `_scopeAxis()`，**能力位 `scope_axis_from_pan` 为真且
`scope_start_freq > 0` 时以 pan 的实际起点为准**，否则退回"VFO 居中"（FT-710/IC-7300
行为一字不变）。四处一起改：刻度网格、VFO 红线（`axis.vfoRatio * w`，不再是 `w/2`）、
点击调谐（`axis.leftEdge + x/宽 * span`）、`renderScopeSettings` 里重建刻度。

服务端也顺手修一处：`scope_start_freq` 原来用**我们请求的跨度**算，改用**电台回报的
带宽**（`engine.bandwidth_hz`，由 `display pan` 的 `bandwidth=` 回填）—— 被夹住时轴才不歪。

- 守卫：`ScopeAxisContractTests`（JS 必须用 `_scopeAxis`/`scope_axis_from_pan`、红线不得再是
  `w / 2`、点击必须走同一套轴；能力位默认 False、flex 为 True）、
  `test_the_axis_uses_the_radios_reported_bandwidth`（要 100 kHz、电台给 50 kHz → 起点 −25 kHz）
- `ft710_ui.js?v=48` / `sw.js CACHE=mrrc-v66` 与内容哈希 pin 一并对齐
- 本地 4163 用例全绿

热修段 `requires 1.28.75`，4 个文件（`backends/base.py`、`backends/flex/{backend,scope}.py`、
`static/{index.html,ft710_ui.js,sw.js}`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.76.tar.gz`，24,158,855 字节，SHA-256 `50d047c75ee99e8adf6c23401c3e7fe6fb3a0e8b030f3a415eb4b47ac4e4e865`
- **热修**：`mrrc-modern-patch-1.28.76.tar.gz`，57,843 字节，SHA-256 `fef0d80b9ce4f23423ae77d7f15b646184cbf3ff63458945be1dd167e8b45745`，`requires: 1.28.75`
- 升级后**刷新一次页面**（`ft710_ui.js?v=48` / `sw.js` → `mrrc-v66`）

## [镜像线 v1.28.75 · FP62] — 2026-11-16 — 噪底再提亮一档 + 抹平两端的假信号

操作员问："是不是两侧首尾假的强度太高，把实际的压制住了？"

**一半对**：那是**假信号**，但渲染上并不存在"压制"——前端没有逐帧归一化，瀑布字节直接查
颜色。真正的黑是窗口给的：FP61 之后实测每个 FFT 桶的噪底 ≈ **−125 dBm**（100 kHz 跨度、
118 Hz/桶），在 −130..−50 的窗口里只落到 **UI 15/255**。

**"两端是假的"这条被证伪到确凿**：在 7.074 / 9.850 / 14.270 MHz 三个完全不同频点上，
亮桶的**位置与数值一字不差**（bin 5–10 = 105/148/192/237/255/91，bin 18–23 =
253/255/236/208/180/151）——真实信号不可能这样。同时帧是活的（帧间平均差 ≈1、换跨度
几何跟着变），所以不是冻结。

两处改动：

1. **亮度再提一档**：`UI_MIN..UI_MAX` 从 −130..−50 改到 **−140..−60**（80 dB 不变，
   整体下移 10 dB）。实测噪底 −125 → **UI 48**（19%，可见的草）；S9(−73) → **UI 214**；
   只有强于 −60 dBm 才削顶。pan 孔径同步 −140..−50，保证 UI 窗口不越界。
2. **抹平两端伪影**：每帧首 26 / 尾 12 个桶替换为**帧内部的中位数**（不是填黑，所以
   不会挖出一个黑洞），常量 `FFT_EDGE_HEAD_BINS`/`FFT_EDGE_TAIL_BINS` 记着实测依据。
   SmartSDR 也是把这段藏起来的。

- 守卫：`test_the_radios_edge_artifacts_are_flattened`（被抹平的头部必须等于内部中位，
  且不再出现 255 的"幽灵"）、亮度用例改成钉 **40–90**（噪底可见）与 S9 ≥ 150；
  e2e/映射用例把有辨识度的桶挪到中段（0–25 已被引擎接管）
- 本地 4160 用例全绿

热修段 `requires 1.28.74`，2 个文件（`backends/flex/vita.py`、`backends/flex/engine.py`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.75.tar.gz`，24,157,443 字节，SHA-256 `4b37af8b2085db1faa44cd2c7f237f07b0c834b282a8e4d40fb97d394d134411`
- **热修**：`mrrc-modern-patch-1.28.75.tar.gz`，18,723 字节，SHA-256 `150e2ac3e27b0811a1c2bf557cbe3c8092a1fe7e462b923d9f0a8f8481771ea5`，`requires: 1.28.74`
- 纯后端，升级后下一次连接即用新窗口

## [镜像线 v1.28.74 · FP61] — 2026-11-16 — 频谱终于看得见了：亮度窗口把噪底压成了黑

问「频率和频谱对上了吗」。**对上了** —— 实测四个频点（7.074 / 9.850 / 14.270 / 15.800 MHz），
`scope_start_freq + span/2 − vfo_a_freq` 全是 **+0 Hz**（FP59 的 `ensure_pan_covers_vfo()` 生效）。

但瀑布看着还是空的，量下去是**亮度窗口**的问题：

| | 改前 | 改后 |
| --- | --- | --- |
| pan 孔径 `min_dbm..max_dbm` | −120 … **0** dBm（120 dB） | −130 … **−40** dBm（90 dB） |
| 浏览器字节窗口 `UI_MIN..UI_MAX` | −120 … **0** dBm | −130 … **−50** dBm（80 dB） |
| 实测噪底 ≈ −118.6 dBm/桶（100 kHz 跨度）落到 | **UI 1–3 / 255**（黑） | **UI ≈ 35**（可见的噪底草） |
| S9（−73 dBm） | **0**（黑） | **UI ≈ 182** |

关键认识：**决定亮度的是 UI 那一侧的窗口**，pan 孔径只决定电台内部的量化。旧代码把最上面
40 dB 让给了永远不会出现的信号（0 dBm），于是一条接得好、正在出声的 HF 天线画出来是纯黑。
另一条 `255 − pixel` 的"一次减法"捷径只在两个窗口重合时成立，现在两者不同了，映射老老实实
走 dBm（每帧 850 个浮点，可以忽略）。顺带在文档里记下：`pixels_to_ui` 不再等价于
`255 − pixel`，别再拿它当契约。

- 守卫：`test_the_browser_byte_follows_the_ui_window_not_the_aperture`（噪底必须在 25–60、
  S9 ≥ 150、顶/底照样裁切）、引擎侧改成钉"中间是灰的、两端才裁切"，
  不再钉那个已失效的减法恒等式
- 本地 4159 用例全绿

热修段 `requires 1.28.73`，1 个文件（`backends/flex/vita.py`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.74.tar.gz`，24,156,656 字节，SHA-256 `1738693e094d31232f619a36290a757d9398f6f542d03a5ab32c4aa4e667acd3`
- **热修**：`mrrc-modern-patch-1.28.74.tar.gz`，**6,316 字节**，SHA-256 `6ae677909eacb1bf031dc44299e43f57468612dd2261166bc915a7a8310c3c44`，`requires: 1.28.73`
- 纯后端常量，刷新与否都能生效（下次连接即用新窗口）

## [镜像线 v1.28.73 · FP60] — 2026-11-16 — LSB 信号弱：把 AGC-T 交出来（并记下 rfgain 量程未证）

操作员：**LSB 下信号也很弱**，AM 同理。查下来不是带宽、不是天线 —— 是**接收增益链**，
而这几根旋钮我们一个都没给：

| 旋钮 | 电台字段 | 我们之前 |
| --- | --- | --- |
| RF 预放/RF 增益 | `rfgain`（SCU×天线） | 不解析、`set_rf_gain()` 直接 `return False` |
| AGC 速度 | `agc_mode` | 有（`set_agc`） |
| **AGC-T** | `agc_threshold`（0–100） | **根本没有** |

厂商的调法是三步，而且顺序不能换：**先设 RF 预放 → 再定 AGC 速度 → 最后调 AGC-T**；
AGC-T 是"**能施加的最大增益**"，调法是从**最右往回收**，收到频段噪底刚开始变小为止
（FlexRadio《How Does the AGC Function in SmartSDR》）。AGC-T 太低 = 弱信号永远弱。

这一版：引擎解析 `rfgain` / `agc_threshold` / `agc_mode` / `agc_threshold_mode` 并广播，
`RadioState` 新增 `rf_gain_raw` 与 `agc_threshold`，服务端新增 WS 命令 `agc_threshold`，
「电台参数」里新增**接收增益**分区（AGC-T 滑块 + 那条调法提示）。后端
`set_agc_threshold()` 发 `slice s <n> agc_threshold=<v> agc_threshold_mode=manual`。

**单独记一笔 `rfgain`**：后端已实现 `slice s <n> rfgain=<v>`，但**量程未证** —— 真机上
`rfgain=99` 被拒（`0x50000031 RF Gain out of range (0.00000)`），而现场串口后端那套
0–255/百分比语义套上来必然撒谎，所以 `has_rf_gain` 仍为 `False`（不显示那个滑块），
等拿到电台真实的上下限（SmartSDR 的 ANT→RF Gain 滑条量程）再开。

- 守卫：`test_receive_gain_controls_map_to_the_radio_fields`（rfgain 与 AGC-T 的命令形状、
  0–100 夹紧）、能力位仍断言 `has_rf_gain is False`
- `ft710_ui.js?v=47` / `sw.js CACHE=mrrc-v65` 与内容哈希 pin 一并对齐
- 本地 4160 用例全绿

热修段 `requires 1.28.72`，8 个文件（`server.py`、`radio_state.py`、`backends/base.py`、
`backends/flex/{engine,backend}.py`、`static/{index.html,ft710_ui.js,sw.js}`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.73.tar.gz`，24,156,231 字节，SHA-256 `783debaf9fbeeb08bfe1c1c368047d366686c0c2858c22bcd32b6111927a74ac`
- **热修**：`mrrc-modern-patch-1.28.73.tar.gz`，205,762 字节，SHA-256 `3103699317c3985b9cff07448d3f668792a77f9bd5ccf208bc548fa9162c136e`，`requires: 1.28.72`
- 升级后**刷新一次页面**（`ft710_ui.js?v=47` / `sw.js` → `mrrc-v65`），然后 ☰ → 电台参数 → **接收增益 → AGC-T**

## [镜像线 v1.28.72 · FP59] — 2026-11-16 — 有声音、瀑布却在另一条带：panadapter 没有跟着 VFO

操作员把天线切到 ANT2 之后**有声音了，但瀑布和频谱一片空**。实测：

```
vfo_a_freq      = 15.800 MHz（LSB, ANT2）
scope_start_freq= 14.050 MHz   (span 200 kHz ⇒ pan 中心 14.15 MHz)
```

**瀑布和正在听的频率差 1.65 MHz** —— 不是没信号，是**看的是另一条带**。

根因是 `set_frequency()` 里的 `slice t <n> <MHz> autopan=0`：这个标志本来是为了
「点瀑布里的信号时别把瀑布拖走」（对，保留），但它同时让**跨段调谐、记忆信道回放、
直接输入频率之后，panadapter 留在旧频段**。其它后端都是"瀑布以 VFO 为中心"，只有 flex
会这样分叉，所以症状看起来像"射频坏了"。

修法：新增 `ensure_pan_covers_vfo()` —— **VFO 在视窗内（±0.45×跨度）就什么都不做**
（点视窗内仍然不拖），**越界才 `display pan set <pan> center=<MHz>`** 把它拉回来；
`set_frequency()`、连接成功之后、改跨度之后三处都调用。

- 守卫：`test_tuning_inside_the_span_does_not_drag_the_panadapter`（窗内：只有
  `slice t … autopan=0`，不发 pan 命令）、
  `test_tuning_outside_the_span_recentres_the_panadapter`（窗外：必须发
  `display pan set <pan> center=…` 并把 `pan_center_hz` 更新）
- 顺带的实测结论（记进 `docs/flexradio-antenna-protocol.md` §6）：六个天线口的
  S 表差 **≤1 dB**、音频域噪底一样（`RX tap level rms≈690/32768`）—— 在**天线没接到**
  那个口时就是这种读数，"换天线没变化"要先怀疑射频侧再接软件。
- 本地 4159 用例全绿

热修段 `requires 1.28.71`，1 个文件（`backends/flex/backend.py`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.72.tar.gz`，24,154,679 字节，SHA-256 `33f3c24995d7b8b883b854a84a7d8df53c14e15efffb39b7a765ae24d109523a`
- **热修**：`mrrc-modern-patch-1.28.72.tar.gz`，**10,032 字节**，SHA-256 `cdd20bd8f0de69078cdc4f30aa01d8316828d05aecf13f99d9fe220c694013fa`，`requires: 1.28.71`
- 纯后端改动，前端没有变化（不用刷缓存）；升级后第一次调谐就会把 pan 拉回 VFO

## [镜像线 v1.28.71 · FP58] — 2026-11-16 — 天线搬进「电台参数」，并修掉让"切了没反应"的三个真凶

FP57 把 `rxant` 做通了，但操作员反馈「切了也没变化」。查下去是**三处叠加**，不是一处：

**① S 表读的是别人的**（直接原因）

`meter N.src=SLC#N.num=<slice 号>#N.nam=LEVEL` —— **每条 slice 一张 S 表**。本机四条 slice
分别 −109.7 / −112.8 / −110.4 / −109.9 dBm，而 `s_meter_dbm()` 取的是**第一条**
（= 别人的 slice）。于是改自己的天线，界面上的表一动不动。现在按 `own_slice` 取自己那张，
取不到才退回"任意一张"（老固件只有一条的情形）。

**② panadapter 与 slice 从不回收**，重连一次漏一个

`stop()` 只断 TCP，不还 `display panafall create` 建出来的东西。客户端断开后电台**不保证**
回收：现场崩溃重启 98 次之后，`available_panadapters=0`、`available_slices=0`，
下一条连接连 pan 都建不出来（`0x50000009`）。现在 `stop()` 先 `slice remove`（**只删
`client_handle` 是我们的**）再 `display panafall remove`。

**③ 没有 panadapter 时"半连接"继续跑**

拿不到 pan 就等于没有频谱，而 `_slice_id()` 会退回 `min(slices)` —— 别人的 slice。现在
`_connect_once()` 在 `ensure_pan()` 失败时**明确失败**（日志点名 `0x50000009` 与"槽位被占"），
不去驱动别人的东西。

**功能侧：天线设置搬进「电台参数」**（主面板那个循环键撤掉了）

按手册的正确模型分组：**接收天线按 Panadapter**（同一块瀑布上的 slice 共用，改一条等于
改整块），**发射天线按 slice**。面板列出每块 pan 及其 slice（频率/模式/是否在解调/是不是
本机），本机那块可改，别的客户端只读。候选全部来自电台自己报的 `ant_list` / `tx_ant_list`。
新增状态 `RadioState.antennas`（`{"rx":[…], "tx":[…], "pans":[…]}`, 由
`engine.antennas_snapshot()` 产出、变化才广播）与 WS 命令 `tx_antenna`。

- 守卫：`ReleaseResourcesTests`（2 条：删自己的、不删别人的）、`EnsurePanTests` 增 1 条
  （无 pan 不半连接）、引擎快照 2 条（按 pan 分组、变化才广播）、后端 TX 天线 1 条、
  `RadioState.antennas` 往返 1 条；`ft710_ui.js?v=46` / `sw.js CACHE=mrrc-v64` 与
  内容哈希 pin 一并对齐
- 真机事实（写入 `docs/flexradio-antenna-protocol.md`）：`licensed_clients=2`，
  两个 GUI 席位占满时第三条连接**只拿到 prologue**、不再推送任何状态
- 本地 4158 用例全绿

热修段 `requires 1.28.70`，8 个文件（`server.py`、`radio_state.py`、`backends/base.py`、
`backends/flex/{engine,backend}.py`、`static/{index.html,ft710_ui.js,sw.js}`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.71.tar.gz`，24,153,942 字节，SHA-256 `09beaaa577ae74bb7f525e2eb9903d6cac01e6a037c2b4f10610e6813e58b787`
- **热修**：`mrrc-modern-patch-1.28.71.tar.gz`，203,012 字节，SHA-256 `9a66a047d46ee9feeef7339d91711118cf14b932b65d7a509adc57c9efdca871`，`requires: 1.28.70`
- 升级后**刷新一次页面**（`ft710_ui.js?v=46` / `sw.js` → `mrrc-v64`），否则浏览器会继续跑没有天线面板的旧 JS

## [镜像线 v1.28.70 · FP57] — 2026-11-16 — 天线选择（FlexRadio 的 rxant）＋「应用到底在操作哪条 slice」

现场那句话是「增加天线选择…否则没信号啊」。查下去发现是**两个**缺陷叠在一起。

**① 天线选择：字段名一直是错的，而且 UI 里根本没有控件**

真机（FLEX-6600 v4.3.16）的 `slice <n>` 状态里，决定收不收得到信号的是 **`rxant`**，
可选值由电台自己报在 **`ant_list`** 里：

```
slice 2 ... rxant=XVTA pan=0x40000002 active=1
          ant_list=ANT1,ANT2,RX_A,RX_B,XVTA,XVTB
          tx_ant_list=ANT1,ANT2,XVTA,XVTB
```

而旧代码发的是 **`ant=ANT1`** —— 这个固件**没有 `ant` 这个键**，命令被接受、什么都没改。
于是 slice 停在出厂/上一个客户端留下的接口上（现场两条 slice 的 `rxant` 是 **`XVTA`**，
那是变频器输入，没接变频器），盒子显示瀑布、频率也对，就是一个信号都没有。
逐口实测（7.245 LSB，切 `rxant` 后等 3 s 读 S 表）：

| ANT1 | ANT2 | RX_A | RX_B | XVTA | XVTB |
| --- | --- | --- | --- | --- | --- |
| −101.2 | −101.6 | −110.5 | −111.4 | −111.1 | −110.9 dBm |

—— 前两个是接了天线的，其余是空口（差 9–10 dB）。

现在：`slice set <n> rxant=<名字>`；名字与候选**全部来自电台**（`ant_list`），不硬编码；
UI 在 DSP 按键行多一个 `ANT` 键（点一下换下一个口，标签就是电台的叫法），
`antenna_list` 为空时**整个键不出现** —— 所以 FT-710 这类没有名字型选择的机型看不到它。
`RadioState` 新增 `antenna_name` / `antenna_list`，服务端 `antenna` 命令同时接受
整数（旧的串口语义）与名字（新）。

**② 顺带挖出来的根因：应用根本没有自己的 slice**

引擎**从不创建 slice**，`own_slice` 只能靠「某条 slice 带着我们的 `client_handle`」撞上。
真机上撞不上（slice 是另一个客户端建的），`_slice_id()` 于是回退到 `min(slices)` ——
**别人的 slice**：调频率写到别人的 slice 上、天线选择会切别人的接口、自己创建的
panadapter 显示的是没人听的频段。这台盒子上就是这样：应用起来、瀑布在跑、**没有信号**。

`ensure_slice()` 现在按可靠程度依次认领：① 带我们 handle 的 slice；② 我们自己
panadapter 上**正在解调**（`active=1`）的 slice；③ 自己 pan 上的任意一条（并 `active=1`）；
④ 都没有就 `slice create pan=<pan>`。`ensure_pan()` 同时补了一个洞：`display panafall create`
被拒（pan 槽位被别的客户端占满）时，旧代码把**错误回执里的数字**当成 pan id ——
实测拿到 `0x40000000`，也就是别人的 panadapter，之后每条 `display pan set` 都在动别人的瀑布。
现在拒了就去看 `display pan` 状态里带我们 handle 的那块，没有就**点名失败**并说明原因。

- 守卫：`EnsurePanTests`（3 条）、`EnsureSliceTests`（4 条）、`AntennaSelectionTests`（5 条）、
  引擎状态解析 2 条、`RadioState` 天线字段往返 1 条；`ft710_ui.js`/`index.html`/`sw.js`
  的缓存版本与内容哈希 pin 一并对齐（`CACHED_ASSETS` 是内容哈希，不是字面量）
- 真机复核：`ensure_pan` 建出 `0x40000003`、`ensure_slice` 在它上面建 slice 3 并认领
  （`mine=True`），六个接口逐个切换电台逐一回报正确，S 表如上表
- 本地 4150 用例全绿

热修段 `requires 1.28.69`，8 个文件（`server.py`、`radio_state.py`、`backends/base.py`、
`backends/flex/{engine,backend}.py`、`static/{index.html,ft710_ui.js,sw.js}`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.70.tar.gz`，24,150,415 字节，SHA-256 `2be670c0addbdb480c59f024ecf7f9da00d019fac7864065826b6471401bce91`
- **热修**：`mrrc-modern-patch-1.28.70.tar.gz`，199,781 字节，SHA-256 `657e9628352ddcc29b120b8ba7f278148626a1c2aa2a1cedc21ef31a4ee17856`，
  `requires: 1.28.69` —— 含 8 个文件与两个戳（静态资源的 `?v=` 一并 bump，`sw.js` 的 `CACHE` 到 `mrrc-v63`，否则浏览器会继续跑旧 UI）

## [镜像线 v1.28.69 · FP56] — 2026-11-16 — FP55 装上之后现场又跑出来的两处

FP55 热修在 `ba1rb` 那台盒子上按 md5 逐一对上了（5 个文件与仓库 HEAD 完全一致），
服务 `running`、`NRestarts` 停在 99、`sock_sendto`/`_cancel_polls` 归零、启动行
`Radio model: flex, network host: 192.168.124.16`、浏览器四路 WebSocket 全在跑
（`spectrum frames high=4239`、`audio_rx 2.89 MB`）。**跑起来之后**又暴露出两处：

**① `RadioState.mode` 在 flex 下是字符串，把整次状态广播打死**

```
ValueError: Unknown format code 'X' for object of type 'str'
  radio_state.py:393 in to_dirty_dict → to_dict(include_derived=True) → mode_name
  → f"M{self.mode:X}"
  server.py:1446 in _broadcast_state
```

`mode` 在 CAT 后端是数字索引（1=LSB…），而 flex 引擎把**电台自己的**名字
（`USB`/`CW`）推给 `_on_cat_broadcast` → `radio.update(mode="USB")`。`mode_name` 的
兜底 f-string 于是在**每一次**脏字段广播里炸，8 分钟里丢了 3 次状态推送（页面上表现为
某个字段停在旧值）。`mode` 的类型现在如实标注 `int | str`，`mode_name` 对字符串原样
返回、对未知数字仍给 `Mn`、对 `None` 给 `UNKNOWN`，任何形态都不再抛异常 —— 一个派生属性
能抛异常就等于"广播随时可能丢"，这个面必须封死。

**② flex 的 RX 音频消费占空比恰好 100%，常驻半秒积压**

`read_rx_chunk()` 每次只返回**一块** 20 ms，而电台每秒推 1 秒音频、引擎队列上限也是 1 秒。
没有余量的后果在真机上很具体：FT8 的 RX tap 每 3 秒把时间轴重锚一次（`+0.50 s`，
一分钟 20 条告警），浏览器那路则一直背着约 0.5 s 的积压（漂移探针 `drift=+0.09s → +0.33s`
一路上浮）。现在一次读把队列**全部**取空、按整 20 ms 块交付：Opus 编码器本来就自带
帧累加器（任意块长都行），录音与 tap 也都是流式的，所以对谁都没有副作用。

- 守卫：`tests/test_radio_state.py::test_mode_name_survives_a_network_backends_mode_string`
  （字符串 / 空串 / `None` / 未知数字，以及**序列化**这条会抛的路径）、
  `tests/test_flex_audio.py` 两条（一次读必须取空、不足一块的尾巴要留到下一次）
- 本地 4135 用例全绿

热修段 `requires 1.28.68`，2 个文件（`radio_state.py`、`backends/flex/audio.py`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.69.tar.gz`，24,146,006 字节，SHA-256 `5ea55f60459bac19185dbf74ba7d9ea4b218eaf2ff9aa536e17d289b14cf85c8`
- **热修**：`mrrc-modern-patch-1.28.69.tar.gz`，**9,953 字节**（整包的 1/2426），SHA-256 `2a38f36e3d6551902c0eb1cbdf4abd7f54f41ee1aa2c380bd79b7739e72cf447`，
  `requires: 1.28.68` —— 含 `radio_state.py`、`backends/flex/audio.py` 与两个戳
- 现场那台（1.28.68 · FP55）在更新卡上看到的就是这条 10 KB 的热修

## [镜像线 v1.28.68 · FP55] — 2026-11-16 — FlexRadio 首次上真机：五处，第一处是盒子起不来

现场：盒子 `ba1rb`（W103D，1.28.67）在连接设置里切到 FlexRadio 之后**启动即崩** ——
`NRestarts` 从 36 一路涨到 98，每 ~5 s 一次，整个 Web 界面拿不到。电台是 **FLEX-6600**
（`1618-1546-6600-4131`，固件 4.3.16.42034，protocol 1.4.0.0），`192.168.124.16`，
ATU 在手；现场同时开着 SmartSDR-Win（这个「共存」状态正是第四处的成因）。

**① uvloop 没有 `loop.sock_sendto` / `sock_recvfrom`**

uvloop 的 loop 类**挂着**这两个名字（`hasattr` 为真），只在 await 时抛 `NotImplementedError`；
而产品跑在 uvicorn 的 `loop="auto"` 上（`uvicorn[standard]` 在 Linux/macOS 会装 uvloop），
Flex 的 159 个用例却全跑在 `IsolatedAsyncioTestCase` 的默认 selector loop 上。三个调用点
同时中招：UDP 端口登记、TX 节拍器、发现（后者还要源地址，而 uvloop 唯一实现的
`sock_recv` 恰好丢掉地址）。盒子实测能力边界：`sock_sendto`/`sock_recvfrom` 均
`NotImplementedError`；未连接 socket 的 `sock_recv`、`create_datagram_endpoint(sock=…)` 正常。

改法：登记与 TX 用**裸** `socket.sendto()`（uvloop 无关，非阻塞 socket 上永远不阻塞），
收包继续 `loop.sock_recv`，发现改成 datagram endpoint。守卫
`tests/test_flex_uvloop_compat.py`：运行时用真 uvloop（没装 uvloop 的平台把这两个方法
打成 `NotImplementedError` 模拟）+ 一条 AST 扫描禁止生产代码再出现这两个调用点。

**② 那块 UDP socket 绝不能 `connect()` —— 电台的 VITA-49 从 4993 发出**

第一版修 ① 时顺手把 socket `connect((host, 4992))`，理由是「已连接 socket 走内核的
connected 路径，还白拿对端过滤」。真机结果：握手完美、pan 与两条流都建好、`client udpport`
也答 0，然后 **0 个包**。树外探针（不 connect）8 秒收到 3094 个包，源地址一律
`192.168.124.16:4993` —— 命令走 4992，**流从 4993 来**；已连接 socket 按对端端口过滤，
内核把包全丢了。于是：socket 保持未连接、地址每次显式传。

**③ `stream create` 的回执是裸十六进制**

`display panafall create` 回 `0x40000002,0x42000002`（带前缀、逗号分隔），而
`stream create` 回 **`4000008` / `84000000`** —— 十六进制、前导零被省掉、没有 `0x`。
`_first_int` 当十进制解析，得到 `rx_stream_id=4000008`（真值 0x04000008）：RX 音频照样能听
（电台无条件推送），但 TX 会往一个不存在的流发包。现在 6–8 位全十六进制字符的裸 token
按十六进制读（短的全数字 token 仍是十进制，slice 序号靠这条）。

**④ 必须按 stream id 过滤：`sub pan all` 收的是所有客户端的 pan**

现场 8 秒里 238 段来自我们的 `0x40000002`、**198 段来自别人的 `0x40000000`**，两路不同带宽
的段喂进同一个 850-bin 组装器就是垃圾。`_handle_packet` 现在按 `pan_id` / `rx_stream_id`
过滤，被挡下的计入 `foreign_packets`。

**⑤ `poll_scheduler` 读控制器的私有 `_cancel_polls`（12 个调用点，无条件）**

网络控制器没有这个 Event，于是每个 0.5 s 的 TX 表周期抛一次 `AttributeError` ——
5 分钟 **626 条 traceback**，正好是支持包里最没用的那种噪音。改成
`_polls_cancelled()`（没有串口锁就没有可让的东西），
`tests/test_poll_scheduler.py::ControllerWithoutPollCancelTests` 用**没有**该属性的控制器钉住。

**⑥ 启动日志对所有网络机型都印 `SUNSDR_HOST`**

于是这台盒子写着「network host: not configured」而 `MRRC_FLEX_HOST` 明明有值 ——
排障读的第一行是假的。`model_connection()` 现在带 `host_attr`/`local_bind_attr`，按机型取。

**真机验收**（树外副本跑在 8901，安装目录未动）：`/api/auth/login` →
**`/WSspectrum` 6 秒 89 帧、每帧 1701 B**（= 850 bin 的 wf1+wf2，≈14.8 fps，与请求的 15 fps 一致）→
**`/WSaudioRX` 6 秒 251 帧 / 32561 B ≈ 43.4 kbps** Opus；引擎层 8 秒 3140 包
（FFT 238 段 / 音频 1502 包 / 表 250 包），`rx=0x04000008 tx=0x84000000` 解析正确，
`foreign_packets=204`，真实 S 表 **−71.6 dBm**，`RX audio broadcast active: Opus, peak=4.1%`，
无 traceback。`MRRC_ALLOW_UNVERIFIED_TX` 全程关闭 —— 电台一次都没键控。

- 守卫：`tests/test_flex_uvloop_compat.py`（5 条）、`ControllerWithoutPollCancelTests`（2 条）、
  `test_flex_engine`（裸十六进制、外来 pan 帧）、`test_sunsdr2dx_config`（`host_attr` 契约）
- 文档：AGENTS.md 的 flex 行、`docs/flexradio-smartsdr-analysis.md` §2.2/§5、
  设计规格 §11.1（含「connect 那版被真机推翻」与「协助窗口里起第二个实例会掐掉隧道」两条教训）
- 本地 4132 用例全绿

热修段 `requires 1.28.67`，5 个文件（`server.py`、`poll_scheduler.py`、`backends/__init__.py`、
`backends/flex/session.py`、`backends/flex/engine.py`）。

### 交付

- **整包**：`mrrc-modern-src-1.28.68.tar.gz`，24,145,342 字节，SHA-256 `4d793b4f8f152335dc0e16172267c2f19715ec28686e4d95d31e94d7f2d15e28`
- **热修**：`mrrc-modern-patch-1.28.68.tar.gz`，158,509 字节（整包的 1/152），SHA-256 `9442586c327044349df7111923ea8f7ffe4e41cd04c7bd8675cb0e3cb210bc6b`，
  `requires: 1.28.67` —— 含 `server.py`、`poll_scheduler.py`、`backends/__init__.py`、`backends/flex/session.py`、`backends/flex/engine.py` 与两个戳（`version.txt`/`fixpack.txt`）
- 现场那台（1.28.67 · FP54）在更新卡上看到的就是这条 158 KB 的热修；1.28.66 及更早走整包

## [镜像线 v1.28.67 · FP54] — 2026-11-16 — 保存新机型不生效：重启定时器被一个 `AttributeError` 吃掉

现场（bundle `20261116-000702-36fa`，W103D + 1.28.66）：操作员在连接设置里先选 FlexRadio、
再改回 SunSDR2 DX，两次保存都回 `200 OK`、`env/mrrc.env` 也写对了（第二次连本机
`192.168.16.100` 都在），**但盒子一直跑着 flex**。`systemctl show` 的 `ActiveEnterTimestamp`
停在第一次保存那一次，`journalctl` 里 00:00 与 00:04 没有任何退出记录 —— 进程根本没重启。

真凶不在 `/api/setup`。`_schedule_restart()` 先做一件好事（按键中就先释放 PTT，再由 1.2 s
后的定时器 `os._exit(42)`），而那道闸门读 `cat.connected`，flex 的 `FlexController` **没有这个成员**：

```
Exception in thread Thread-2:
  File "/opt/mrrc_modern/server.py", line 5005, in _exit
    and c.connected and r.is_transmitting):
AttributeError: 'FlexController' object has no attribute 'connected'
```

异常把定时器线程打死，`os._exit()` 那一行永远走不到 —— 于是「保存成功、永不生效」，
而页面上什么也看不出来。

- `server.py::_schedule_restart`：探针改防御式、`os._exit` 放进 `finally`，**任何后端答不上来都必须照常重启**
- `backends/flex/backend.py` 补 `FlexController.connected`（委派 engine）；`/api/health` 读的是同一行，
  在 flex 下它每次回 500 —— `server.py::api_health` 改走 `_probe_attr`，缺成员或属性抛异常一律 `degraded`
- `static/modules/connection_settings.js`：主机框是两个机型共用的，从 SunSDR2 DX 切到 FlexRadio 时
  它把 SunSDR 的地址当 `MRRC_FLEX_HOST` 存了下去（现场 `SmartSDR connect to 192.168.16.200:4992
  failed — TimeoutError`，那台机器上并没有 Flex）；现在按所选机型重新取值（`resyncHost`）
- `support_bundle.py`：盒子的 systemd stdout tee 在 `<install>/logs/`，解析器只看
  `~/.local/share/MRRC-Modern/logs` —— **这个诊断包因此恰好缺了唯一写着 traceback 的文件**，
  自动摘要还写着「无崩溃痕迹」。现在两个目录都收
- 守卫：`tests/test_backend_controller_contract.py`（每个后端的 `cat` 必须答
  `connected`/`connect`/`disconnect`/`set_ptt`/`set_frequency`/`set_mode`，且 `/api/health`
  不许因缺成员 500）、`ScheduleRestartTests` 两条（缺成员 / 属性抛异常都必须退出）、
  `test_sunsdr2dx_config`（主机框按机型重取）、`test_support_bundle`（盒子双日志目录）
- 顺手：1.28.66 发版时漏跑了 `dev_tools/make_assistant_kb.py`，`assistant_kb.json` 已重新生成
  （`test_make_assistant_kb` 那两条之前是红的）

热修段 `requires 1.28.66`。flex 没连上时那条每 11 s 的 `RX capture stalled` 没有动：它的
`restart_rx()` 会清掉正在到达的音频队列（与 2026-11-13 G7250 同一类陷阱），要等真机连上验证
之后再决定怎么改。

## [镜像线 v1.28.66 · FP53] — 2026-11-15 — 连接设置里补上 FlexRadio 这一项

FP52 把后端、注册表、`/api/setup`、profile 与主机字段都送出去了，唯独**连接设置的下拉框**
里没有这一项 —— 于是操作员在界面上根本选不到 FlexRadio，只能改 env 文件或者
`mrrc-radio use flex`。后端再好，没有一个能点的入口就等于没上。

- `static/index.html`：「电台机型」下拉增加 `FlexRadio（SmartSDR，实验性；地址可留空自动发现）`
- `tests/test_backend_factory.py::ModelChooserTests`：把下拉框里的 `<option>` 与
  `known_models()` 逐一对照，并检查每项都有可读的文字。这个测试之前不存在，所以
  "注册了但选不到" 没有任何东西能发现 —— 现在它与注册表一起被钉住

热修段只含这一个静态文件，装完刷新一次页面即可（服务会重启）。

## [镜像线 v1.28.65 · FP52] — 2026-11-15 — FlexRadio（SmartSDR）成为一个可选机型

客户问「我这台 FLEX-6400 能不能用」。Flex 没有串口 CAT、也没有 USB 声卡：控制是 **TCP 4992**
的文本命令（`C<seq>|…` / `R<seq>|hex|…` / `S<handle>|…`），频谱与音频是 **VITA-49** 的 UDP 流，
发射音频电台**只收 Opus**。这跟 SunSDR2 DX 同属「盒子只吃一根网线」的形态，于是照
`backends/sunsdr/` 的架构做成原生后端。设计记录
`docs/superpowers/specs/2026-11-15-flexradio-backend-design.md`，协议证据
`docs/flexradio-smartsdr-analysis.md`。

- **一个注册键 `flex` 覆盖全族**（6300/6400/6500/6600/6700 与现行 8400/8600）：机型、序列号、
  固件来自 `info`/`radio` 状态，ATU 有无来自 `atu` 状态 —— **没有一行按型号分支**。硬编码的
  能力表只会让界面提供电台不接受的按钮（AetherSDR 就吃过"给 6400 提供第 3 个 pan"的亏）。
- `backends/flex/`：`vita`（VITA-49 头 / FFT 分片拼帧 / `0x03E3` 24 kHz 大端 float32 立体声 /
  `0x8002` 表 / **发射 Opus 包**）、`protocol`（`C/R/S`、多词对象名、`meter` 的 `#` 分隔符）、
  `session`（握手：`sub`→`client gui|program|station`→**端口登记就是那一个 0x00 UDP 字节**，
  `client udpport` 的 `0x50001000` 属预期；interlock 状态机；1/2/4/8→30 s 退避）、
  `engine`（socket 唯一所有者、RX 环、TX 10 ms 节拍器、表按 **名字** 解析、UDP 4992 发现）、
  `audio`（24 kHz 浮点立体声→单声道→半带 2×→48 kHz，TX 反向→Opus）、`scope`、`backend`。
- **频谱不建瀑布流**：1701 B 帧的 wf1/wf2 都由 `spectrum_rx1` 生成，所以只要 FFT。请求 pan 时用
  `ypixels=256 / min_dbm=-120 / max_dbm=0`，于是 UI 字节恰好等于 `255 − pixel` —— 一次减法，
  没有舍入漂移（测试逐点断言）。
- **发射默认关**（AD-019 / NFR-067）：`VERIFIED=False`，每次按键重读
  `MRRC_ALLOW_UNVERIFIED_TX`，**释放永不拦**。按键要看到 interlock 进 `TRANSMITTING`（1.5 s），
  否则自己 `xmit 0`。另有一道自证：按键 1 s 内电台自己的 `SC_MIC` 表没有能量、而我们的队列非空，
  就立即 unkey 并锁住后续按键 —— 宁可拒绝发射，也不发**静音载波**（这也是"PC 音频选成发射源"
  没做对时的第一条线索）。
- 地址可留空：盒子听 UDP 4992 的广播自己发现电台（`MRRC_FLEX_HOST` 留空＝自动发现）；
  「连接设置」与 `/api/setup` 都接受空值，占位符写着这件事。
- `_diag_flex.py`：发现 → 握手 → `info` → pan 抓帧 → RX 音频 → 表 → interlock，默认只读，
  `finally` 里删掉自己建的 pan/流并释放 PTT；`--tx-check --allow-tx` 才发 200 ms 载波。
  第一台真机到手时一条命令出证据。
- **热修通道补一处**：`box_update.stage_over` 现在把 `packaging/common/profiles/*.env` 同时装到
  `<home>/profiles/`（`mrrc-radio` 的机型切换器只在那里找），与 `linux/mrrc_update.sh` 一直
  在做的搬家对齐 —— 否则"热修里带了一个新机型"等于没带。

离线 159 项 Flex 用例全绿（含用假电台跑通 握手→pan/流→FFT→音频→48 kHz 块的端到端）。
**未上真机**：待验项 U1–U6 写在设计记录 §12（PC 音频源默认值、RX 包率、fps/带宽上限、
选配 ATU 的 `atu` 形状、音质、8400/8600 同构性），验收清单在 §11。

## [镜像线 v1.28.64 · FP51] — 2026-11-15 — SCU-LAN10 音频采样率按帧内头自适应

客户的雅司 SCU-LAN10 软件截图里，「音频质量」选的是 **PCM(48kHz)**；而我们的实现把设备率
写死成 16 kHz —— 那份逆向规范的抓包确实全是 16 kHz，但官方客户端可以要 48 kHz。把 48 kHz
当 16 kHz 送去重采样，听到的是三分之一的语速和音高，而没有人会把这种症状连到一个常量上。

- `client.py`：每帧从音频内层头（byte 4-7，LE u32）读单位声明的采样率，落在 4 kHz–192 kHz
  才采纳，变化时记一条 INFO
- `audio.py`：`adopt_rate()` 重建重采样器；声明为 48 kHz 时干脆不做转换
- `_diag_scu_lan.py`：报告里打印声明速率与每包帧数（16k / 48k 一眼能看出来）
- `docs/scu_lan.md` 新增「客户在用雅司官方软件时」一节：会话独占要二选一、端口是 base+0..+3、
  音频质量那条怎么读

SCU-LAN 的发射仍然关闭（TX 音频帧内层头未解），真机验证仍然缺。

## [镜像线 v1.28.63 · FP50] — 2026-11-15 — SCU-LAN10 的连接配置与诊断证据

FP49 上线后自查「连接设置」挖出来的三处，其中一处是 FP49 自己引入的回归：

- **引导页把 SCU-LAN 当成了 SunSDR**：`/api/setup` 按 `transport == "network"` 判分支，
  于是走 SCU-LAN10 的雅司车主在「连接设置」里保存会撞上 `sunsdr_host required`（400），
  即使绕过去也会把 `MRRC_SERIAL_PORT` 与两个声卡键**清空**。现在分三支
  （sunsdr / scu_lan / serial）：SCU-LAN 支不求端口也不求主机，并且保留已存的串口与声卡 ——
  表单里没有这些字段，保存不该把它们抹掉
- **支持包不带这条链路的证据**：配置白名单补 `MRRC_SCU_LAN` / `_HOST` / `_PORT`
  （登录名与口令故意不进包：包是传来传去的，"配没配"由开关 + `password_set` 回答）；
  `env.json` 新增 `scu_lan` 块（已连、会话号、频谱/音频包计数、tx_audio），三处都带守卫
- 主界面仍不显示这条链路状态（只在盒子设置页的卡片上），桌面版仍只有 env 入口 —— 都记在
  `docs/scu_lan.md` 的已知项里

真机验证仍然缺：FTDX101 的频谱边界规则、`SS` 应答形状、`TX;` 读回、TX 音频内层头。
发射在 SCU-LAN 模式下继续关闭（静音载波）。

## [镜像线 v1.28.62 · FP49] — 2026-11-15 — 雅司三机型接 SCU-LAN10：一根网线出 CAT、瀑布与接收音频

FTDX101MP/D、FTDX10、FT-710 的瀑布只有两条来源：自己做 13-pin ACC 的 SPI 转接板（每台一份硬件，
ACC Pin8 还有 13.8 V / 3.15 A 一次性保险丝），或吃客户**已经买下**的 SCU-LAN10。选后者 —— 盒子
不再需要串口与声卡，`MRRC_SCU_LAN=1` 一个开关同时点亮四台。电台仍是那台电台：profile、滤波器、
表头、PTT 规则全部复用，变的只是"怎么跟它说话"（AD-035）。

- `backends/yaesu/scu_lan/`：`protocol`（5A5A 组帧 + 8 字节头 + gTable XOR + 四通道/消息类型）、
  `client`（七阶段会话 + 心跳 + CAT 发两遍去重 + 断线重建）、`transport`（**串口外观**，
  `YaesuCatController` 一行不改跑在 UDP 上）、`scope`（4096 B 扫描体 → 850 bin，频率轴走
  `SS`/`FA` 而不是猜帧内元数据）、`audio`（16 kHz 立体声 → 48 kHz 单声道，soxr 用 QQ 不用 HQ：
  HQ 会憋到内部块满再吐，多 30 ms 且速率不精确）
- 设置页新增「SCU-LAN10 网络接入」卡片：开关 + 地址/账号/口令 + **只握手不落盘**的「测试连接」
  （回报会话号、CAT 回话、频谱/音频包数）。口令永不回显、留空表示不改动；改完提示要重启 ——
  接线是在后端构造时定的，不假装立即生效；盒子正在用这条链路时「测试连接」是灰的，
  因为第二个客户端会把会话顶掉
- **发射关闭**：单位的 668 字节 TX 音频帧内层头尚未解出，按键只会得到**静音载波**，所以
  网络模式拒绝 key-up（释放永不拦）。这是产品行为，不是缺陷 —— 解出后翻一个 flag 即可
- `_diag_scu_lan.py`：真机自检（会话 / CAT 往返 / 频谱 marker 与可用 bin / `--spans` 逐档扫 /
  RX 存 WAV / `--tx --allow-tx` 验 PTT 读回）
- 逐条对照上游规范（MIT，原文收在 `docs/vendor/sculan10-protocol/`）后发现并修掉**两处我们自己的
  线缆不一致**：post-auth CTRL 序号应从 07 继续（从 01 重开等于重放单位见过的 id，它按"见过就丢"
  处理），CAT 发两遍应换线缆头序号（原来发的是两份相同字节）

真机未验证：FTDX101 上的频谱边界规则（上游只在 FTDX10 验过）、`SS` 应答形状、`TX;` 读回、
TX 音频。默认关闭，对现有盒子零影响。

## [镜像线 v1.28.61 · FP48] — 2026-11-14 — 升级器会自更新；属主中途就改对；运行期目录回落要出声

三处都是 1.28.50 → 1.28.59 真机升级（217）拓出来的，且都属于"界面一切正常、实际做错了事"。

- **升级器自更新**：`/usr/local/bin/mrrc-update` 是镜像构建时装下的**副本**，从来没有被
  升级过 —— 217 上那份还是 10 月 12 日的 72 行版本，于是 remote-mic 的 unit、resolv.conf
  修复、box-helper 重启、FT8/SDR 重建**全都没执行**，而升级报告"成功"。现在脚本在
  staging 之后把自己用 rename 换上去（原地写会破坏正在执行的 bash）。
- **属主在 staging 之后立刻改对**：stager 以 root 运行并保留源树带来的属主（git clone
  是 root、tar 包是打包机的 uid），原来那步 `chown -R` 排在**最后**，中途任何失败都会把
  `/opt/mrrc_modern` 留在别人名下。末尾那次保留（`pip install` 以 root 跑，venv 里会多出
  root 属主的文件）。
- **运行期目录回落不再静默**：安装目录不可写时，`server.py` 会把 `mem_channels.json`、
  `auth-tokens.json`、`audio-levels.json`、`recordings/` 悄悄切到
  `$HOME/.local/share/MRRC-Modern/`（217 上的表现：记忆频道读成空、令牌写去别处）。
  现在回落会打一条 WARNING 并说明该跑哪条命令，启动日志也会写明三个运行期文件的实际路径。

## [v1.28.60] — 2026-11-14 — G7250 网口：音频、真瀑布、调频、SPAN 四条实测修复

1.28.58 让网口的 CAT/音频/频谱三条链路都通了，但真机一用还是「没声音、瀑布是假的、
调了频率又弹回去」。这一版是在客户那台 G7250（Windows 11）上把源码树跑起来、逐条对
电台发帧测出来的，**每一条都有真机证据**。

### 音频

- **`_rec_tap_rx(pcm, audio._rx_dev_rate)` 每 20 ms 抛一次 `AttributeError`**：这个属性
  只存在于 PyAudio 的 `AudioHandler` 上，G7250 走网口时是 `IcomNetAudioHandler`，没有它。
  而它就在 `if pcm:` 之后的第一句，所以一抛异常，后面的 Opus 编码 + 下发全被跳过 ——
  链路通了、浏览器一帧都收不到。现在 tap 吃 `RX_RATE`（`read_rx_chunk()` 的契约域）。
- 同一个参数还让**每一份 FT-710 录音慢了 8.85%**（48 kHz 数据被当成 44.1 kHz 又重采样
  一次：20 ms 的块变成 21.77 ms）。同一条改动一起修掉。

### 瀑布（CI-V 0x27）

- **`civ_codec.DEFAULT_MAX_FRAME` 是 64 字节**——那是照 USB 串口的分段形状定的（475 点被
  切成 11 段、每段 ≈57 B）。网口是**整帧投递**：一帧 497 字节（实测 8.5 帧/秒）。解析器
  把超过 64 字节的帧当噪声丢弃，于是**每一帧瀑布都被扔掉**，界面永远停在 S 表合成曲线。
  上限提到 1200（689 点的 IC-7610/7760 需要 711）。
- G7250 profile 的 `scope_seq_max` 从 rig 文件的 11 改成实测的 **1**（整帧投递），不再每次
  会话多一条「分段数 1 != 预期 11」的误报警告。

### 调频 / SPAN

- **`CMD_SET_FREQ` 原本是 `0x05`**，而 0x05 是「读当前频率」，`0x00` 才是「send frequency
  data」。电台收到 `05 <5B BCD>` 一声不吭，2 秒后轮询把真实频率读回来 —— 用户看到的就是
  「调了又跳回去」。
- **写频率前先发 `07 00`（选 VFO A）**：实测电台停在**记忆信道**时，`00 <freq>` 会被静默
  丢弃；`07 00` 幂等，加一条之后四次四中。这就是「有时好有时不好」的来源。
- **`set_scope_span` 发的是一条半截帧**。`27 15` 是**三合一**：`<mode> <中心频率 5B>
  <半带宽 5B>`；少了前两段，电台把半带宽首字节当模式解析，几何一点没动而界面显示新值。
  现在两个 setter 共用 `_send_scope_geometry()`。
- 顺带确认（写进代码注释，免得下次再猜）：这台电台的网口 CI-V **不支持 `FA`/`FB`**，
  `27 12`（span 索引）只会被原样回声，**模式写 `01` 完全不被接受**（6 种形状 × 13 个模式
  字节 × 4 种控制器地址全试过），USB 串口那一路是个**有状态的哑接口**（四个地址全应答、
  写进去只改它自己）。模式只能在电台面板或 wfview 里切。

### 测试

3771 → 3777：新增钉住「27 15 整帧形状」「07 00 排在频率写之前」「整条扫频帧不被 64 字节
上限丢弃」「录音 tap 吃 codec 域」等用例，并把三处按旧字节写死的断言改成正确值。

## [镜像线 v1.28.59 · FP47] — 2026-11-14 — 遥控器四个键落位；蓝牙配对不再被连点卡死

**遥控器键位（小米 2 / 2 Pro 与 CMCC 共用同一张表）**

- **电视键换波段**（`u:0x70035` / `k:41`）：实测它**发蓝牙**，不像 CMCC 那支只发红外。
  波段表来自 `backend.bands`，落在该波段的默认频点。
- **主页 / 首页键 = 一键 CQ**：按一下开始呼叫，10 秒内再按一次是中止。
- **确定键**没有待输入数字时，一步回到 **7.050 LSB**（频率+模式一条命令，不是两次 set）。
- **菜单键切「VFO / 频道」**：频道模式下 ▲▼ 回放**网页里保存的**频道，到底回绕；
  回放走与网页 `memRecall` 同一条原子路径（先频率、再模式、再补一次频率，期间跳过
  轮询），所以不会被波段栈把保存的模式改回去。遥控器没有屏幕，切模式本身不改频率。

**蓝牙配对（217 现场：小米 `MI RC` 一直配不上）**

- **同一时刻只允许一个蓝牙操作**：连点两次「配对」= 两个并行的 3 分钟重试循环，各自在
  pty 里 `power on` + `scan on`，把 MT7663S 顶到内核
  `Opcode 0x2042 failed: -16 / Unable to disable scanning: -16`。此后**所有**扫描都是
  Busy/InProgress，页面连旁边 9 台手机都搜不到。第二个请求现在直接回 409 并在页面上
  说明原因。
- **适配器自愈**：扫描看到 `InProgress` / `Busy` / `Unable to disable scanning` 时，
  经新的 root 动词 `reset-bluetooth`（`hciconfig hci0 reset`）复位一次再重试 ——
  重启 bluetoothd 与 `bluetoothctl power off` 都撼不动这个 EBUSY，只有设备 reset 能。
- 配对前先 `scan off`：扫描与连接并发时这颗芯片的 `LE Extended Create Connection`
  会以 0x3e 失败。
- `_pty_session()` 收尾真的杀掉子进程（此前会留下 `bluetoothctl --agent` 占着 agent
  与发现状态）；默认名字表加入 `MI RC` / `Xiaomi` / `小米`。
- 已配对但**链路空闲**（蓝牙遥控器为省电不保持连接）不再走「remove bond + 控制器上下电」
  那条补救路，只提示按一下键唤醒 —— 这条误判会把一支本来能用的遥控器拆掉。

**波段模式**

- 波段默认模式明确为 **10 MHz 以下 LSB、10 MHz 以上 USB**（60 m 按这条线落 LSB）。
- 波段变更在设完模式后补一次频率：FT-710 的 SSB 切换会搬动显示频率 700 Hz
  （10 m 28.450 → 28.4493）。

**本地控制通道**：`LOCAL_CONTROL_FIELDS` 增加 `band` / `cq` / `mem` / `qsy`，全部复用
现成的 set 执行器，权限面没有变大；状态行下发 `backend.bands` 与保存的频道，每条回复
带回电台真实的 `freq`/`mode` 供遥控器校正游标。

## [v1.28.58] — 2026-11-12 — G7250 网口：子流 socket 也要握手（音频/频谱真正的开关）

1.28.57 的诊断包（`20261112-222527-3316`）把最后一块指了出来：

```
Xiegu G7250 running over its LAN port: CI-V 0xA0, 7230000 Hz, CAT + audio + spectrum all from the network
Scope-init CI-V commands complete
Spectrum broadcast active: S-meter fallback, 1701 bytes/frame, 3 clients
CI-V scope stream stalled — no complete waveform for >3s
Icom network: no audio for 16 s — restarting the session
```

**CAT 全通（型号 `00 A0`、`7230000 Hz` 都是经隧道读到的），但音频和频谱一个包都没到。**
对照那个能收到 664 字节音频包、518 字节瀑布帧的现场探测器，差别只有一条：它在
civ/audio **两个子流 socket 上各发了几次 `are you there`**，收到 `I am here` 后回
`I am ready` —— 我的客户端只在控制流上跑了这套握手，子流上来就发数据，电台不理。

现在 `_pump_streams()` 在子流上按 `are you there → I am ready → idle` 的节奏敲门，
`_on_sub_control()` 处理子流上的 16 字节控制包；收到第一份数据后自动转 idle。
3 秒还没数据就停止敲门（不让一个哑流变成 10 Hz 的包泄漏）。

测试 **3740 → 3741**：新的 `SubStreamHandshakeTests` 直接盯这条，并且**假电台也改成
「音频 socket 没握手就不推流」**——它之前无条件推流，正好掩盖了这个 bug。

## [v1.28.57] — 2026-11-12 — G7250 网口：CAT 通了，补上频谱的「踢一脚」与音频竞态

1.28.56 的日志第一次走到了终点：

```
stream open — radio CI-V port 50002, audio port 50003
Opening CI-V over the network transport (CI-V 0xA0)
Radio reports model ID 00 A0                     ← 型号都是经隧道读到的
Initial state: freq=7230000 mode=AM s_meter=48   ← CAT 确实在网口上
Xiegu G7250 running over its LAN port: CI-V 0xA0, 7230000 Hz, CAT + audio + spectrum all from the network
```

剩下两处：

1. **频谱不启动**：`Spectrum broadcast active: S-meter fallback` + `CI-V scope stream stalled`。
   `init_scope` 的四条使能是 fire-and-forget，可能赶在电台认下这个会话之前就发出去了；
   现场探测器证明**一条 `27 00`（读波形）就能让电台立刻开始推流**（当场回了一帧 518 字节）。
   现在使能之后补一条 `request_scope_waveform()`（`27 00`）——文档里的读命令，对任何机型都安全。
2. **音频处理器报 `client start failed:`（空消息）**：`start_rx()` 在 `to_thread` 里等事件循环，
   而循环正忙着开声卡（Windows 上要几秒），5 秒超时抛的是空字符串的 `TimeoutError`。
   同一个会话在 CAT 阶段早就起好了 —— 现在 `connected` 就直接返回，超时也从 5 s 放宽到 15 s。

测试保持 **3740**（两条改动都用现有用例覆盖：`test_icom_net_audio` 与 `test_xiegu_g7250`）。

## [v1.28.56] — 2026-11-12 — G7250 网口最后一块：串口面缺 `flush()`

1.28.55 的日志终于走到了终点前一步：

```
stream requested (civ on 52838, audio on 52839)
stream open — radio CI-V port 50002, audio port 50003      ← 会话成功
Opening CI-V over the network transport (CI-V 0xA0)
[ERROR] CI-V write error for cmd 1A: 'NetworkCivTransport' object has no attribute 'flush'
G7250 LAN CI-V tunnel is silent — falling back
```

`CivController` 每次写完都调 `ser.flush()`（pyserial API），而网络传输层只实现了
`read/write/close/reset_input_buffer` —— 第一个 `0x1A` 写就抛 `AttributeError`，
控制器据此判定「隧道静默」并退回串口。补上 `flush()` / `flushInput()` /
`flushOutput()` / `in_waiting`，并加一条用例把 pyserial 这组方法钉住：
缺一个，整条网口 CAT 就静默失效。

测试 3737 → 3738。

**随后补了一条端到端测试**（假电台 → 会话 → 传输层 → 真正的 `CivController`）：
它当场抓出假电台把应答方向写反了（`FE FE 94 E0` 是「发给电台」，应答应是
`FE FE E0 94`）—— 这类「每个部件都对、接起来不通」的错误，正是前四轮现场的
共同形状。全套件 **3740**。

## [v1.28.55] — 2026-11-12 — G7250 网口：token 不是问答，串流请求要重发

1.28.54 的现场日志（19:41:33）：

```
login sent as 'G7250'
logged in (connection 'WFVIEW')
radio 'IC-7300' ... (… 10 Hz)          ← 之后 10 秒**什么都没有**
G7250 LAN session did not open a stream within 10 s
Opening CI-V over the network transport (CI-V 0xA4)   ← 回退时仍在用网络传输
```

两件事：

1. **电台从不回答 token 请求**。现场探测器当初也没等它（它从登录应答里取 token 就直接发串流请求），
   而客户端把「收到 token 应答」当成前置条件 —— 于是 `logged in` 之后永远不再前进一步。
   现在 `_send_token()` 直接置 `_have_token`（请求本身就是凭证），串流请求在
   「有 token + 见过 conninfo」任一后到时就发，并且**每 1 秒重发**直到电台真的开流。
2. **回退路径还在用网络传输**：`_make_controller()` 只看 `G7250_NET_CIV`，于是失败回退后
   又拿着网络串口去探测 4 个地址，白等 40 秒。回退现在显式 `network=False` 建**串口**控制器。
3. 附带：能力应答里的采样率字段这台机器报 `10`（应为 16000），低于 8000 一律当作误读、
   退回我们请求的 16 kHz —— 这个值只用于显示与适配器初始化，不能让它当真。

测试 **3735 → 3737**（"没有 token 应答也能开流"、"CI-V 端口来自状态应答"）。

## [v1.28.54] — 2026-11-12 — G7250 网口修复：三处真实的接线错误，环环相扣

1.28.53 在客户机上跑起来了，但日志把三件事一次说清：

1. **`server.py` 从不调用 `backend.connect()`**，它拿 `cat = backend.cat` 再 `await cat.connect()`。
   我把「先试网口、失败退回串口」写在了 `backend.connect()` 里 —— 于是网口分支**永远没被执行**：
   `Opening CI-V port COM3` 在启动第 4 毫秒就打印了，网口客户端到 4 秒后才由音频处理器顺手创建。
   `cat` 现在返回一个**稳定的代理**：`connect()` 选路，其余调用转发给当前活着的控制器；
   网口没起来就**重建串口控制器**再走原来的地址探测，瀑布退回合成曲线并说明原因。
2. **握手死锁**：电台要**先收到我们的 `0x06 I am ready`**，才回它自己的，然后才接受登录。
   客户端却在等它先发 —— 日志停在 `radio answered` 后再无进展。现在收到 `0x04` 立刻回 `0x06`，
   并在 0.4 s 内等它的回包；等不到也照样登录（现场探测器两种顺序都验证过）。
3. **音频处理器抢跑**：`start_rx()` 在客户端还没起来时调用 `start()`，5 秒超时后打了
   一条空消息的 `client start failed:`。现在 `start()` 幂等，且 CAT 传输层在 `open_async()`
   里负责把会话启动并**等到真的开流**（`CivController` 优先用这个异步入口）。

测试 **3733 → 3735**（新增「server 走 cat 代理」与「失败退回串口」两项，盯住第 1 条）。

## [v1.28.53] — 2026-11-12 — G7250 走网口：CAT + 频谱 + 音频，一个开关

- **现场实测（BG7YQV 的 G7250，在客户机上跑了一个自带自检的 PowerShell 探测器）**：
  这台电台有**两套 CI-V**。USB 口自报 `ID 00A4`（G90 子集），`27 00` 之后**一段波形都不给**
  ——这就是 1.28.52 日志里 `CI-V scope stream stalled` 的来源。网口那套自报 **IC-7300 / CIV 0xA0**：
  `27 14` 直接返回整帧（475 点），3 秒 **60 段**，约 20 fps；音频 4 秒 2271 包（峰值 1.9 万，
  ≈ 真声音）。所以「USB 拿控制 + 网口拿音频」的架构判断是错的，正确做法是**全都走网口**。
- **`backends/icom_net/client.py` 重写为三 socket**：控制（50001）/ CI-V（50002）/ 音频（50003）
  各自一条本地 UDP socket，端口写进 stream request 再申报——实测电台**只往申报的端口发数据**，
  单 socket 复用会得到「登录成功然后一片静默」。三条流各跑一遍
  `are you there → I am here → I am ready`（电台先要收到我们的 0x06 才回自己的，然后才接受登录），
  之后 idle 100 ms 保活。
- **五个字节级事实**（每一个都解释了此前的一次静默，全部有现场数据支撑）：
  ① 登录/token/conninfo/status 的 `type` 字节是 **0x00** 不是 0x01；
  ② status 里的端口是 **16 位**大端（请求里才是 32 位）；
  ③ token 在 **0x1C 小端**；
  ④ 音频与 CI-V 是**独立会话**，端口必须先建 socket 再申报；
  ⑤ CI-V 隧道要**反复发 open 包**（0x16 / magic 0x04）直到真的收到帧，
  `datalen` 小端、`sendseq` 大端，地址 **0xA0**。
- **`backends/icom_net/transport.py`（新增）**：把隧道包装成**串口形状**
  （`read/write/close/reset_input_buffer`），`CivController` 的读线程、分帧、超时、
  优先级抢占、重连一行不改就跑在网络上。写入走 `send_civ_threadsafe`（写发生在 executor
  线程，socket 属于事件循环）。
- **一个开关**：`MRRC_G7250_NET=1` 把 **CAT + 频谱 + 音频** 全搬到网口；`MRRC_G7250_NET_AUDIO`
  和 `MRRC_G7250_NET_CIV` 保留为半开关。缺 `MRRC_G7250_NET_HOST/_USER/_PASS` 时**点名缺哪一个**，
  然后退回串口 + 声卡；LAN 会话 10 秒开不出流也退回串口并在日志里说清（电台被占用？
  口令不对？），绝不让操作员对着一片空瀑布猜。
- 测试 **3720 → 3733**：传输层 8 项（读超时返回空、大帧分次读、写入走线程安全路径、
  关闭摘回调）+ CAT 接线 5 项（默认关、缺参点名、一个客户端两半共用、控制器拿到网络传输、
  串口路径不受影响）+ 客户端三 socket 重写后的握手/隧道用例。

## [v1.28.52] — 2026-11-12 — G7250 的频谱回到 CI-V 0x27（裸 IQ 路径退役）；Windows 远程协助真的能用了

- **现场（BG7YQV，Windows 11，Xiegu G7250，1.28.39 + 昨天的诊断包
  `20261111-212640-e397`）**：接入 Cloud Hub 后开了一个远程协助窗口，口令对了、exec 探针也能回话，
  但**交互式 shell 一个字节都不回**。根因不是网络也不是口令：`help_session.spawn_shell()`
  开头 `import fcntl / pty / termios`，这三样 Windows 上没有，线程在起 shell 之前就抛
  `ModuleNotFoundError` 死掉，而 paramiko 早已把 shell 请求应答成成功 —— 支持者拿到的是
  一个永远沉默的通道。**这台是接入 Cloud Hub 的第一台 Windows 实例，所以这个洞从没暴露过**。
- **远程协助（`help_session.py`）**：新增 `PIPE_SHELL = os.name == "nt"`。Windows 上没有 pty，
  就用一对管道：powershell 会从重定向的 stdin 逐行读命令（并回显与提示符），我们只负责把
  stdin/stdout 两头接上（子进程输出走独立线走，`select` 在 Windows 只能等套接字）；会话开头
  写一行 `MRRC help: powershell.exe over pipes (no pty)`，并给 `platform_shell()` 加 `-NoProfile`
  （支持会话每次拿到同一个壳，不受客户 profile 影响）。壳起不来时**立刻关通道**并报
  `cannot start …`，而不是把人挂在那里；收尾的计数/审计与 pty 那条路共用一处（`_shell_ended`）。
  代价写清楚了：没有窗口大小、没有作业控制、`Ctrl-C` 不是信号。
- **G7250 接收音频（`backends/xiegu/audio.py` 新增）**：配了 `MRRC_G7250_LAN_IP` 之后，
  RX 音频从**同一个 UDP IQ 流**解调（复用 SunSDR2 DX 的 `AudioDemodulator`，`if_offset_hz=0`
  —— 后者的 30.5 kHz IF 偏移原本写死在模块常量里，现在可按实例给，默认不变）；TX 音频仍然
  走电台内置 USB 声卡（网口协议不带发射音频），所以这个适配器是**组合**而不是替换。
  模式来自 CAT：`_ModeTrackingController` 观察 `get_mode`（2 s 轮询）**与** `set_mode`
  （操作员按钮）——服务端用的就是 `cat = backend.cat`，包在 backend 上会漏掉一半。
  一个 UDP 端口只能有一个主人，所以音频与频谱**共用一个 producer**：`create_audio_handler()`
  建它，`create_scope_producer()` 把 scope handler 附上去；`keeps_running()` 让
  `ws_spectrum` 在最后一个瀑布关闭时**不要**停掉它（否则没人看瀑布时 FT8/录音一起静音）。
  `MRRC_G7250_LAN_AUDIO=0` 退回声卡，不动瀑布。
- **顺带修掉三个真的会误导排查的地方**：① `lan_iq.iq_to_spectrum` 在块不满 2048 点时
  用 `(2048,)` 缓冲乘 `(n,)` 窗 → `operands could not be broadcast together`，emit 循环
  把那帧吃掉（已改整窗 + 零填充）；② 网口 5 秒没有包时点名一次
  `G7250 LAN IQ: no packets for N s from <ip>`（线/IP/防火墙/HDSDR 四件事一句话指到），
  包回来时再报一句 all-clear；③ `/api/perf` 的 `audio.device_rates()` 把**属性**当方法调，
  TypeError 被 except 吞掉 → 所有机型的性能页音频块一直是空的。
- **测试**：`tests/test_help_session.py` 新增 `PipeShellTests` 7 项（`PIPE_SHELL` 跟随平台、
  pty import 必须留在 pty 那一支的结构化守卫、管道壳真跑命令、无 TTY 横幅、壳立刻退出时
  通道必须结束、壳起不来要说人话、断开计数）；`tests/test_xiegu_g7250.py` 新增 18 项
  （`if_offset_hz` 参数与默认值、IQ→48 kHz 音频、边带跟随模式、队列有界、静音看门狗、
  TX 委托、无网口不建适配器、音频与频谱共用 producer、`keeps_running`、模式经控制器到解调器、
  真 UDP 端到端）；`tests/test_server_setup.py` 的对话框源码契约改成**不挑引号**（biome 格式化
  把双引号改成单引号就让行为测试变红，这件事不该发生）。全套件 3674 → **3701** 项通过（8 skip）。
- **文档**：`docs/G7250_USER_GUIDE.md`（§1 两条线、§3 真频谱、排障表、速查）、
  `docs/remote_help.md`（Windows 那条「已知边界」改写：不是未验，是根本走不通，现在走管道）、
  连接设置对话框里 G7250 那段加一句「接收音频也从网口来」。
- **未做**：`MRRC_G7250_SWAP_IQ` 仍未进界面（IQ 极性属于厂家未记录的事项）；同一份诊断包里
  FT8 DSP worker 每槽 `worker_exit … status None` 是**另一个**问题（Windows 上 64 MB 大栈线程
  已在位仍照退），本次未动。

- **发布后现场（1.28.51，诊断包 `20261112-133432-a85d` + 一次真机协助会话）**：升级后
  `stream asked for at 7229900 Hz (tune frame sent)` 与 `no packets for 5 s` 同时出现 ——
  调谐帧确实发出去了，电台仍然一个包不回。协助会话里从客户机（已确认是管理员、防火墙
  **三个配置全部关闭**）逐项排除：`192.168.110.50/24`（WLAN）、ping 电台 2–9 ms、
  应用 socket 绑在 `0.0.0.0:50001`、`pktmon` 抓包证明那 14 字节**真的出了网卡**
  （`192.168.110.50.50001 > 192.168.110.199.50002`），而电台（MAC `54-6C-50` = **WCH 南京沁恒**，
  即 CH9121 这类串口↔网口透传桥）**一个 UDP 包都没回来**：8 种帧变体（大小端 × 带不带零尾 × 50001/50002）、
  50000/50003/50004 各听 10 秒、CH9121 风格的 50000 探测（单播+广播）全部零响应，TCP 也没有任何端口开放。
- **据此定位到电台侧**：那块桥要么没被配置成往这台 PC 发（CH9121 的 UDP Client 模式只发往固定目的 IP），
  要么电台菜单里的网络输出没开。**软件侧已无可做**，下一步需要电台屏幕（或用厂家的 HDSDR + ExtIO 跑通一次，
  用 pktmon 抓出真正的握手）。
- **顺带修掉一个自己造的缺陷（真机才暴露）**：管道壳**一次只执行一行** —— PowerShell 的控制台读取器
  按行读，而泵把整批作为一次写投进去，支持者贴一段多行诊断块时只有第一行跑了、其余静默消失。
  泵现在按行写、行间 30 ms（`_PIPE_LINE_GAP_S`），并加了一条「三段批次必须全部执行」的回归测试。
  同轮还修掉 `G7250 RX audio from the LAN IQ stream (…: UDP 48 …)` 里把端口写成 `48` 的打印错误。

- **G7250 的网口模型被现场推翻，整条 IQ 路径退役（同一天，第三次改）**：在同一台机器上发现
  **wfview 2.24 工作正常**（有频谱有声音）。它的日志给出真相：网口是 **Icom 的 RS-BA1 网络电台协议**
  —— 50001 控制（`I am here` → 登录 → token → capabilities，电台自称 **IC-7300**、CIV `0xA0`）、
  50002 CI-V 隧道、50003 音频 16 kHz。厂商随 wfview 发的 rig 文件（`docs/wfview-g7250.rig`，
  已随仓库留存）还写着 `HasSpectrum=true`、475 点 / 11 段 / amp 160 —— **这台机器的 CI-V 里有 `0x27`**。
  - **退役**：`backends/xiegu/lan_iq.py` 与 `audio.py` 删除，连接设置里的「网口 IQ 地址」输入框删除，
    `MRRC_G7250_LAN_IP` 仍被读但只在日志里点名一次「已不使用」（老 env 不会让人以为是自己配错了）。
  - **改法**：`G7250Backend` 回到 IC-7300 的形状 —— 频谱用共享的 `CivScopeProducer`（`civ27`），
    `scope_on` 回到轮询表，`set_scope_*` 交还共享实现。
  - **profile 按厂商表修正**：`scope_bins=475`、`scope_seq_max=11`、`scope_amp_max=160`；
    `has_auto_notch=True`（`16 41`）、`has_vd_id_meters=True`（`15 15`/`15 16`）；
    CI-V 地址候选补上 **`0xA0`**（网口上报的地址，排在三个有现场证据的之后）。
  - 测试 3711 → **3679**（退役 32 项 LAN-IQ/音频适配器用例，新增「频谱是 civ27」「能力位被厂商表修正」
    「老 LAN 地址点名一次」等 8 项）。分析全文：`docs/g7250-wfview-analysis.md`。

- **当天第二个包（`20261112-114916-7b99`，1.28.50，问题描述「7250无声音无频谱」）把频谱那一半
  钉死了：网口地址已配、UDP 50001 已绑，但四个会话全是「`listening on UDP 50001` → 0.4 秒后
  `S-meter fallback`」，**一个 IQ 包都没来**。原因不在网络：那 14 字节调谐帧不只是「调到这个频率」，
  它同时是「往我这里送流」的请求，而它只在操作员**改频率**时才发；客户从头到尾没在网页上调过频率
  （`Initial state: freq=…` 是 CAT 轮询读来的），于是电台从来没被请求过。**
  - **真正的根因比"没发过"更难堪**：那帧写在一个 `G7250Backend.set_frequency()` override 里，
    而服务端的十处调用全是 `await cat.set_frequency(...)`（`cat = backend.cat` 是 **CI-V 控制器**）
    —— override 从来没被调用过。第二个包 `20261112-122412-f0aa` 正好证明：操作员 12:11–12:23
    在网页上连续调了十来次频率，`LAN tune failed` 一次都没有，一个 IQ 包也没回来。
    现在由 `_G7250CivController` 观察控制器的 `set_frequency` **与** `get_frequency`
    （后者让电台面板上的旋钮也能带动瀑布），与「模式观察」同一处。
  - `G7250Backend.init_scope()` 现在用 CAT 读到的频率把流叫醒（`stream asked for at N Hz`），
    启动与串口重连都会跑；`start()` 会把它记住的那一帧发出去。
  - 流一直不来时，调谐帧每 5 s 重发一次（`RETUNE_WHILE_DRY_S`，包一到位立刻停）——电台重启、
    或一开始就没收到时，瀑布会在几秒内自己活过来，而不是永远停在合成曲线。
  - `lan_iq.tune_now()` 是同步核心（`tune()` 保留成 async 门面）：调用它的是 CI-V 控制器回调，
    那里不能 await。
  - `support_bundle` 的配置白名单补上四个 `MRRC_G7250_*`：网口地址不是秘密（服务端日志本来就
    明文打印它），而丢掉这一行会让读包的人无法区分「没配」与「被白名单丢掉」——这份包正是这样。
  - 测试 +10（`LanTuneSeedTests` 3 项：start 发记住的那一帧 / 干流按间隔重发 / 正常流不重发；
    `BackendTuneSeedTests` 2 项；`CivObservationTests` 4 项 —— 含「controller.set_frequency →
    backend → producer → UDP」这条把调谐帧真送上线的回归；`test_support_bundle` 1 项），
    全套件 3701 → **3711**。

### 同版另一批（2026-11-11）— 连接设置补「网口 IQ 地址」；RX/TX 音频不再静默选中电脑环回设备

- **现场（诊断包 `20261111-212640-e397`，Xiegu G7250，Windows 11，1.28.39）**：用户报「电脑
  没有接收到电台的声音」+「瀑布图很卡」，网线已经插上（`192.168.110.199`）。两件事都不是缺陷，
  但**两件事都是界面把人引进去的**：① `MRRC_G7250_LAN_IP` 当时只能手改 env 文件，连接设置里
  根本没有这一项，所以日志里是 `no CI-V scope — set MRRC_G7250_LAN_IP …` 加
  `Spectrum broadcast active: S-meter fallback`，合成曲线被读成「瀑布很卡」；② RX/TX 音频
  下拉框把 `主声音捕获驱动程序` / `立体声混音 (Realtek HD Audio Stereo input)` 这类**电脑环回
  输入**与电台 USB 声卡并列，用户选了它 —— 流能打开、日志只有一句 `Configured audio device …
  not found`，然后一片安静。
- **连接设置**：新增「网口 IQ 地址」（仅机型为 G7250 时显示，`#cs-g7250-fields`），保存写
  `MRRC_G7250_LAN_IP`，`GET /api/setup` 回读 `g7250_lan_ip`。校验只收裸地址/主机名
  （带 `://`、`/`、空格的粘贴值 400，不落盘 —— 这个值直接进 UDP `sendto()`，存进去只会在
  运行期变成一个看不见的解析错误）；非 G7250 机型保存时**保留**已存的值，来回换机型不会把它
  忘掉；保存时日志点名这一次的地址。
- **音频设备护栏**：`audio_handler.is_loopback_device_name()` 认环回/虚拟端点
  （`主声音捕获驱动程序`、`主声音驱动程序`、`立体声混音`、`Stereo Mix`、`What U Hear`、
  `Primary Sound`）。自动检测的四层都不再返回它们（只剩环回时宁可选不出来 →
  `No audio input device found`，而不是开一条注定静音的流）；用户**显式**选了环回仍然照办，但
  日志与选择器都会说清楚「电脑自带，非电台」（选择器由 `/api/devices` 的 `loopback` 字段驱动，
  名字清单只在 Python 里有一份）。TX 侧同理，避免按键后电台拿到的是一片静音。
- **顺带修掉两个真的会误导排查的地方**：`Configured audio device … not found` 现在分两种 ——
  设备确实不在，和「在、只是刚才打开失败被跳过」（`-9999` 重试路径）——后者原来会把人赶去找一个
  明明在下拉框里的设备；`feed_tx_audio` 的峰值统计不再可能因为一个畸形 buffer 抛异常打断发射。
- **测试**：`tests/test_audio.py` 新增 6 项（环回谓词、自动检测跳过、只剩环回返回 None、
  显式选择仍尊重并告警、TX 侧跳过、失败重试不再报 not found），`tests/test_server_setup.py`
  新增 9 项（保存/清空/拒绝粘贴 URL/换机型保留/`/api/setup` 回读/环回标记/对话框源码契约 3 项）；
  全量 **3659 → 3674** 项通过（8 skip）。
- **未做**：`MRRC_G7250_SWAP_IQ` 仍未进界面（IQ 极性属于厂家未记录的事项，等真机反馈再说）；
  FT8 DSP worker 每槽 `worker_exit … status None` 是同一份包里的**另一个**问题，本次未动。

### 网口音频：实现 Icom 网络协议的接收链路（实验性，默认关闭）

现场剩下的最后一件事是「有频谱、没声音」：那台机器的内置 USB 声卡采集三天都是
`rms=2`（≈ −70 dBFS），而 wfview 从**网口**听得很好。于是按 wfview 的协议事实
（字段偏移/类型码/握手顺序，GPL 源码只做接口事实参考，不复制代码）实现了最小子集：

- `backends/icom_net/protocol.py` — 纯编解码：`passcode` 置换表、控制/ping/登录/token/
  能力/连接状态/请求串流/状态应答/音频包，逐字段按大端小端标注。
- `backends/icom_net/client.py` — 控制面状态机：`are you there` → `I am here` → `I am ready`
  → 登录（随机 tokrequest）→ token → 能力 → 连接状态（被占用时明确拒绝）→ 请求串流
  → 收到电台端口；ping 500 ms、idle 100 ms、token 60 s 续期；无音频 15 s 自动重来。
- `backends/icom_net/audio.py` — 16 kHz PCM → 48 kHz（流式 soxr；直接 ×3 会在
  12–20 kHz 留下镜像带，是可听见的嘶声），20 ms 块、有界队列、TX 委托给声卡。
- `G7250Backend.create_audio_handler()` — `MRRC_G7250_NET_AUDIO=1` 且用户名/口令/地址
  齐备时才接管 RX；缺参时**点名缺哪一个**再退回声卡，绝不悄悄换路。
- 测试 +38 项：协议 18（含逐字段字节断言）、假电台握手到音频 4（712 Hz 音调经真 UDP 回到
  回调）、适配器 12（16k→48k 后**频率保持**，不是「有数据」）、接线 4。
- **CI-V 隧道（50002）**：`open_civ()` / `send_civ()` / `on_civ` —— 现场 1.28.52 的日志
  证明 USB 侧（`ID 00A4`）对 `27` **完全不应答**，而 wfview 的瀑布来自这条隧道，
  所以这个机型的 CAT 可能也得走网口（设计记录 §6.5）。三个坑写进了注释与测试：
  隧道包的 type 字节与登录/token/conninfo 撞车（改按 `reply==0xC1` + `datalen` 判别）、
  `datalen` 小端而内层 `sendseq` 大端、隧道必须先发 open 包并每 100 ms 重发。
- `_diag_g7250_net.py`：现场自检（握手 → `0x27` 探测 → 音频统计 + 可选 WAV），
  可打包成单文件推到没有仓库的机器上跑。
- **未真机验证**：包序与 `codec=4`（16-bit PCM 16 kHz）来自 wfview 的协议事实，
  下一个协助窗口按设计记录 §6 验收。全套件 **3679 → 3720**。

## [镜像线 v1.28.50 · FP46] — 2026-11-10 — 遥控器面板：已配对的那一行给「忘记」，自动配对不再重配已配过的设备

- **现场（BG8GGG，W103D 1.28.49）**：小米蓝牙遥控器配好之后，原来那支中国移动遥控器再也
  配不上；「搜索」列表里连已经断电的小米都还在。根因不在蓝牙缓存，而是页面上**没有解绑入口**
  叠加一条破坏性自动路径：`/api/box/bt/forget` 早就实现，但 `row()` 对每台设备只渲染「配对」
  （已配对的也一样）；每次「搜索」时若按名字（`CMCC_Voice_Remote`）没有命中候选，页面就退到
  「唯一在广播的 HID 输入设备」这条自动路 —— 小米正好满足（`input-*` + RSSI），于是被**再配一遍**。
  `net_bt.pair()` 对「paired 但 keys_work=false」的候选取的是 `restart_bluetoothd()` →
  `remove()` + `power_cycle()`：清 bond、控制器上下电、每台 25 s × 最多 6 轮。操作员这时点移动
  那支的「配对」，控制器正被另一轮占着或刚被上下电，于是 `Failed to pair` /
  `Device … not available`，看起来就是「配不上了」。
- **`net_bt.scan()` 带 `paired`**：从**本来就要跑的**那次 `bluetoothctl info`（取 `icon` 用的）
  一起读出来，不多起子进程（每台一次 subprocess，多跑一遍是感觉得到的）。
- **页面**：已配对的行写「已配对」、按钮换成「**忘记**」（`/api/box/bt/forget`，**不带**
  `power_cycle` —— 清 bond 就够，上下电会把另一支遥控器的链路一起踢掉）；未配对的仍是「配对」。
  自动配对的两条路（按名字、按「没名字但像遥控器」）都排除已配对的设备；名字对上但都已配过时
  只提示「已经配过了 —— 要重配先点它右边的『忘记』」，不再自动重配。
- **顺带修掉一个真 bug**：`pair()` 的补救分支写的是 `remove()`，而签名是
  `remove(address, runner=None)` —— 只要走到「配上了但按键没反应」那条补救路径就是
  `TypeError: missing 1 required positional argument: 'address'`，而页面对操作员说的恰恰是
  「点重配再试一次」。测试早先用 `lambda runner=None:` 替掉了 `remove`，正好把签名错误挡住；
  现在钉住「清的是这一台」。
- **静态守卫**：`bluetoothctl` 文本的 `int()/float()` 改走 `_int()`（一行坏输出不再毁掉整次
  扫描），`parse_btmgmt` 的 Optional 下标修掉；`net_bt.py` 的 10 个阻断项清零。
- **测试**：`tests/test_net_bt.py` 48 项（新增 4、加固 1，全部先红后绿）；全量 3659 项通过。
- **热修**：`mrrc-modern-patch-1.28.50.tar.gz` **31,505 B**，
  SHA-256 `e7a7a3bb4db31773b1b3a15ee33ae10e92d010d62c1c2d81653a64813f28644c`
  （`net_bt.py` + `static/settings.html` + 两个戳，`requires 1.28.49`）；
  整包 `mrrc-modern-src-1.28.50.tar.gz` **22,773,196 B**，
  SHA-256 `580bd6f188371228d34fe598cb44413847f720fc89433b47ac191088f8e72bd6`。

## [镜像线 v1.28.49 · FP45] — 2026-11-10 — FP 自己补齐服务与依赖：麦克风守护进程由服务端兜底

- **问题（FP44 做了一半）**：网页热修只能覆盖代码，装不了 `/etc/systemd/system` 的
  unit（没有 root），也不会跑 pip；一台没有 unit / 没有 `bleak` 的盒子会拿到
  `remote_mic.py` 却永远不会启动它。
- **服务端兜底**：`server.py` 新增 `_remote_mic_supervisor()`。`systemctl is-active
  mrrc-remote-mic` 为真时，镜像/git 装的 unit 继续持有麦克风，服务端不重复拉起；否则
  （没有 unit，或 unit 停了）服务端自己启动 `remote_mic.py`，缺失的 `bleak` / `dbus-fast`
  直接 `pip install` 进盒子自己的 venv（mrrc 拥有 venv，无需 root），随后监督重启；子进程
  日志并入服务端日志，服务端停止时一并终止。
- **单实例 flock**：`remote_mic.py` 启动时锁 `/run/mrrc/remote-mic.lock`。unit 与服务端
  兜底同时存在时后到者**阻塞等待**，前者退出（unit stop / server restart）后自动接管 ——
  不会两个 ATVV 客户端同时 `MIC_OPEN`，也不会让 unit 的 `Restart=always` 进入重启循环。
- **验证（W103D 实机）**：unit 持锁时服务端不拉起；停 unit 后服务端兜底启动；再启 unit
  的进程打印 `waiting`；重启服务端后 unit 接管；`pip uninstall bleak dbus-fast` 后重启
  服务端，日志出现 `installing bleak/dbus-fast`，18 s 后子进程拉起并连上遥控器。
- **对盒子来说**：1.28.44 / 1.28.46 / 1.28.47 → 整包 1.28.49；1.28.48 → 小热修。

## [镜像线 v1.28.48 · FP44] — 2026-11-10 — 蓝牙语音遥控器：麦克风进发射链路（ATVV）

- **新能力（AD-028 续）**：小米蓝牙遥控器 2 / 2 Pro 的语音键不只是 PTT —— 遥控器的
  麦克风也能作为发射 mic。它不是声卡，走 Google **ATVV**
  （`AB5E0001-5A21-4F05-BC7D-AF01F617B664`）：主机订阅 `…0003` 音频特征，语音键后
  （部分固件只发 `0x04`，没有单独的 `0x08`）回 `MIC_OPEN`（`0C 00`），收到
  **16 kHz 单声道 IMA ADPCM**（120 字节 / 15 ms），松手 `MIC_CLOSE`（`0D`）。
- **`remote_mic.py`**（新，`User=mrrc`）：BlueZ/bleak 连接、ATVV 状态机
  （`0x08`/`0x04` 每会话只开一次，避免刷屏）、ADPCM 解码（与
  `audioop.adpcm2lin` 逐位一致）、16→48 kHz 连续上采样、可调增益
  （`MRRC_REMOTE_MIC_GAIN_DB`，默认 12 dB）。断线后自动重连，并恢复被 bleak
  拆掉的 HID 链路，按键/PTT 不丢。
- **`server.py`**：新 `/run/mrrc/mic.pcm`（0600）原始 PCM socket，按 20 ms 切帧后走
  `_feed_tx_from_uplink` —— 与浏览器麦克风同一条路（盒级 `tx_mic_db`、录音 tap、
  `feed_tx_audio`）。PTT 仍由 `local_ctl` 的语音键负责，音频只在按键期间存在。
- **`local_ctl.py`**：Xiaomi 键位（`0x70028` 确定 / `0x700f1` 返回 / `0x7004a` 主页 /
  `0x70080` `0x70081` 音量）；音量键改为**能力驱动**：后端 `has_af_gain` 为真时照旧
  发 `af_gain`，为假（SunSDR2DX）时改发盒级 `rx_db`（网页 🔊 Vol 同一个数，
  −20…+30 dB，3 dB/步，可长按连发）。
- **识别不靠名字**：`find_device()` 名字不匹配时回落到“蓝牙总线 + EV_KEY”的第一台
  设备；`net_bt.scan()` 退回 `bluetoothctl` 时同时扫 BR/EDR 与 LE（ble-only 遥控器
  在 `scan bredr` 里永远不出现）。
- **服务层**：`mrrc-remote-mic.service`（镜像与 `mrrc_update.sh` 缺失时补装）；
  `requirements.txt` 加 Linux-only 的 `bleak` / `dbus-fast`。
- **测试**：`test_local_ctl` / `test_remote_mic` 共 69 项通过（无硬件）。

## [镜像线 v1.28.47 · FP43] — 2026-11-10 — FT-710 真频谱静默消失：两个库名指向同一份库，却载入了两个 D2XX 实例

- **现场（W103D 盒子 MRRC-BG1SB，2026-11-10）**：瀑布图只剩 S 表合成曲线，每次
  `scope_pipe` 启动都是 `spi_init_retry:attempt_N:error_1000` →
  `fatal:cannot_open_device`，`frames=0`；同一时刻 CAT 正常（`ID0800`、7.050 MHz、
  LSB、`TX0`）。**1000 = `FT4222_DEVICE_NOT_SUPPORTED`**（"this device is not a
  FT4222 chip"），而且 `FT_OpenEx` 是成功的 —— 失败发生在 `FT4222_SPIMaster_Init`。
- **根因**：`vendor/ftdi/libftd2xx.so` 从树里出厂的 symlink 变成了 `libft4222.so`
  的**拷贝**（两者 SHA-256 相同）。FTDI 的 Linux LibFT4222 静态链接 libftd2xx 并
  再导出其符号，于是两个路径名让 `dlopen` 载入**两个独立对象**、两张 D2XX 设备表：
  `FT_OpenEx` 在 A 里建的句柄，`FT4222_SPIMaster_Init` 在 B 里查不到。symlink 解析到
  同一个 inode，只载入一次 —— 这就是那份文件必须是 symlink 的全部理由。
- **为什么潜伏了两天**：坏布局只影响**新**启动的 pipe。11-09 01:39 起的那个 pipe
  早已把库映射进进程，一路正常到 11-10 08:27 服务器重启；而 pipe 只在有频谱客户端
  时才启动，于是故障一直没露头。
- **修复**：新增 `scope_libraries.load_ftdi_libraries()` / `classify_ftdi_pair()`。
  FT4222 库自带 D2XX API（Linux 是静态导出，macOS 是它链接的依赖）时，**同一个句柄
  服务两个槽位**，拷贝布局也能正常工作；否则（薄封装构建）照旧分开载入。
  `scope_pipe` 的状态行改为打**完整路径** + `d2xx=shared|separate`，并在第二槽位是
  拷贝时输出 `libs_warning:libftd2xx.so is a COPY of libft4222.so…`（`scope_producer`
  把它记为 WARNING）。旧的 `libs_loaded:ft4222=libft4222.so:ftd2xx=libftd2xx.so` 只打
  基名，正好看不见这类问题。同一处也接到 `scope_handler.py`（进程内老路径）。
- **验证**：盒子上把 symlink 复原后 `spi_ready:attempt_1:clk_div_6` + `first frame
  received — spectrum active (span=6, s_meter=129, wf1_max=139)`；另在**真机 + 真实
  的拷贝布局**下用新加载器复测：`shared=True`、`FT_OpenEx=0`、`FT4222_SPIMaster_Init=0`。
  `tests/test_ftdi_library_pair.py` 钉住分类（symlink / 拷贝 / 同尺寸不同内容）与
  单实例决策。文档：`packaging/box/vendor-ftdi.md` 新增「When it is a copy」一节。
- 交付：`mrrc-modern-patch-1.28.47.tar.gz` **18,473 B**，
  SHA-256 `7d86ee932948e9820dc728142e961c728bc43c79ced971a0cd43558f66cea8a7`
  （4 个运行时文件 + `version.txt`/`fixpack.txt`，`requires 1.28.46`）；
  整包 `mrrc-modern-src-1.28.47.tar.gz` **22,758,244 B**，
  SHA-256 `84876ca9325eeece03096f98e5d63f630631ab5152c6631741bce25d163392b5`。
  盒子侧点一次「升级」即走 18 KB 热修，不必拉整包。

## [镜像线 v1.28.46 · FP42] — 2026-11-09 — SunSDR2 DX 滤波器：新增 2.5 / 2.7 kHz，循环改由服务端表驱动

- **SSB/DIGI 滤波器新增 2.5 / 2.7 kHz**；现在完整循环为
  **1.8 / 2.4 / 2.5 / 2.7 / 3.0 / 3.3 kHz**（CW 仍为 0.4 / 0.8 / 1.2 kHz）。
  2.5 / 2.7 kHz 在 `VOICE_FILTER_WIDTHS` 中以索引 4/5 加入，索引 2/3
  继续表示 3.0 / 3.3 kHz，因此默认 3.0 kHz 与 CW 的 1.2 kHz 默认值都不变。
- **修掉滤波器按钮在 SunSDR 上失效**：Web/Android 的 `getNextFilter` 原来硬编码
  FT-710 的 `voice[9,13,17,20,23]` / `narrow[3,6,10,13,17,21]`。SunSDR 的索引只有
  0–5，点击后发出索引 9，服务端回 `Filter width command failed: 9`，UI 标签变成
  `--`。现在 `filter_table()` 下发 `voiceCycle` / `narrowCycle`，Web 与 Android
  按服务端顺序轮转；没有该字段的 FT-710/Yaesu 继续使用原策划表，行为不变。
- 静态资源 `ft710_ui.js` bump 到 `?v=44`，Service Worker 缓存 bump 到
  `mrrc-v60`；新增服务端表与 Android 轮转测试。
- 本版为**盒子线源码包**；桌面安装包仍为 v1.28.45（下一轮桌面重建时带入）。
- 产物：`dist/w103d/mrrc-modern-src-1.28.46.tar.gz` **22,756,125 B**，
  SHA-256 `fc9a456cebd3917ef7aaa44036586ab83219caf439a408657480454323f958ea`。

## [v1.28.45] — 2026-11-09 — 桌面安装包重建：追平盒子线 FP35–FP41（SunSDR2 DX、WDSP 可选、S 表）

- **桌面安装包自 v1.28.39 后首次重建**，把镜像线 FP35–FP41 的代码统一进 Windows/macOS
  安装包：SunSDR2 DX 原生 UDP 后端、四档 IQ 频谱、48 kHz 软件解调/SSB 调制、网络设置、
  PTT 确认/释放恢复，以及 700 Hz TUNE。
- **WDSP NR2/ANF** 现在随包提供可选原生库：macOS 使用随包 `libwdsp.dylib`+fftw，
  Windows 缺库时自动隐藏 NR/AN；NR/AN 按钮保留但**默认关闭**，默认接收链走 Python
  解调。点开后才建立 48 kHz 音频后处理。实验性 IQ 路径仍需 `MRRC_WDSP=on`。
- S 表改为每块只更新一次、250 ms 时间常数，消除高频闪动；NR/NB/AN/COMP/SQL/RF Gain/
  VFO-B/SPLIT/电台电源等能力位如实上报，Web/Android 隐藏不支持项。
- 盒子线 FP35–FP41 的全部修复同版进入桌面安装包；桌面安装包不含 SDRplay 服务/盒子
  运行期配置，SDRplay 仍是盒子镜像的可选组件。
- 本版为桌面双平台重建；产物大小与 SHA-256 见下方/发布清单。

## [镜像线 v1.28.45 · FP41] — 2026-11-09 — 盒子线：S 表平滑与单次更新

- **S 表高频闪动修复**：旧实现每个 3125-IQ 块更新两次（先从整个 `bb`，
  再从滤波后的 `band`，都是固定 0.7/0.3），等效时间常数约 40 ms，UI 看起来
  就是 25–50 Hz 的高频抖动。现在 Python 路径只在滤波后更新一次；WDSP 路径
  只在基带更新一次；系数改为 **250 ms 时间常数**，与 IQ 速率无关。
- 新增 `test_s_meter_has_time_based_ballistics`：一个 40 ms 强信号块后接
  一个静音块，S 表只能下降有限幅度，不能整段跟随。
- 盒子现场把 RX 下发电平从用户临时设置的 **+9 dB 调回 0 dB**（日志显示
  +9 dB 时约 5.7% 样本削顶）；需要更大音量请用浏览器 🔊 Vol，而不是盒子
  RX 增益。当前保持 **78k**、NR/AN 默认关闭、SDRplay 服务关闭。
- 产物：`dist/w103d/mrrc-modern-src-1.28.45.tar.gz` **22,755,835 B**，
  SHA-256 `46d573a2e5557cb445ecf1805a9b36c47590a5636f193407fa76c3b3d3b0fdad`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [镜像线 v1.28.44 · FP40] — 2026-11-09 — 盒子线：升级器处理只读文件 / 排除 macOS 动态库

- **盒子源码包不再携带 macOS 的 `libwdsp.dylib` / `libfftw3.3.dylib`**：
  `stage-tree.sh` 排除 `backends/sunsdr/vendor/*.dylib`。盒子只需 aarch64
  `libwdsp.so`，这也避免把只读的 Mac 库带进升级路径。
- **`box_update.stage_over()` 先 unlink 再 copy**：随包 vendor 文件可能是
  0444（原来的 fftw dylib），`shutil.copy2` 以 mrrc 身份写会 `EACCES`。
  FP39 的盒子升级就在 `libfftw3.3.dylib` 上失败并留下 `failed` 状态；
  现在只读目标会先删除/重建，源码模式仍保留。
- 新增 `test_read_only_target_is_replaced`（POSIX）与 stage-tree 排除规则；
  升级器版本号写入失败时仍走既有的回滚/告警路径。
- 功能与 FP39 相同：NR/AN 按钮保留、默认关闭；默认 Python 解调，
  点开才建立 48 kHz WDSP 音频后处理；`MRRC_WDSP=on` 仍只开实验性 IQ 路径。
- 产物：`dist/w103d/mrrc-modern-src-1.28.44.tar.gz` **22,755,746 B**，
  SHA-256 `de248526db2054a25f911124045bb1e6d3e06aa5786f9c85057e7dcdd22b3587`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [镜像线 v1.28.43 · FP39] — 2026-11-09 — 盒子线：NR/AN 按钮恢复，默认关闭

- **NR/AN 控件恢复**：WDSP 库存在时能力位即为 true，Web/Android 的 NR/AN
  按钮重新显示；默认状态仍是关闭。以前把“默认关”误做成“隐藏”，这次纠正。
- **默认音频不变**：未打开 NR/AN 时完全不创建 WDSP 处理器，接收链仍是 Python
  解调（干净、无 WDSP IQ 失真）。点开 NR/AN 后才建立 48 kHz 的音频后处理，
  AGC 关闭、固定增益 1，只做 NR2/ANF；再关闭时不再处理。
- **实验性 IQ 路径仍显式 opt-in**：`MRRC_WDSP=on` 才启用 3125→1024 分块后的
  IQ 前处理；该路径在 W103D 上仍不建议日常用。`profiles/sunsdr2dx.env` 保持 off。
- 盒子现场保持 **78k**、RX **0 dB**、TX mic **+6 dB**；`sdrplay.service` 已
  `disable --now`。FP39 把上述代码、能力和测试带进源码包。
- 新增/更新测试：默认态不创建 WDSP 音频处理器；NR/AN 打开后音频后处理
  真正运行并返回同块长；能力位与库可用性一致。
- 产物：`dist/w103d/mrrc-modern-src-1.28.43.tar.gz` **24,078,965 B**，
  SHA-256 `cdf68cdc664f96cf3ba1297d92367451b5696a0d58547552120e70959a055154`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [镜像线 v1.28.42 · FP38] — 2026-11-09 — 盒子线：WDSP 降噪改为默认关闭

- **WDSP NR2/ANF 改为显式 opt-in**：`MRRC_WDSP` 不再 auto，只有 `on` 才加载
  原生库；默认走 Python 解调，NR/AN 按钮隐藏。原因：FP37 修掉了 3125/1024
  的分块补零，但 WDSP IQ 路径在 W103D 上仍有可闻失真，不能作为默认接收链。
- `profiles/sunsdr2dx.env` 改为 `MRRC_WDSP=off`；盒子现场 env 也已写入
  `MRRC_WDSP=off`，78k、RX 0 dB、TX mic +6 dB，音频走 Python 解调。
- `sdrplay.service` 在不用 SDRplay 的盒子上已 `disable --now`；镜像默认仍按
  AD-029 安装该功能，若构建/重刷时确定不用，可设 `MRRC_SDR=off`。
- 新增默认关闭回归测试：库存在但未设 `MRRC_WDSP=on` 时 `wdsp_available()`
  必须为 False，NR/AN setter 必须返回 False。
- 产物：`dist/w103d/mrrc-modern-src-1.28.42.tar.gz` **24,078,180 B**，
  SHA-256 `c4c8d308ab4165432d6e0516e92a462a35b61d33729e52fdf42a556475a9066f`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [镜像线 v1.28.41 · FP37] — 2026-11-09 — 盒子线：修复 SunSDR WDSP 音频失真

- **WDSP IQ 分块修复**：引擎每次交付 3125 个 IQ 样本，而 WDSP 环是 1024 IQ；
  把 3125 整块交给 `process_iq()` 会让 `want = n * ratio` 长期欠载，每个输出块
  被补上约一半静音 —— 听感就是严重的“变形/失真/嗡嗡”。现在按 1024 IQ 切片喂入，
  余数带入下一次调用，每个切片恰好产出 205（78k）/103（156k）个音频样本。
- 新增 `test_engine_sized_blocks_do_not_pad_silence`：用 2 秒单音检查稳态
  48 kHz PCM 的静音比例和最长连续静音段，防止这个块长契约再漂移。
- 盒子现场同时把 RX 下发电平从 **+5 dB 调到 0 dB**（`audio-levels.json`），
  削顶计数停止增长；`sdrplay.service` 在不使用 SDRplay 的盒子上已
  `disable --now`，不再常驻 `sdrplay_apiService`。
- 产物：`dist/w103d/mrrc-modern-src-1.28.41.tar.gz` **24,078,155 B**，
  SHA-256 `653a6b0981509321df57a356eb6e2288823e6acb500e42a0e354e57d23b72c4e`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [镜像线 v1.28.40 · FP36] — 2026-11-09 — 盒子线：SunSDR2 DX WDSP NR2/ANF + 控制能力位矫正

- **WDSP 原生 RX DSP**：`backends/sunsdr/wdsp.py` 是逐符号 ctypes 绑定；随包提供
  aarch64 `vendor/libwdsp.so`、macOS `vendor/libwdsp.dylib`（`@loader_path` 链接同目录
  fftw）与 GPL 源码 `vendor/wdsp-src/`。`MRRC_WDSP=on/off/auto`，缺库时自动退回
  Python 解调，NR/AN 按钮按能力位隐藏。
- **NR2 / ANF 真正可用**：NR Level 1–15 映射到 WDSP 0–100；AN 自动陷波；
  RX 在基带上先做 NR2/ANF 再解调。WDSP 的 **SNB 不启用**（`snb.c` 有 use-after-free，
  开启会崩整个服务进程），NB 改为 MRRC 自己的软件脉冲抑制，NB Level 0–10 控制门限。
- **能力位矫正**：`RadioCapabilities` 新增 NR/NB/COMP/SQL/RF Gain/AF/Mic/Split/VFO-B/
  电台电源等字段；SunSDR 如实上报不支持项，Web/Android 隐藏，server 对不支持的
  NR/NB/AN/COMP/SQL/RF Gain/Mic/AF/Split/VFO-B 不再“乐观更新”假状态而是回 error。
  COMP/SQL/RF Gain/VFO-B/A=B/SPLIT/电台电源在 SunSDR 页面隐藏；AGC/滤波/ATT/PRE/
  DRIVE/PTT/TUNE/频谱/录音/FT8 保留。
- **W103D 实测**：WDSP 处理 78k 约 12.7% 单核（Python 解调基线 20.9%）、156k 约
  15.4%、312k 约 20.6%；整机 156k 约 66% 单核、无持续事件循环 lag。78k 仍是默认，
  156k 可日常用，312k 只作实验。非盒子平台不限制 CPU；macOS 用随包 dylib，Windows
  缺库时自动只保留软件 NB。
- 源码包新增 `vendor/wdsp-src/`（GPL-2.0-or-later，含 COPYING）并随 `libwdsp` 同包
  分发；`packaging/pyinstaller` 收 `backends/sunsdr/vendor` 与 `backends.sunsdr.wdsp`。
- 产物：`dist/w103d/mrrc-modern-src-1.28.40.tar.gz` **24,077,828 B**，
  SHA-256 `ba617858426dcb504b2e0108dead0adb491c90f3c766ea7575f51b0c482e9292`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [Unreleased] — 2026-11-08 — SunSDR2 DX 原生网络后端

- 新增 `MRRC_RADIO_MODEL=sunsdr2dx`：UDP 控制、四档 IQ 频谱、48 kHz 软件解调/SSB 调制、遥测、录音、FT8、CQ 与标准浏览器/手机协议。
- 设置页按网络机型显示电台地址和可选本机绑定地址，不再要求串口、波特率或 USB 声卡；新增 `_diag_sunsdr.py` 与操作手册。
- 从 `~/HAM/sunsdr` 参考实现移植现场验证过的行为：频谱 +IF 旋转到 VFO 居中（修掉 30.5 kHz 频率轴偏移）、TX 200-sample 起始斜坡、PTT ON 2 秒未确认重发一次、TX 欠载重灌注 8 包、`DUCC_NUM_THREADS=1` 规避 macOS scipy fork 崩溃；AM/FM/CW 键控显式拒绝，采样率切换后保持 LSB/USB 边带；`_diag_sunsdr.py` 修正 `avg_w` / `pa_temp_c` 字段名。
- 保持 `verified=False`，发射默认关；AM/FM/CW 发射不开放，S 表未校准，不虚构 SWR/ALC。桌面安装包本轮未重建；盒子线以 **1.28.39 · FP35** 源码包交付。

## [镜像线 v1.28.39 · FP35] — 2026-11-08 — 盒子线：SunSDR2 DX 原生网络后端

- 盒子源码树新增 `MRRC_RADIO_MODEL=sunsdr2dx`：UDP 50001/50002 控制与 IQ、四档
  39062/78125/156250/312500 S/s、48 kHz 软件解调/SSB 调制、遥测、录音、FT8、CQ 和
  标准浏览器/手机协议；无串口、无 USB 声卡。
- 从 `~/HAM/sunsdr` 参考实现移植现场验证行为：频谱 +IF 旋转到 VFO 居中（修掉
  30.5 kHz 频率轴偏移）、TX 200-sample 起始斜坡、PTT ON 2 秒未确认重发一次、
  TX 欠载重灌注 8 包、`DUCC_NUM_THREADS=1` 规避 macOS scipy fork 崩溃；AM/FM/CW
  键控显式拒绝，采样率切换后保持 LSB/USB 边带。
- **W103D 可行性**：M2 上 RX 解调 + 850-bin 频谱 + TX 调制合计 3.01% 单核；
  按仓库既有 A53@1.8 ≈ 0.57× Pi 4 系数外推约 60%，再加现有 Opus/WS 约 30% →
  **约 90% 单核**。因此盒子线建议只用 **78k**；156k/312k 未验证且很可能跟不上。
  W103D 真机尚未复测（盒子上 `bench` 与四档 IQ 验收仍是待办），发射默认关
  （`profiles/sunsdr2dx.env` 写 `MRRC_ALLOW_UNVERIFIED_TX=0`），S 表未校准，
  不虚构 SWR/ALC。首次发射必须假负载。
- 源码包现在把 `packaging/common/profiles/*.env` 落到包的 `profiles/` 根，
  源码升级后 `mrrc-radio list/use` 也能看到新机型；同时排除本机
  `audio-levels.json`，避免把开发机的 TX/RX 增益带到客户盒子。
- 产物：`dist/w103d/mrrc-modern-src-1.28.39.tar.gz` **20,235,271 B**，
  SHA-256 `3a4391d7cf45ebcbb99071b801f3c0f2167c8b3dc07a087fa809c17dca9ba673`。
  本次是盒子线源码/FP 交付，不重建桌面安装包。

## [v1.28.39] — 2026-11-07 — 桌面安装包重建：追平镜像线 FP20~FP34（含 Yaesu 天调 AC 命令修正、协谷 G7250）

自 1.28.23 桌面版后镜像线已发 FP20~FP34（v1.28.24~v1.28.38），本版把这些修复统一
重建进 Windows 桌面安装包（版本号跳过镜像线已占用的 1.28.24~1.28.38，取 1.28.39）。

### 本版相对 1.28.23 的关键变化

- **Yaesu 天调 AC 命令形状修正**（FP34）：FTDX101MP/FTDX10/FTDX101D/FTX-1 的 ATU
  开/关/调谐键之前发 `AC0`/`AC1`（单数字）被电台静默忽略，现改为 `AC000`/`AC001`/
  调谐触发（FT-991A 为 `AC002`）。
- **协谷 G7250 接入**（FP33）：USB 走 Icom CI-V，网口走裸 IQ 做真频谱。
- **FT-991A 转硬件已验证**（FP31）：默认发射门禁解除。
- **FT-710 频率显示多一个「1」**（FP32）、**没有频谱的机型不再烧 86% 上行**（FP31）、
  **TX 音频写线程被 CAT 抢执行器**（FP28~FP30）、**2 m/70 cm 机型频率窗口**（FP23）、
  **损坏的 wheel 吃掉 FT8**（FP24）、**AI 助手网关上线**（FP20）。

## [镜像线 v1.28.38 · FP34] — 2026-11-07 — Yaesu 天调 AC 命令形状修正：FTDX101MP 的 ATU 设置无效

现场（BG7ZHS，诊断包 `20261107-085055-43fa`，FTDX101MP）：ATU 设置无效，其余按键
（模式/NR/NB/VFO/A-B/COMP/AMP/ATT）都正常，频率也同步。

根因在共享 Yaesu 核（`backends/yaesu/cat_core.py`）的 `set_tuner`：

- 旧代码发 `AC{value}` = `AC0`/`AC1`/`AC2`（单数字）；
- 正确格式是 `AC` + P1P2P3：P1=0、P2=0（标准天调，P2=1 无效），P3=0(OFF)/1(ON)/调谐触发。
  FT-710 的现场验证路径就是 `AC000`(关)/`AC001`(开)/`AC003`(调谐)（`backends/ft710/cat_controller.py`）。
- 电台静默忽略 `AC0`/`AC1`，所以界面上点 ATU 没反应。本仓自己的 FTX-1 一致性审计
  （`docs/ftx1-technical-analysis.md` §12）早就标了 `AC`「形状错」。

修法：

- `set_tuner(0/1/2)` 改为 `AC000`(关)/`AC001`(开)/`tuner_tune_cmd`(调谐)。调谐触发位按
  profile 走：FTDX10/FTDX101D/FTDX101MP/FTX-1 是 `AC003`，FT-991A 是 `AC002`（CAT 手册 p.5）——
  保持 profile 驱动、无机型分支。
- `set_tune()` 的 `tune_via="atu"` 分支同步修正（同样的 `AC0`/`AC1` 形状错，当前无 profile
  走这条路径）。

测试 3351 → 3355（`test_yaesu_cat_core.py` 新增 4 条）。

**这是盒子源码包通道（FP）的一次交付**：桌面安装包未重建，`MRRC.iss` 仍停在 1.28.23；
盒子升级到 `1.28.38 · FP34` 后即可用到修复。FTDX101MP 仍是未验证机型，TUNE 键（载波路径）
仍受发射门禁限制，需 `MRRC_ALLOW_UNVERIFIED_TX=1` 解锁；ATU 开/关/调谐键（AC 路径）不受限。

## [镜像线 v1.28.37 · FP33] — 2026-11-07 — 新增协谷 G7250：CI-V 控制 + 网口 IQ 真频谱

第一台非 Icom／非 Yaesu 的机型（`MRRC_RADIO_MODEL=g7250`）。两条控制面，
都不是猜的，来源都写在代码注释里：

- **USB 串口＝Icom CI-V**（协谷 X6100/X6200/G90 的既有方言），默认 **115200**。
  协谷不公布 G7250 的 CI-V 地址，所以连接时依次试 **0xA4 → 0x88 → 0x70**，
  留下第一个能答频率读取的那个并写进日志；`MRRC_G7250_CIV_ADDR` 可钉死。
- **网口＝裸 IQ 基带**（不是 wfview/Icom 那套 LAN 协议）：电台在 **UDP 50002**
  收 14 字节调谐帧，往 PC 的 **50001** 推 768 字节 int16 I/Q 包（48 kS/s = ±24 kHz）。
  配 `MRRC_G7250_LAN_IP` 后瀑布来自这条流（真频谱），不配就退回 S 表合成瀑布。

需要注意的取舍：

- **没有 CI-V `0x27`**：这台机器不提供 CI-V 频谱，所以 `scope_on` 不再轮询、
  `set_scope_*` 不动作，避免每 2 秒一个 `FA`。前端零改动——span 表仍由
  `capabilities.scope_spans` 重建，本机型只有一档 `{0: 24000}`。
- **调谐写两条链路**：`set_frequency()` 既发 CI-V 也发 LAN 调谐帧；IQ 中心只认后者。
- **发射默认关**：未实测机型，`MRRC_ALLOW_UNVERIFIED_TX=1` 才允许键控（释放永不拦）。
  表头曲线、天调形式、USB 声卡名都还是 `TODO(hw-verify)`，等第一台真机用
  `_diag_civ.py` 回填。
- 顺带把 `CivController.connect()` 改成**画像里没有 Transceive 设置项就不发**——
  猜一个 `1A 05` 载荷可能改到无关参数。

接入说明：网页 <a href="https://www.vlsc.net/mrrc_modern/g7250.html">g7250.html</a>（仓库内
`docs/G7250_USER_GUIDE.md`），含两条线、真频谱开启四步、发射门禁与首次上车检查清单。

**这是盒子源码包通道（FP）的一次交付**：桌面安装包未重建，`MRRC.iss` 仍停在 1.28.23；
盒子升级到 `1.28.37 · FP33` 后即可选到新机型。

测试 3327 → 3351（159 → 160 模块）。

## [镜像线 v1.28.36 · FP32] — 2026-11-01 — FT-710 频率显示多出一个「1」：FP23 忘了 bump 缓存版本号

现场（FT-710）：「频率显示多了 100M」。根因不是渲染逻辑，是**缓存**：

- FP23（v1.28.27）给页头加了百 M 位 `<span class="freq-digit freq-lead" id="f100m">1</span>`，
  并在 `ft710.css` 里加了 `.freq-lead { display: none; }`；
- 但 `index.html` 里 `ft710.css?v=27` 与 `ft710_ui.js?v=40` **一个都没动**。

于是浏览器拿到**新 HTML**（多了那个 span）、却还在用**旧 CSS/JS**（没有那条 `display:none`、
也没有 `f100m` 的渲染）—— 那个默认文本 `1` 就直接显示出来了。所有机型都受影响，FT-710 最显眼。

### 修法（三层）

1. **立刻 bump**：`ft710.css?v=27→28`、`ft710_ui.js?v=40→41`，`sw.js` 的 `mrrc-v57→v58`
   与它的预缓存清单同步。
2. **失败安全**：`#f100m` 加上 `hidden` 属性 —— 作者样式
   （`#freq-display.wide .freq-lead{display:inline}`）照常覆盖它，但**即使 CSS 还是旧的**，
   浏览器内置的 `[hidden]{display:none}` 也会把它藏住。这类"新 HTML + 旧 CSS"的组合从此不再露数字。
3. **守卫换成内容哈希**：原来的守卫把 `?v=27`/`v=40`/`mrrc-v57` 这些**字面量**钉住，
   所以文件改了它照样绿 —— 漂移就是这么过去的。新增
   `test_every_cached_asset_version_tracks_its_content`：按 `sw.js` 的预缓存清单逐个比对
   **sha256 前 12 位**，改文件不 bump 就红，并提示新值该怎么填。已实测：改动 css 一个字节即失败。

### 验证

- 全套件 3326 → **3327**；新增守卫已用"改一个字节"验证会失败。
- 浏览器侧：升级后首次加载会因 `?v=` 变化重新取 CSS/JS，`sw.js` 的 `CACHE` 换代后旧缓存被清。
  若仍看到那个 `1`，硬刷新一次（或退出重进），是因为旧 SW 还在接管当前页面。

## [镜像线 v1.28.35 · FP31] — 2026-11-01 — 没有频谱的机型不再烧 86% 的上行带宽；FT-991A 转为硬件已验证

### 合成频谱不再重复发送同一张图（实测省 86% 上行）

现场（BG7MWR 的 W103D + FT-991A）：会话遥测连续三条都是

```
uplink spectrum 298.0 / 291.2 / 307.8 kbps, audio_rx 51.7 / 48.3 / 42.6 kbps
```

**频谱占了上行的 86%**，而这台机型根本没有频谱数据（`Spectrum broadcast active:
S-meter fallback, 1701 bytes/frame`）—— 合成曲线只随 S 表变化（本机约 2.4 Hz），
却按 `SPECTRUM_BROADCAST_FPS`（30 Hz）把**同一份 1701 字节**发了 30 次/秒。

修法：回退路径与"重复帧检测"合流 —— 与上一次**逐字节相同**的合成帧直接跳过这一拍
（客户端本来就握着那一帧，画面没有任何变化）。发送速率自动落到 S 表的更新速率。
真频谱路径不受影响（它本来只在 `_frame_count` 前进时发）。

预期：同一场景频谱上行 300 kbps → 约 25 kbps，总上行从 ~350 kbps 降到 ~75 kbps；
山区/4G 链路上的卡顿与流量同比例下降。

### FT-991A 转为「硬件已验证」

见下一条（今天在真机上验到的项与"未验证项"清单）。

### 验证

- 全套件 3324 → **3326**（新增两条：不变量帧只发一次；S 表变化时照常逐帧动画）。
- 待真机复测：观测遥测行的 `uplink spectrum` 应降到几十 kbps。

### FT-991A 转为「硬件已验证」机型（同上一条发布）

**FT-991A（`ft991a`）从「未验证」列表移出。** 今天在一台真机上（BG7MWR 的 W103D
aarch64 + FT-991A，v1.28.25 → 1.28.34，两轮诊断包 + 四次现场协助会话）实际看到：

- `ID;` → `ID0670;`（身份对）；
- `FA/MD0/SM0/SH0/SQ0/AG0/RG0/PC/PA0/RA0/GT0` 全部读回正确，频率跟着旋钮跨 HF 与
  2 m/70 cm（7.068 / 14.270 / 29.600 / 119.0 / 144.5 / 435.0 / 438.5 MHz）；
- `NL0;` 应答 `NL0003;`、`RL0;` 应答 `RL001;`/`RL007;`，**电平现在真的写得进去**
  （三位变两位的修复见 v1.28.29）；
- 发射电表 PO/SW/ALC/COMP 在真实发射中读出；PTT 与 USB 声卡（44.1 kHz, hw:1,0）
  双向通语音；CAT 链路实测 4800 bps（菜单 031 出厂值）、单次查询 21.6 ms。

**没有验证到的**（因此不计入已验证）：内置天调（`AC002`）、C4FM/AM-N 模式、
以及 Vd/Id 电表（这个后端从来不轮询它们）—— `unverified_meters` 只保留 `("vd", "id")`，
不再把已经读到的 S/PO/SW/ALC/COMP 说成"未验证"。

改动：

- `backends/yaesu/yaesu_profiles.py`：`verified=True`、`tx_gated=False`，
  `provenance["model_overall"]` 改写为这次的验证记录（含"未验证项"清单）；
- `packaging/common/profiles/ft991a.env`：不再写 `MRRC_ALLOW_UNVERIFIED_TX`
  （已验证机型不该有这个键，与 ft710/ic7300 一致）；
- 设置页「实验机型的发射」卡片不再列出 FT-991A（未验证机型 9 → 8）；
- 相关守卫用例按新事实拆分：**只有 FT-991A 免门禁**，其余五台 Yaesu 与三台 Icom 照旧；
  `test_mrrc_radio` 的"缺 profile 时回落 gated"改用 FT-891（已验证机型缺 profile 仍应报错）。

发射门禁的实际效果：这台盒子的 `MRRC_ALLOW_UNVERIFIED_TX=1` 不再需要（留着也无害），
启动日志里那条「NOT hardware-verified — transmit is ENABLED by env override」会消失。

## [镜像线 v1.28.34 · FP30] — 2026-11-01 — 堵住最后一环：TX 音频写线程被 CAT 抢执行器（45.2 vs 50 帧/秒）；并装上事件循环停滞探针

FP29 也没修好。这次把诊断行读出来了，它直接把话说完：

```
TX queue overflow: queued=420 ms (21 frames, cap 400 ms),
                   just fed 20 ms in one call, last write 213 ms ago
```

- `just fed 20 ms in one call` → **不是浏览器突发**（一次一帧，正常节奏）；
- `last write 213 ms ago` → **写线程 213 ms 没成功写一帧**；
- 吞吐账：`frames=828 written=750` → **45.2 帧/秒**，而实时需要 50.0 → 欠 10%，
  队列因此一路涨到 400 ms 上限并稳定丢帧（828 帧丢 63，7.6%）。

### 真因

`_audio_tx_drain_loop` 用 `asyncio.to_thread` —— 那是**默认执行器**，和每一次 CAT 查询共用
（`cat_core._read_until` 的 10 ms 轮询循环就住在里面）。发射期间轮询约 34 次/秒，音频写线程
抢不到执行机会。**音频被迫排在控制流量后面**，这个优先级顺序本身就是错的。

### 修法（两条）

1. **TX 音频写改用专属单线程执行器**（`_TX_AUDIO_EXECUTOR`，`thread_name_prefix="txaudio"`）：
   CAT 再怎么忙也碰不到它。
2. **装一条事件循环停滞探针**：`_event_loop_lag_probe()`，50 ms 心跳，实际延迟 ≥100 ms 时每 5 秒
   报一次（带「发射中/接收中」与客户端数）。这条不是为这次修的——它让"是不是被事件循环堵了"
   以后一眼可判，而不是像今天这样连发三个版本才问到点子上；诊断包里也有它的价值。

### 三次尝试的记录（照实写）

| 版本 | 改了什么 | 结果 |
| --- | --- | --- |
| FP27 | 把节奏从 ×6 改成 ×1.83 | **引入**了丢帧（此前长发射为 0） |
| FP28 | 降 TX 表计档 183→275 ms | 无效（721→12、588→20、456→14） |
| FP29 | 发射期间设置/慢档停摆 + 溢出诊断 | 无效，但诊断行给出了定性依据 |
| **FP30** | **TX 写用专属执行器 + 循环停滞探针** | 待真机复测 |

### 验证

- 全套件 3322 → **3324**（含"TX 写必须交给线程""必须有专属执行器""探针必须被启动"三条守卫）。
- 待复测：升级后发一次 10 秒长发射 —— 期望 `queue_drops=0`；若仍有，日志里会有
  `Event loop stall: …` 与/或新的 `TX queue overflow` 行，两者一起就能定位到具体是哪一段阻塞。

## [镜像线 v1.28.33 · FP29] — 2026-11-01 — 发射丢帧的真凶：成批的设置档，不是表计档；附一条能定案的诊断日志

FP28（把 TX 表计档从 183 → 275 ms）**没修好**，而且更长的发射丢得更多：

```
FP25（×6）      307/307/272/271 帧（5.4-6.1s）   drops = 0
FP27（×1.83）   319→5  250→4  205→5                ≈ 0.8 帧/秒
FP28（TX 表计 275ms） 721→12  588→20  456→14       ≈ 1.0-1.7 帧/秒
```

结论：**表计档不是元凶**。真正的差别是 FP27 把**所有**档都加快了 3.3 倍，其中
**设置档是"10 次查询连着发"的突发**（Yaesu 家族 10 项）——4800 上约 300 ms 的串口线程连续占用，
和 TX 音频写线程抢同一个 `to_thread` 默认执行器。5 秒以下的小发射恰好躲开它，长发射必定撞上。

### 修法

- **发射期间，设置档与慢档停摆**（`_skip_while_transmitting()`）：没人会在键着的时候去调 preamp/att/AGC/静噪；
  VFO 档、TX 状态档、TX 表计档照常（它们只有 1-5 次查询，界面还需要）。
- **加一条能定案的诊断**：每个 TX 会话第一次溢出时打一行
  `TX queue overflow: queued=N ms (N frames, cap 400 ms), just fed N ms in one call, last write N ms ago`
  —— `last write` 大 = 事件循环被堵（停滞），`just fed` 大而 `last write` 小 = 浏览器/网络成批投递（突发）。
  这两种在会话汇总里长得一模一样，光看 `queue_drops` 永远分不清。

### 验证

- 全套件 3321 → **3322**。
- 待复测：升级后再发一次 5-10 秒长发射 —— `queue_drops` 应为 0；若仍不为 0，那行 `TX queue overflow` 会直接
  指向是"停滞"还是"突发"，不必再猜第三次。

## [镜像线 v1.28.32 · FP28] — 2026-11-01 — 发射时丢 100 ms 音频：FP27 的节奏把 TX 音频写线程挤掉了

这是在真机上用运营者的实际发射抓到的，**是 FP27 引入的回归**：

```
12:54（FP25, ×6）     frames=307/307/272/271（6.1s/5.4s）   queue_drops=0
13:22–13:25（FP27）   319→5   250→4   205→5   …但 189/115/83 → 0
```

- **只有发射期间、且只有超过约 4 秒的发射**会丢 4-5 帧（4×20 ms ≈ 80-100 ms，SSB 上是一处可闻的断音）。
- 机理：发射时 TX 电表档是 `0.1 s × 节奏` = 183 ms，每轮 **5 次查询**（PO/SWR/ALC/COMP/S）
  ≈ 27 次/秒、约 810 ms/s 的串口线程占用。这些查询走 `asyncio.to_thread`，与
  TX 音频写线程共用同一个执行器 —— 表计刷新把音频写挤出去，队列碰到 400 ms 上限就开始丢最旧的帧。
  FP25 时这一档是 600 ms（8 次/秒），所以长发射也不丢。
- 修法：`_tx_meter_floor()` —— 发射表计档最多占链路 50%：
  `max(0.1, 5 × 单次查询成本 / 0.5)`。4800 → 275 ms；**19200 及以上仍是 100 ms，不受影响**
  （38400 的 floor 算下来 56 ms，低于该档本来就用的 100 ms）。

### 验证

- 全套件 3319 → **3321**（占用率与"快链路不受影响"各一条）。
- 待复测：升级后再发一次 5 秒以上的长发射，`queue_drops` 应为 0。

## [镜像线 v1.28.31 · FP27] — 2026-11-01 — 4800 波特上的最佳档位：按实测成本定节奏，界面刷新快 2.3 倍

运营者确认电台就是 4800（菜单 031 改不动/不必改）。既然 4800 是固定条件，就必须算清楚**这条链路到底
能做多快**——真机实测（同一根 tty，每项 7-8 次取中位数）：

```
ID;   3+7 字节  23.3 ms      MD0;  4+5  字节  20.9 ms
SM0;  4+7 字节  25.5 ms      FA;   3+12 字节  34.8 ms
连发 10 次     21.6 ms/次  →  46 次/秒
```

### FP24 的 ×6 是错的（过头 3 倍）

成本模型是「固定 ~2.5 ms + 字节数 × 10 / 波特率」：4800 的一次 12 字节查询 27.5 ms，
38400 只要 5.6 ms —— **差 4.9 倍，不是 8 倍**。当初 FP24 拿"整圈循环时间"当"单次查询成本"，
用 `38400/波特率` 算出 ×8 再截到 ×6，于是把界面刷新白白压到 1.29 圈/秒（实测），
而链路其实只占用 15%。

### 现在用「占用率预算」

- 常数如实写下：固定开销 2.5 ms、平均每查询 12 字节、名义档位表要 ~30 次/秒。
- 规则：**轮询最多占用链路的 45%**，于是 4800 → ×1.83（100 ms 档变 183 ms），
  9600/19200/38400 全部 ×1（不受影响，FT-710 与 CI-V 的流逐字节不变）。
- 45% 是留白的取舍：**PTT、调谐、记忆召回本来就抢占轮询**（`_cancel_polls`），
  交互路径最多等一次在途查询（4800 上约 30 ms），所以轮询不必留到 85% 的空闲。
- 那行提示也改成报实测数字：`CAT link at 4800 baud (~27.5 ms per query) — poll intervals ×1.83 so the port stays under 45% busy.`

### 预期效果（下次重启即可见）

- 100 ms 档：600 ms → **183 ms**，即频率/模式/S 表刷新从 ~1.29 圈/秒到 ~2.5 圈/秒（**约 2 倍**）；
- 设置档 12 s → 3.7 s，VFO 档 3 s → 0.9 s；
- 链路占用稳定在 45%，比原来的 15% 高、比无节制的 95% 低。

### 验证

- 全套件 3318 → **3319**（模型、占用率、日志各有用例；`_query_cost` 对着实测表钉死）。
- 真机数据如上表；**升级后按日志里的 `~27.5 ms per query` 与 `×1.83` 复核**。

## [镜像线 v1.28.30 · FP26] — 2026-11-01 — 「4800 是哪来的？」：连接设置一保存就把操作员的 baud 改回机型默认

起因是运营者的一句反问（盒子明明是 38400，日志却老说 4800）。查下来 4800 有三个来源，
其中第三处是真缺陷：

1. **电台本身的出厂值**：FT-991A 菜单 **031 CAT RATE** 出厂就是 4800 bps（Yaesu 规格表与
   microHAM 的设置表都这么写）。真机复测（同一根 tty 上两种速率各试两次）：
   `@38400 → b'\x80\x00\x80\x80…'`（把 4800 的流按 8 倍采样，帧全乱）、
   `@4800 → b'ID0670;AG0100;RG255;'`（真帧）。所以那台电台此刻确实跑在 4800。
2. **启动探测的阶梯**：`CAT_RATE_LADDER = (4800, 9600, 19200, 38400)`，配置的 38400 静默时
   按这个顺序试，先试 4800 —— 这条提示本身是对的。
3. **连接设置保存（缺陷）**：对话框没有 baud 字段，保存时却**无条件**写
   `MRRC_BAUD_RATE = default_baud_for(model)`。V2.33 当年这样做是为了修 IC-7300 继承
   FT-710 的 38400（CI-V 频谱起不来），但代价是：**任何一次保存**（换个声卡、改个口令）
   都会把操作员特地调成 38400 的 FT-991A 打回 4800。

修法：`config.baud_for_save(model, stored_env)` —— 机型没变就**保留**已存的值，只有机型
切换或压根没存过才写机型默认。V2.33 的修复保留（换机型仍然重新对齐），但不再降级电台。
5 条用例钉住这四种组合（未变/切换/空/大小写空格）。

### 验证

- 全套件 3313 → **3318**。真机证据如上（两种速率的原始字节）。
- 盒子 FP26 源码包 + 补丁见 latest.json；升级后可以放心点「连接设置」保存了。

## [镜像线 v1.28.29 · FP25] — 2026-11-01 — 真机验回三件事：`RL` 多写了一位数（NR 电平从来没设进去过）、启动时的假停滞、`NL` 是对的

FP24 上线后在同一台真机（BG7MWR 的 W103D + FT-991A）复测，拿到三条硬证据：

### `RL` 是 P1 + **两位**，代码发的是三位 —— NR 电平从来没设进去过

- 复测方式：用带认证的 WS 直接下发 `nr_level=7`，看服务端自己的回读告警。日志：

  ```
  NR level set to 7 but the radio reports 1 — the radio did not take the command
  (check the RL command width)
  ```

  电台对 `RL0;` 的应答是 `RL001;` —— P1（`0`，Fixed）+ **两位**电平。而这条分支发的是
  `RL0{level:03d}` = `RL0007;`，电台根本不应答，所以**家族里除 FTX-1 以外的每一台**
  （FTDX10/FTDX101D/MP/FT-891/FT-991A）NR 电平都只写不生效；FTX-1 分支本来就用两位，
  这就是为什么只有它好使。Hamlib 同形：`newcat.c:4569` 写 `RL0%02d`。
- 同一次下发里 `nb_level=3` **没有**告警，`NL0;` 应答 `NL0003;` —— `NL` 是 P1 + 三位，
  现有 `NL0%03d` 是对的，**不改**。
- 顺手删掉一条把这个缺陷钉成期望值的旧测试（`test_family_nr_level_stays_three_digits`
  断言 `RL0005;`）。真机证据与它冲突时，错的是测试。

### 启动时那条假「采集停滞」还有一半没修

- FP24 修的是「锚点在进程启动时刻」那一半：现在锚点跟着采集流打开时刻走（真机日志从
  `no PCM for 8 s` 变成 `4 s`，说明改对了）。
- 剩下的一半是真硬件行为：FT-991A 的 ALSA 采集流 `open()` 返回后要 **约 5.4 s** 才吐出
  第一个 PCM（实测 `RX audio started` 12:08:12.777 → 首个 PCM 12:08:18.2）。3 s 看门狗
  先响，重开一次流，而重开在 120 ms 内就有数据 —— 于是每次启动都多一条 WARNING、多一次
  无谓重开，还让 FT8 时间轴丢 0.8 s。
- 修法：**从没吐过第一个字节的流**多给 `RX_FIRST_PCM_GRACE_S = 8 s`；一旦有过数据，
  grace 归零，真停滞照旧 3 s 报警。

### 复测确认没问题的

- `dev_tools/verify_venv.py` 在盒子上跑通：`OK — 4184 files match their RECORD hashes`。
- `CAT link at 4800 baud — poll intervals ×6 …` 按设计出现。
- `NL` / `RL` 的原始应答形状都拿到了（`NL0003` / `RL001`），这正是当初加那条 INFO 的用途。

### 验证

- 全套件 **3310 → 3313**（+3，另删 1 条钉缺陷的旧用例）。
- 真机：`nr_level` 回读告警由「设 7 报 1」复现原始缺陷；修复后的 `RL007;` 形态与电台
  应答宽度一致（Hamlib 同形）。
- **待复测**：升级后再下发一次 NR 电平，应不再出现 `did not take the command` 告警。

## [镜像线 v1.28.28 · FP24] — 2026-11-01 — 损坏的 wheel 悄悄吃掉 FT8；4800 波特把串口跑满；重启后协助窗口变黑洞

来源：BG7MWR 的 W103D + FT-991A（包 `20261031-171247-5ec1`，现场协助窗口两轮）。
起因是「很多功能要真机确认」，真正确认出来的是四个**与电台无关**、但会让盒子静默丢功能的缺陷。

### FT8 在这台盒子上从来没活过（根因：venv 里两个二进制被截断）

- **RECORD 校验对不上**：`numpy/random/mtrand*.so` 与 `scipy/linalg/_flapack*.so`
  装进镜像时被截断（`pip` 报成功，`import numpy`/`import scipy` 也都过），
  `import numpy.random` 抛 `UnicodeDecodeError: ... byte 0x80 in position 0`。
  `ft8/runtime.py` 会 `import scipy.signal`，于是**每一次启动**都
  `FT8 composition failed — running SSB-only`（50/50 次），界面看着正常。
  现场修法：`pip install --force-reinstall --no-deps numpy==2.2.6 scipy==1.14.1` +
  重启，FT8 引擎随即起来（`FT8 engine started at boot`、每槽 `slot … result(s)`）。
- **防复发**：新增 `dev_tools/verify_venv.py`（按 pip 自己的 RECORD sha256 逐个校验，
  `--repair` 精确重装受损的 dist），`install.sh` 在装完依赖后跑它 ——
  **损坏的 venv 现在失败在构建期，而不是客户那边**；同时补一条
  `import scipy.signal, numpy.random` 的惰性导入门禁（`import server` 碰不到它们）。
- **`/api/ft8/*` 不再每请求抛未捕获异常**：组装根缺席时回
  `503 {"reason":"ft8_unavailable"}`，而不是让每个请求在鉴权依赖里
  `RuntimeError: FT8 API state not bound yet` + 一整段 ASGI traceback。

### 4800 波特下的串口饱和（FT-991A / FT-891 出厂速率）

- 实测（同一台盒子）：100 ms 档的 IF 轮询**实际只有 2.49 圈/秒**
  （`loop=0`→`1500` 用了 603 s），即每圈 401 ms —— 端口被轮询占满，
  用户命令和 PTT 排在后面，TX 电表突发里第一条（`Power`）每次键起都丢。
- `PollScheduler._pace_factor()`：间隔按 `38400 / 波特率` 拉伸（上限 6×），
  **38400 及以上逐字节不变**（FT-710、CI-V 的流式路径不受影响）。
  切换时打一条带数字的 warning，直接告诉运维该把电台 CAT RATE 调到多少。
- `_adopt_cat_rate()`：落到该机型自己的出厂速率时记 **INFO** 而不是 WARNING
  —— 那是电台按出厂配置工作，不是故障（以前每次启动一条 WARNING）。

### Yaesu 家族：NB / NR 电平只写不读；FTX-1 的 RF 功率读成 2012 W

- `server.py` 的 `nb_level` / `nr_level` 下发后会回读，但
  `YaesuCatController` **没有** `get_nb_level` / `get_nr_level`：
  每次从界面调 NB/NR 电平都是一次 `Command error (...): 'YaesuCatController'
  object has no attribute 'get_nb_level'`，写入可能已生效而界面收到报错。
  补两个读取器（按尾部数字解析，兼容家族里不同的应答宽度，原始应答形状
  INFO 一次以便真机钉死）+ 2 s 档轮询（与 FT-710 2026-10-28 的修法一致）。
- `get_rf_power()` 把 `PC` 的**功率等级位**当成数字：`PC2012;`（FTX-1 的
  100 W 级、12 W）被读成 **2012 W**，日志里就是 `RF_PWR=2012W`。
  四位数且首位是 1/2 时跳过等级位（与 `effective_power_max()` 同一个事实）。

### 远程协助：应用一重启，入口变黑洞且客点不开新窗口

- 协助窗口只活在内存里（SSH 服务、凭据、frpc 子进程都在本进程），但它的
  **退出路径只有 `close()`**：点击关闭 / 到期 / 出错。进程被重启（每一次升级都会）
  就什么都不清理 —— frpc 会按旧配置把中继端口重新绑上，frps 留着监听但每条连接
  都在 key exchange 就被关掉（支持者看到
  `kex_exchange_identification: Connection closed by remote host`），
  门户那边的占用也不释放，于是客户再点「开启协助」被回
  「已有进行中的协助窗口」，最长卡三小时。本次诊断中撞了两次。
- `cloud_hub.clear_help_proxy()`：启动时、frpc 起来**之前**把残留的协助代理从
  隧道配置里摘掉（不动主代理、不调 frpc admin API），随后释放门户占用。

### 启动时的一次假「采集停滞」

- `RX_STALL_ALERT_S = 3 s` 的锚点是进程启动时刻，而采集流是几秒后才开的：
  于是**每次启动**都会打一条 `RX capture stalled: no PCM for 3-4 s` 并白光重开一次
  正常的采集流（顺带让 FT8 时间轴丢 0.8 s 重锚）。流刚（重）开的那一拍重新锚定。

### FT-991A 机型表按 CAT 手册（1711-D）重新核对

- 同一轮里另有一次核对（`dbd6629a`）：`SH/WIDTH` 是「按模式 × NA 窄带标志」的二维表，不是 Hamlib 暗示的三档选择器（旧表里还有个越界的索引 24）；`RA` 衰减器在 CAT 上是 0=OFF/1=ON 单档；`MG`/`PL` 是裸三位（无 P1 通道位）；天调用 `AC002` 而不是 FT-710 的 `AC003`（新增 profile 字段 `tuner_tune_cmd`，FT-710 默认值不变）。同时确认 `RM` 表计索引（S=1 COMP=3 ALC=4 PO=5 SWR=6 ID=7 VDD=8）、`MD`、`ID 0670`、`SQ/AG/RG`、`PC`、`PA` 都是对的。

### 文档与验证

- 未验证机型的发射提示不再自相矛盾：TX 已被 env 打开时不再叫人去设
  `MRRC_ALLOW_UNVERIFIED_TX=1`（那句话正是把它打开的那句）。
- 全套件 **3273 → 3310**（+37，新增 `tests/test_venv_integrity_and_pacing.py`，
  Yaesu 传输层 +7、Cloud Hub +5）。
- 真机（本机操作，aarch64 W103D + FT-991A）：venv 按 RECORD 修复后
  `numpy.random` / `scipy.signal` 均 OK，FT8 引擎起来并逐槽运行；
  4800 波特下轮询节奏与启动假停滞如上实测。**NB/NR 回读、`PC` 等级位、
  轮询拉伸三者需升级后复测**（当前盒子仍跑 1.28.27）。

## [镜像线 v1.28.27 · FP23] — 2026-11-01 — 2 m/70 cm 机型不再被当成 HF 机；SQL 回读；频谱设置不再报错

现场（包 `20261101-103310-caf7` / `20261031-171247-5ec1`，BG7MWR 的 W103D + FT-991A）：
「频率显示在 100M 以上不显百 M 位」「频谱只能在 100 宽度」「sql 没能同步」。
三句话对应四个真缺陷，全部是「FT-710 假设被写死在全链路里」，换一台带 2 m/70 cm 的
机型就暴露：

### 频率（服务端 + 网页）

- **75 MHz 天花板**在 6 处：`poll_scheduler` 的 IF/VFO 两级轮询、`server._on_cat_broadcast`
  的 CI-V 广播闸、`ft710_ui.js` 的步进/瀑布点击/手动输入、`listen.js` 的步进。
  在 FT-991A 上后果是：电台明明收下了 `FA144500000`/`FA435000000`，轮询回来的
  144.5/435 MHz **被丢弃**，状态跟不上去；网页上按一次 ▲ 会把电台拉回 75 MHz。
  现在窗口由**该机型自己的 band 表**派生（`config.plausible_freq_range`，75 MHz 只作下限，
  FT-710/IC-7300 行为逐字节不变），FT-991A/FTX-1/IC-705 放宽到 450/440 MHz。
  被丢弃的读数会计数并周期性打一条 warning（以前是静默的）。
- **频率显示**只有 7 位（最大 99.999 MHz）：145.000.000 显示成 `45.000.0`。
  加了百 M 位（`#f100m`），只在该机型 band 表越过 100 MHz 时显示 —— FT-710 的
  7 位版式不变。

### 频谱 / 静噪

- **`scope_span` / `scope_speed` / `scope_mode` 在 Yaesu 控制器上不存在**，于是每
  一次点选都抛 `AttributeError: 'YaesuCatController' object has no attribute 'set_scope_span'`，
  状态保持默认，选择器弹回 100 kHz。Yaesu ASCII CAT 本来就没有频谱数据流，这三个
  设置是 UI 级参数（合成瀑布的坐标轴由 `radio_state.scope_span` 决定），现在由控制器
  接受并记账，不再走 CAT、也不再报错。
- **静噪只写不读**：`SQ0;` 从来没被轮询过，所以面板 SQL 旋钮永远到不了网页，
  下发失败也看不出来。Yaesu 六机型加 `get_squelch()` + 2 s 档轮询 + 首帧同步；
  FT-710 同一条 `SQ0` 查询一并补上（与既有的 AG0/RG0/PC 同一形状）。

### FT-991A 机型数据

- **CAT RATE 出厂值是 4800**（实测）：旧表按 Yaesu 家族惯例写 38400，于是每次启动
  都要走一遍静默阶梯才落回 4800，日志常驻一条「no answer at 38400」。默认值改为 4800，
  控制器那条提示也不再指名 FT-891 的菜单。

### 验证

- 全套件 **3246 → 3273**（+27，新增 `tests/test_vhf_uhf_support.py` 与 Yaesu 传输层用例）。
- 真机：在客户的 W103D（aarch64, Python 3.11）上用补丁文件跑 13 项逐一断言 ——
  窗口放宽/FT-710 不变/145·435 MHz 通过轮询闸/静噪在轮询表/三个 scope 方法可调/
  `ft991a` 默认 4800 —— 全部 PASS。**真机 CAT 回读（`SQ0;` 与 span 落盘）仍需升级后复测**。

## [v1.28.23] — 2026-10-31 — FT-991A 机型接入（第 6 个 Yaesu profile）

### 机型

- **FT-991A**（`ft991a`）接入：CAT 控制 + 内置 USB 声卡 + 内置天调 + HF/6m/2m/70cm +
  C4FM/AM-N 模式 + Vd/Id 电表 + `ID 0670` 身份核对。频谱仍是 S 表合成（Yaesu 全家族
  CAT 无 scope 数据流）。未验证机型：默认只收不发，`MRRC_ALLOW_UNVERIFIED_TX=1` 才可发射。
- 热修通道自愈：`linux/mrrc_radio.py` 的 `read_profile()` 对已知但缺 `.env` 的未验证
  机型回落 gated 默认（AD-019），不再 `FileNotFoundError` —— 已验证机型缺 profile 仍拒绝。

## [镜像线 v1.28.26 · FP22] — 2026-10-31 — FT-991A 机型接入

第 6 个 Yaesu profile（`ft991a`）：CAT 控制 + 内置 USB 声卡 + 内置天调 +
HF/6m/2m/70cm + C4FM/AM-N 模式 + Vd/Id 电表 + `ID 0670` 身份核对。频谱仍是
S 表合成（`scope_type=none`，同全家族）。滤波是窄/中/宽三态选择器（`SH0NN`），
不是 FT-891 的 17/21 档阶梯。未验证机型：默认只收不发，`MRRC_ALLOW_UNVERIFIED_TX=1`
才可发射。

顺带修一处热修通道缺陷：`linux/mrrc_radio.py` 的 `read_profile()` 对已知但缺
`.env` 的未验证机型回落 gated 默认（AD-019），而不是 `FileNotFoundError` ——
否则热修加新机型后 `known_models()` 里有它、选它却报错。已验证机型缺 profile 仍拒绝。

## [镜像线 v1.28.25 · FP21] — 2026-10-30 — 补上 FP20 漏发的三个静态文件

FP20 的热修只写了 `server.py` + `assistant_client.py`，漏掉同一次功能里的
`static/assistant.html`、`static/assistant.js`、`static/index.html`。在**从未装过 FP19** 的
盒子上（1.28.21 · FP17）后果是：`/api/assistant/status` 回 `{"enabled":true,"endpoint":true}`、
问答接口 200 / 3.4 s 正常，但 ☰ 菜单里没有入口、`/assistant.html` 回 404 ——
**功能看起来"没上线"，日志里一片正常**。

补丁是差分：凡是基线设备上没有的文件都必须显式带上。这一版把它们补进去（5 个文件），
并给 `dev_tools/make_box_patch.py` 加了 `--base-tag`：自基线标签以来**新增**的、盒子真的
会跑的文件（`static/`、`backends/`、`packaging/`、`linux/`、`tools/`、根目录 `.py`）
若没出现在补丁清单里，脚本直接拒绝构建。

## [镜像线 v1.28.24 · FP20] — 2026-10-30 — AI 助手正式启用：网关上线，开箱即用

**为什么不在微信里做**（取证，不是偏好）：企业微信在**外部客户群**上不存在「自动答话的机器人」
这个形态 —— 群机器人不能进外部群、智能机器人只进内部群、消息推送不支持外部群、读群只能买
会话存档（服务版 900 元/人/年）、发群限「群发 1 条/天且需成员确认」；个人微信群更彻底：
官方连读都没有。于是交互放回**自己的网页客户端**。

**架构**：薄客户端 + 中央大脑。知识库集中在服务端（盒子不留副本 ⇒ 断网就没有助手，面板直说），
盒子上只做三件事：摘白名单状态、转发、把失败翻译成人话。

**三条路径**（先便宜后贵）：规则层（串口没连 / 声卡没开，0 成本）→ KB 检索（BM25，0 成本，
事实必须来自条目并带出处）→ 兜底生成（扣配额 20 次/台/天，答案带「AI 生成 · 待确认」）。
**任何指不回出处的断言一律降级**；模型提到与本机或条目对不上的版本号，同样降级。

**隐私**：只发白名单 9 个字段（机型/版本/修复包/串口与声卡开关/最近 3 条归一化错误码/平台/语言），
≤2 KB，键集由测试精确断言并扫描黑名单字样；客户在界面上看得见发出去的是什么。
会话留存 180 天、客户可一键硬删；看板只引用归并后的共性。

**实测**（`deepseek-flash`，真 key）：规则层 0.00 s / 知识库命中 3.4 s（1,143 tokens）/
兜底生成 4.1 s / 多轮追问 2.9 s；一次问答约 $0.0003（约 350 次/元）。
**踩到的坑**：DeepSeek V4 的思考模式**默认打开**，思维链先吃掉 `max_tokens`，`content` 回来是
空串 —— 面板上就是一条空白答案。现在请求里显式 `thinking: disabled`，并且**空答案一律当失败**
（回落到知识库条目 + 待确认），不能让一个空气泡看起来像产品坏了。

**FP20：启用。** 网关已部署到 <https://www.vlsc.net/mrrc_modern/assistant/v1>（独立 unit、
0600 env、nginx `^~` 前缀），URL 与访问口令**随包写成默认值**，客户开箱即用；关掉仍是
`MRRC_ASSISTANT=off`。

**身份与口令分开**（这一版的关键设计）：口令是**共享**的（一个 token 发给所有盒子），
如果身份也用它，全舰队会挤进同一个会话桶和同一份每日配额。所以每台盒子首次运行时
生成自己的匿名 box id（`assistant_client.box_id()`，落数据目录、0600），请求里带
`X-Mrrc-Box` —— 会话、配额、留存都按 box 分开；口令只回答「能不能用」。
网关侧另有 **40 次/小时/box** 的滑动窗口，防的是一个共享口令被拿去刷。

规格 `docs/superpowers/specs/2026-10-30-ai-assistant-design.md`，计划
`docs/superpowers/plans/2026-10-30-ai-assistant.md`。套件 3148 通过 / 1 跳过。

## [镜像线 v1.28.22 · FP18] — 2026-10-30 — CQ 泵按队列深度补料（FP17 只修好了 Linux）

**为什么在 FP17 之后又发一个**：FP15/FP17 把 CQ 发射的供料改成按墙钟排程，Linux 实测
**20.006 ms/帧**（理论 20.000），盒子的问题解决了。但同一份代码在 Windows 上只有
**20.64 ms/帧** —— `asyncio.sleep(0.02)` 在 Windows 的计时器粒度（15.6 ms）下要晚到 ~31 ms
才返回，迟到的那一拍再怎么「补」也补不回粒度。3.2 % 的赤字仍会让声卡在每次呼叫的两三秒后
开始饿，桌面安装包会带着同一个「有点失真」。

**修法**：泵不再「每拍喂一帧」，而是**每次醒来把队列补到 `CQ_LOW_WATER_FRAMES`**。队列永远
不高于这个水位 ⇒ 平均速率由声卡自己决定（20.000 ms），Python 定时器只负责「别超前」，不再
负责「定速」。代价是醒来时可能一次喂 2 帧（Windows），CQ 的起播延迟仍然 ≤ 100 ms。

**守卫**：`CQCadenceTests` 现在用一个模拟 20 ms 声卡的 `_FakeAudio(drain_s=0.02)`，阈值放到
4.5 % —— 计数版实测 21.65 ms/帧照样红，而按队列补料在 Mac 与 Windows 上都是 20.00 ms。

**顺带把版本号统一了**：本条与桌面 `v1.28.22` 是同一棵树，W103D 与树莓派镜像也从这棵树构建，
四份产物的 `version.txt` 都是 `1.28.22`。

## [v1.28.22] — 2026-10-30 — 桌面安装包与两条镜像线统一到 1.28.22；CQ 发射不再饿声卡

**全平台统一到一个版本号（2026-10-30 的决定）**：在此之前桌面线在 1.28.6、盒子线在 1.28.21、
W103D 镜像停在 1.28.7、树莓派镜像停在 1.28.12 —— 售后问一句「你那个版本」要问四次。
自此**桌面安装包、盒子源码包、W103D 镜像、树莓派镜像共用一个三段版本号**，盒子线的修复包
编号（`FPn`）继续作为「第几次修复交付」的标签，不参与版本比较。

**桌面线（Windows / macOS）**：自 v1.28.6 起，盒子线已经用热修向前走了 13 个修复包
（FP3…FP15），而两端安装包停在 1.28.6。这一版把那些修复一次性打进安装包，并带上今晚
才定位到的 CQ 发射缺陷。**桌面安装包与盒子线是同一棵树**，所以下面的条目在盒子上早已生效。

### CQ（新功能 + 一个真缺陷）

- **自己的 CQ 录音**（FP10）：设置页「CQ 呼叫录音」录一段带自己呼号的呼叫，存进盒子的数据
  目录，**换版本不丢**；服务端校验格式、峰值归一到 −3 dBFS、立即生效，主界面的 CQ 键就用这一条。
- **CQ 收尾的载波释放**（FP11）：播完那一刻收到中止，载波不再有可能挂在空中。
- **CQ 发射的供料节拍**（FP15，本版头条）：CQ 泵用 `await asyncio.sleep(0.02)` 每帧喂料，
  而 sleep 只保证「至少 20 ms」——循环体自身约 0.9 ms 不补偿，于是每帧实际 **20.87 ms**。
  声卡的 44.1 kHz 晶振每 20.000 ms 吃掉一帧 882 采样，而 CQ 泵刻意只压 80 ms 队列 ⇒
  **约两秒后队列见底**，之后每 21 ms 插进 1 ms 静音。操作员的描述是「发射 CQ 的时候声音
  有些失真」。改成按墙钟排程（帧 *k* 排在 `t0 + k × 20 ms`），平均正好 20 ms。证据：盒子
  日志 20 次 CQ 实测每帧 20.8–21.1 ms；一条 10.48 s 素材键控了 11.00 s，差的 0.52 s
  ≈ 524 × 0.87 ms。守卫 `CQCadenceTests` 反向验证过会红。
  （盒子线上的 `1.28.19 · FP15` 就是这个版本，Linux 实测 20.006 ms/帧。）
  **只按墙钟排程还不够**：Windows 上 `asyncio.sleep(0.02)` 会晚 ~31 ms 才醒，光还债只能
  从 5.5 % 改善到 20.64 ms/帧（3.2 %），声卡照样会饿。所以泵改成**按队列深度补料** ——
  每次醒来把队列补到 `CQ_LOW_WATER_FRAMES`，队列永远不高于这个水位，于是平均速率
  **由声卡的 20.000 ms 决定**，Python 定时器不再参与定速。

### 电台 / 后端

- **IC-7300 的 FT8 从来启动不了**（FP5）：模式号、模式名、滤波表三张都拿错了后端。
- **电台参数里有静噪（SQL）**（FP7）。
- **FTX-1：控件按它自己的手册发命令**（FP12），写不进去的会说出来（不再静默乐观更新）。

### 修复

- **一个重复键让「连接设置」永久失效**（FP4）—— IC-7300 连不上电台的真根因：env 文件里
  同一个键出现两次时，写入器只改第一行、读者取最后一行。
- **盒子线热修通道**（FP6）：一次修复不用再拉 18 MB；**热修包不盖版本号**（FP9）。
- **设置页的脚本落点**（FP14）：一张新卡片插进了上一块 `<script>`，页面报
  `Can't find variable: loadTxGate`，还连带公网入口面板不加载。

### 界面 / 网络

- **设置页可以开关「实验机型的发射」**（FP13）：红字写明风险、两道确认、改完立即生效。
- 隧道没起来时不再沉默，设置页看得见 `tunnel_running` / `tunnel_error`。
- 已发货盒子的 DNS 修复（网页口令即可）与出厂两条备用 DNS。

## [镜像线 v1.28.21 · FP17] — 2026-10-29 — NR 等级是 `RL0` + 两位，不是三位（217 真机实测；FP16 的 NR 那条被电台回 `?`）

**怎么发现的**：FP16 上线后 BG7ZHS 仍然报「没有变化」。这一次没有继续改代码，而是把
217 盒子上的服务停掉、**直接对着串口量**（脚本 `/tmp/nrnb_probe*.py`，全程不发 PTT）：

| 发出去 | 电台应答 | 结论 |
| --- | --- | --- |
| `NL0;` | `NL0006;` | NB 等级 = `NL0` + **三位** |
| `NL0005;` | （无应答） | 接受，回读变 `NL0005` |
| `NL005;` | `?;` | 拒收（1.28.19 及以前的形态） |
| `NL0011;` | `?;` | 拒收 ⇒ 量程 0–10 |
| `RL0;` | `RL004;` | NR 等级 = `RL0` + **两位** |
| `RL008;` | （无应答） | 接受，回读变 `RL008` |
| `RL08;` | `?;` | 拒收（1.28.19 及以前） |
| `RL0008;` | `?;` | **拒收 —— 这是 1.28.20 / FP16 的形态** |
| `RL016;` | `?;` | 拒收 ⇒ 量程 1–15 |
| `NB01005;` / `NR01008;` | `?;` | 开关命令不带等级段（`NB01`/`NR01` 才是开关） |

**根因**：两条命令的**值宽度本来就不相同**（NL 三位、RL 两位），而 FP16 照同家族核心
（`backends/yaesu/cat_core.py`）把它们统一成三位 —— NB 因此修对了，NR 被改成了更长一
位的 `RL0008`，继续被拒。教训写在代码注释里：这一层的事实只能来自这台电台的应答，不能
从家族形态推。

**改法**：`set_nr_level` → `RL0{level:02d}`（`RL008`）；`_read_level` 与
`parse_ft710_sync` 的 `int(resp[3:])` 本来就同时吃得下 `NL0006` 与 `RL004`，不动。

**真机端到端（217，重启服务后走产品自己的 WS，不是脚本直连）**：

```
set nr_level=12 -> state 12     set nr_level=4 -> state 4
set nb_level=3  -> state 3      set nb_level=7 -> state 7
停服务直读电台：NL0; -> NL0007;   RL0; -> RL004;   与界面一致
```

日志侧同时验证了写后回读的价值：23:44–23:45（操作员正在拖滑块）留下一串
`NR level set to X but the radio reports 4 — the radio did not take the command`，
正是 FP16 被回 `?` 的那一分钟；改后同样的操作不再产生 WARNING。

**测试**：`test_cat_controller` 的 NR 断言改为 `RL008` / `RL015` / `RL001`，NB 保持
`NL0005` / `NL0010`，回读两种宽度各一条（`NL0006`→6、`RL004`→4）。

## [镜像线 v1.28.20 · FP16] — 2026-10-29 — NR/NB 的等级真正写进电台，并把电台的值读回来（诊断包 20261028-204920-087c）

**现场**：BG7ZHS 报「网页版和安卓版的 NR/NB 与电台不同步，设置了对电台无效，电台设置
也不同步」。两个客户端共用同一条服务端通路，所以只可能出在服务端 CAT 层。两个方向各有
一个缺陷，而两个都被同一处乐观更新盖住了：

- **读方向：这个字段从来没被轮询过。** `radio_state.py` 的注释自己写着
  `nr_level ... # RL; 1-15 (although we don't poll this)` —— `settings_poll_items()`
  只有 `NB0`/`NR0` **开关**，`initial_state_sync()` 的 24 条查询也没有 `NL0`/`RL0`。
  界面上的等级永远显示服务端默认值 **NR 8 / NB 5**，电台面板怎么设都与它无关。
- **写方向：命令宽度不是家族形态。** `set_nb_level()` 发 `NL0nn`（两位）、
  `set_nr_level()` 发 `RLnn` —— **连通道位 0 都没有**（等级 8 就是 `RL08;`），而同家族
  core（`backends/yaesu/cat_core.py:763/776`）发的是 `NL0`/`RL0` + **三位**。宽度不对
  电台就不认，拖滑块只有界面在动。
- **两头都被掩盖**：`server.py` 这两个分支不检查 `set_*` 的返回值、也不回读，直接
  `radio.update(...)`，于是「写失败」与「写成功」在界面上长得一模一样。

**改法**：`NL0{level:03d}` / `RL0{level:03d}`（CAT 层再夹一次：NB 0–10、NR 1–15）；
新增 `get_nb_level()`/`get_nr_level()`，解析用 `int(resp[3:])`（两位值与三位值都认，
回读不会重犯「只认一种宽度」的错）；两个字段进 `settings_poll_items()`（2 s 档）与
`initial_state_sync()`，`parse_ft710_sync()` 补解析器；`server.py` 改为**写后回读**
（照 `filter_width` 的既有做法）—— 电台报的值与请求不一致时记一条带两个数字的 WARNING，
并把状态改成**电台的实际值**，而不是用户拖到的那个数。不支持读回的后端
（`RadioBackend.get_nb_level()` 默认 `None`）行为一字不变。

**更正（同日 FP17，217 真机实测）**：本条把 `RL` 也改成了「`RL0` + 三位」，实测被电台回 `?;`
（`RL0;` 报的是 `RL004;`，即 `RL0` + **两位**）。NR 因此在 1.28.20 上仍然无效 ——
正确的形态见下面的 `[镜像线 v1.28.21 · FP17]`。NB 侧（`NL0` + 三位）本条是对的。

**判据**：把 NR 滑块拖到 12，5 秒内界面停在 12 且日志无 WARNING；改之前刷新页面必回 8。
若电台仍不吃这条命令，日志会印出「请求的 X / 电台报的 Y」—— 这是给下一次诊断包留的读数。

**边界**：只有离线测试（套件 3095 OK / 1 skip），**未上真机**。真机回 `NL0`/`RL0` 的
宽度仍按家族形态与仓库既有记录推断；该值已在回读里兼容两种宽度。

## [镜像线 v1.28.19 · FP15] — 2026-10-29 — CQ 发射节拍：供料比声卡慢 5%，后半段呼叫在「挖洞」

**现场**：操作员换了自己录的 CQ 之后报「发射 CQ 的时候声音有些失真」。不是削顶、不是重采样、
素材本身量过（峰值 −2.96 dBFS、零个满刻度采样、无平顶段、低频瞬态全是语音起始的基频）。

**根因**：`cq_player._run()` 每帧 `await asyncio.sleep(_TICK_S)`（20 ms），而 `asyncio.sleep()`
只保证「**至少** 20 ms」—— 循环体自身的耗时（numpy 重采样 + 队列簿记，约 0.9 ms）不会从睡眠里扣掉。
CQ 泵每帧实际 **20.87 ms**，而 FT-710 的 44.1 kHz 声卡每 **20.000 ms** 就吃掉一帧 882 采样。
两边速率不一致本来还能靠缓冲吸收，偏偏 CQ 泵刻意把队列压到 80 ms（`CQ_LOW_WATER_FRAMES = 4`），
所以**大约两秒后队列见底**，之后每个周期差约 1 ms —— 一秒 48 个洞，叠在语音上就是那个「失真」。

**证据链**（盒子日志 + 本机复现，两头闭合）：

- 20 次 CQ 会话实测每帧 20.8–21.1 ms；354 帧/524 帧两点拟合 = 固定 64 ms + **20.87 ms/帧**。
- 524 帧素材 = 10.48 s，电台实际键控 **11.00 s**，差 0.52 s ≈ 524 × 0.87 ms —— 少掉的那段音频
  就是插进中间的静音，数字对得上。
- 本机原样复现：空循环体 `sleep(0.02)` 已是 20.996 ms/帧，加 0.9 ms 循环体 → 21.865 ms；
  改成按墙钟排程 → **20.006 ms**。

**为什么只有 CQ 中招**：麦克风路径是**网络推**（浏览器按自己的音频时钟推 50 帧/秒，队列攒到
400 ms 上限，永远不缺料）；CQ 是**服务器自计时**，且缓冲最小。

**排除项**：48k→44.1k 线性插值在块边界**没有**不连续（把 1 kHz 满幅正弦按 960 采样分块喂
`resample_pcm()`，块边界/内部跳变比 0.998，最大杂散 −67 dB = 16-bit 量化极限；882/960 恰等于
44100/48000）；`feed_tx_audio()` 里没有任何增益；`queue_drops=0`、`written` 恒等于 `fed`、
`write_err=0`（ALSA xrun 被 PortAudio 内部静默恢复，这也是日志一直干净的原因）。

**修法**：帧 *k* 排在 `t0 + k * _TICK_S`，平均正好 20 ms，某一拍迟到由下一拍补回来而不是永久累积；
队满（声卡落后）时按 500 Hz 轮询而不是 `sleep(0)` 空转。顺带把 `load()` 里的峰值计算挪进
`try`（畸形素材走「CQ asset unusable」而不是逃出启动），`status()` 不再重复 `round()`。

**守卫**：`tests/test_cq_player.py::CQCadenceTests::test_feed_cadence_tracks_the_wall_clock`
（50 帧 1.000 s 音频，断言实际耗时 < 1.025 × 音频时长）。**反向验证**：把 `_run()` 换回计数版，
它报 `pump ran 21.65 ms/frame` 并变红；换回来即绿。

**验证**：全量套件 **3089 通过 / 1 跳过**。真机复测待做（同一个 CQ 重放，听 ‑ 或者看键控时长
是否回落到 ≈ 素材时长 + 0.1 s）。

**产物**（`dist/box`，站上同名）：

```
mrrc-modern-src-1.28.19.tar.gz    18,696,729 B  7fb7f85b…
mrrc-modern-patch-1.28.19.tar.gz       4,849 B  8ece56d3…  requires 1.28.15
```

热修包只有 `./cq_player.py` + 两个戳（`version.txt` / `fixpack.txt`），是整包的 **1/3856**——
一台在客户家里的盒子拉它不到一秒。

**升级矩阵**（`check_box()` 对真实清单跑出来的）：

| 本机 | 会拿到 |
| --- | --- |
| 1.28.13 / 1.28.14 | 整包 18.7 MB（早于 `requires`，小包里没有它们缺的东西） |
| **1.28.15 / .16 / .17 / .18** | **热修 4,849 B** |
| 1.28.19 | 已最新 |

## [镜像线 v1.28.18 · FP14] — 2026-10-28 — FP13 那张卡片插错了 `<script>` 块：改回同一块并加守卫

**这是盒子线的第 14 个 Fix Pack**（版本 `1.28.18`，编号 `FP14`）。

**现场（约 20 分钟）**：1.28.17 装上去之后，设置页报 **`Can't find variable: loadTxGate`**
（Safari 措辞；Chrome 是 `Uncaught ReferenceError: loadTxGate is not defined`）。
症状是那张卡片永远显示「读取中…」、勾选后保存也不生效 —— 而且异常打断了
`load()` 的 `.then()` 链，**紧跟其后的「公网入口」面板也不加载了**。

**根因**：`settings.html` 里有多个 `<script>` 块，前一块是 CQ 录音、后一块是设置页，
两块**各自**有一个 `function load()`。我把新卡片插到了「第一处 `function load()`」之前，
于是它落进 CQ 那一块：`renderTxGate` / `loadTxGate` 成了那个闭包里的局部名字，
设置页的 `load()` 看不见它们。（`Box.on("#txgate-save")` 反而还在，所以点「保存」会发一个
`enabled: false` 的空操作。）

**为什么没被发现**：HTML 结构校验、390px 截图、以及「页面里出现 `/api/box/unverified-tx`」
这类文本断言**全部通过** —— 页面渲染正常、样式正常，只是那段 JS 从未跑到。JS 语法也没问题，
`node --check` 那一类看起来也不会报。

**修法**：把整块（`renderTxGate` / `loadTxGate` / 保存按钮的 handler）搬回设置页那块
`<script>`，放在真正的 `function load()` 之前。服务端与端点未变。

**守卫（这次必须有）**：`tests/test_server_box_pages.py::SettingsInlineScriptScopeTests`

- 按 `<script>` 切块，取含 `"/api/box/status"` 的那一块；凡是这块调用的、文件里任何地方
  定义过的函数，都必须在**同一块**里定义；
- 另有一条点名 `loadTxGate` / `renderTxGate` / `Box.on("#txgate-save")` / `loadTxGate();`
  都要在设置块内。
- **反向验证**：把块搬回 CQ 那块（即 1.28.17 的布局），守卫报
  `['loadTxGate']` 并变红；搬回来即绿。

**验证**：套件 **3086 通过 / 1 跳过**（+2）。另外用无头 Chrome 抓控制台确认
`settings.html` 不再有未捕获异常，并**先用一份故意写错的页面验证这条抓法能抓到**
（`Uncaught ReferenceError: loadTxGate is not defined` 出现在 `CONSOLE:` 行里）。

**产物**：`mrrc-modern-src-1.28.18.tar.gz` **18,694,838 B** `9ab046ea…`；
热修 `mrrc-modern-patch-1.28.18.tar.gz` **149,657 B** `e6f7841e…`。
`requires` 定在 **1.28.16**（不是 1.28.17）：小包覆盖的仍是 FP13 那四个文件，
1.28.16 与 1.28.17 的底座都够，于是刚升到 1.28.17 的盒子只需再下 146 KB，而不是 18 MB。

**边界**：桌面线未发版；1.28.17 的其余内容（端点、`model_verification()`、安全门禁那条说明）
与 FP14 完全相同，本版只修页面脚本的落点。

## [镜像线 v1.28.17 · FP13] — 2026-10-28 — 设置页可以开关「实验机型的发射」，风险写在红框里

**这是盒子线的第 13 个 Fix Pack**（版本 `1.28.17`，编号 `FP13`）。

**触发**：FP12 发出后一小时，同一位客户的升级包回来了 —— 频率那条修好了
（`memory channel selected — sending VM000 before the set` → `vfo_a_freq changed: 29600000 →
29636325` → 轮询确认），也没有出现「写后回读不符」或 `?;` 拒收。卡住他的只剩发射门禁，
而自动答复给出的办法还是「`vi /opt/mrrc_modern/env/mrrc.env` 加一行，`systemctl restart`」——
对一个没有 SSH 的盒子主人，那等于没有这条路。

**新增**：设置页 → 「实验机型的发射」（在「电台」之后、「安全门禁」之前）。

- **红字风险块**：点名「**有烧毁电台（末级功放）的风险**」，写清功率/驻波/天调/AMC/压缩
  都可能与这台机器不一致、错的方向可能是「按下去不松」或「功率拉满」；第一次发射接假负载、
  从最小功率起步、人在旁边；验证前不要挂一键 CQ / FT8 自动呼叫；并说明这是**全盒子**的开关，
  换机型不会自动关。
- **两道确认**：页面勾选 + 一次必须读完的 `confirm`；服务端再要 `confirm: "allow-unverified-tx"`，
  所以页面被改成自动勾选也开不了。**关闭不需要确认**。
- **立即生效，不用重启**：值经 `env_store` 单键写入 env（一个键一行 —— 2026-10-26 那个
  「`MRRC_SERIAL_PORT` 写两行、六次保存全被忽略」的现场），同时改 `config.ALLOW_UNVERIFIED_TX`
  与 `os.environ`；后端每次按键读 `backend.capabilities.tx_gated`，下一次按键即按新值判定。
  控制界面需刷新一次（F5）才解禁按钮，页面会这么说。
- **列出八个未验证机型**：新增 `backends.model_verification()`，直接从 profile 表读 `verified`，
  不实例化后端（实例化要串口、连接会碰硬件）。开/关都记日志（开启是 WARNING，带机型清单与
  「命令表来自手册」的提示）。

**不变的部分**：AD-019 / NFR-067 仍然成立 —— 出厂默认关、需要两次显式确认、写入即记日志；
`box_ops.SAFETY_FIELDS` 里那一条只读快照保留，说明改为指向新卡片。

**验证**：套件 **3084 通过 / 1 跳过**（+8：端点 6、页面 3 —— 实际 8 条）。端点测试钉住
「缺 confirm → 400 且不写文件」「带 confirm → 文件里该键只出现一次、其他键不动」
「关闭免确认」「非布尔拒绝」「状态里恰好八个未验证机型、不含 ft710」。手机 390px 实测过排版。

**产物**：`mrrc-modern-src-1.28.17.tar.gz` **18,694,826 B** `82f7c750…`；
热修 `mrrc-modern-patch-1.28.17.tar.gz` **149,589 B** `2a861ca2…`（整包的 1/125，
含 `server.py`、`static/settings.html`、`backends/__init__.py`、`box_ops.py` 与两个版本戳）。
`requires` 是 **1.28.16** —— 客户今天升级到的正是这个版本。

**边界**：桌面线未发版（`latest` 仍是 1.28.6）。本次只加了一个入口与一个端点，没有改
发射链路本身；`MRRC_ALLOW_UNVERIFIED_TX` 的语义与 AD-019 一致。

## [镜像线 v1.28.16 · FP12] — 2026-10-28 — FTX-1：控件按它自己的手册发命令，写不进去的会说出来

**这是盒子线的第 12 个 Fix Pack**（版本 `1.28.16`，编号 `FP12`）。

**触发**：现场报告 `20261028-131231-0b0f`——「FTX-1 控制和瀑布都不正常」。瀑布是电台的限制
（CAT 没有扫频命令，这一条不会变）；但「频率改了被拉回」与「某个开关点了没反应」是我们自己的
事：这台机器的命令表与 FT-710 不是一套，共用传输层按家族形态发出去，要么多一个通道位、
要么少一位数字、要么是这台机器根本没有的命令。当时日志对写失败**完全空白**，所以两次修复
分两步走：先补证据，再改形状。

**第一批：让失败留下证据（`1548cd00`）**

- **存储信道**：`VM` 的读法从 `VM;` 改为 `VM0;`，判据从 `resp[2]`（那是 P1 主/副）改为
  `resp[3:5] == "11"`。旧判据只会在「问副通道」时成立，于是 `VM000;` 从来没发出去过；
  现在 `set_frequency()` 之前也走这一步，按 1 秒缓存探测（拖滑块不会一句一查）。
- **写后回读**：`FA`/`FB` 是写-only 命令，由 100 ms 轮询的下一次读回来判定；只有当电台报的
  值与设置前**完全一样**时才警告（两个 set 在飞时的旧应答不算失败），零额外流量。
- **拒收可见**：写-only set 之后，在已有的 20 ms settle 窗口里看一眼缓冲区，是 `?;` 就记一条
  带命令原文的 WARNING。这条同时把技术分析附录 B 第 2 条（位宽发错时回 `?` 还是沉默）
  变成现场可测量。

**第二批：把控件接通（`e116d51b`）**

| 界面控件 | 以前发的 | 现在发的 |
| --- | --- | --- |
| 麦增益 / 语音处理电平 / AMC | `MG0nnn` `PL0nnn` `AO0nnn` | `MGnnn` `PLnnn` `AOnnn` |
| DNR 等级 | `RL0nnn`（三位，回 `?`） | `RL0nn`（通道 + 两位） |
| DNR 开关 / 噪声消除 | `NR01` / `NB01`（本机型无此命令） | 折进 `RL0` / `NL0` 的 0，并记住上次的等级 |
| ATT | `RA0` + 0–8 档位索引（第 3 档起越界） | `RA00` / `RA01`，界面缩成 OFF / ON |
| 功率 | `PCnnn`（P1=0 非法） | `PC1nnn` / `PC2nnn`，机型位取 `PC;` 回读 |
| 前置放大 | `PA0n`（频段位固定 0） | `PA{0/1/2}n`，频段取上一次回读的频率 |

实现方式是把差异做成 profile 数据（六个默认值 = 家族形态的新字段），传输层里**没有一处**
`if model == "ftx1"`。因此 FT-710 与 FTDX10/101D/101MP/FT-891 发出的字节与上一版**完全一致**，
每个修复都配了反向断言。

**故意没动的四条**：`PR`（手册 1=OFF/2=ON 与 AD-014 的 FT-710 现场勘误方向相反，`PR02` 会杀掉
TX 音频）、`KP`（00–75 的单位查不到）、`AC`（受 `cat-ac-mapping` 约束）、`ML`（界面不暴露监听）。
共同点：手册那一条不足以写出正确字节。

**一个副作用**：ATT 从九档变成两档。这不是缩水，是这台机器的事实（CAT 只有 ON/OFF，dB 阶梯在
菜单里、读不到）；服务端的 `attenuator_label` 随之变成 `OFF` / `ON`，浏览器、安卓、iOS 读同一字段。

**验证**：套件 **3076 通过 / 1 跳过**（+20：`FTX1CommandFormTests` 18、后端标签 2），其中
五条是否定控制——四台非 FTX-1 机型既不探 `VM`、也不比对回读、也不读 set 的应答，命令字节与改动前一致。

**产物**：`mrrc-modern-src-1.28.16.tar.gz` **18,690,258 B** `782f9e8d…`；
热修 `mrrc-modern-patch-1.28.16.tar.gz` **24,148 B** `f40e8306…`（整包的 1/774，
只含 `backends/yaesu/` 的三个文件与两个版本戳，共 5 个成员）。`requires` 是 **1.28.15**。

`check_box` 对这份清单实测：`1.28.1` / `1.28.12` / `1.28.14` → 整包 18,690,258 B；
`1.28.15`（FP11，即现场那台）→ **热修 24,148 B**；`1.28.16` → 已最新。

**边界**：本次只走盒子线（桌面版未发版，`latest` 仍是 1.28.6）；文档与站点页（`docs/FTX1_USER_GUIDE.md`、
`website/ftx1.html`、手机端表格改卡片）不进盒子包，已单独发布。仍有 10 项等待真机
（`KP` `AC` `PR` `ML`、`AN` `RT` `RU` `XT`、`has_vd_id_meters`、以及 `TX2` 能否当按键用）。

## [镜像线 v1.28.15 · FP11] — 2026-10-27 — 播完那一刻被中止，CQ 不再把载波挂在空中

**这是盒子线的第 11 个 Fix Pack**（版本 `1.28.15`，编号 `FP11`）。

**触发**：核对「CQ 播完就停、转回接收」时，正常路径是对的（喂完最后一帧 → 优雅排空 50 ms →
`set_ptt(False)` → 清 TX 表 → 跳一次 `tx_status` 轮询 → 广播 `complete`），但收尾有一个窄窗口：

`_finish()` 先把 `state` 写成 `complete`，再去 `await` 优雅排空（`audio.stop_tx(graceful)`，
`TX_DRAIN_MS` + 线程调度）。`abort()` 若正好落进那个 await：

1. 取消打在 `to_thread(stop_tx)` 上；
2. `TxSession.unkey` 里 **`set_ptt(False)` 在排空之后**，被跳过；
3. `abort()` 回头看 `state == "calling"` —— 已是 `complete`，**它也不补一次**。

于是电台保持按下，而没有任何人还会发 `TX0`（`MRRC_PTT_MAX_TX_SECONDS` 默认 0，没有兜底）。
断开页面（`_cq_abort_if_client_gone`）或连点 CQ 恰好落在最后 50–70 ms 就能进这个窗口。

**改法（两处，都是「释放不能被取消」）**

- `cq_player.abort()`：只要**取消了一个还在跑的 task**就必须释放，不再只看 `state`。
  `_release` 幂等，多写一次 `PTT off` 的代价远小于一把悬着的载波。
- `TxSession.unkey()`：PTT 释放放进 `finally`，并用 `asyncio.shield` 起独立任务——排空是可被
  取消的 await，取消不该跳过 `TX0`。这条同时覆盖 FT8 与将来任何调用方。

**验证**：两个新测试都做了反向验证（去掉修复即红、加上即绿）——
`test_abort_during_the_final_drain_still_releases_the_carrier`（abort 落在收尾排空里仍要 unkey）、
`test_unkey_still_releases_ptt_when_cancelled_during_the_drain`（`_cq_unkey` 被取消时仍要落 PTT）。
全量 **3042 通过 / 1 跳过**。正常播完的路径一行未改。

**产物**：`mrrc-modern-src-1.28.15.tar.gz` **18,686,380 B** `47b6fac1…`；
热修 `mrrc-modern-patch-1.28.15.tar.gz` **115,919 B** `4ef3eda8…`（整包的 1/161，
只含 `cq_player.py` 与 `server.py` 两个文件）。`requires` 是 **1.28.14**——小包只带这两个文件，
更旧的盒子必须走整包，否则会把自己写成 1.28.15 却缺掉 FP10 的 CQ 录音。

`check_box` 对这份清单实测：`1.28.1` / `1.28.12` / `1.28.13` → 整包 18,686,380 B；
`1.28.14` → 热修 115,919 B；`1.28.15` → 已最新。

## [镜像线 v1.28.14 · FP10] — 2026-10-27 — 自己的 CQ：网页录一段，随时换

**这是盒子线的第 10 个 Fix Pack**（版本 `1.28.14`，编号 `FP10`）。

**触发**：CQ 键播的是随包那段录音，不是操作员自己的声音；想换成自己的呼号，得拆开安装树改文件。

**改了什么**

- **「盒子设置 → CQ 呼叫录音」**：麦克风录音（上限 30 秒，到点自动停）、试听、保存、
  恢复出厂。主界面的 CQ 键**立刻**换素材，不用重启。
- **浏览器直接录原始 PCM**（AudioWorklet + 前端写 RIFF 头）：服务端只有编码器、没有解码器，
  `MediaRecorder` 出的 webm/opus 进不来，而为一个功能拉 ffmpeg 不值得。
- **服务端六条校验**：真 WAV / 16-bit PCM / 8k–192k / 单或双声道 / 0.5–30 秒 /
  峰值不得为 0 且不低于 −40 dBFS——每条拒绝都给中文理由。保存时把峰值**归一**到 −3 dBFS
  （只加不减，避免把本来录得正好的素材压小），并把增益量回报给页面。原子写（tmp + fsync +
  `os.replace`），失败不动旧文件。
- **存 `data/cq.wav`**：`static/` 每次升级被整包覆盖，而 `data/` 在 `box_update.KEEP` 里，
  所以录音不会因为一次热修就丢。随包 `static/audio/cq.wav` 保留为回退出厂；「恢复出厂」= 删掉自定义。
- **两道闸门**：发射中（含 FT8）或 CQ 播放中替换素材 → 409。判据写在
  `_cq_write_refusal()` 一处，上传与恢复出厂共用。
- **状态同形**：`cqState` 增加 `source` / `has_custom` / `max_seconds`，
  `GET /api/cq`、广播、`fullState` 共用一份载荷。

**明确没做**：不支持 MP3 等其他格式（没有解码器）；不做降噪/压缩/EQ，只做峰值归一；
不做多份 CQ 管理（一个自定义槽位 + 一个出厂默认）；CQ 播放链路一行未改。

**验证**：全量 `python -m unittest discover -s tests` **3040 通过 / 1 跳过**；
真服务端烟测（`--no-ssl`、临时数据目录）：出厂 6.14 秒 / 峰值 −9.7 dBFS，上传一段 2 秒
音调后 −18.1 → −3.0 dBFS（+15.1 dB）、`source` 变 `custom` 且无需重启，非 WAV 与静音分别
400 并给出各自理由，`DELETE` 后回落出厂。**真机录音未验**（麦克风权限、手机浏览器、录出来的
实际音色）：那要一台带麦克风的设备，不在套件里冒充。

**设计/计划**：`docs/superpowers/specs/2026-10-26-cq-recording-design.md`。

**产物**：`mrrc-modern-src-1.28.14.tar.gz` **18,686,164 B** `f7e9f639…`；
热修 `mrrc-modern-patch-1.28.14.tar.gz` **144,506 B** `113becf4…`（整包的 1/129）。
热修的 `requires` 是 **1.28.13**：小包里只有这次改动的 7 个文件，一台 1.28.11/12 的盒子
吃下去会把自己写成 1.28.14，却缺掉 FP9 的 `upgrade_core.py`/`box_update.py`——那正是
「装完还报旧版本」那个坑的另一面，所以它们必须走整包。

`check_box` 对这份清单实测：`1.28.1` / `1.28.11` / `1.28.12` → 整包 18,686,164 B；
`1.28.13` → 热修 144,506 B；`1.28.14` → 已最新。

## [镜像线 v1.28.13 · FP9] — 2026-10-27 — 热修包不盖版本号：盒子「升级成功、版本没变」

**这是盒子线的第 9 个 Fix Pack**（版本 `1.28.13`，编号 `FP9`）。

**触发**：FP8 发布后在 217 盒子上点「立即升级」，页面走完整个流程、服务也确实重启了，
版本号却仍是 `1.28.11`，更新卡于是**永远提示同一个热修** —— 每点一次"成功"一次。

现场证据（同一台机器，全部可复核）：

| 观测 | 说明 |
| --- | --- |
| `update: applying 1.28.12 from …patch-1.28.12.tar.gz` + `POST /api/update/apply 200` | 升级开始了 |
| 更新目录里是 `package-new.tar.gz`(3003 B) / `staged-new/` | 命中了 `f"package-{version or 'new'}"` → **`plan["version"]` 是空串** |
| `linux/fix_resolv_conf.sh` 已是新内容 | 覆盖成功 |
| `version.txt` 仍是旧值、mtime 没动 | `write_version(home, "")` **静默 return** |
| `ActiveEnterTimestamp` 比点击晚 18 秒、`NRestarts` +1 | 服务确实重启了 —— 所以页面上"完全成功" |

### 根因：`apply()` 读的键，`check_box()` 从来没给

`box_update.apply()` 用 `plan["version"]` 决定要盖哪个版本号，而
`upgrade_core.check_box()` 的两个分支只返回 `latest`。整包自带 `version.txt`，
`version_in(tree)` 一直默默替它兜住了这个空洞 —— 这条路径**从上线起就没被走到过**。
FP8 的热修包只含一个 shell 脚本、**没有 `version.txt`**，于是：

```
write_version(home, "" or "")  →  if not version: return   # 静默 no-op
```

覆盖成功、重启成功、版本号不动 —— 三者同时成立，页面上与成功完全一样。

### 修了什么

- **`check_box()` 两个分支都给出 `version` 与 `fixpack`**（热修分支的 FP 只在"这个热修
  就是那条线的版本"时才写，否则那是未来那个包的编号）。
- **`apply()` 拒绝没有版本的计划**；覆盖后**回读** `version.txt`，不符就**还原并如实
  报失败**，不再留下"新代码 + 旧版本号"这种既成事实。
- **`server.py` 给升级任务挂异常收口**：`asyncio.create_task` 的异常没人 await 就等于
  不存在 —— 这次全部痕迹就是这样丢的（日志里一个字都没有，只能靠磁盘上那两个
  `-new` 文件名倒推）。
- **`dev_tools/make_box_patch.py`（新）**：热修包**必须**自带 `version.txt` 与
  `fixpack.txt`，脚本不接受把这两个文件作为参数传入，打完再用设备端同一份解包器
  自解一遍核对。这一次的洞就是手工 `tar` 忘了它们。

### 交付

- **整包**：`mrrc-modern-src-1.28.13.tar.gz`，18,678,734 字节，
  SHA-256 `340e9f1ab66033b99c56d9b049f7c6dccace6f00f3f928a262e5e551210eeb23`。
- **热修**：`mrrc-modern-patch-1.28.13.tar.gz`，126,953 字节（整包的 1/147），
  SHA-256 `01aa77be2e23e88e030bd7992c9b8e6c4b89a08beb38eb95f3125fa7c1b44749`，
  `requires: 1.28.11` —— 含 `upgrade_core.py`/`box_update.py`/`server.py`/
  `linux/fix_resolv_conf.sh` 与两个戳。
- 已装 `1.28.11` / `1.28.12` 的盒子拉 **127 KB**；`1.28.11` 以下拉整包。

### 验证

- **现场路径（217 盒子，真机）**：先用自己的 **1.28.11 旧代码** + 一个**没有 `version`
  键**的计划验证过 —— `version.txt → 1.28.13`、`fixpack.txt → FP9`、修复代码已就位；
  随后在该机上真正装了一次并重启（`ActiveEnterTimestamp` 07:28:26），落盘
  `1.28.13` / `FP9`，`check_box` 回 `available: false`（已是最新）。即这个包能让卡住的
  盒子一次装对，并从此跑在修好的升级代码上。
- **新代码路径**：`check_box` 三个起点（1.28.1 / 1.28.11 / 1.28.12）给出的
  `version`/`fixpack` 与大小都正确，`apply` 端到端落 1.28.13 · FP9。
- 全量单测 3015 通过（新增 4 条钉住这个契约：热修计划必须带版本、没有 `version.txt`
  的包也必须盖上戳、写不进去要**报失败**而不是报成功）。

## [镜像线 v1.28.12 · FP8] — 2026-10-27 — 树莓派镜像重出：一键升级与盒子设置控制全面可用

**这是盒子线的第 8 个 Fix Pack**（版本 `1.28.12`，编号 `FP8`）。

**触发**：站上那张树莓派镜像停在 `1.28.1`（2026-10-17 构建），而盒子线已经到
`1.28.11 · FP7`。差的不是"几个功能"，而是**整条升级链**：`box_update` 于 2026-10-18
才落地，那之前的镜像里没有一键升级，也没有 FP 编号。

### 修掉四条只在 Pi 平台暴露的缺陷

- **出厂 Wi-Fi 是关的**（根因：构建参数缺失）。pi-gen 的
  `stage2/02-net-tweaks/01-run.sh` 在 `WPA_COUNTRY` 未设时把
  `WirelessEnabled=false` 写进 `NetworkManager.state`，而构建器的配置里从来没有这个键
  —— 于是 `/settings` 的 Wi-Fi 面板扫到 0 个网络，`/boot/firmware/mrrc-wifi.txt` 预置
  也连不上，而这正是"烧好卡直接寄给客户"唯一的免屏配网路径。默认 `CN`
  （`MRRC_PI_WPA_COUNTRY` 可覆盖）。
- **构建脚本读错版本号**：只认 `## [vX.Y.Z]` 的正则不匹配镜像线标题
  `## [镜像线 vX.Y.Z · FPn]`，今天构建会把自己报成 `1.28.6` —— 开机就提示"可升级到
  1.28.11"，再拉 18 MB 覆盖同样的代码。现在 `packaging/common/version_of.sh` 是唯一读法，
  三处调用、一个测试钉住。
- **「修复 DNS」在健康的 Pi 上给出错误结论**：树莓派的解析链是 NetworkManager 直写
  `/etc/resolv.conf`，`systemd-resolved` 不跑，于是 stub 不存在，旧判据退出 1 ——
  文件没动（对的），结论是错的。现在先问"这台机器用不用 resolved"，不用的机器退出 0
  并说明原因。
- **产物门禁补七条**（`packaging/rpi/verify-image.sh`）：一键升级与提权通道能导入且
  已 enable、出厂 Wi-Fi 未被软关闭、版本号来自镜像线、`/etc/resolv.conf` 不是构建机残留、
  回滚探活的 `curl` 在镜像里。

### 交付

- **树莓派镜像重出**：`MRRC-Modern-rpi64.img.xz`（固定名）——
  `MRRC-Modern-v1.28.12-rpi64.img.xz`，516,230,552 字节，
  SHA-256 `9b33e656adfcfb9b915c7a0c6b4f821a38f1aad82a96c8ee16fe70b4e77096cc`。
  产物实测：`/boot/firmware/cmdline.txt` 带 `cfg80211.ieee80211_regdom=CN`（管制域真的落了），
  `/var/lib/NetworkManager/NetworkManager.state` 不存在（Wi-Fi 未被软关闭）。
- **热修包**：`mrrc-modern-patch-1.28.12.tar.gz`，3,003 字节（相对整包 18,676,537 字节）
  —— 已装 `1.28.11` 的盒子只下 3 KB。
- **盒子线**：`linux/fix_resolv_conf.sh` 的行为修正随整包/热修下发给已装盒子；
  对其余功能无影响。

> **离线门禁**：产物七项检查通过（`packaging/rpi/verify-image.sh`）。
> **真机验收**：矩阵与结论见 `docs/superpowers/specs/2026-10-27-rpi-box-parity-design.md`
> §5，结论回填本条目。

## [镜像线 v1.28.11 · FP7] — 2026-10-26 — 电台参数里有静噪（SQL）了

**这是盒子线的第 7 个 Fix Pack**（版本 `1.28.11`，编号 `FP7`）。

**触发**：服务端从第一天就收 `squelch`（0–100、钳位、随 `fullState` 与 `stateUpdate` 广播），
三个后端也都实现了 `set_squelch`（FT-710/Yaesu 发 `SQ0xxx`，Icom 用 CI-V `14 03` 的 0–255 映射），
但网页上**没有任何旋钮** —— `radioState.squelch` 一直只有一个默认 0。于是 FM 通联里想压底噪的人
在界面上找不到它。

**改了什么**（只动前端，`server.py` 与 `backends/` 一行未改）：

- ☰ →「电台参数」弹窗里新增 **SQL 滑杆（0–100）**，位置在 RF Gain 与 Mic Gain 之间；`input`
  只更新读数、`change`（松手）才下发，与 RF PWR 同一条已被验证的路径。
- 值记 cookie `ft710_sql`：重开弹窗/重开页面拿回上次下发的值。Yaesu 机型**不回读**，
  滑杆下的说明就写明「显示的是最后下发的值」——不回读这件事不能靠操作员猜。
- **Icom 的 5 s 回读接到了滑杆上**：`squelch` 进 `renderUpdates` 的 `settingsFields` 与
  `needSliders` 分支，`renderSliders()` 在状态与拇指不一致时回显（拖动中让路）并同步 cookie。
  于是 IC-7300 上滑杆 5 s 内收敛到电台真值，面板旋钮动过也会跟着变。
- 顺手修掉一处旧账：`addSlider()` 里 `pSlider.dataset.dragging !== '1'` 这个判据**从来没人
  置位**（全仓只有读取那一处），轮询随时能把正在拖的拇指弹回去；现在 `input` 置位、`change`
  清除，RF PWR 那条守卫才真的生效。
- 缓存：`ft710_ui.js?v=40`、`CACHE = 'mrrc-v57'`（`index.html` 是 cache-first，CACHE 不动
  等于没发）。

**明确没做**：不给 FT-710/Yaesu 加 `SQ` 轮询（每 2 s 一条 CAT 查询，换不到足够收益——用户
选的方案）；主界面不加滑杆；`listen`/`sdr` 页面不动（SDR 页那条静噪属 SDR 自己的解调器）；
安卓/iOS 不动（它们本来就有 `squelch` 字段）。

**验证**：全量 `python -m unittest discover -s tests` **2999 通过 / 1 跳过**；`node --check`
`static/ft710_ui.js` 通过；真服务端烟测（`--no-ssl`、临时日志目录）确认 `/` 返回 200、页面 pin
为 `?v=40`、服务端实际发出的 bundle 含 `slider-sql`、`sw.js` 首行为 `mrrc-v57`。
**真机未验证**：静噪真的把底噪压掉需要一台电台 + FM 模式，本机没有，所以只到源码级契约测试为止。

**设计/计划**：`docs/superpowers/specs/2026-10-26-radio-settings-squelch-design.md`、
`docs/superpowers/plans/2026-10-26-radio-settings-squelch.md`。

**产物**：`mrrc-modern-src-1.28.11.tar.gz` **18,675,594 B** `4178cd55…`；
热修 `mrrc-modern-patch-1.28.11.tar.gz` **146,553 B** `0beabc71…`（整包的 1/127，
只含 `server.py` 与三个前端文件）。已装 `1.28.10` 的盒子走热修，更旧的盒子走整包——
这正是版本号必须从 `1.28.10` 走到 `1.28.11` 的原因：`check_box()` 只看三段版本号，
FP 号按设计**只显示不参与比较**，停在原版本号的 FP7 对已装 FP6 的盒子是隐形的。

## [镜像线 v1.28.10 · FP6] — 2026-10-26 — 盒子的热修通道：一次修复不用再拉 18 MB

**这是盒子线的第 6 个 Fix Pack**（版本 `1.28.10`，编号 `FP6`）。

**触发**：FP5 发布后给 bg7kxr（IC-7300）升级，盒子从公网拉 18 MB 整包，5 分钟只下
3.8 MB 就超时了——而 FP5 相对 FP4 只改了**两个文件**。

**改了什么**（`upgrade_core.py`）：

- `latest.json` 的 `boxLine` 可以带一个 `patch` 段：`{version, requires, url, sha256, size}`。
- `parse_manifest` 按与整包同样的严格程度校验它：https、64 位 sha256、正整数 size，
  并且 `requires` 必须旧于 `patch.version`。**缺 `requires` 直接拒读**——没有版本门槛的
  补丁等于一份假承诺。
- `check_box`：**本机版本 ≥ `requires` 且 < `patch.version`** 时才用热修，否则退回整包。
  这条门槛是整件事的关键：热修包里只有改动的文件，一台 1.28.1 的盒子吃下去会把自己写成
  1.28.9，却缺掉 1.28.2–8 的全部内容。
- `box_update.apply` 不用改：它本来就是「覆盖、不删除、`KEEP` 保护 `env/` 等」，
  一个小包天然能走同一条路。

**实测**（线上清单，四种装机版本）：

```
1.28.1 → full   18,673,619 B
1.28.7 → full   18,673,619 B
1.28.8 → PATCH     231,352 B   ← 81 倍小
1.28.9 → 已最新
```

## [镜像线 v1.28.9 · FP5] — 2026-10-26 — IC-7300 的 FT8 从来启动不了：模式号、模式名、滤波表三张都拿错了后端

**这是盒子线的第 5 个 Fix Pack**（版本 `1.28.9`，编号 `FP5`）。FP 号不参与版本比较。

**触发**：`bg7kxr`（中兴 W103D + IC-7300，1.28.8）—— 只要一点 FT8，`POST /api/ft8/mode`
就回 500；30 多分钟日志里 4 次尝试全部失败。

**根因**：`ft8/platform/cat.py` 把 FT-710 的表硬编码给了所有机型。FT8 启动要过「频率 → 模式 →
滤波」三步，其中**两步都依赖这两张表**，所以任何 Icom 机型都走不到「开始解码」：

1. **滤波档位**：`from backends.ft710.config_ft710 import FILTER_WIDTHS_NARROW`（21 档，50–4000 Hz）。
   `set_filter_width(3000)` 按这张表算出 index **18**，而 IC-7300 的
   `civ_controller.set_filter_width` 只收 `1/2/3`（FIL1-3），越界直接 `return False`：

   ```
   ft8.engine.rig.RigError: CAT: set_filter_width(3000 Hz) refused
   ```

2. **模式号**：`FT710_MODE_NUM` 是 Yaesu 编号（`USB=0x02`）。Icom 的 `0x02` 是 **AM** ——
   即使第 1 条修好，FT8 也会把电台切到 AM 上发射。
3. **模式名**：FT8 设置存储的默认 `rig_mode="DATA-U"` 是 Yaesu 的 DATA 子模式；Icom 的
   CI-V 模式表里根本没有它（只有 LSB/USB/AM/CW/RTTY/FM）→
   `RigError: CAT: unknown mode 'DATA-U'`。

**改了什么**：

- `ft8/platform/cat.py`：新增可选 `backend=` 参数，模式号与滤波表都从
  `backend.mode_name_to_num` / `backend.filter_tables()["narrow"]` 取；没有 backend 时仍退回
  FT-710 表，老调用点与既有单测不受影响。硬件能力回到它唯一的来源。
- 同一文件：`mode_name_to_num` 在 `RadioBackend` 上是 **property**（`base.py:210`），不是方法。
  按方法调用会抛 `TypeError`，被守卫吞掉后**静默退回 FT-710 表** —— 等于没修。现在两种形状都接受。
- 同一文件：`set_mode` 做后端感知回退（`DATA-U` → `USB`，Icom 承载数据业务的边带），
  不再因为一个 Yaesu 模式名让整个 FT8 启动失败。
- `server.py`：`PlatformRig(cat, …, backend=backend)`，把后端接进来。
- `tests/ft8/platform/test_cat.py`：+6 条（Icom 模式号 / FIL1-3 / property 与方法两种形状 /
  `DATA-U→USB` / 未知模式回退 / 无 backend 时仍用 FT-710 表）；`FakeIcomBackend` 按真实形状
  写成 property —— 否则第 2 条那类缺陷测不出来。

**验证**（bg7kxr 真机，IC-7300，1.28.8 + 本补丁）：

```
PlatformRig commands: [('mode', 1), ('width', 1)]        ← Icom USB + FIL1
profile mode USB = 0x1                                   ← 不是 Yaesu 的 0x02
POST /api/ft8/mode {"mode":"ft8"} → 200 {"ok":true,"mode":"ft8"}
/api/ft8/state  → engine_running: true, radio.freq_hz: 7265000
切回 SSB        → 200 {"ok":true,"mode":"ssb"}
tests/ft8/      → 1009 passed, 4 skipped, 1 xfailed
```

## [镜像线 v1.28.8 · FP4] — 2026-10-26 — 一个重复键让「连接设置」永久失效：IC-7300 连不上电台的真根因

**这是盒子线的第 4 个 Fix Pack**（版本 `1.28.8`，编号 `FP4`）。FP 号不参与版本比较。

**触发**：`20261026-194408-16d0`（中兴 W103D，1.28.7）——「无法控制 IC7300」，频率读不到、
也调不动。

**根因**：盒子 `env/mrrc.env` 里 `MRRC_SERIAL_PORT` 出现了**两次**，真值在前、空值在后：

```
MRRC_SERIAL_PORT=/dev/ttyUSB0        ← 第 9 行（Serial 段）
...
MRRC_SERIAL_PORT=                    ← 第 24 行，空
MRRC_RADIO_MODEL=ic7300
```

读者按**后一条**取值（`env_store.parse_env_text` 与 systemd 的 `EnvironmentFile` 都是后者胜），
而写者只改**第一个**匹配行（`render()` / `linux/first_run.update_env_file` 的 `pending.pop`）。
于是界面上保存端口是**永远无效**的：日志里 `Saving connection settings: model=ic7300
port=/dev/ttyUSB0` 出现 6 次（另有 ttyS0×5、ttyS1×1），每次之后重启仍是
`Opening CI-V port  at 115200 baud`（空），`Failed to connect to : [Errno 2] ...: ''`。
26 天日志里 `Opening CI-V port /dev...` **一条都没有** —— 这台盒子的 CI-V 从来没打开过任何端口。
`MRRC_RADIO_MODEL` 在文件里只有尾部那一处，而进程报告的正是 `ic7300`，这证明尾部那段确实被读进来了，
同一段里的空端口就是进程拿到的值（因此不是「文件没读到」）。

**改了什么**（四条，前两条是根因，后两条是让同类事故不再沉默/不再需要人工）：

- **写入器收掉重复键**：`env_store.render()` 命中的键写成**一行**，后续同名行直接丢掉；
  `only_if_absent` 下把重复行合到**读者本来看到的值**上，所以生效值不变。一次保存即可修好这类文件。
- **两份首启实现合并到唯一写入者**：`linux/first_run.update_env_file` 与
  `macos/first_run.update_env_file` 改为 `env_store.update_env_file` 的别名（D-8 漏网的手抄版），
  顺带拿到文件锁与保留 `0640`；`server.py` 按名字 patch 它们的地方不受影响。
- **启动自愈**（`config.py`）：`env_store.collapse_duplicates()` 在启动时把重复键收成一行，
  **空值表示「没设」而不是覆盖** —— 现场那份文件留下的是 `/dev/ttyUSB0`，不是空。
  修完把值写回 `os.environ`，好让**这一次**启动就用上（否则补丁包送到盒子还要再重启一次）；
  但只补「环境里那一个是空的」这一种，显式的非空环境照旧优先。日志留一句
  `env file had duplicated keys, repaired in place: ...`。
- **保存必须回读**（`POST /api/setup`）：写完后用读者的解析器读回 `MRRC_SERIAL_PORT` /
  `MRRC_BAUD_RATE` / `MRRC_RADIO_MODEL`，不一致就 **500 + 生效值**且**不重启**，
  不再返回 `{"ok": true}` 让人以为存上了。
- **空端口要在日志里点名**（`MRRC_SERIAL_PORT is empty — no serial port is configured…`，含配置文件路径），
  并让 IC-7300 后端在连接失败时**打印可用端口列表**（此前只有 FT-710 后端打印，这也正是这包里
  看不出 `/dev/ttyACM0` 到底在不在的原因）；同一轮失败里只打一次，桥一天掉 30 次也不会刷满日志。

**测试 2965 → 2991（+26，六个模块）**：`test_env_store`（重复键写入/收键/幂等/保 mode/注释语义共 13）、
`test_config`（启动自愈三条：遮蔽值被修好且这次就用上、干净文件不动、显式非空环境不被改写）、
`test_linux_first_run`（写入器唯一性 + 重复键写到读者看得见的地方）、`test_first_run`（macOS 同一条）、
`test_server_setup`（空端口点名 + 保存回读三条，其中「写不进去必须 500 且不重启」先红后绿）、
`test_civ_controller`（空端口点名 + 端口列表每次故障只打一次）。

**顺带修掉两个既存红灯**（先于本次改动、已在干净的 HEAD worktree 上复现）：`static/settings.html`
被格式化器从单引号排成双引号后，`test_server_box_pages` / `test_net_bt` 里 4 条**断言引号风格**
的用例一直是红的 —— 改成断言行为（仍然钉住「输入框/掩码/二次确认/拿 HID 类型当判据」）；
`website/{guide,zh/guide}.html` 相对 `build_guide.py` 已过期（本机 pandoc 3.9 输出比提交的页面
多一层中日韩排版空格，纯空白、内容逐字节等价），按守卫的提示重新生成（332/332 对称 diff）。

**边界**：这台盒子的修复路径有两条 —— ① 点一次「软件更新」拿到 FP4，重启时自愈会把
`MRRC_SERIAL_PORT` 修回 `/dev/ttyUSB0`；② 远程协助进去改一行。**两者都还要确认端口本身对不对**：
IC-7300 自带 USB 在 Linux 上是 `CDC-ACM` ⇒ `/dev/ttyACM0`，`/dev/ttyUSB0` 是外接 USB-TTL/桥。
修正后 CI-V 仍连不上时，先看新日志里的 `Available serial ports:` 一行，再核对电台菜单
（`CI-V USB Baud Rate` / `CI-V USB Port` / `USB Serial Function`）。

## [Unreleased] — 2026-10-29 — FT-710 的 NR/NB 等级：从来没有读回来过，发出去的那条也不是家族形态（诊断包 20261028-204920-087c）

**触发**：BG7ZHS 报「网页版和安卓版的 NR/NB 与电台不同步，设置了对电台无效，电台设置对它们不同步」。
两个客户端共用同一条服务端通路，所以同现于两端只在服务端 CAT 层。

**根因（两个方向各一条，都在代码里）**：

- **读方向：这个字段从来没被轮询过。** `radio_state.py` 自己的注释写着
  `nr_level ... # RL; 1-15 (although we don't poll this)` —— FT-710 的
  `settings_poll_items()` 只有 `NB0`/`NR0` 两个**开关**，没有 `NL0`/`RL0` **等级**；
  `initial_state_sync()` 的 24 条查询同样没有。于是界面上的等级永远是服务端默认值
  **NR 8 / NB 5**，电台面板怎么设都与它无关（「电台设置对它们不同步」）。
- **写方向：命令宽度不是家族形态。** `CatController.set_nb_level()` 发 `NL0nn`（两位）、
  `set_nr_level()` 发 `RLnn` —— **连通道位 0 都没有**（等级 8 就是 `RL08;`），而同一 Yaesu
  家族 core（`backends/yaesu/cat_core.py:763/776`）发的是 `NL0`/`RL0` + **三位**，
  本文件 FTX-1 那一批（见下方「DNR 等级 | `RL0nnn`」表）也把家族形态记成三位。
  宽度不对电台就不认（「设置了对电台无效」）。
- **两头都被掩盖：** `server.py` 这两个分支不检查 `set_*` 的返回值、也没有回读，
  直接 `radio.update(nb_level=v)`，所以「写失败」与「写成功」在界面上长得一模一样。

**改法**：

- 命令改成 `NL0{level:03d}` / `RL0{level:03d}`（客户端传来的等级在 CAT 层再夹一次：NB 0–10、NR 1–15）。
- 新增 `get_nb_level()` / `get_nr_level()`，解析用 `int(resp[3:])` —— 两位值与三位值都认，
  这样回读不会重犯「只认一种宽度」的错。
- 两个字段进 `settings_poll_items()`（2 s 档，`NL0`/`RL0`）与 `initial_state_sync()`，
  `parse_ft710_sync()` 同步补两个解析器。
- `server.py` 改为**写后回读**（照 `filter_width` 的既有做法）：电台报回来的值与请求不一致时
  记一条带两个数字的 WARNING，并把状态改成**电台的实际值**，而不是用户拖到的那个数。
  读取不支持的后端（`RadioBackend.get_nb_level()` 默认返回 `None`）保持原行为不变。

**自证判据**：把 NR 滑块拖到 12，5 秒内界面应停在 12 且日志无 WARNING；改之前刷新页面必回 8。

**测试** 3089 → **3095**（+6：`test_cat_controller` 命令宽度 ×2、夹取与非法输入 ×1、两种宽度回读 ×1；
`test_radio_state` 的 NL/RL 解析 ×1；`test_server_ws_protocol` 的「两个字段必须被轮询且必须回读」×1）。

**边界**：本次只有离线测试，**没有在真机上验证过** —— FT-710 实际回的 `NL0`/`RL0` 宽度仍是按
家族形态 + 仓库既有记录推断的；若真机回的仍是两位，`int(resp[3:])` 已能兼容，但需要一份
覆盖操作时段的诊断包（现包里没有一行 NL/RL 或 `?;`）来确认写方向真的生效。

## [Unreleased] — 2026-10-26 — 盒子级音频电平：TX 麦克风与 RX 下发各一个 dB 旋钮（AD-032）

**触发**：现场两个抱怨其实是同一件事 —— 电平没有主人。FT-710 的 USB 音频偏轻，网页端的
`AUDIO_GAIN_BOOST = 10.0` 拉满就是上限，再往上没有旋钮；而麦克风的软件增益归**浏览器**
（🎙 Vol，cookie，0–200 线性 = 0…+6 dB，一台设备一份），偏轻的耳机麦克风加 6 dB 也不够，
手机与电脑还各是一个声音。

**改了什么**（两个数字，各只有一个所有者）：

- **盒子级 TX 麦克风增益**（−20…+25 dB，默认 0），只作用于 `_feed_tx_from_uplink` 的麦克风上行：
  CQ 播放与 FT8 波形不经过它（它们的电平不该被“人声”这个旋钮带着走）。TX 录音 tap 移进同一函数
  并放在增益之后 —— 录下来的是**电台实际收到的信号**，也顺手统一了三种上行格式（此前只有 Opus
  那支被录进 TX 录音）。
- **盒子级 RX 下发电平**（−20…+30 dB，默认 0），只加在 `encode_rx_audio()` 之前：录音、FT8 解码、
  盒子本地扬声器全部拿原生电平。一个软件增益不能把电台没发出来的信息变出来，把解码链路顶到削顶
  只会换来解不出的信号。
- **🎙 Vol 上限 2×（+6 dB）→ +25 dB**，滑块改成 dB（−20…+25，0 dB = 原样），旧 cookie
  `ft710_micVol`（0–200 线性）一次性迁移。
- 网页端 🔊 的 10× boost **一个字节都没动**：两个盒子电平默认 0 dB，所以 day-one 的流与按钮前
  逐字节相同，安卓 / iOS / listen / SDR 四端不需要同版本发布。代价是 **盒子 RX 电平与浏览器 🔊
  相乘**，这句话写在卡片上。

**接口**：`GET/POST /api/audio/levels`（部分更新；越界/非数字/未知键 **400 + 允许区间**，不静默
夹取），落盘 `audio-levels.json`（原子写，`MRRC_AUDIO_LEVELS_FILE` 可覆盖），变更后广播
`{"type":"audioLevels",…}`、`fullState` 带同一形状。削顶按方向计数，比例 >1% 时每 30 s 最多
一条警告 —— 是盒子把信号顶掉的，要让日志说出来。

**入口**：☰ 菜单「音频电平（盒子）」两条滑块（别的设备改了这里跟着动）、`settings.html` 的
「音频电平」卡片（带复位与三句说明）、电台参数弹窗里的 🎙 Vol。

测试 2945（+46：`test_audio_levels.py` 29、`test_audio_levels_server.py` 17），模块 152；
磁盘上的数字由 `tests/test_spectrum_profile_docs.py` 与 `tests/README.md` 对账。

## [Unreleased] — 2026-10-25 — 已发货盒子的 DNS 修复：Windows 一条命令

**触发**：现场两台盒子「连不上门户」，其中一台（MRRC-BG1SB）的真因是 `/etc/resolv.conf`
指向**做镜像那台机器**的 DNS（Docker Desktop 的 `192.168.65.7`），在任何客户网络上都不存在：
glibc 每次解析撞 5 秒超时后失败，而 `ping <IP>` 一切正常。修它要 root，可客户多半按指南改过
root 口令 —— 所以修复不能靠 root 口令。

**新增三条通路，共用一个脚本**（`linux/fix_resolv_conf.sh`，幂等、备份为
`/etc/resolv.conf.mrrc-bak`、并重启 resolved 以清掉它从旧文件吸进全局列表的那条死地址）：

- **root 助手新动词** `fix-resolv-conf` → `POST /api/box/fix-dns`（`box_ops.fix_dns`）：只要
  **网页登录口令**，不需要 SSH / root；只认常量脚本路径、不收参数，`OUTPUT_VERBS` 把脚本输出
  原样带回（"改了什么"是操作员唯一能核对的证据）。
- **`dev_tools/mrrc-fix-dns.cmd`**（另有站上副本 `website/downloads/MRRC-FixDNS.cmd`）：
  双击 → 输 IP 与网页口令 → 打印查到的旧内容与新链接 → **再跑一遍证明已幂等**
  （第二遍必须出现 `already a symlink`）。比这个修复早的盒子没有该接口，脚本给两条出路
  （先升级，升级自己会修；或有 root 口令手工三行）。
- **指南页** `website/fix-dns.html` + `website/zh/fix-dns.html`，并进 W103D 指南索引的两个
  页面（表格一行 + 一张卡片）；`docs/W103D_FAQ.md` 的 DNS 一节交叉链接过去。
  顺手把 zh 索引里缺的那条「常见问题」也补上（它落后了上一版）。

测试 2894（+17：`test_fix_dns_cmd.py` 10、`test_box_helper.py` 3、`test_server_box_actions.py` 3、
`test_box_update_cmd.py` 的固定拷贝对 1 项），模块 150。

## [Unreleased] — 2026-10-25 — 远程协助面板显示「端口」

**触发**：现场开了一个协助窗口，面板上只有 用户名 / 口令 / 剩余 / 已连接 —— 支持者要先问
「端口是多少」才能连（`ssh hub -W 127.0.0.1:<port>`），而这是唯一猜不到的字段。
`/api/help/status` 一直就返回 `port`（`help_session.status()`），是面板没渲染。

**改了什么**：`static/support.html` 的协助卡片加一行「端口」（未分配时显示 `—` 而不是 `0`），
「复制口令」改成「复制连接信息」，一次复制 用户名 / 口令 / 端口 三行；接口未改动。
测试 +4（`tests/test_support_frontend.py::HelpPanelTests`，含「`0` 不许当成端口」与
「口令仍然只作为文本渲染、不拼进链接」）。

## [Unreleased] — 2026-10-25 — 盒子出厂默认带两条备用 DNS（114.114.114.114 / 8.8.8.8）

**触发**：同一天两台盒子报「连不上门户」，其中一台的真因是**系统时间慢了 24 天**
（`certificate is not yet valid`）。往下追一层：开机时 Wi-Fi 比 DHCP 早，`/etc/resolv.conf`
是空的 → chrony 解析不到 `pool 2.debian.pool.ntp.org` → 时钟停在镜像日期 → 之后所有 HTTPS
都失败。DNS 是这条链的根，所以把它补成**出厂默认**。

**改了什么**：

- `net_wifi.FALLBACK_DNS`（`114.114.114.114`、`8.8.8.8`）：建 profile 时写入
  （`write_profile`，新连的网一次到位）；已保存的 profile 由 `ensure_fallback_dns()` 在**每次
  启动**补一次（幂等，只在真的改了什么时记一行 INFO）——这是**升级路径**，已经发出去的盒子
  重启后自动获得。**操作员自己配的 DNS 不覆盖**，备用项追加在后面；`ipv4.ignore-auto-dns`
  保持 `no`，路由器下发的 DNS 照旧可用。
- `packaging/common/preflash.sh`：救急 Wi-Fi profile 与**基底自带**的每个 `.nmconnection`
  在构建期补上（`MRRC_PREFLASH_FALLBACK_DNS` 可覆盖这两条）。
- 测试 2852 → **2865**（`tests/test_net_wifi.py` +7、`tests/test_preflash.py` +3、新增
  `tests/test_server_boot_dns.py` 3），模块 147 → **148**；`tests/README.md` 的总数与模块数
  顺手对齐到实测值（原来写着 2819 / 145，已经漂了 33 个用例）。

**顺带挖到的、更靠底的一层**（2026-10-25 现场复验，BG7SB）：镜像构建时为了让 chroot 里的
apt/pip 能解析，`packaging/box/build-image.sh` 把**容器的 `/etc/resolv.conf`** 拷进了 rootfs，
而基底原本是 `-> /run/systemd/resolve/stub-resolv.conf` 的符号链接 —— 这份拷贝留在了成品里。
后果实测：盒子上 `resolvectl status` 报 **`resolv.conf mode: foreign`**，文件里只有一条
`nameserver`，而 `resolvectl dns wlan0` 已经有 `114.114.114.114 8.8.8.8 192.168.31.1` 三条；
glibc 读的是那个文件，所以**任何写进网络 profile 的 `ipv4.dns` 都是空转**。已在构建期还原符号
链接（`--preflash` 与普通镜像都走这条）。

**存量盒子怎么救**（新文件 `linux/fix_resolv_conf.sh`，由 `linux/mrrc_update.sh` 以 root 调用）：
幂等、可单跑（`sudo bash /opt/mrrc_modern/linux/fix_resolv_conf.sh [--dry-run]`）、原文件备份为
`/etc/resolv.conf.mrrc-bak`，没有 systemd-resolved 的机器一律不动。**它多做了一步**：换完符号
链接还要重启 resolved —— 实测（MRRC-BG1SB，2026-10-25）换完之后 `resolvectl status` 的
**Global 仍是 `192.168.65.7`**，因为 resolved 在 `foreign` 模式下把旧文件的服务器吸进了全局
列表，只有重启才会重新读文件；全局条目会被链路口径不认领的查询用到，所以那条死地址必须清掉。
测试 8 个（真跑脚本 + 临时目录，含"没有 resolved 时不动"、"stub 不存在时放弃"、"幂等"）。

**验证**：`python -m unittest discover -s tests` → 2865 tests, OK（1 skip：macOS 上的
fake-radio 可选用例）。

## [Unreleased] — 2026-10-25 — 从 Windows 电脑远控升级盒子；顺带修掉一个「每次升级都回滚」的看门狗缺陷

**触发**：一台盒子只在局域网里够得着（客户没有 SSH、也没有桌面），要给它升级。
`dev_tools/mrrc-diag.cmd`（2026-10-24）已经证明「Windows 电脑 + curl + 盒子自己的 API」
这条路可行，升级只是同一个形状的另一半。

**顺带找到的缺陷**（写这个工具时撞上的）：`box_update.watchdog_command()` 用
`curl -skf …/api/health` 判活，而 `/api/health` **不是公开路径**（`PUBLIC_PATHS` 里没有它），
盒子从回环问也一样要令牌 —— 它答的是 **401**，而 `-f` 把 401 当失败（实测退出码 22）。
后果是：新树已经起来、页面能用，看门狗 90 秒后照样把备份翻回来 —— **每次自升级都静默
回滚**，页面上只看到「完成」和一句重启。判据改成「有没有 HTTP 应答」
（`%{http_code}` != `000`），与 `launcher_net.answers()` 已经用过的那条一致。

**新增** `dev_tools/mrrc-update.cmd`（不是安装包的一部分，与取包脚本一样由仓库提供）：
问一次 IP 与口令 → 读 `/api/update/check` 并把「当前 / 线上 / 包大小 / 更新说明」摆出来
→ 要一次 `YES` → `POST /api/update/apply` → 每 4 秒跟 `/api/update/state` → 等盒子回来 →
再读一次版本，**并明确说出它是升上去了还是被回滚了**。升级本身仍然全在盒子上做
（下载、校验、备份、覆盖、重启、失败自回滚），电脑只是替用户点那一下。

- 发射门禁不绕过：PTT/TUNE/CQ/FT8 与磁盘不足都是盒子自己拒，脚本只把 `reason` 原文转给操作者。
- 口令只进 `%TEMP%` 的一份 JSON（`--data-binary @file`），**不进命令行**（任务管理器与
  `ps` 都看得见 argv），收尾时删掉；输出目录里只有版本、状态与原始应答。
- 老构建（< 2026-10-18）没有升级接口：脚本把 404 与「请求本身失败」分开说，并指出那条
  盒子走 USB / `mrrc-update` 的路。
- 文件保持纯 ASCII：cmd.exe 按当前代码页读批处理，中文注释在 936 上有过吃掉下一行的
  历史；控制台上的中文靠 `chcp 65001` + PowerShell 的 `OutputEncoding`。

**老盒子（1.24 ~ 1.27）也能"只换程序、不刷机"** —— 但走**另一个工具**：
`dev_tools/mrrc-update-ssh.cmd`（`MRRC-Update-SSH.cmd`）。分开的理由是职责与权限：
那条路要在客户机上开 SSH、以 root 覆盖 `/opt/mrrc_modern`，它不该躺在一个双击就跑、
只调盒子 API 的工具里；两份 batch 也一定会漂。

- `mrrc-update.cmd` 只负责**指路**：确认前先探一次 `/api/update/state`，老构建当场停下，
  说明它没有远程升级器、去用 `MRRC-Update-SSH.cmd`，并点名 ≤1.25.5 那个会删数据的 `mrrc-update`。
- `mrrc-update-ssh.cmd`：按清单（`box` / `boxLine`）下载发布包 → 核对 SHA-256 → `scp` →
  在盒子上跑随包发布的 `mrrc-remote-update.sh`（先备份、只覆盖不删除、pip、重启）→
  等 `/api/health` 应答。**不需要网页口令**；不带 `-f` 判活（401 也算活着）。
- `mrrc-remote-update.sh` 是 `box_update.apply()` 的 shell 双胞胎：同一个 keep 列表、
  同样的"绝不删除"、`version.txt`/`fixpack.txt` 取自包里；pip 失败就不重启（旧代码继续跑）。

**测试**：`tests/test_box_update_cmd.py`（15 条）把脚本与盒子的契约钉住——端点与 HTTP 方法
对得上 `server.py`、等的状态名来自 `box_update` 的常量、确认在动手之前、口令不进 argv、
探活用状态码而不是 `-f`、文件纯 ASCII、老盒子那条路从**清单**取包（盒子的 `check` 在旧构建上
给的是桌面版 installer）、`%HOST%` 真的被赋值；`tests/test_box_update.py` 新增一条盯住
「看门狗必须把 401 当成活着」；`tests/test_remote_update_script.py`（7 条）在假树上跑安装器：
运行期目录一个字节不动、包外文件不被删、先留回滚包、无 `version.txt` 的包直接拒绝。

## [v1.28.6] — 2026-10-26 — 盒子级音频电平：TX 麦克风与 RX 下发各一个 dB 旋钮（AD-032）

**桌面线（Windows / macOS）与盒子线同一棵树**：这一版把「两条音频通路上到底多响」收归盒子，
并把盒子线的修复包编号（`FPn`）与更新清单的写法一起理顺。盒子线已先行以 `1.28.6 · FP2`
交付（见下方 `[镜像线 v1.28.6 · FP2]`），桌面安装包与 W103D 镜像在本条目发布。

### 音频

- **盒子级 TX 麦克风增益**（−20…+25 dB，默认 0）：菜单「音频电平（盒子）」一条滑块，作用于
  **浏览器麦克风上行**，CQ 播放与 FT8 波形不经过它。TX 录音 tap 移到增益之后——录下来的是
  **电台实际收到的信号**。
- **盒子级 RX 下发电平**（−20…+30 dB，默认 0）：只加在下发编码之前，**录音、FT8 解码、盒子本地
  扬声器保持原生电平**。软件增益补不出电台没发出来的信息，把解码链路顶到削顶只换来解不出的
  信号。
- **网页端 🎙 Vol 上限 2×（+6 dB）→ +25 dB**，滑块改 dB，旧 cookie 一次性迁移。
- 两个电平默认 0 dB ⇒ **升级后声音一个字节不变**；网页端 🔊 的 10× boost 未动，所以安卓 / iOS /
  `/listen` / `/sdr` 不需要同版本发布。代价写在卡片上：**盒子 RX 电平与浏览器 🔊 相乘**。
- 坏值**拒绝**（400 + 允许区间）而不是静默夹取；削顶按方向计数，单块比例 >1% 时每 30 s 一条
  警告——盒子自己造出来的失真必须由盒子说出来。

### 盒子侧（同树一起到桌面包）

- 公网入口 502 时不再沉默：缺 `fleet/frpc` 或隧道配置就把**具体路径**写进设置页与日志，隧道
  没跑时「已接通」的绿标变红。
- 解析链三层修复：备用 DNS（114.114.114.114 / 8.8.8.8）写进每个 NM profile 并在启动时补齐；
  构建期把 `/etc/resolv.conf` 还原成 systemd-resolved 的 stub 链接；新增 `fix-resolv-conf`
  root 助手动词与 `POST /api/box/fix-dns`（只要网页口令）。
- 远程协助面板补「端口」一行；「复制口令」改成复制 用户名 / 口令 / 端口 三行。

### 更新通道

- 修复包编号（`FPn`）整条链：清单 `boxLine.fixpack`、tarball 里的 `fixpack.txt`、
  `/api/update/check` 的 `current_fixpack`/`latest_fixpack`、更新卡与页脚的 `版本 · FPn`。
  **FP 不参与版本比较**（现场盒子只认三段版本号）。
- `dev_tools/make_latest_json.py` 现在**只写 `boxLine`**：此前写的是 `box`，而现场盒子的解析器
  要求 `box.version == latest`，盒子线领先时会让那些盒子的「检查更新」直接报错。新增
  `--box-only`（只换盒子段，不重新哈希一个不在本机的安装包）与 `--box-notes`。

### 测试

- `unittest` **2952 项**（1 skip）；`tests/ft8` 的 pytest 套件另行运行。
- 设计：`docs/superpowers/specs/2026-10-26-audio-levels-design.md`、`2026-10-22-box-fixpack-design.md`；
  SDD §9.13 + AD-032。

## [镜像线 v1.28.7 · FP3] — 2026-10-26 — 备用 DNS 终于真的生效了（ignore-auto-dns + reapply）

**这是盒子线的第 3 个 Fix Pack**（版本 `1.28.7`，编号 `FP3`）。FP 号不参与版本比较。

**触发**：现场「昨天修好了的，换了 WI-FI 就不行了」（BG7ZHS，`192.168.66.x`）。

**根因（两处，各自独立，都是实测）**：

- **`ipv4.dns` 在 `ipv4.ignore-auto-dns=false`（出厂默认）时根本不生效。**
  profile 里写着 `dns=114.114.114.114;8.8.8.8`，而 `resolvectl dns wlan0` 只列出
  DHCP 那台（`192.168.66.1`）。也就是说：2026-10-25 起"每条 profile 都带备用 DNS"
  那套里，备用项一直是**装饰**——盒子仍然只靠 DHCP，换到一个 DHCP 发死地址（或干脆
  不发）的网络，名字解析立刻全挂，随后时钟、门户、升级、诊断包上传一起坏。
- **改 profile 不影响已经起来的连接。** 只 `nmcli connection modify` 不会让活动链接
  换解析器；`nmcli device reapply <ifname>` 才会，而且它不断开关联（现场验证：地址
  与骑在这条 Wi-Fi 上的 SSH 隧道都在）。

**改了什么**：

- `net_wifi.write_profile()`：新 profile 除了 `ipv4.dns`，同时写
  `ipv4.ignore-auto-dns yes`。
- `net_wifi.ensure_fallback_dns()`：补老 profile 时一并打开这个开关；补完对**活动的
  Wi-Fi 设备**调 `nmcli device reapply`（新增 `_active_wifi_devices()`，只挑 Wi-Fi）；
  没有任何改动时不 reapply。
- 代价写在代码注释里：`ignore-auto-dns=yes` 会丢掉 DHCP 下发的 **IPv4** DNS（路由器
  那台），换来 114/8.8.8.8 一定可用；`mrrc.local` 走 mDNS，不受影响。操作员手填的
  DNS 仍然按原顺序保留、备用项追加在其后。

**一并到达**：`fix-dns.html` / `zh/` 删掉了"固件早于 1.28.6"一节里我写过的手工三行
与 `scp`（违反该页自己的守卫测试：客户页面上不出现 `ln -sfn` / `systemctl` / `ssh`）；
`MRRC-FixDNS.cmd` 的 404 分支改为**脚本自己走 SSH**（用户只输一次口令，不抄命令），
并把"任何非 200"都当成"这个固件没有网页接口"（1.28.6 之前回的是 405，不是 404）。

**同日第二处修正（1.28.6 镜像的 web 起不来）**：一台刚刷的 1.28.6 打不开 8888 ——
`mrrc-modern.service` 每 4 秒一次 `Main process exited, code=killed, status=11/SEGV`，
重启计数 97。`faulthandler` 栈指向 `ft8/engine/audio_rx.py:21` 的 `import scipy.signal`。
该机 CPU 只到 ARMv8.0（`fp asimd evtstrm aes pmull sha1 sha2 crc32 cpuid`，**没有**
dotprod/fp16），而 `requirements.txt` 写的是 `scipy>=1.12`，构建时装到了 **1.17.1** ——
它的 aarch64 wheel 在这颗 Cortex-A53 上 import 即段错误。改成 `scipy>=1.12,<1.15`
（1.14.1 在同一台机器上实测 `import scipy.signal` 正常）。升级路径同样受益：
`pip install --upgrade -r requirements.txt` 会把已经装上的 1.17.1 降下来。

**同日修正（第一版 FP3 自身的缺陷）**：`ensure_fallback_dns()` 的"没有缺的东西就跳过"
早退条件只看 `ipv4.dns` —— 于是一个"已经带着 114/8.8.8.8、但 `ignore-auto-dns=no`"的
profile 会被跳过，而那正是现场每一条 profile 的状态。实测（BG7ZHS，1.28.7 首版）：
把开关设成 no、重启服务，**仍然是 no**。早退条件改成同时检查开关；读取器
`_ignore_auto_dns_on()` 兼容 `nmcli -g` 的本地化布尔值（中文机器答「是」/「否」）。

**测试**：`tests/test_net_wifi.py` 53 → 59（profile 出生即带开关、补老 profile 时一并
打开、只 reapply 活动的 Wi-Fi、没改动不 reapply）；`tests/test_fix_dns_cmd.py` 的 404
判据按新方向改写（允许脚本内部有 `ssh`，仍然禁止要用户抄命令的文案）。

## [镜像线 v1.28.6 · FP2] — 2026-10-26 — 盒子级音频电平进菜单；另含 FP1 以来合入的解析链修复

**这是盒子线的第 2 个 Fix Pack**（版本 `1.28.6`，编号 `FP2`）。FP 号全局递增、不复用，
**不参与版本比较**：现场盒子的解析器只认三段版本号。包里还带着 FP1 之后合入、但盒子
**一直没拿到**的几笔现场修复，见下面「一并到达」。

**主线：盒子级音频电平（AD-032）** —— 电平归盒子，一个量一个所有者。

- **TX 麦克风增益**（−20…+25 dB，默认 0）：只作用于**浏览器麦克风**上行
  （`_feed_tx_from_uplink`），CQ 播放与 FT8 波形不经过它——让"人声的旋钮"推动 FT8 的 ALC
  是事故面。TX 录音 tap 移到增益之后，于是录音录的是**电台实际收到的信号**。
- **RX 下发电平**（−20…+30 dB，默认 0）：只加在下发编码之前，**录音、FT8 解码、盒子本地
  扬声器保持原生电平**——软件增益补不出电台没发出来的信息，把解码链路顶到削顶只换来
  解不出的信号。
- **两个入口**：☰ 菜单「音频电平（盒子）」两条滑块（一台盒子一个值，别的设备改了这里跟着动）、
  `settings.html` 的新卡片（带复位与三句说明，其中一句是**盒子 RX 电平与浏览器 🔊 相乘**）。
- 网页端 🎙 Vol 上限从 2×（+6 dB）提到 **+25 dB**（现场一支偏轻的耳机麦克风 6 dB 不够），
  滑块改 dB，旧 cookie 一次性迁移。
- **升级后声音一个字节都不变**：两个默认值都是 0 dB，网页端 🔊 的 10× boost 没动，所以安卓 /
  iOS / `/listen` / `/sdr` 无需同版本发布。坏值**拒绝**（400 + 区间）而不是静默夹取；
  削顶按方向计数，单块比例 >1% 时每 30 s 一条警告——盒子自己造出来的失真必须由盒子说出来。

**一并到达（FP1 之后合入，盒子此前没有）**：

- **解析链三层修复**（2026-10-25 两台现场盒子）：备用 DNS（114.114.114.114 / 8.8.8.8）写进
  每个 NM profile 并在启动时补齐、构建期把 `/etc/resolv.conf` 还原成 systemd-resolved 的
  stub 链接（`resolvectl status` 报 `foreign` 时每 ipv4.dns 都是死配置）、`fix-resolv-conf`
  这个 root 助手动词 + `POST /api/box/fix-dns`（只要网页口令，不需要 SSH / root）。
- **root 助手**：升级后重启它（它自己也是被这次升级覆盖的文件）；`fix-dns` 的 404 分支改成
  优先提示 SSH。
- **远程协助面板**补「端口」一行（此前支持者只能先问端口号），「复制口令」改成复制
  用户名 / 口令 / 端口三行。

**记录与守卫**：`CHANGELOG` 的 `[镜像线 vX.Y.Z · FPn]` 标题是版本号与 FP 号的唯一来源
（`make_box_source.version_of()` 一次读两个值）；`tests/test_release_artifacts.py::BoxLineFixPackTests`
把「CHANGELOG 最新镜像线条目 ↔ 清单 `boxLine`」钉在一起；`dev_tools/make_latest_json.py`
现在**只写 `boxLine`**（此前写的是 `box`——盒子线比安装包线新时，老盒子的解析器会因
`box.version != latest` 直接报错），并新增 `--box-only` 只换盒子段、不去重新哈希一个不在
本机的 80 MB 安装包。

**验收**：`unittest` 2945 项绿（1 skip）、`release_check` 离线 0 failing；本机真起服务实测
`GET/POST /api/audio/levels` 回环、越界 400、落盘、两个入口的滑块；线上 tarball 大小与
SHA-256 逐字节复核。

## [镜像线 v1.28.5 · FP1] — 2026-10-22 — 隧道没起来时不再沉默：缺什么就点名什么

**这是盒子线的第 1 个 Fix Pack。** 从这一版起，盒子线的每次修复交付在版本号之外多一个
编号（`FP1`、`FP2`…），它出现在页脚、更新卡与诊断包里——为的是一句「你装的是哪个 FP」
就能指认一次交付。编号**不参与版本比较**：现场盒子的解析器只认三段版本号，把 FP 拼成
`1.28.5.1` 会让那一版在它眼里等于 `1.28.5`，等于没发
（设计：`docs/superpowers/specs/2026-10-22-box-fixpack-design.md`）。

**修复本体**（2026-10-22 现场，`bh7kyz.mrrc.vlsc.net`）：公网入口连续四天 502，而盒子
自己的设置页写着「已接通」。hub 侧逐层无异常——路由、证书、信任包、端口都就位，
nginx 只有一句 `connect() failed (111: Connection refused) … 127.0.0.1:18816`，
frps 四天零登录记录——断点在盒子的 frpc 隧道上。

- `_cloud_start_tunnel()` 在 `fleet/frpc` 或 `fleet/frpc-<label>.toml` 缺失时原本**静默
  `return`**：不写日志、不留状态；而设置页只在 `tunnel_error` 非空时才提隧道。两处沉默
  正好对齐 ⇒ 页面上只剩一个绿色的「已接通」。现在缺什么就点名什么，并按内容去重打一条
  WARNING（该端点每 30 秒被轮询一次），隧道起来后自动清空。
- 盒子设置页的「隧道」行改为**无条件显示**（运行中 / 错误原文 / 未运行），隧道不在跑时
  连「已接通」那个绿标一起变红（`已接通 · 隧道中断`）。

**配套**（这次一起到的）：盒子线修复包编号的整条链——清单 `boxLine.fixpack`（老解析器
忽略这个新键）、tarball 里的 `fixpack.txt`、`/api/update/check` 的
`current_fixpack`/`latest_fixpack`、更新卡与页脚的 `版本 · FPn` 显示、
`make_box_source.py --fixpack` 与 `make_latest_json.py --box-fixpack`、
`CHANGELOG` 的 `[镜像线 vX.Y.Z · FPn]` 标题（`version_of()` 一次读两个值）。

**验收**：`unittest` 全套绿；`release_check.py` 离线 0 failing；
`tests/test_release_artifacts.py` 新增守卫把「CHANGELOG 最新镜像线条目 ↔ 线上清单的
`boxLine`」钉在一起（此前这条对齐全靠人）。

## [v1.28.2] — 2026-10-21 — 启动器不再把用户选的机型改回 ft710；FT-891 自己找 CAT 波特率；FT8 深路径不再每槽杀死 DSP worker

### 栈：`sync8var` 的工作数组放在**调用线程**的栈上

同一份包（`20261021-123324-81ab`，Windows 10 + 1.28.1）里还有第二个独立缺陷：
`ft8-worker.log` 之外，主日志里是 **50 条**

```
[WARNING] ft8.engine.cascade: deep decode path failed; keeping the fast results
ft8.core.supervisor.WorkerFault: worker_exit: worker process exited with status None
                                （generation 35, restarts 34）
```

—— 每一次**深路径**解码都让 worker 进程消失，且没有任何 Fortran 提示（`stop` 会打印消息，
静默死亡说明是硬崩溃）。macOS 上同一份代码、同一套 `tests/ft8` 全是绿的，所以这不是解码逻辑。

**根因**：`sync8var` 把工作数组声明在**栈**上 ——
`real s(NH1,NHSYM)` = 1920 × 372 × 4 B ≈ **2.7 MB**，加 `sync2d`/`syncq` 的 ±62 dt 窗口
（`patched/ft8_decodevar.f90:199-251`）又是 ~1.2 MB，**单个栈帧 ≈ 4 MB**。
Windows 给线程的是 exe 的 PE 预留（**2 MB**），溢出即进程当场消失；macOS 主线程 8 MB，
所以本地永远复现不出来。`OMP_STACKSIZE` 管的是 OpenMP 的**工作线程**，而解码器是从
请求循环所在的线程进入的 —— 它救不了。

本机实测（源码构建的库，子进程）：

```
2 MB 栈 → 退出码 138（SIGBUS）   3 MB → 138   4 MB → 存活   8 MB → 存活   64 MB → 存活
```

- `ft8/core/worker.py` 新增 `WORKER_STACK_BYTES = 64 MB` 与 `_run_with_large_stack()`：
  请求循环跑在一个显式设过大栈的线程上（`threading.stack_size` 只影响其后创建的线程，
  所以设完 `start()` 立刻还原，进程里其他线程不受影响）。64 MB 是**保留**地址空间，
  物理页按需提交，小盒子上不占内存。
- 守卫：`tests/ft8/core/test_worker.py` 新增 4 项 —— 线程确实按 `WORKER_STACK_BYTES` 创建、
  异常回到调用线程、`worker_main` 不再自己持有 `while` 循环（结构化断言，避免有人把它挪回去）、
  以及一条**真跑子进程**的测试：2 MB 栈必须死、我们的栈必须活。

### 呼号库：`ALLCALL7.TXT` 从来没进过安装包

同一条 worker 日志的第一行是

```
ALLCALL7.TXT is too short or broken?             d
```

Fortran 用 `share_dir = '.'`（`prog_args.f90:4`）**相对当前工作目录**打开它，而且**没有 setter**。
源码 checkout 的 cwd 正好是仓库根，所以本地一辈子看不见；装好之后 cwd 是启动器所在目录，
呼号库于是静默变成空（`ldbvalid = .false.`，深路径的呼号搜索直接 bail out）。

- `packaging/pyinstaller/mrrc_modern_server.spec`：把仓库根的 `ALLCALL7.TXT` 收到
  PyInstaller 的 `_internal` 根（与 DSP 库同目录），Windows 与 macOS 共用这份 spec。
- `ft8/core/worker.py`：新增 `share_dir()` 与 `worker_main` 里的 `os.chdir(share_dir())`
  （在加载 DSP 库、第一次解码之前；该进程没有别的相对路径 I/O）。
- 守卫：`tests/test_ft8_packaging.py::CallSignDatabaseTests` 3 项（仓库里有这个文件 /
  spec 的落点是 `"."` / worker 会 chdir 到含该文件的目录）。

**边界**：`ft8/dsp/` 一个字节没动，所以四条 DSP 构建路径不需要重编；但**两个安装包必须重出**
才会有正确行为（盒子镜像本来就带这个文件，chdir 对它是无操作的兼容）。

### 启动器：机型白名单来自注册表（FT-891 / FTX-1 都是受害者），探测结果不再覆盖用户的选择

一台 **FT-891** 上报「设备不工作」（包 `20261021-123324-81ab`，Windows 1.28.1），日志里三行说明一切：

```
12:27:18  Saving connection settings: model=ft891 port=COM6 baud=38400   ← 用户在界面上改成 ft891
12:30:00  Radio model: ft710, serial port: COM6 @ 38400 baud             ← 重启后又变回 ft710
12:30:02  No ID response from radio on COM6. Check connection.
```

根因在 `macos/first_run.py`，**两个缺陷叠加**：

- `VALID_MODELS` 是手写的三个机型（ft710/ic7300/ic7300mk2）。凡是后来加入的机型
  （FT-891、FTX-1、FTDX10/101、IC-705/7610/7760）都不在白名单里 ⇒ `needs_first_run()`
  **每次启动**都判「未配置」⇒ 每次都重新探测。
- `probe_ft710()` 只验应答前缀（`ser.read(64).startswith(b"ID")`），而 FT-891 回的是
  `ID0680;` —— 以 `ID` 开头 ⇒ **任何 Yaesu ASCII-CAT 电台都会被认成 ft710**；就算电台
  不应答（波特率不对），也会落到 `RADIO_MODEL_FALLBACK = "ft710"`。两条路都通向 ft710。

于是 FT-710 后端（38400、要求 FT4222 频谱）去驱动 FT-891，界面自然「不工作」。
这与 2026-10-17 那三条 FTX-1 上报（`20261017-225339/225416/225430`）是**同一个缺陷**，
当时无人值守实施了三次都因补丁格式失败，而受害者已经排到第二个。

- `VALID_MODELS` 改为从 `backends.known_models()` 派生（注册表是唯一真相源，静态集合只在
  启动器打包时缺 `backends` 树的情况下兜底）。
- `apply_first_run()`：只有「机型还没选过」时才采纳探测结果；已选机型只填端口，并打印
  `Radio answers like … keeping the configured model …`。
- 守卫测试：`tests/test_first_run.py::RegisteredModelWhitelistTests` —— 每个注册机型都必须
  算「已配置」（否则重启就重探）；已选 `ft891` 时探测不得改写它；机型为空时探测照旧生效。

### FT-891 的 CAT 波特率：默认按手册的 4800，并且能自己找到

同一份现场：`MRRC_BAUD_RATE=38400`，而 FT-891 的菜单 **05-06 CAT RATE** 出厂值是
**4800**（Yaesu FT-891 操作手册，西班牙语/俄语版同表：4800/9600/19200/38400）。电台对
错误波特率是**完全沉默**，所以现场只看到一句 `No ID response` —— 这是界面上唯一看不出来的
配置错误：线缆、端口、电台都「看起来正常」。

- `config.py` 与 `backends/yaesu/yaesu_profiles.py` 的 FT-891 默认速率 38400 → **4800**。
  此前那个 38400 的依据是 2026-09-17 的现场记录，而那台机器的用户**已经**把菜单改成 38400
  （DigiRig 的 FT-891 数字模式指南也推荐 38400），不能当出厂值。
- `YaesuCatController`：配置速率下 `ID;` 一个字节都不回时，按菜单的四个档位
  （`CAT_RATE_LADDER`）依次试，命中后**本会话**采用它并留一条可照做的告警；四个都不应时
  端口仍按原速率打开，日志给出「菜单 / 线缆 / 端口名」三件事。**不写配置文件** —— 环境文件
  属于用户，静默改写比一条告警更糟。
- 守卫测试：`tests/test_yaesu_baud_autodetect.py` —— 速率正常时不得多开一次端口；沉默时
  采用真正应答的速率；全沉默时回到配置值交给重连。

## [Unreleased] — W103D 发货版（预置）镜像：固定口令、零初始化、Wi-Fi 与公网入口都在设置页

卖家代刷一批 W103D 快递给用户，「开箱即用」这条链上的三处硬拦一次拆掉（设计
`docs/superpowers/specs/2026-10-17-w103d-preflash-design.md`、计划
`docs/superpowers/plans/2026-10-17-w103d-preflash.md`、SDD V2.92 / AD-027 / NFR-069）。

### 盒子自更新：`/settings` 里点一次就升级（失败自动回滚）

用户没有桌面、没有 SSH、也没有 Linux 能力 —— 所以升级必须是一页里的一个按钮，而不是
`ssh` + `mrrc-update`。新的 `box_update.py` 把这件事做成一条链路，全部在盒子本地判断：

- **检查**：`GET /api/update/check` 现在认清单里的 `box` 段（盒子跑的是源码树，不是安装包）；
  没有这一段就退回原来的桌面语义，页面不用分叉。
- **升级**：`POST /api/update/apply` → 下载 tar.gz → **校验 size + sha256** → 解包（拒绝绝对
  路径与 `..`）→ 备份当前树 → 覆盖（**不删任何文件**，`venv`/`logs`/`env`/`.local` 一概不碰）
  → 写 `version.txt`/`VERSION` → 重启服务。
- **三道闸门在动手之前**：发射中（`radio.tx_status` 非零，PTT/TUNE/CQ/FT8 都算）、磁盘不足
  400 MB、已有一次在跑。它们的语义是「不能开始」，不是「开始了再失败」。
- **失败能自己退回去**：覆盖前把旧树打成 `rollback-<ver>.tar.gz`；重启前拉起一个**脱离进程**
  的看门狗（90 秒后探 `/api/health`，探不到就还原 + 重启）。重启用 `pkill` 自己，不需要 root ——
  服务的单元是 `Restart=on-failure`，所以这条链路上**没有给服务端加任何提权通道**。
- **页面**：`/settings` 新增「软件更新」卡片（当前/可升级版本、说明、进度、失败原因），
  重启阶段自动重载页面。
- **发布侧**：`dev_tools/make_box_source.py` 产出 `mrrc-modern-src-<ver>.tar.gz` 并打印
  可直接贴进 `latest.json` 的 `box` 片段；`dev_tools/make_latest_json.py` 加 `--box`，
  版本必须等于 `latest`（网页上「最新」只有一个）。
- 真机（`.217`）：跑通整条链路 —— 下载/校验/解包/备份/覆盖/写版本号，`version.txt` 变成包里的值，
  回滚包可解出旧树；`/api/update/state` 与 `/api/update/check` 都按预期回答。
- 测试 **+19**（`tests/test_box_update.py`：清单 `box` 段、size/SHA、越界路径、不覆盖 env/venv、
  不删文件、版本号来源、整链路 + 坏哈希不动手、看门狗命令）。

### 刷机镜像改为对外下载版：预置（`--preflash`）即发布

- 操作员决策（2026-10-18）：老的公开镜像要先走一遍首启引导（生成 Web 口令、探测串口与声卡、
  `/setup`），对大多数用户**太复杂**；而代刷发货用的预置版开机即可登录。于是**对外下载的
  就是预置版**：Web `abcd!1234`、`root` `abcd1234`、`mrrc` `abcd1234`，时区 `Asia/Shanghai`、
  区域 `zh_CN.UTF-8`，不需要任何初始化。
- 代价写清楚：下载页上每一份都是同一组**公开口令**，且镜像的 `sshd` 默认允许 root 口令登录。
  两张下载卡都改成「**第一件事是改掉这三个口令**」并链到用户指南；`packaging/box/README.md`
  的发布说明同步改写（原来那句「发货版不该上传下载页」作废，理由与替代约束写在同一段）。
- 产物（本机真构建 + 四步验证全绿）：`MRRC-Modern-1.28.1-w103d.img.gz`，
  **1,205,308,280 B**，SHA-256 `83cd9df1…`。验证含：代码身份逐字节、`bluez` 已装、
  `input:x:102:mrrc`、五个 systemd 单元 + logrotate 配置、11 份 profile、frpc 是 aarch64 ELF、
  SDRplay API/`libsdr_dsp`/udev 规则在位、`/tmp` 零残留、D-11 双指向、chroot 真跑导入
  （含 `paramiko` 与 `sdr_frames/sdr_hub/net_bt`）。

### 遥控器配对必须在 pty 里跑：`No bonding` 是配不上的真正原因

- 现场（盒子 `.217`，蓝牙遥控器 `CMCC_Voice_Remote`）：配对**看起来**成功过，`btmon` 却给出
  `SMP: Pairing Request … Authentication requirement: No bonding … (0x28)` →
  `SMP: Pairing Failed: Invalid parameters (0x0a)`；链路上来了、属性全拒（`hog-lib.c: HID
  Information read failed`，ATT `0x0E`），HID 设备建不出来，`keys_work` 永远是 false。
- 根因不是遥控器：**一次性 `bluetoothctl --timeout N pair` 不注册配对 agent**，bluez 于是请求
  「不绑定」；而 BLE HID 遥控器必须存一把密钥才能重连，只能回 `Invalid parameters`。
  把同一串命令打进 **pty**（`--agent NoInputNoOutput`）后请求变成 `Bonding (0x29)`，
  `Pairing successful`，bluez 随后建出 `CMCC_Voice_Remote Keyboard`，键立刻能调频。
- `net_bt.pair()` 现在跑交互式会话（`pty` + 脚本：`power on` → `scan on` → `pair` → `trust`），
  没有 pty 的平台退回一次性调用。面板文案改成「先扫 12 秒再配，全程约 30–45 秒」。
- **顺带补上第三个缺口**：`mrrc` 不在 `input` 组。`/dev/input/eventN` 是 `root:input 0660`，
  缺组时 `mrrc-localctl` 每次 open 都是 `Permission denied`，而界面上没有任何地方会报
  「缺组」——遥控器看着配好了、按键却毫无反应。两条镜像线（`packaging/box/box-overlay.sh`、
  pi-gen 的 `00-run-chroot.sh`）都加上 `input`，并有一条 parity 测试钉住。
- **按名字配对，不认 MAC**：`CMCC_Voice_Remote`（可用 `MRRC_BT_REMOTE_NAME` 改，逗号分隔）
  的名字对上一台就配一台，对上几台就配几台（串行，最后给「N/M 台成功」的汇总）。
  来料批次会换地址，而「这台叫什么」是能一眼看见的事实；多配一台的代价远小于「这台不认」。
- **固化进镜像，新盒子不再逐个适配**：`packages.txt` 加 `bluez`（缺它时面板永远扫到
  0 个设备，界面上却只说「遥控器在配对模式吗？」）、服务层 `enable bluetooth.service`、
  两条镜像线把 `mrrc` 加进 `input` 组、配对走 pty+agent。四条都有测试钉住。
- 测试 +3（配对脚本顺序与等待上限、镜像 `input` 组）。

### 遥控器音量键只能推到 39 %：百分比当成了 0–255 的寄存器

- 现象：按住「音量 +」到底，声音仍然不够大。
- 根因是一个**单位错**，和配对无关：`local_ctl.Controller.volume` 是 **0–100 百分比**，
  却被原样写进 `af_gain`，而电台的 AF 增益是 **0–255 寄存器**（`radio_state.af_gain`、
  Yaesu `AG0xxx`、Icom `LVL_AF`；网页上同一个量就是 0–255，`ft710_ui.js` 用
  `/255*100` 显示百分比）。满格只到 `100/255` ≈ **39 %**。
- 现在按 `round(pct / 100 * 255)` 换算（`gain_from_volume` / `volume_from_gain`），
  每次按键仍是 5 %（≈13 个寄存器台阶），第 20 下就是 255。
- **同一个面上的第二个缺陷**：服务器的 `state` 首行只带 `freq`/`mode`，守护进程的音量
  从自己的 50 起算——第一次按「音量 +」会把电台从 200 直接改成 55（往下走）。现在
  `state` 带 `af_gain`，**每条命令的回复也带回当前增益**（操作员也可能直接拧电台旋钮），
  `_absorb_gain` 回读成百分比，按键从电台当前值开始加减。
- `linux/mrrc_update.sh` 现在还会 `systemctl try-restart mrrc-localctl`：那个守护进程
  跑的是**自己进程里**的 `local_ctl.py`，只重启 `mrrc-modern` 会让改好的换算一直躺在
  `/opt` 里不生效（`try-restart`：没装这个 unit 的老盒子不会让升级失败）。
- 测试 2560 → 2568（满量程 / 步进百分比 / 到底静音 / `state` 回读 / 回复回读 /
  脏值忽略 / 两边 `af_gain` 在场 / 热升级重启遥控守护进程）。

### 遥控器「频道 + / −」改为七个固定落点，模式跟着走

- 现场：遥控器上有「频道 + / −」两个键，而原来的实现是「跳到相邻波段里同样的相对
  位置」——落在哪儿取决于你从哪儿来，而遥控器没有显示屏，按完只能看电台。
- 现在按 `PRESET_CHANNELS` 逐个跳：**3.850 LSB → 7.050 LSB → 10.100 USB →
  14.270 USB → 21.240 USB → 28.500 USB → 29.600 FM**，到底回绕；当前频点不在这七个
  上时先归到最近的那个，再走一步。模式规则写死在表里（10 MHz 以下 LSB、以上 USB、
  29.600 FM），改一处就够。
- **频率和模式成对发**（先频率后模式）：电台换波段时可能自己重挑模式，预设的模式必须
  是最后一句。`next_band()` 与它的「相对位置」测试一并删除。
- 真机（`.217`）：七个落点逐个下发均 `ok`，`29.600 → FM`、`7.050 → LSB`、
  `10.100 → USB` 都被电台接受。
- 测试 2705（频道走表 / 回绕 / 就近归一 / 模式随行 / 半途数字输入被清掉）。

### 遥控器面板：发现就直接配，失败要说出原因

- 现场（盒子 `.217`，00:10–00:16）：操作员连点三次「配对」，服务端三次
  `POST /api/box/bt/pair → 400`，日志只有 `keys_work=false`；其中两次打的是
  `44:3E:8A:10:DB:F8`（一个叫 `CASL 39982` 的 LE 信标）。真正的原因——遥控器已经退出
  配对模式——只出现在终端里，页面上一个字都没有。
- **不再点第二次**：扫描结束后，如果只有**一台**「bluez 认得出是 HID 输入设备
  （`input-*`）**且**这次扫描有信号强度（= 它正在广播，也就是在配对模式）」的设备，
  页面直接调用配对，并说明「找到遥控器「X」，正在配对…」。多于一台、或一台都没有时
  仍然列出清单，不替操作员猜。
- **失败要说出原因**：`net_bt.pair()` 现在把 `bluetoothctl` 的那一行带回来
  （`Failed to pair: …` / `Device … not available` / `Authentication*` / `org.bluez.Error.*`），
  页面显示「没有配上：`<原话>`」。上一版对任何原因都只说「确认遥控器在配对模式」。
- 测试 2477 → 2481（`tests/test_net_bt.py` +4：自动配对判据、错误原话提取、成功无错误）。

### 遥控器面板：给信号强度，让它能被找出来

- 现场（盒子 `.217`）：BR/EDR 扫出 **23 个**设备，页面只给「地址 + 名字」——操作员没法判断
  该点哪一个（绝大部分是无名 LE 信标，而且 `bluetoothctl` 还会重放 bluez 的**缓存**）。
- 三处改动：① 扫描改用 `btmgmt find -l`（有 RSSI 与地址类型），服务器没有 CAP_NET_ADMIN 时
  退回 `bluetoothctl`，并从它的 `[CHG] … RSSI:` 行里取信号强度；② 既没名字也没信号强度的条目
  直接丢掉（那是缓存回声），列表按「像遥控器的在前 → 当场扫到的在前、强的在前」排序；
  ③ 每个设备查一次 `bluetoothctl info` 取 `Icon`，`input-*` 的直接在页面上写「遥控器/键盘」。
  实测结果是遥控器排在第一行，带 `input-keyboard` 标记。
- 两个解析陷阱（都是实测出来的）：`bluetoothctl` 给每个彩色 token 套了 `\x01`/`\x02` 字节，
  只剥 ANSI 会让 `^[(NEW|CHG|DEL)]` 全部匹配失败（18 行 RSSI 解析出 0 个）；`[CHG]` 行是属性流，
  把它的尾部当名字会让设备**被叫做** `TxPower: 7`。名字只从 `[NEW]` 取，RSSI 只从 `[CHG]` 取。
- 测试 2468 → 2477（`tests/test_net_bt.py` +9：信号强度解析/去重取最强/排序/缓存回声丢弃/
  加粗字节与 `input-*` 排序）。

### 热升级装不上单元，这一条写进指南

- 真机（盒子 `.217`）把 1.25.5 升到 1.28.1 之后，`/api/box/status` 仍报 `helper_available: false`：
  `mrrc-update` 只换代码，**systemd 单元与系统集成只在镜像构建时装**（`mrrc-box-helper` /
  `mrrc-localctl` / `mrrc-cpufreq` / `mrrc-logrotate.timer`）。表现是设置页那几个按钮是灰的、
  蓝牙遥控器不来、CPU 不锁频、日志无轮转 —— 都不会报错，只是「新版本没有新能力」。
- `docs/W103D_GUIDE.md` 的「升级」小节写清楚了这条边界，以及补装时要连
  `RuntimeDirectory=mrrc` 一起加（否则 `/run/mrrc` 建不出来，两个套接字无处安放）。
- 实测（`.217`）：三个单元 + polkit 规则装上后重启，`helper_available: true`、写动词通
  （`/api/box/timezone` 幂等提交）、governor `schedutil → performance`、`/run/mrrc` 两个套接字
  权限正确、云入口 302、电台与频谱都在。

### 热升级不再留下旧版本号（`mrrc-update`）

- 盒子上「热升级」走的是 `linux/mrrc_update.sh`：stage 树 → pip → 重编 FT8 → 重启。
  它**从来没写过 `version.txt`**，所以 1.25.5 的盒子升到 1.28.1 的树之后，诊断包
  manifest、`/api/update/check` 的「当前版本」和 ☰ 菜单页脚仍然说 1.25.5 ——
  「升级了但行为没变」这类报告因此无从分辨（2026-10-17 实测，盒子 `.217`）。
- 现在 updater 会盖版本号：`MRRC_UPDATE_VERSION` → 源树 `CHANGELOG.md` 的第一条
  `## [vX.Y.Z]` → 源树 `version.txt`，三个来源按可信度排；第二个在**喂一棵已 stage
  过的树**时不存在（`stage-tree.sh` 的 `/*.md` 排除），第三个就是为那种情况留的。
  `version.txt` 与 `VERSION` 一起写，和镜像同一条规则。
- 同一轮还发现：`maxsize 5M` 只在 logrotate **跑的时候**才被看见，日更等于把上限变成
  「一天里能涨多少」。`mrrc-logrotate.timer` 改成**每小时**（`OnCalendar=hourly`，
  `Persistent=true`），没到尺寸时是一次毫秒级空转。

### 远程协助在盒子上接通：两个真缺陷，一个在配置里、一个在接线里

用盒子 `192.168.1.217`（v1.25.5，Cloud Hub `ba4eg`）跑完整条链路时拓出来的，两个都不是协议问题：

- **「开启协助」每次都失败，报 `frpc admin API unreachable on 127.0.0.1:0`。** 端口 **0** 是线索：
  它表示这份隧道配置里**没有 `webServer` 段**。实例是在管理段进入生成器（2026-10-12）之前入网的，
  而 `connect()` 不会为已入网的实例重写配置、`set_help_proxy()` 也不敢擅自铸一个（跑着的 frpc
  不认新端口）。新增 `cloud_hub.ensure_admin_segment()`：在**启动隧道之前**补一段——frpc 只在
  启动时读一次配置，那是唯一安全的时机——并在 `set_help_proxy()` 遇到无管理段时给一句能行动的话
  （「重启一次应用就会自动补上」），而不是拿 0 号端口去重试 3 秒。
- **「已连接」永远是 0；「连错 5 次自动关闭」也从未发生。** 同一形状的两条死接线： `HelpSession.note_connection()` 没有任何调用者：SSH 门
  （`SshHelpServer`）只发 `on_event`，而计数住在会话上，两边从来没接线。单测直接调
  `note_connection()`，所以这个洞一路活着。现在门在会话结束时回调 `on_disconnect`，
  `build_session()` 把它接到 `note_connection()`；新增的测试**走接线本身**（真 paramiko shell
  会话 → `connections == 1`，探针 exec 不计数），去掉那行接线它立刻变红。口令失败那条更严重：
  门的 `check()` 自己数失败次数，而决定关窗的 `HelpSession.note_auth_failure()` 没有调用者，于是
  「连续试错 5 次自动关闭」是一句没有实现的承诺。现在 `on_auth_failure` 接上，两条测试钉住
  （错一次 → `failures: 1`；第五次 → `closed / auth_failures`）。**OpenSSH 默认一次连接试 3 遍口令**，
  所以一次 typo 会吃掉 3 次预算 —— 支持者用 `-o NumberOfPasswordPrompts=1`。
- 真机验收（盒子，2026-10-17）：开窗 → 从 hub `ssh -p 18818` 交互式登入，`id -un` = **`mrrc`**
  （不提权）→ `connections: 1` → 客户「停止协助」→ hub 端口释放、配置里的协助代理摘掉、主入口
  全程 302 不抖。记录与排障表更新在 `docs/remote_help.md`。

### 硬盘不会被日志写满：轮转、journald 上限、录音拒写

- **触发它的是一次实测**：盒子上的 `local_speaker.py` 是旧版（缺「一条警告一条 streak」
  的修复），蓝牙耳机不在线时每 20 ms 写一条 `Local speaker write failed` —— 5 小时
  **14.5 万条 / 17 MB**。修掉刷屏后，这个问题还在：`logs/server-stdout.log` 是 systemd
  `StandardOutput=append:` 写的，**systemd 不轮转 `append:` 目标，服务端也不轮转它**，
  它是整个镜像里唯一没有上限的文件（`server.log` 2 MB × 2 代、`ft8-worker.log` 2 MB、
  support bundle 留 5 份，其余都有界）。6.5 GB 的根分区，一个慢一点的缺陷就能走完。
- **服务层新增 `/etc/logrotate.d/mrrc`**：`server-stdout.log` 满 5 MB 触发、留 3 代、
  压缩，**`copytruncate`**——systemd 持有 fd，rename 会把后续写入留在一个已 unlink 的
  inode 上：目录看着转了，硬盘继续涨，比不轮转更糟（它把增长藏起来）。
- **scheduler 是自己的**：`mrrc-logrotate.timer`（`OnBootSec=10min`、`OnCalendar=daily`、
  `Persistent=true`）。不押注镜像里 cron 有没有被 mask，也不押注 Debian 的
  `logrotate.timer` 在不在——两者都可能无声地不跑。
- **journald 上限**：默认是根分区 10%（这台 650 MB，整机的六分之一）。新增
  `/etc/systemd/journald.conf.d/50-mrrc-size.conf`：`SystemMaxUse=128M`、
  `SystemKeepFree=256M`。
- **录音**：新增 `MRRC_RECORDINGS_MIN_FREE_MB`（默认 200）。开始录音前测一次剩余空间，
  不够就**拒绝并在界面上说明**，**绝不删除任何一段录音**——删除是破坏性的，产品不做。
  64 kbps / 16 kHz mono ≈ **29 MB/小时**，客户自己触发的录音是这台机器上唯一无界的写入方，
  而磁盘写满不是「录音停了」：PTT、音频、配置写入一起坏。
- 测试 2449 → **2460**：`tests/test_log_rotation.py` 6 项（轮转的文件名 == 单元的
  `append:` 目标、`copytruncate`、大小触发 + 代数 + 压缩、自带 timer 并 enable、
  `packages.txt` 里有 `logrotate`、journald 有上限）；`tests/test_recorder_api.py` +5
  （够了 / 不够 / 测不出 / 关掉 / 命令层在会话创建之前就拒绝）。

### 设置页配对遥控器（客户手里没有 SSH）

- `/settings` 新增「遥控器」面板：**搜索附近设备 → 选中 → 配对**，全程网页完成。
  遥控器侧只需同时长按「OK + 返回」5 秒进入配对模式。
- 新模块 `net_bt.py`（与 `net_wifi` 同一个套路：stdlib only、每次调用可注入 runner、
  测试不需要控制器也不需要 root）。三个端点：
  `GET /api/box/bt/scan`（BR/EDR 搜索，约 12 秒）、`GET /api/box/bt/state`、
  `POST /api/box/bt/pair`、`POST /api/box/bt/forget`（可选同时给控制器上下电）。
- **页面显示的判据是"按键能用"，不是"bluez 说配上了"**：现场那次 `Paired: yes` 但链路
  没加密、bluez 建不出键盘设备、每个键都是死的。`state()` 的 `keys_work` 来自
  `/proc/bus/input/devices` 里有没有该地址的键盘设备；配对标志只做诊断。没通时页面直接
  给「重配」按钮（清旧配对 + 蓝牙上下电），这就是文档里那条修法。
- 实测（W103D）：`{"paired":true,"bonded":true,"connected":true,"keys_work":true}`。
- 测试 2437 → **2449**（`tests/test_net_bt.py` 12 项）；`net_bt` 进镜像导入门禁。

### 省 CPU 两处：锁频调速器 + 只给扬声器时不编码 Opus

- **调速器 `schedutil → performance`**（服务层新增 `mrrc-cpufreq.service`）：这台的负载是
  碎而密的（音频 50 Hz、频谱 30 Hz、FT8 时隙），`schedutil` 一直在变频，每次都要付延迟和
  governor 自身的开销（`sugov:0` 累计占一核的 17.8%）。实测（W103D，vmstat 5 s ×3，三次复现）：
  整机忙 **27% → 14%**，**SoC 温度 48.2–48.4 °C 完全不变**。盒子是市电供电，"降频省电"在这里
  换不来什么，反而赔掉半个核。
- **没有浏览器时不编码 Opus**：录音、FT8 tap、本地扬声器要的都是 **PCM**，而 RX 循环原来
  只要有"人"在听就编码。现在编码门只认 `audio_rx_clients / 录音 / FT8 tap`，纯扬声器盒子
  不再每 20 ms 白烧一次 numpy + libopus。
- 测试：`test_audio` 的两条源码守卫随之更新（编码门 + `None if (_radio_txing or not _needs_frames)`）。

### ☰ 菜单里的 FT8 引擎开关（省 CPU）

- FT8 引擎设计上**开机就在后台解码**，在小盒子上那是实打实的一个核（那个
  `multiprocessing.spawn` 的 DSP worker）。设置区现在有一个开关：关掉 → 引擎停、
  DSP worker 退出、RX tap 释放；开回来 → 立刻恢复解码。
- 走的是**已有的**设置路径 `PUT /api/ft8/station {"engine_always_on": …}`
  （它本来就落盘并启停 runtime），没有第二条命令通道；开关状态读 `GET /api/ft8/station`。
  既有的单向「切到 FT8」菜单项不动——它要移动电台并跳转，回答的是另一个问题。
- 实测（W103D）：关 → `engine_always_on:false`，DSP worker 2 → **1**；开 → 回到 2。
- `ft710_ui.js?v=37 → 38`（否则已装用户的浏览器不会重新拉）。
- 测试：pytest `tests/ft8/web/test_ft8_api.py` +2（开关驱动 runtime、状态可读）；
  unittest `tests/test_ft8_engine_switch.py` 6 项（菜单位置、绑定的端点、状态来源、
  不劫持单向入口）；计数 2430 → **2436**。

### 盒子本地的耳朵：RX 音频进蓝牙耳机（AD-028 续）

- 新模块 `local_speaker.py`：把服务端已经在编码的 RX 音频再分一路给本机 ALSA 设备，
  队列有界、满了就丢（计数），播放走 `aplay` 子进程（蓝牙设备是 **ALSA PCM 名**
  而不是 PortAudio 的枚举索引），设备掉线自动重启子进程。
- 配置 `MRRC_LOCAL_SPEAKER_DEVICE`（ALSA 设备名）、`_RATE`、`_CHANNELS`，默认关闭；
  关着时浏览器路径逐字节不变。RX 循环的空闲门把本地扬声器算作「有人在听」
  （FT8 tap 已经上过这一课）。
- **实测（W103D + 荣耀亲选耳机X5e）**：A2DP 48 kHz 立体声**可用**，电台的 RX 音频
  稳定进耳机；**HFP/SCO 两条都不通** —— 播放无声音、采集 0 字节（`hfpag/source`
  打开后不送数据）。所以耳机麦克风在这颗 MT7663 上用不了，发射的本地音源要走 USB 麦克风。
- 测试 2420 → **2430**（`tests/test_local_speaker.py` 10 项）。

### 本地操作台：蓝牙遥控器直接调电台（AD-028）

现场操作员站在盒子旁边，用一支普通蓝牙遥控器调频、切模式、按住语音键发射。

- 新模块 `local_ctl.py` + systemd 单元 `mrrc-localctl`（`User=mrrc`）：读遥控器的
  `/dev/input/eventN`，按 **HID 扫描码**查键位表，把命令写成一行 JSON 发给服务端的
  **本机控制 socket** `/run/mrrc/localctl.sock`（0600，与服务同一用户，字段白名单）。
  **socket 的权限就是认证**：物理按键没有网页口令。最初那版让守护进程走网页登录，
  几分钟就把「5 次 / 5 分钟」的登录闸门撞成 429 并彻底失联；换成 socket 后没有登录、
  没有令牌、没有 TLS，命令与浏览器走同一条执行路径。没有遥控器时它空转等待；
  蓝牙断开后节点消失会自动重开。
- **键位**（W103D 上实测：中国移动语音遥控器 `CMCC_Voice_Remote`）：语音键 = 按住发射；
  ▲▼ = 频率 ± 步进；◀▶ = 步进档；频道 ± = 波段上下；数字 0–9 + 确定 = 直接输入 kHz；
  设置 = 模式循环；菜单/返回 = 取消输入；音量 ± = AF 增益；电源 = 交给我们（不再关机）。
- **必须先加密才认键**：那次配对报了成功，但 `btmon` 显示链路未加密，遥控器于是拒绝
  所有 GATT 读、bluez 建不出 HID 设备。删除设备 + 控制器上下电重配后
  `Encryption: Enabled with AES-CCM`，输入设备立刻出现。运维步骤写进 `docs/W103D_USER_GUIDE.md`。
- 电源键：`/etc/systemd/logind.conf` 的 `HandlePowerKey` 由服务层改为 `ignore`
  （此前按一下就真的关机，现场看起来像"盒子自己重启了"）。
- **按住不放要真的连续**：遥控器按住时发 `value 2`，而 evdev 里重复事件的 `pressed`
  是 `False`——最初的重复分支要求 `pressed=True`，于是所有重复被自己丢掉，按住只有
  第一下生效（"不灵敏"的真因，日志里 `key … []` 一串）。
- 测试 2369 → **2410**（`tests/test_local_ctl.py` 45 项 + `tests/test_local_control_socket.py` 6 项，无硬件）。
- **未做**：遥控器麦克风（厂商私有 BLE 通道 + 服务端目前没有"本地麦 → TX"通路）；
  红外（这块板注册了 `meson-ir`，但两次抓取 0 脉冲——接收头没焊）。
- 文档：新增 **`docs/W103D_REMOTE_GUIDE.md`《W103D 盒子遥控器指南》**（配对、按键表、
  kHz 输入、排障、换遥控器），站点页 `w103d-remote.html` 由 `build_w103d_guide.py` 生成，
  用户指南 §9.12 链过去。

### 出厂预置：`build-image.sh --preflash`（默认关）

- 新脚本 `packaging/common/preflash.sh`：env 里写固定 Web 口令（默认 `abcd!1234`）并显式清空
  `MRRC_AUTO_PASSWORD`、`chpasswd` 设 `root`（`abcd1234`）/ `mrrc`（`abcd!1234`）、时区 `Asia/Shanghai`、
  区域 `zh_CN.UTF-8`。按批次可用 `MRRC_PREFLASH_*` 覆盖。**不预置电台型号/串口**。
- **不传开关的镜像逐字不变**（口令照旧每台现生成）；`preflash.sh` 自己还有一道「开关没置 1 就拒绝写入」的闸门。
- 于是发货版**不需要任何初始化**：上电 → 浏览器用固定口令登录 → 完事。代价写进指南 §7：
  **固定口令就是公开知识**（Web 可在页面改，root/mrrc 需 SSH/HDMI）。

### 设置页：Wi-Fi 可手输、公网入口可申请

- Wi-Fi 面板：SSID 变成可手输的文本框（点扫描结果只是把它**带入**这个框）—— 隐藏网络与「芯片刚重启、
  扫描返回空表」这两种情况从此有出路；密码框加显示/隐藏（默认仍掩码）；空表时给一句可读提示；面板写明
  只支持 2.4 GHz。
- 新增「公网入口」面板：填呼号 → 申请 → 状态（等批准 / 已接通 + 入口地址 / 被拒绝），只调既有三个
  `/api/cloud/*` 端点；**已有令牌时按钮变「查询状态」**（门户对同呼号重复申请是查重拒绝的）。
- 已保存的 Wi-Fi 密码仍然**不回显**（NFR-068 / AD-021 不动）；该页 7 处 `innerHTML` 清空换成
  `replaceChildren()`、扫描行改 `createElement`，该页不再有 innerHTML。

### 首启探测：从「跑过一次」改成「跑到定型为止」

- `MRRC_PRESEED=1` 不再短路：它只表示「别发明口令」。**2026-10-17 对 1.28.1 产物的只读检查证实：
  镜像上的串口/声卡探测从未运行过**（口令是服务启动时生成的），`/setup` 的免密引导窗口也因此从未打开过 ——
  后者不在本次范围，已在指南 §6/§9.8 标注现状。
- 完成判据改成「配置已定型」（`needs_first_run` 为假 **且** 记下的串口节点此刻在场）：没探到电台的盒子
  每次开机再探一次。卖家工作台上那次开机（U 盘、没电台）因此不会把「已完成」克隆给用户。
- 顺带补齐 `linux/first_run.py` 相对 macOS 那份漏掉的两条：口令在探测**之前**落盘、探测循环之前先打印
  一行（卡住时 HDMI 不再全黑）。

### 记录在案的现状（本次不改）

- **`/setup` 的免密引导窗口在镜像上从未打开过**（`MRRC_AUTO_PASSWORD` 永远为空）：改它等于重新开一个
  免口令窗口，是安全决策，需要单独一次设计与验收。

### 真构建与产物验证（2026-10-17 实测）

两份镜像都真构建并跑了四步验证（预置版与对照版）：

| | 字节数 | SHA-256 |
| --- | --- | --- |
| **发货版**（`--preflash`） | 1,212,223,182 | `17f3fe797a3d6a8dabaae0d5612dfcff2305aa3f9397c05c258bfac3c744adc5` |
| 标准版（不带开关） | 1,191,513,586 | `8f743cf30a214ed20cdc5f8b14b6f8f023c98dd37ca87be75867daf288268a0b` |

预置版：固定口令 + `Asia/Shanghai` + `zh_CN.UTF-8` 均落入产物（`crypt` 复算 root/mrrc 口令为 `True`）、
型号/串口**未被预置**、D-11 单元身份、11 份 profile、`/tmp` 零残留、chroot 导入门禁全绿；
对照版全部相反（时区 `Etc/UTC`、locale `en_US`、shadow 不符）。两版都在产物里真跑了一次首启包装器：
**无电台 ⇒ 不盖 `firstboot-done`**（下次开机再探）而证书照生成。两份产物的 `gzip -t` 通过、
`gzip -dc` 的内容哈希等于各自构建树的哈希（产物与树互证）。

构建过程中被产出的两个真缺陷：
① **脚本对基底的 NTP 实现做了假定**（无条件 `systemctl enable systemd-timesyncd`，而基底是 chrony
且已 enable）—— 改成"不挑实现、但没有 NTP 单元就构建失败"（`d7af424`）；
② **两个会话并发构建同一个产物路径**，交错写入产生 `trailing garbage` 的坏包 —— 本次把验收门
加严为"`gzip -t` 通过 **且** 日志 SHA == 文件 SHA"，并只保留一份干净构建。

### 未验/边界

- **真机验收（指南 A1–A8）待做**：三条口令实测登录、`/setup` 302、手输 SSID、呼号申请与审批、
  插上电台后重探、`timedatectl` 同步 —— 本机没有盒子，读数必须回填指南与 SDD，不得以"应该可以"代替。
- **无 AP 兜底**：用户既没网线、也没人替他配 Wi-Fi、盒子又连不上他家 Wi-Fi 时，盒子够不着。
- **发货版镜像不上传下载页**：它带的是公开固定口令，公开下载等于把同批盒子的口令发给所有人。

### Wi-Fi 加入不再依赖扫描：AP 不在场也能预置（`net_wifi.connect_wifi`）

给客户代刷盒子时，客户的 AP 在工作台上**必然扫不到**，而这一点正好把旧实现打穿：`connect_wifi` 一直在发
`nmcli device wifi connect <SSID> password <PSK>`，而 nmcli 这条快捷方式是**基于扫描**的——SSID 不在列表里
就报「未发现 SSID 为 … 的网络」并**一个 profile 都不写**。实测（1.28.1 / nmcli 1.42.4，真机）：

```
$ nmcli device wifi connect ZZZ-NOT-VISIBLE-9871 password testpass123 ifname wlan0
错误：未发现 SSID 为 "ZZZ-NOT-VISIBLE-9871" 的网络。
profile 数：5 -> 5
```

同一句判断也解释了第二个症状：**隐藏 AP 永远不在扫描列表里**，哪怕它就在隔壁。`linux/wifi_preseed.py`
（开机从 `/boot/mrrc-wifi.txt` 连网）形状相同——它的全部目的就是「在看不见的时候连上」。

改为**写 profile 再 up**：`connection add` + `connection modify`（`802-11-wireless.hidden yes`、
`802-11-wireless.band bg`、`connection.autoconnect yes`、`connection.autoconnect-retries 0`）+ `-w 25 connection up`。
`hidden yes` 对广播 AP 无损（真机实测：同形态 profile **5 秒内**连上可见 AP，`freq 2422`），对隐藏 AP 是唯一出路；
`band bg` 把 2.4 GHz 钉死（MT7663S 连 5 GHz 会「关联成功但数据面不通」，~100 s 后固件不再应答扫描）；
`autoconnect-retries 0` 是 nmcli 的「无限重试」，让「AP 以后才出现」这件事成立；`-w 25` 是有界的——SSID 不在场时
nmcli 会等它自己 90 s 的默认值，而 `perform_wifi_switch` 后面只有 30 s 的 DHCP 预算。

顺带把一条既有守卫的语义钉紧：`test_the_server_never_asks_nm_for_a_secret` 原先按字面量禁掉整个
`wireless-security.psk`，于是**一个合法的写入**撞红了它。现在禁的是**读**的四种形状（`--show-secrets`、
`-g` 查 psk、`connection export`、直接读 NM 的 keyfile 目录），并把「密码只在 join 里写一次」做成断言。

测试 2327 → **2336**（`test_net_wifi.ConnectTests` 4 → 13：不碰扫描、先删后建、hidden/band/autoconnect/retries
四个字段、密码只出现一次、开放网络不写安全、`add`/`modify` 失败不下到设备、`up` 有界、失败带原因、默认接口；
`test_box_ops_wifi_switch` 的 17 处桩键由 `device wifi connect` 改为 `connection up NewNet`，语义不变）。
**真机验证**（W103D，eMMC 固化后）：同形态 profile 冷启动 5 秒自连可见 AP；客户 AP（扫不到）的 `con up`
报错落在「SSID 找不到」而不是「属性无效」——即 profile 合法、只缺那个 AP。

**还有下半段（同日第二次现场）**：面板能把「扫不到的 AP」存下来了，却**立刻把它禁用**——
`box_ops._roll_back()` 在切换失败时无条件写 `connection.autoconnect no`（旧 Hotspot 的教训：失败的网络
不该每次开机重试）。于是操作员看到的是「已保存 HG888（不自动连接）」：到了客户家里它永远不会连。
现在按**失败类别**分开：「不在范围内」（超时 / 未发现 SSID）→ 保留 `autoconnect=yes`，并把提示改成
「已保存，这个网络出现在范围内时自动连接」；「凭据被拒」（`Secrets were required`）→ 仍然禁用，因为重试
一万次也不会成功。判断只有一处出处：`net_wifi.access_point_absent()`。面板也不再把这个结果染成红色：`/api/box/wifi/status` 多一个布尔 `saved`，页面据此用绿色显示「已保存…自动连接」，而不是一条失败红。测试 +7，2327 → **2343**。

### 进不去之后还能救回来：面板改系统口令 + 预置救急 Wi-Fi

两件都是"客户把盒子弄到一个进不去的状态"之后的退路。

**系统口令可以在面板里改**（`/settings` →「系统账号口令」）：root 与 `mrrc` 两条 SSH/HDMI 口令，
走 root helper 的新动词 `set-password`（允许表里只有这两个账号，自由用户名会让这个套接字变成"变成任何人"）。
口令**只走 `chpasswd` 的 stdin**——不进 argv（`/proc/<pid>/cmdline` 全世界可读）、不进日志、不进状态字典。
真机验证：面板改完立刻用新口令 SSH 登录成功，再改回去；短口令被 400 拦在前面；
`journalctl -u mrrc-box-helper` 里只有 `set-password ok for 'root'`，没有口令本身。

**预置一条救急 Wi-Fi**（`preflash.sh`，发货通道）：SSID `rescue` / 口令 `abcd1234`
（`MRRC_PREFLASH_RESCUE_SSID` / `MRRC_PREFLASH_RESCUE_PSK` 可按批覆盖），
`autoconnect=true`、`priority=-10`、`retries=0`、`hidden=true`、`band=bg`。
**方向是盒子当客户端**——这块 MT7663S 做不了 AP（2026-10-11 真机：软件能开、信标发不出去，
手机与 Mac 都扫不到，`tx_packets` 60 秒 +2），所以救急只能是"客户用手机开一个叫 `rescue` 的热点，
盒子自己连上去"。优先级 -10 保证客户家里的网在的时候它绝不抢。

`--wifi-only` 是给单测**真跑**用的入口（配 `MRRC_PREFLASH_WIFI_DIR` 指到临时目录）：keyfile 内容、
0600 权限、口令长度与换行的拒绝，都是真跑一次脚本验出来的，不是在源码上 grep。

## [镜像线 v1.28.4] — 2026-10-19 — ☰ 菜单里的「性能负载」：一眼分清是盒子不够快，还是服务端自己卡住

☰ 菜单新增「性能负载」：点开能看到盒子与服务的 CPU、负载、内存、磁盘 IO、网络、温度/主频，
以及**服务端自己的症状**——事件循环延迟、页面连接数、TX 队列与丢弃、RX 静音时长。

判据只有一条：**先分清「盒子不够快」和「服务端自己卡住」**。CPU 不高而事件循环延迟 900 ms
是后者，换个更强的盒子不解决任何问题。所以页面顶上是一句判定（`host_perf.verdict`），
下面才是数字。

技术要点（都是这类页面最容易做错的地方）：

- **速率只能来自两次采样**：第一次返回 `available: false`，不返回 0——「0% CPU」与「还没测出来」
  在页面上长得一样的话，正好在故障时误导人。
- **进程名取自 `cmdline`**：我们的进程全叫 `python`，不看 cmdline 就分不清 `server.py`、
  `scope_pipe`、`sdr_pipe` 与 FT8 worker，而"哪个在吃 CPU"正是这一页要回答的。
- **分区不计入磁盘速率**（`mmcblk2p1` 的扇区已经算在 `mmcblk2` 里，再加一遍会得到「磁盘忙 140%」）；
  `lo` 与 `sit0`/`ip6tnl0` 不出现在网络表（服务自己的频谱与音频走的就是 `lo`）。
- **读不到的字段是缺失而不是 0**：没有温控区时不报 0 °C——那在这台盒子上读作「很凉快，继续跑」。
- 判定优先看**事件循环延迟**：它在进程内测（250 ms 的 `sleep` 实际睡了多久），外部工具看不见，
  而它正是"卡一下"的手感来源。

页面 `/Perf`（`listen`/`sdr` 会话 403，接口 401/403 双重把关），接口 `GET /api/perf`，
数据源 `host_perf.py`（stdlib only、可注入读取器、22 项单测）；SDD §9.12 与 SDD/11 已记录。

## [镜像线 v1.28.3] — 2026-10-19 — 蓝牙 HID 的两处真缺陷：残库要重启 daemon，helper 的 socket 被自己的 unit 删掉

两个缺陷都是同一晚在现场被逼出来的，且都不是「配置问题」——是代码/打包的错误。

### 蓝牙遥控器：配上、链路也通，键盘设备却建了又拆

判据是 `/proc/bus/input/devices` 里键盘设备**连续几秒都在**，不是 bluez 的 `Paired: yes`。

- **残库在内存里，不在磁盘上。** 现场抓到 bluez 自己那句
  `No attribute found within the given range`：bond 文件里 `[LongTermKey]` /
  `[PeripheralLongTermKey]` / `[SlaveLongTermKey]` 全在、加密也正常，但守护进程拿一份
  残缺的 GATT 数据库去读，读不到就拆设备（`dmesg` 里 `…0300.0002 → …0004` 一路翻号）。
  **清 bond + 控制器上下电 + 再配，连做三次都没用**；`systemctl restart bluetooth`
  一次就成，bond 原样重读。
- 所以 `net_bt.pair()` 的补救**改了顺序**：配上但按键不来 → **先**重启 bluetoothd
  （无破坏性）→ 仍然不行才清 bond 重配。这条通道走 root helper 的新固定动词
  `restart-bluetooth`（零参数，唯一 argv 是 `systemctl restart bluetooth`，
  `SO_PEERCRED` 只认 `mrrc`），服务用户自己没有 root。
- 残库是**操作造成的**：连接会话只能有一条。两个会话同时连 → `le-connection-abort-by-local`
  → 服务发现做到一半被掐断 → 内存里留半份库，之后每次重连都拆设备。文档与 skill 都记了这条。
- 订正：`ATT 0x0E` **不能**单独判成「链路没加密」——残库时它也刷，而重启后同一把密钥就正常。
  分界线是 bluez 那句 `No attribute found`。

### root helper 的 socket 会被服务端重启删掉（长期潜伏）

`mrrc-box-helper` 与 `mrrc-modern` **都声明了 `RuntimeDirectory=mrrc`**，而 systemd 在带这个
指令的 unit 停止时会**删掉整个目录**。于是一次服务端重启就把 `/run/mrrc/box-helper.sock`
删了，而 helper 继续绑着一个已 unlink 的 socket：**主机名、时区、重启、avahi 全部静默失效**
（页面只显示一句「不可用」），只有重启一次 helper 才能恢复。

- 一个目录一个主人：helper 搬到 `/run/mrrc-box/`（0770 root:mrrc），`/run/mrrc` 归服务端独占。
- 新增回归测试：没有任何两个 unit 声明同一个 `RuntimeDirectory`。

## [镜像线 v1.28.2] — 2026-10-19 — NanoVNA 天线诊断台进盒子；蓝牙遥控器配对的两个真缺陷

> **这是盒子镜像线（W103D / 树莓派）的版本，与桌面安装包线分开编号。**
> 桌面线（DMG / Setup.exe）仍是 v1.28.1：Windows 构建机尚未重建，而 `latest.json` 的
> 校验器要求 `installer.version == latest`，所以这条线不通过清单发布，只发镜像下载卡。
> 桌面代码本身已包含本条目里的内容，下一次桌面发版会一并带出。

这一版的主角是**盒子上的天线工具**与**蓝牙遥控器**，两者都是在真机上被现场问题逼出来的。

### NanoVNA 天线诊断台（`/Nano`，AD-030）

插在盒子 USB 上的 NanoVNA-H/H4 变成一台天线诊断台：量的是天线本身的**复数 S11**，
不是拿反射功率反推。1–54 MHz / 401 点约 1 秒。

- **判定卡**：段内最高 SWR → 免调可用 / 天调可修 / 勉强 / 不建议；并按「谐振频率与波段
  中心的相对偏差 ≈ 振子长度的相对偏差」直接给出修剪量（每 10 m 剪/加多少 cm）。
- **野外独立使用**：一键把设备自己配成「1–54 MHz / 401 点、只留一条 S11 的 SWR 迹线、
  网格数值、标记在中点」并写入 SAVE 槽 4。实测发现**迹线格式不在 config 里**——
  `saveconfig` 甚至固件的「记住关机前状态」都留不住，只有 `save`/`recall` 存整套状态，
  所以带出去用是「开机 → RECALL 4」。
- **基准配置**：`docs/nano/field-baseline.json` 从真机倒出，`/api/nano/baseline?compare=1`
  逐项比对扫描范围/迹线/标记/测量设置。
- **固件升级**：ROM DFU 路径（`reset dfu` → `0483:df11` → `dfu-util`），变体看机器标签
  （MS/SI/ZK），成功判据是刷后设备自报的版本；默认上锁（`MRRC_NANO_ALLOW_FLASH=1`）。
- **真机上修掉的六个缺陷**：`marker` 命令是 1 基的（传 0 不报错也不动）；状态轮询与扫描
  并发读同一个 pyserial 句柄会抢帧字节、且忙时把 `connected` 报成 false（页面每扫一次就喊
  「设备掉线」）；死句柄装在线直到下次扫描才炸；`fitCanvas` 让 Retina 屏每次刷新把画布
  翻一倍；`server.py` 的日志器叫 `logger` 而 nano 块写成 `log.`（只有真连上设备才炸）；
  `disable_all_traces` 只有调用没有定义。
- 操作手册 `docs/nano_vna.md`；SDD §9.11、SDD/11 组件清单、AD-030。

### 蓝牙遥控器：配不上 / 配上了但按键全死

- **配不上**的真因是遥控器没进配对模式，而 bluez 会把它的**名字**留在列表里（缓存）；
  更糟的是**这台遥控器的广播里没有 RSSI**，所以"等它带 RSSI 出现"这个判据**永远为假**——
  操作员把按键按烂也走不到配对。改为**直接配 + 每 5 秒重试 6 轮**（约 3 分钟窗口），
  失败时给出 bluez 原话 + 「按住 OK+返回 5 秒」。
- **配上了但按键全死**：`Paired/Bonded/Connected` 全 yes，但链路没加密，遥控器对每次
  GATT 读回 ATT `0x0E`，bluez 把键盘设备**建了拆、拆了建**（dmesg 里 `…0300.0006/0007/0008`
  序号一路涨）。判据从"bluez 说配对成功"改为**键盘设备连续 3×1 秒稳定存在**；配上但
  不稳定时自动执行文档里的补救（清 bond → 控制器上下电 → 再配一次），并把 ATT 0x0E 写进
  错误文案。`/api/box/bt/pair` 现在把 `pair()` 的原因透传给页面（此前被覆盖成一句"配不上"）。
- 现场分诊沉淀为 `w103d-bt-remote` skill；`docs/W103D_REMOTE_GUIDE.md` §2 订正。

## [v1.28.1] — 2026-10-17 — Claude Hub 云证书不再被孤儿化；FT8 的 DSP worker 不再自己杀掉自己

两个都是**已经落地但从未到达用户**的修复：云证书那一笔在 10-15 就写完并验证，却一直躺在
未合并的分支上；FT8 那一笔是上一包发完当天才定位到的。

### Claude Hub：实例证书不会再有第二把（`ssl_bootstrap.sign_for()` 变幂等）

登记流程原先**每次重签一把一次性密钥对**，而 `connect()` 只登记刚签的那一把。只要
第二次签署之后登记没成功（重试、双击「连接」、网络抖动），hub 钉住的与服务的就是两份
不同的证书——而且**重启治不好**，进程只会继续服务盘上那份更新的。现场
`https://bg7kxr.mrrc.vlsc.net/` 整夜 502 就是这个形态，nginx 报
`upstream SSL certificate verify error: (18:self-signed certificate)`。

现在同名且证书可用（CN/SAN 匹配、距到期 > 30 天、私钥与证书配对、文件可解析）就**复用且不重写文件**：
「签了但登记没成功」变成无害，之后每一次登记发的都是同一份字节。轮换成了显式动作（删掉证书
文件）。**已经坏掉的实例点一次「连接」即可自愈**——它会重新登记盘上那把，正好等于 hub 将钉住的。

### FT8：DSP worker 不再被 Fortran 的 `stop` 当场杀掉

FT8 深路径（WSJT-X Improved）每个时隙都以 `worker_exit: worker process exited with status None`
收场，快路径的结果保住了、深路径一次也没落地。根因是原生代码里有三处 Fortran `stop` 会直接
终止**宿主进程**，而 worker 是服务器的子进程：

- `wsjt_improved.f90` 的 FFTW 线程初始化 `error stop` → 改为返回 `WSJT_E_INTERNAL`，**绝不 abort**；
- 另两处（`four2avar.f90`、`packjt.f90`）仍在，但现在**能看见**了：

DSP worker 自己的 stdout/stderr 现在落到有界的 `logs/ft8-worker.log`（此前 launcher 的启动 tee
在服务器答 HTTP 后就不再写盘，Fortran 的死亡信息与未捕获 traceback 一律被丢弃，诊断包里只剩
一句 `status None`）；诊断包新增收集这个文件（含上一代 `.1`）。`worker_exit` 的日志同时带上
**第几代 + 重启次数**，崩溃循环不再看起来像一次偶发。

### 静态资源：不再每次重新加载（实例 `Cache-Control` + 条件请求；hub 边缘 gzip + 缓存）

实例此前只发 `ETag`/`Last-Modified`、**不实现条件 GET**：带 `If-None-Match` 仍返回 200 与**完整
534 KB** 的 `modules/opus_wasm.js`，所以"重新加载"等于"把 534 KB 重新推过一遍隧道"；而 hub 边缘
只压 `text/html`（nginx 默认），首屏 13 个引用合计 816 KB 原样过隧道。现在：

- 文档类（HTML/JSON/`sw.js`）`Cache-Control: no-cache` —— 部署后新版必须立刻可见；
- 其余静态件 `public, max-age=3600` —— `?v=` 是手工 bump 的，1 小时是漏 bump 的最长窗口；
  **刻意不写 `immutable`**，那会把这个代价放大成一年；
- `If-None-Match`（含 `W/` 弱校验）与 `If-Modified-Since` 命中回 **304**，不再重传文件；
- 有扩展名但文件不存在 → **404**（`/favicon.png` 此前拿到 40 KB 的 `index.html`，浏览器把它当图标
  收下），无扩展名的 SPA 路由仍回落 `index.html`。

hub 边缘（`mrrc_hub` V0.37）按同一套值加了 gzip 与 1 小时边缘缓存：只缓存 200（未登录的重定向
一旦带上 `max-age`，已登录用户会在一小时内反复被打回登录页），硬刷新带 `Cache-Control: no-cache`
时穿透回源。实测 `opus_wasm.js` 534,520 → 170,402 B（gzip），第二次起由边缘 304 作答。

设计：`docs/superpowers/specs/2026-10-17-static-asset-delivery-design.md`。
套件 2280 → **2296**（新模块 `tests/test_static_cache_headers.py`）。

### Installers

- 版本号、`version.txt`、下载页与指南全部对齐 v1.28.1。

## [v1.28.0] — 2026-10-16 — 电台电源回到菜单；出站 HTTPS 只信随包的根；FT8 的深路径第一次真正跑起来

四条各自已经落地、又各自值得单独写下来的工作合成这一次发布：**电台电源**回到 ☰ 菜单
（「重开」与「关机」是两种不可混淆的意图，唤醒改成有界可取消的持续尝试，真机 7 场景验收）；
**出站 HTTPS** 不再把信任判定外包给本机证书库；**FT8 级联**的决策截止算术错误修掉 ——
在那之前深路径在生产里一次也没跑过；以及**支持流水线**停摆六天的两个静默失效。

### 电台电源回到界面：菜单里的「重开电台…」与「关机…」

顶栏 **⏻** 依旧只管 Web 连接；电台电源放在 ☰ 菜单里，而且**分成两种意图**——
`重启电台（关闭后自动尝试唤醒）…` 关机后每 30 秒再试一次（最多 15 分钟、随时可在顶栏 `PWR` 上取消）；
`关机（保持关闭）…` 先取消救援，然后只关机、**绝不**自己上电（确认框写明远程将不可用、需到现场开机）。

这条路径 2026-07 被撤回过一次（`PS1;` 唤醒不可靠、`PS0;` 落启动窗口会把 FT-710 的 CAT MCU 卡死），
所以守卫一条不少：发射中（**含 FT8 正在发射**——原分支只查 `radio.is_transmitting`，是本次补掉的真空档）拒绝、
`PS1` 后 15 秒内拒绝 `PS0`（带剩余秒数）、`PS0` 双发、端口未连时一轮都不写。
唤醒改成有界可取消的持续尝试（每轮复用原有的 `PS1`≤3 + `FA;`/CI-V 回读校验），15 分钟没醒就明说
「需要到现场按面板开机」。协议向后兼容：`power` 的 `true|false` 语义未变，新增 `"restart"` 与 `"cancelRescue"`。

**真机验收（2026-10-16，W103D 盒子 + FT-710）**：

| # | 场景 | 实测（2026-10-16，真机：W103D 盒子 + FT-710，干净室实例 + `/dev/serial/by-id/…`） | 结论 |
| --- | --- | --- | --- |
| V1 | 关机 | `power_on=false`，电台熄灭 | ✅ |
| **V2** | **重开** | **第 1 轮醒来，耗时 4–8 秒**（日志 `Power rescue woke the radio on round 1 after 5 s`）；三次独立运行全部第 1 轮 | ✅ |
| V3 | 救援中取消 | `cancelled`，之后未再唤醒、未上电 | ✅ |
| V4 | 救援中点「关机」 | 被拒：`电台正在启动，请 15 秒后再关机`（正是防 CAT MCU 卡死的那条守卫） | ✅ |
| V4b | 窗口过后关机 | 能关掉（`power_on=false`） | ✅ |
| V5 | TX / FT8 发射中 | 未测（没抓到发射窗口） | — |
| V6 | 拔电后重开 | 未测（没有拔电；但运行期间电台 USB 真的重新枚举过一次，服务端按设计等端口回来才发 `PS1`） | — |
| V7 | listen 角色 | `power` 的四个取值全部被角色门拒绝（日志 `Listen-only client refused set power` ×4） | ✅ |
| 附加 | 单次开机（`true`） | `Power-on verified (PS1 attempt 1)` —— `FA;` 回读路径在真机上通 | ✅ |

**结论：2026-07 那条「`PS1` 唤醒不可靠（3 次/36 秒全失败）」在真机上不复现** —— 第 1 轮、4–8 秒就醒，三次运行皆然。最可能的解释正是设计时那条待复核的怀疑：旧脚本拿一个过期的 `/dev/ttyUSB*` 路径去发 `PS1`，而电台关机后 USB 会重新枚举、节点名会变；救援循环改成「等端口回来再写」，所以第一次写就落在活着的端口上。逃生舱**未触发**，两项都发布。

**真机跑出来的两个真缺陷（已修 + 测试）**：① 救援路径唤醒成功后没有更新状态 —— 日志说醒了，界面还是「关」；② `_power_on_radio` 回读确认后没有跳过一次 `power_on` 轮询，紧跟其后的 `PS;` 会把已确认的开机读回成关（单次开机那条路径本来就跳过，救援路径漏了）。

**顺带一段现场事实（与本功能无关，但设备侧值得记住）**：测试期间电台 USB 重新枚举了一次，CP2105 从 `ttyUSB0/1` 变成 `ttyUSB1/2` —— 固定写 `MRRC_SERIAL_PORT=/dev/ttyUSB0` 的生产配置当场失效（CAT 永久不通，直到改配置或重启）。已把该盒子的串口改成 by-id 稳定路径（`/dev/serial/by-id/usb-Silicon_Labs_CP2105_…-if00-port0`），并确认云入口恢复 401。

### 出站 HTTPS 只信随包的根证书：一个持续了一个夏天的缺陷的另一张脸

接入云端在一台 Windows 上报 `certificate verify failed: certificate has expired`，而同一台机器的浏览器打开同一个门户完全正常。
真相不在门户、也不在网络：**这台机器的证书库里有一份与被服务链条同名同密钥、却已经过期的副本**（Windows 会缓存见过的中间证书，
Let's Encrypt 的中间证书换代重签，缓存那份到期后正是这个形态）。OpenSSL 把库里那张放进链里判它过期，**不会**回退到服务器送来的有效副本；
浏览器用自己那套根，所以照常能开。

应用侧的错误是**把信任判定外包给了机器**：`net_tls` 只在本机库**为空**时才装随包 CA —— 与 2026-10-04 那次（macOS 库为空、
所有外发 HTTPS 全挂）是同一个缺陷的两张脸。现在改成**只信我们自己的根**（`MRRC_CA_BUNDLE` → 随包 `vendor/ca/cacert.pem`），
不再读本机库、也不读 `SSL_CERT_FILE/DIR`；只有在没有可用 bundle 时才回退平台库并告警。部署在 TLS 解密环境里的运维用
`MRRC_CA_BUNDLE` 指自己的 bundle。

**证据**：`tests/test_tls_trust_store.py` 用合成 PKI + **真握手**把这个场景离线复刻 —— 受污染的库那一侧必须真的以 expired 失败
（反向对照），我们构造的上下文必须握手成功；另加一条策略断言（结果里的根数 = 我们 bundle 的条数）。
未升级的机器继续用 `MRRC-CertDoctor.zip`（同日的免安装体检/修复工具）自救。

### FT8 级联的深路径此前从未运行过：决策截止的算术错误

**修一个让功能整体空转的算术错误**：级联解码器按策略判据升级到深路径的那条路，
在生产里**一次也没走通过** —— 决策截止 `DEFAULT_DECISION_CUTOFF_SECONDS` 是照着
**单条**解码路径量的 2.5 s，而级联需要它覆盖「快路径结果落地延迟 + 最深那条路径的
耗时」。预算守卫实际拿到的余额是 2.5 − 0.48 − 0.05 = **1.97 s**，低于深路径下界
**2.3 s** ⇒ 每一次升级都被拒绝。现场一个约 2.5 小时的窗口里累计 **263 次 `deadline_risk`、
0 次升级**，盒子一直只跑快路径；而升级率当时没有任何出口，界面上完全看不出来。

- **截止 2.5 → 4.0 s**，并把守卫减掉的那一项（快路径结果落地 **+0.48 s**）从注释里的
  散文提成具名常量 `FAST_PATH_FINISH_DELAY_SECONDS`。新增守卫测试断言
  `截止 − 快路径落地 − 安全余量 ≥ 深路径实测下界`，并做反向验证：把截止改回 2.5
  必须让守卫变红（不是装饰性断言）。
- **顺带修掉一处同源的不一致**：`LatencyHistogram` 自称桶对齐决策截止，但最后一个
  边界停在 2.5 —— 截止抬到 4.0 之后，2.5~4.0 s 的解码全掉进溢出桶、彼此不可分辨
  （一个 2.6 s 与一个 3.9 s 的读数完全一样，而它们离截止的远近截然不同）。边界只在
  **尾部**增长到 4.0（0.5…2.5 不动，历史分桶语义不变），并用「常量对常量」的测试
  把桶边界与截止钉在一起，下次改截止不会再漏。
- **观测**：新增只读 `GET /api/ft8/engine/stats`（与其它 `/api/ft8` 同一道会话门，
  只读所以不占 lease），FT8 页面状态栏每 30 s 轮询显示**升级率**与计数
  （时隙/跳过/快路径/升级/超时/错误）。升级率是判断这次修复有没有生效的**唯一**读数：
  修之前恒为 0，修之后必须非 0。用浮点而不是百分比整数 —— 0.4% 的升级率显示成 0
  就白测了。`runtime.cascade_stats` 同时增 `escalations`/`fast_decodes`。
- **文档同步**：截止的 2.5 逐字写在 `SDD/09`、`SDD/13`、级联 spec 与由它生成的网站上，
  四处全部改为 4.0 并注明理由；`SDD/09:104` 与版本历史里同名但无关的 2.5
  （ATR1000 的 meter wait）刻意不动。
- **测试**：`tests/ft8` 754 → **770** 项（767 passed / 2 skipped / 1 xfailed）。

**本次未包含**：Phase B（把 `ft8_lib` 的快路径内核按 ROI 顺序增量移植：参数 → OSD →
多趟+减除 → 精修）。它的优先级由 Phase A 的现场基线决定，计划另开。

### 自动分诊停摆六天：轮询被一个参数短路，发布失败还被记成「已发布」

答复页从 10-11 起不再更新，用户点 `#编号` 直达只看到空白。两个静默失效叠在一起，各自都能让这条链停摆。

**轮询从未执行。** cron 每 10 分钟都在跑，但命令行里那个裸 `--implement` 在 argparse 里取 `const="ALL"`——真值。
`main()` 的分支顺序把它排在 `--once` 前面，于是每轮都在「实施看板」分支直接 `return`，接收端一次都没被轮询。
`dist/support_autopilot/run.log` 从 10-10 21:20 到 10-16 21:10 共 1728 行，**没有一行**「没有新包」或「处理中」。
这六天里的五份上报（10-10 22:04、10-11、10-13、10-16 两份）全部原地堆积；再往前的 10-01、10-02、10-04、10-07
四天五份也没进过 state —— 这条链在更早的时候就已经不稳。

**发布失败被记成成功。** 修好轮询后的第一轮 cron 立刻撞上第二张脸：`cron_line()` 的 PATH 里没有 `/usr/bin`，
而 `git`／`rsync`／`ssh` 都住在那里（现场报 `FileNotFoundError: 'git'`）。更糟的是 `publish()` 先写 state 再发货——
卡片没上线，state 已是 `published=True`，而 `run_once` 只按「编号在不在 state 里」取新包，这条于是永远不会重试。
第一轮就吃掉一条：`20261001-192738-30c2` 有结论、有草稿、本地页面也写了，线上什么也没有。

**修法**：`main()` 里 `--once` 先于 `--implement` 判定（原地留注释说明为什么不能换回来）；cron 命令行删掉多余的
`--implement`；`cron_line()` 的 PATH 补回 `/usr/bin:/bin:/usr/sbin:/sbin`；`publish()` 改为发货不成功就撤回 state
记录、下一轮重试；`git_commit()` 连 `OSError`（二进制根本不在）一起当失败。

**守卫**：`tests/test_support_autopilot.py` 新增四条 —— cron 命令必须仍调用 `run_once`、cron 行不许出现裸
`--implement`、PATH 必须含系统目录、发货失败不许写「已发布」。事故当场撤回被误标的 `20261001-192738-30c2`，
其余积压交给修好的 cron 逐轮消化。

### 按发射之后进程消失、电台永远停在发射 —— PortAudio 重初始化不得在 RX 流仍开着时 terminate

现场（诊断包 `20261016-230940-40c1`，Windows 11 + FT-710）：**手机上按发射，电台一直发射不再停下来，同时服务端进程消失**。
两件事互为因果 —— 进程死了，而**所有放键路径都在进程里**：没有谁能再去写那个 `TX1;`。

根因是音频侧的进程级崩溃：TX→RX 转换要重建采集流（全双工 codec 恢复），而重建时的 PortAudio
`terminate`/`initialize` 与**仍在读的 RX 流**撞在一起 ⇒ 原生访问违例，Python 层没有异常可捕获，
进程直接消失。修法是把重初始化的时机收进一条不变量：**RX 流仍在被读取时不得 terminate PortAudio**
（先停读、再重初始化、再重开），并把这条不变量钉进测试（`tests/test_audio.py` +95 行，
另加 `tests/test_server_setup.py` 的接线守卫）。详见 SDD V2.88。

**发版当天落进来的修复，因此两个桌面产物重建过**：盒子镜像在它之后暂存，而 macOS 与 Windows 的
第一次构建在它之前 —— 四份产物最终出自同一修订（`124fb63`），并逐文件核对过镜像内的
`audio_handler.py` / `server.py` 与工作区一致。

### 打包：发版当天在产物里抓到并修掉的三个缺陷

三条都是**产物**里抓出来的，不是源码评审能发现的 —— 这正是「洁净室真跑」和「构建门禁」存在的理由。

- **干净安装里的 DXCC 库一直是空的。** 冻结包第一次真跑就在日志里留下 `cty.dat unreadable` 的回溯：
  `get_cty_database()` 走 `app_root()`（源码树是仓库根，冻结后是 `_MEIPASS`），而 PyInstaller 的
  datas 只装了 FT8 的**原生库**，没有 `ft8/data` —— 打包版的数据库因此解析到一个不存在的位置，
  loader 记一条带回溯的 ERROR 后降级为空库：**国家名与「新 DXCC」高亮静默失效**。挂载 v1.27.0 的 DMG
  复核，同样的树、同样的缺失 ⇒ 既存缺口。修法是一行 datas；守卫把 spec 的目的地与
  `dxcc.py` 里那句 `app_root() / "ft8" / "data" / "cty.dat"` 钉在一起（**反向验证**：删掉那行必须变红）。
- **镜像差点把并行会话的 venv 一起装进去。** 盒子镜像构建在 `frpc: Cannot write: No space left on device`
  处死掉，日志里一个字没提空间：暂存树里多了一份 `.venv-ml`（并行会话的 macOS venv，torch 一家 596 MB）
  —— 排除清单只有 `venv/` 与 `.venv/` 两个**名字**。修法：`.venv*/`（任一兄弟 venv），并加一条**真跑
  stager** 的守卫（临时源里放三个 `.venv*`，断言一个都没进目标树；反向验证过）。实测暂存树
  16,352 文件 / 619 MB → **430 文件 / 23 MB**。顺带记一条操作纪律：`build/w103d/w103d.img` 是**上一版叠过的树**，
  为发布构建前必须删掉，否则是在上一版之上再叠一遍（实测根分区只剩 638 MiB，`apt-get update` 当场以
  `GPG error … Splitting up … signature failed` 死掉，且不提空间）。
- **三条只在本机 POSIX 上成立的测试从未在 Windows 上跑过。** VM 门禁 3 红，全是
  `ModuleNotFoundError: No module named 'fcntl'`（autopilot 的单飞锁）与缺 bash/rsync（stage-tree 的
  真跑测试）。生产代码是**按设计**只在 POSIX 上跑（autopilot 是维护者在接收端用的工具，注释就写在
  `import fcntl` 旁），所以修的是测试：按仓库既有惯例加平台 skip（VM 上 33 → 36 个 skip），
  而不是把锁降级成假锁 —— 那等于放回它修掉的并发覆写。

**产物（四平台，2026-10-16）**：macOS `MRRC-Modern-v1.28.0-arm64.dmg` **85,038,564 bytes** `4c9f2d3c…`；
Windows `MRRC-Modern-v1.28.0-Windows-x64-Setup.exe` **79,373,225 bytes** `e27021e8…`；
W103D `MRRC-Modern-1.28.0-w103d.img.gz` **1,205,181,718 bytes** `c90dbcf1…`。

## [v1.27.0] — 2026-10-13 — FT8 走进四个平台；解码默认走快路径、按需级联

**一台电台，两种用法**：主菜单多了一项「FT8 模式」——点一下，电台切到 FT8 频点与 DATA-U，
FT8 引擎接管接收与发射；FT8 界面右上角点「←」回到 SSB，台况（频率/模式/滤波/功率/AGC/ATT/PREAMP）
逐字段恢复。两个模式共用同一条 TX 门控，**结构上不可能同时键控**。

**四个平台都拿得到**：W103D 盒子与树莓派镜像在镜像构建期就地编译原生 DSP 库，
macOS 与 Windows 安装包在打包时编译并把运行期依赖一起装进包里——刷机或装包之后直接用，
不再需要登进设备手动装编译器、手动编一遍。

- **复用时的一切**：FT8 用平台的声卡（RX 从既有 44.1 kHz 流分出 12 kHz，TX 波形走 CQ 播放同一条队列）、
  平台的 CAT（`CatController`，不装 hamlib/rigctld）、平台的登录与角色（`operator` 全权 / `listener` 只读）。
- **独立的设置**：呼号、Grid、射频模式（`DATA-U`/`USB`，默认 DATA-U）在 FT8 页面内单独设置，
  与 Cloud Hub 呼号无关。
- **真机验收**：20m 六时隙 4 解码；SSB↔FT8 往返无 PTT 残留（`docs/ft8-m5-acceptance.md`）。
- **解码默认走快路径、按需级联**：新增 `kgoba/ft8_lib` 快路径（C，无 AP/OSD/单趟，0.15 s 量级）
  作为默认；命中升级判据（通联中「AP 上下文」/ 疑似漏解 / 手动「深度解码本槽」）时对
  **同一时隙**补跑 WSJT-X 深路径并取并集，**解出条数不低于"始终走深路径"**，预算不足时
  宁可不升级。W103D 真机：解码完成时刻中位从 **+4.0 s**（仅深路径）降到 **−0.1 s**
  （快路径直出）或 **+1.2 s**（升级槽）——见 `docs/ft8-w103d-decode-perf-analysis.md` §9。
- **dt 显示与「升级过的时隙显示两遍」都修了**：快路径报的 dt 带着一个符号周期（0.16 s）与
  0.5 s 名义信号起点的偏差——页面上几乎每一行都显示 ≈ **+0.6 s**，而真值应接近 0.0
  （这是五秒就能自查的判据）；同一个偏差还让级联合并的 `(frequency, dt)` 键对不上，
  **升级过的时隙把每条信号显示两遍**。两条路径现在对齐到同一帧（含真实解码回归）。
- **快路径的信号强度是真 dB**：修掉快路径照抄上游、把归一化的 Costas 同步分当 SNR 的写法
  （≥ −6 dB 会一直显示 +17，而它会作为「收你多少 dB」发到空中）；改为从水声图量信噪比、
  并与深路径逐点标定（残差 0 dB）。
- **首版不做**：FT4、桌面客户端、band hunter、JTDX ADIF 同步、auto-call-new-DXCC。
- **升级注意（重要）**：≤1.25.5 镜像自带的 `mrrc-update` 会用 `--delete` 同步，
  升级时会删掉盒子上的 `env/`、`profiles/` 与录音——升级前先替换该脚本（或先整目录备份）。

### 打包：原生 DSP 库进入四个平台的产物

以前只有 W103D 上那份**手工编译**的库能让 FT8 跑起来：镜像、安装包里都没有它，刷机或升级之后
FT8 点了就是「库缺失」。这一版把它变成产物的一个组成部分。设计记录：
`docs/superpowers/specs/2026-10-13-ft8-packaging-design.md`。

- **两条镜像线在构建期编译**：`packaging/common/packages.txt` 增加
  gfortran / g++ / cmake / pkg-config / libfftw3-dev；`mrrc-service-layer.sh` 编完
  立刻断言 `libwsjt_core.so` 存在——编不出来是**构建失败**，而不是刷出一个 FT8 点了没反应的镜像。
  实测编译 **7.7 秒**（9 核构建机；W103D 自身 2 分 02 秒）。
- **`mrrc-update` 每次升级重编**（源码摘要未变时秒退），因此升级后不会出现「新 Python + 旧 .so」。
  这一步**不阻断升级**：1.27.0 之前的镜像没有编译器，SSB 照常升级完，FT8 单独退化并在日志里告警。
- **Boost 头文件 vendored**：`<boost/crc.hpp>` 是整棵树唯一的 Boost 用途，而 Debian 只把它装在
  `libboost1.74-dev`（138 MB 头文件）里。改为把 83 个头文件的包含闭包（720 KB，带许可证）
  落进 `ft8/dsp/vendor-boost/`：两个镜像、两台桌面构建机都不再需要装 Boost。
- **Windows**：用 MSYS2 的 mingw-w64 编译 `wsjt_core.dll`，连同 8 个运行期 DLL（FFTW、gfortran、
  gomp、quadmath、libstdc++、libgcc、winpthread，约 16 MB）一起进包；依赖闭包是**走出来的**
  而不是写死的，MSYS2 换代多出一个依赖会是构建失败而不是装机后打不开。顺带修掉两处可移植性缺陷：
  mingw-w64 根本没有 `stpcpy`（GCC 14 起隐式声明是错误，且 x64 上会截断指针），
  以及 MinGW 默认不导出任何符号（DLL 里就找不到那 5 个 `wsjt_*` 入口）。
- **macOS**：编译 `libwsjt_core.dylib`，把 MacPorts 的依赖（FFTW、gfortran、gomp、quadmath、
  libgcc_s）一起收进 app，并把每个 load command 改写成 `@loader_path/`；打包前断言
  **没有任何残留的 `/opt/local` 引用**，有就构建失败——那正是"用户机器上 `dlopen` 失败"的形状。
- **代价**：镜像安装后 +约 70 MB（构建工具链），`.img.xz` 约 +20–25 MB；Windows 安装包 +约 16 MB。
- **验收工具同步**：盒子 `verify.sh` 与树莓派 `verify-image.sh` 都加了一项——
  不只查文件在不在，而是**真加载一次**并核对 ABI 与能力掩码。
- **验证**：`unittest` **2200 项**（macOS 实测；FT8 另有独立的 pytest 套件 751 项）；
  Windows VM 门禁 **2197 项 OK（33 skip）**；macOS 与 Windows 的冻结包**都做了洁净室真跑**——
  这一步抓出两个真缺陷（全新安装没有 `<runtime>/ft8/` 数据目录、冻结包缺
  `multiprocessing.freeze_support()`，后者会让 FT8 worker 永远起不来），两侧修好后日志里都能看到
  `FT8 engine started at boot`。四个平台的原生库都**真加载并核对 ABI**（abb：`abi=2`、`decode_paths=0x7`）。

## [v1.26.0] — 2026-10-12 — 盒子会自己配网了；树莓派镜像追上 W103D；客户按一下就能叫人来修

这一版把三件互不相干的事送到你手里：**W103D 盒子刷完机不再需要 HDMI 与键盘**——接上网线，在局域网里用
浏览器把盒子自己配好（Wi-Fi、名字、时区、重启），引导热点那条路已在真机上被判死（见下）；
**树莓派镜像与盒子共用同一套服务层**，于是它一次性拿到 11 型号切换、开箱即用的真频谱、Cloud Hub 与
一键升级；以及一条**客户主动开启、限时、随时可关**的远程协助通道——客户在自己的界面上按一次，
支持者从 hub 用原生 `ssh` 进去，口令从头到尾只在客户手里。

### 远程协助（新功能）

- **客户开、客户关、限时**：应用「遇到问题」页上的一张卡，选 30/60/180 分钟开一个窗口；到点自动关、
  **不自动续期**，窗口里随时可以按「停止协助」。三条关闭路径（客户 / 到期 / 门户强制）走的是同一个
  `close(reason)`，所以关得干净——协助代理、监听端口、内存里的口令一起消失。
- **口令不在门户手里**：用户名与口令由客户端生成（也可以自己设），只存在于那个进程的内存里；
  门户的记录**结构上没有口令字段**，接口里也没有这个槽位。客户把它念给支持者，仅此而已。
- **两端都不碰公网**：SSH 只绑客户端回环，而 hub 侧的 frp 代理口本来就只绑 `127.0.0.1`，
  支持者先登 hub 再 `ssh -p <协助端口> <用户名>@127.0.0.1`。公网上没有任何 SSH 端口。
- **不提权**：会话拿到的是 MRRC Modern 自己的权限（Windows/macOS 是当前用户，盒子/Pi 是 `mrrc`）；
  盒子上需要 root 的动词仍走既有的 `box_helper`。
- 会话内是平台自带的 shell（`powershell` / `zsh -l` / `bash -l`）；认证失败 5 次即关闭整个窗口，
  连接与失败都写审计并对客户可见。操作与排障见 `docs/remote_help.md`。
- **实测**（2026-10-12，客户机 macOS + 生产门户）：门户分配端口 → 隧道内拿到 `SSH-2.0-paramiko` →
  真口令登录并跑通交互式会话 → 主隧道全程不抖 → 门户强制结束后 20 秒内断开、两端端口关闭。

### 打包：两条镜像线共用一套服务层（能力对齐）

- **排除清单从 3 份收敛到 1 份**（`packaging/common/stage-tree.sh`）：Pi 构建器在宿主侧、box overlay 在
  chroot 里、就地升级器在设备上，三处都调它。过去三份靠测试逐字节比对维持，两份分歧的后果是
  **运行期 ImportError**——现在结构上不可能分歧。
- **服务层从 2 份实现收敛到 1 份**（`packaging/common/mrrc-service-layer.sh`）：装包清单、venv、
  FTDI + udev 规则、frpc、`/usr/local/bin/*`、两个 systemd 单元、env 默认值、导入门禁、空间回收
  只有一处实现，平台差异只剩两个参数（`MRRC_WEB_HOST`、`MRRC_BOOT_DIR`），且被测试逐字钉住。
- **树莓派镜像因此拿到**：11 型号画像、内置 aarch64 FTDI 库（**真频谱开箱即得**，不再需要用户手动放库）、
  Cloud Hub 隧道客户端、`mrrc-update` 一键升级、`mrrc-radio` 型号切换、登录横幅，以及盒子那套
  首启体验（口令/串口/声卡/证书仍在首启解析，不猜硬件）。
- **树莓派构建有了国内网络开关**：pi-gen 的四个上游点（debootstrap、Debian 源、Raspberry Pi 源、
  容器自身的 apt）可在构建时改写，另有 pip 与 GitHub 代理两个开关，置空即回上游。
- 顺带修：隧道配置文件里一直有 frps 的 `auth.token`，而权限是 umask 默认（通常 0644）——本版起
  写为 **0600**。
- Pi 镜像与 W103D 镜像的四步产物验证（代码身份 / 装机内容 / D-11 接线 / arm64 原生 chroot 真跑）
  由 `packaging/rpi/verify-image.sh` 与 `docs/w103d_pack.md` 的配方分别覆盖。

### W103D 盒子（2026-10-11 真机定案）

- 镜像内置 **MT7663S 出厂 2021 版 N9 固件**（`vendor/mediatek/mt7663_n9_v3.bin`，SHA-256 构建期校验 +
  `dpkg-divert` 防 linux-firmware 升级覆盖）：基底自带的 2020 版在这块板上渐进式挂死（每 ~30 秒掉线、
  扫描楔死、~16 分钟 MCU 无响应、软重启不复位）。修复后实测 2.4G 200 包 0.5% 丢包 / 平均 6.3 ms /
  零掉线。溯源见 `packaging/box/vendor-mt7663.md`。
- 真机边界记录：MT7663S 的 AP 模式**不发信标**（初始化热点在此板不可用，首配走有线/HDMI）；
  5GHz 可关联但数据面不可用。`verify.sh` 新增第 12 项（N9 固件钉版校验）。

### Added

- **新增了局域网配置页与两条上线路**：盒子接入你的局域网后，用任意设备打开网页即可配置盒子 OS ——
  引导页 `/setup`（首次上线：设登录口令 + 选 Wi-Fi）与设置页 `/settings`（Wi-Fi 切换、有线口
  DHCP/静态、盒子名字与时区、重启），共用 `static/box_api.js`。**这两条路是本次新增的，尚待下次
  刷机验证**：eth0 能否 DHCP 到地址（R-1）与 polkit 是否真的对 `mrrc` 放行（R-2）都只能在真机闭环
  （见 spec §13），所以本条目**不声明"两条上线路均可用"**。
- **首次窗口只有密码一个键宽**：无密码写面只放行 `MRRC_WEB_PASSWORD`；判据是**状态**（盒子从未被
  用户设过口令 **且** 请求来自盒子自己的任一子网），不是标志位。
- **刷机时预置 Wi-Fi**：`/boot/mrrc-wifi.txt`（`SSID=`/`PSK=`）由独立的 `mrrc-wifi-preseed.service`
  读一次、连上后删除。**Wi-Fi 凭据与 `MRRC_*` env 分开两个文件**——env 会被复制进 `0640` 的配置层、
  可能进支持包，PSK 不能和配置键混在一起（设计 D-4）。
- **盒子名字与 mDNS**：默认主机名改为 **`MRRC-Modern`**，`avahi-daemon` 进镜像并 enable，
  `<名字>.local` 可解析（同网段撞名时 avahi 自称 `MRRC-Modern-2.local`）；DHCP 主机名作为对所有
  客户端都有效的退路。`verify.sh` 第 11 项改为查这套身份 + 提权通道。
- **提权通道**：polkit 规则放行 `mrrc` 用户写 NetworkManager（`packaging/common/49-mrrc-nm.rules`），
  外加只管四个系统动词（reboot / set-hostname / set-timezone / avahi-reload）的小 root helper
  （`linux/box_helper.py`，固定动词表、argv 数组、`SO_PEERCRED` 只认 `mrrc`）。

### Changed

- `net_wifi.py` 收缩为 **STA 半边**（扫描 / 连接 / 地址 / `-t` 转义解析）；其上的纯逻辑——网络体检、
  Wi-Fi 切换状态机、有线口 DHCP/静态、密码校验、helper 客户端——归 `box_ops.py`，两个页面共用。
  `AGENTS.md` 与 `README.md` 的静态清单同步改写。

### Removed

- **退役 setup 热点引导**：删掉 `linux/setup_ap.py`、`mrrc-setup-ap.service`、`static/manage.html`、
  向导端点与 `/run/mrrc/setup-ap/{state.json,wizard.json}` 两个跨用户信箱。原因是**硬件结论**：
  2026-10-11 真机验证**失败**——MT7663S 的驱动与 NetworkManager 都报 AP 已激活，但**信标不上空**
  （手机与 Mac 都扫不到）；换 `prefer_offload_fw=0` 会改载 `_rebb` 固件而芯片**根本不初始化**
  （`MCU initialization failed: -110`）。**AP 模式在这块板子上不成立**，一个谁也扫不到的热点比没有
  引导更糟，所以引导改走局域网页面。`net_wifi.start_hotspot()` 与相关既有条目一并作废。

### 真机验收（2026-10-12，W103D 1.26.0 首次完整走查）

U 盘路线从零刷到能用：刷盘 → 逐字节核对（`cmp` = `IMAGE_MATCH_OK`）→ 扩盘（`growpart` + `resize2fs`，
2.9 G → 227 G）→ 首启 → 口令 → 局域网配网页。结论与缺口都收进文档（指南 §4.1/§7/§9.8/§20.5、
`packaging/box/README.md`、`w103d-box` 技能的陷阱表）。

- **局域网配网页全链路跑通**：`/settings` 里扫描列出 11 个网络 → 选 `CMCC-cnham` → 输密码 → 连上。
  服务端日志 `box: switching to WiFi 'CMCC-cnham'` + `POST /api/box/wifi` 200 + 两次
  `/api/box/wifi/status` 200；NM 落地 `CMCC-cnham.nmconnection`（**0600**、`autoconnect=yes**）
  ——设计 D-4 的“口令只走 argv、不落日志”在产物里成立。
- **2.4 GHz 全绿**：关联 → DHCP `192.168.1.217` → 网关与外网通 → 拿到全局 IPv6 → `NTPSynchronized=yes`；
  全程 `mailbox 报错 0 / MCU 超时 0`。钉版固件确实生效：`N9 Firmware Version: 7663mp1827,
  Build Time: 20210308205639`，`dpkg-divert` 记录在。
- **5 GHz 是坑（新证据）**：连 `…-5G`（ch149）能关联、DHCP 地址也拿到，但**数据面是死的**；
  约 100 秒后 `Message 000500c0 (seq 7) timeout` 起、随后 `W103D mailbox write … failed: -110`
  连发，**扫描从此返回空表**。结论：**只用 2.4 GHz**。
- **“挂死必须断电”修正为“软重启即可”**：钉版固件下 `systemctl reboot` 后 **47 秒**复位
  （固件重载、报错归零、扫描恢复）。老结论来自 2020 版固件年代。
- **已知缺口（记录在案，未修）**：① 盒子线 `MRRC_WEB_HOST=0.0.0.0` 让网页只听 IPv4——
  全局 IPv6 拿得到但 `https://[<v6>]:8888` 打不开（SSH 的 `[::]:22` 正常），要 IPv6 直连网页须改 `::`；
  ② 镜像不带 DDNS 组件，重刷后 machine-id 变 → IID 变 → `w103d.vlsc.net` 的 AAAA 陈旧；
  ③ 扫描空表时 `/settings` 不给任何提示（空白列表）；④ Wi-Fi 面板没有手输 SSID 入口，
  芯片挂死时只能靠 `/boot/mrrc-wifi.txt` 预置或控制台。
- **运维教训（非代码）**：那根 U 盘上的 `/ddbr/BACKUP-arm-64-emmc.img.gz`（2.3 G，原厂 eMMC 全盘）
  是全机唯一一份回原厂路径，而重刷镜像会把它一起冲掉——**刷前先拷走**。

## [v1.25.5] — 2026-10-09 — 快捷行回答「现在在哪」；频谱带宽成为每连接可协商的档位；配置文件的写入只剩一个作者

这一版把三件互不相干的事送到用户手里：主界面那一行按钮从「按下去会变成什么」改成「电台现在在哪」；
频谱带宽从一次性的连接决定变成每个连接可协商的档位，服务端按档位分频；配置文件的写入收敛到一个作者、
读取收敛到一个读者。

### Web：快捷行显示当前值（MODE / BAND / FILTER / ATT / PRE）

五个按钮原先显示的是**按下去之后的值**，现在显示**当前值**，点击仍然轮转到下一个：

- `MODE` / `BAND` / `FILTER` 显示当前模式、当前波段、当前滤波带宽（此前显示的是各自的下一个）；
- `ATT` 显示完整档位 `OFF / 6dB / 12dB / 18dB`，`PRE` 显示 `OFF / AMP1 / AMP2` —— 此前是三字符缩写
  （`OF / 6d / 12 / 18`、`A1 / A2`）；
- 标签由服务端下发的 capabilities（`att_steps` / `preamp_steps`）派生，所以换机型不需要改前端
  （IC-7300 会显示 `OFF / 20dB`）；caps 缺失时回退 FT-710 的常量表。

语义与 Android 客户端一致：按钮回答「现在在哪」，点击回答「下一档」。点击时的乐观更新保留 —— 按下即显示新值，
服务端状态回推后再算一遍。静态资源版本随之抬升（`ft710_ui.js?v=35`、Service Worker `mrrc-v48`）：
**装完第一次打开如果还看到旧标签，强刷一次**（macOS 上 ⌘⇧R）。

### 频谱带宽档位（AD-025）：Settings 里可选 full / mid / low

高频段一直有个被当成常态的浪费：真频谱按 tick 组帧，S-meter 的回退路径每个 tick 重造一整帧 1701 B
（≈408 kbps）—— **坏消息比好消息还贵**。本版把「省带宽」从一次性的格式决定变成**每个 socket 可协商的档位**：
客户端 `onopen` 声明 `spectrumCaps`，服务端按 socket 存档并在两条路径共用的扇出闸门处分频。

- 三档 = 形状 × 分频：`full`（1701 B，每帧）/ `mid`（851 B，每 2 帧）/ `low`（851 B，每 4 帧），
  payload 口径 **151 → 38 → 19 kbps**；切换即时生效，不需要重连。
- **兼容性靠服务端闸门**：没声明 caps 的连接永远拿 `full`，逐字节等于改动前的流 —— 已装的 Android/iOS
  不受影响（Android 的解析器同时硬判帧长 1701 与首字节 `0x01`，是唯一吃不下短帧的客户端）。
- 遥测行改标 `payload≈` 口径，并新增按档位的帧计数：只看 kbps 分不清是哪一档产生的字节。
- 修掉一处静默缺陷：S-meter 回退路径原先没有帧计数闸门、在 `except Exception` 里做计量，会把健康 socket
  误判成「客户端走了」而静默摘掉。

### 配置层：env 文件一个写者、一个读者

`mrrc_modern.env` 此前有 **7 条各写各的**路径（两个平台的 `first_run`、Cloud Hub 的连接、两份 firstboot、
`install.sh`、box overlay）。它们的分歧只有现场报告才看得见：一条会把注释全丢并重排键，一条在盒子上把
`0640` 放宽成 `0644`，而没有一条能发现「自己读之后、写之前」有别的进程写了新键。

本版把它们收敛到 `env_store.py`：容错读（BOM / UTF-8 / cp936 / latin-1）+ 保注释保序的合并 +
跨平台文件锁下的**原子替换**（保留原文件的 mode 与 owner），并带两道围栏（禁写键、安全门禁）。
对策是「写不坏」而不是「写得对」：**写入不再可能截断文件或放宽权限**。Cloud Hub 的连接改走这条通道 ——
这修的是「设置页显示已连接、而服务端读不到证书路径与心跳设置」那一类静默失配。

### 服务端新增只读页 `/manage`

一眼看到两件平时看不到的事：**热点是否在跑**（在此之前答案只活在状态文件和 journal 里），以及
**三个安全闸门当前值** —— 发射门禁、PTT 上限、心跳超时，每个数字旁边写着它的后果（没有后果的数字没人会尊重）。
这一页**只读**：不提供任何网页开关 —— 这几个门禁是本系统的少量不变量，把不变量做成网页开关就是把它做成事故。

### 盒子侧（随包提供，桌面使用不受影响）

- **`/setup` 向导**：自包含、免口令只走热点网段（活心跳 + 网段双重判定），先扫描 Wi-Fi，
  AP→STA 切换**先回响应再切**、失败必回热点并带上原因；设口令复用既有写入通道、只写两个键、不重启服务。
- **`net_wifi` / `mrrc-setup-ap`**：NetworkManager 适配层与热点生命周期 —— 无上行才开热点、开放热点是有意的、
  30 分钟自关且本次开机不重开、PSK 只进 argv。

### 站点

W103D 指南独立成页（含规格图与语言切换修好）、Android 下载卡追平线上 **v1.11.30**（仓库那一半从此不再每次
全站部署都把线上卡片降级）、首页 promo 海报更新。

> 本次到达用户的方式：快捷行是纯静态资源（本可走静态补丁）；而频谱档位的服务端、`env_store`、`/manage`
> 与向导都在 **Python 侧**（`server.py` 是冻结入口脚本）—— 热修通道覆盖不到，只能随安装包到达用户。

### 边界

- **W103D 盒子镜像与树莓派镜像本次不发**（`packaging/box/`、`packaging/rpi/` 的产物留给各自的独立发布）。
- 真机验收项仍待现场：Windows 物理机上的 TX 音频（KVM 的 USB 透传破坏同步 OUT 调度，构建 VM 上**永远**
  验不了）、以及真实电台上的通联/录音验收。

## [v1.25.4] — 2026-10-06 — 隧道残留修的是 Windows 那一半；macOS 这一半的清理代码从来没跑过

v1.25.2 修「每启动一次就多留一个 `frpc`」时，改的是**枚举方式**（`wmic` → `Get-CimInstance`）。
而 `_kill_stale_frpc()` 开头那句 `if os.name != "nt": return`（2026-10-02 `697d9d2`，为「同机上的
第二个实例不受影响」加的）把整段清理关在了 Windows 之内 —— 于是 macOS 上**根本没有清理**：
启动时它立刻返回，什么都没做。

2026-10-06 在 macOS 上实测到同一个故障的第二个平台样本，而且它是**自我循环**的：一次开机之后启动
6 次，留下 6 个孤儿 `frpc`（PPID 全为 1）；当晚 21:39 清场之后只剩一个干净子进程拿到代理名，
21:40 应用再启动一次，新子进程**从那一刻起就再也注册不上** —— 挡住它的正是上一次留下的那个孤儿。
现场日志 86 行里 **67 行**是 33 秒一次的重试：

```
21:39:38 [f86c288674aa3ed1] [bg1sb] start proxy success          ← 孤儿（PID 5023）拿到名字
21:40:24 [45e8ede3fa7d80a3] [bg1sb] start error: already exists  ← 新实例从此每 33 秒重试一次
```

### 修好：macOS 上启动时真的会回收上一个隧道进程

- 枚举改走 `ps -eo pid=,command=`。**只认命令行第一个词的 basename 是 `frpc` 的进程**：用编辑器
  打开着那份 `frpc-bg1sb.toml` 的 `vim`，命令行里也有这个路径，不能把它当成 frpc 杀掉。
- 终止改走 `SIGTERM`，让 frpc 自己关掉控制连接、hub 当场释放代理名；Windows 仍然只有 `taskkill /F`。
- **永不抛出**：`ps` 的快照与 kill 之间进程可能已自己退出（`ProcessLookupError`），那是「无事可做」
  而不是失败；Windows 侧 `taskkill` 超时抛的是 `SubprocessError` 而**不是** `OSError`，两种都得接住。
  调用方是 `TunnelProcess.__init__`，异常从那里冒出去会把隧道建立、连同触发它的那个接口一起带走。

### 修好：关停时停掉隧道子进程

`server.py` 的 `lifespan` 关停半段从来没停过 `_cloud_tunnel`。frpc 是服务进程的**子进程**，父进程没了
它照样活着，把代理名占给下一次启动 —— 上面那段日志就是它造成的。崩溃或被 kill 会跳过这一步，
所以启动时那道清理必须同时成立：两层都在，缺一个故障就会回来。

> 本次修复在 `cloud_hub.py`（冻结包内的 hiddenimports）与 `server.py`（**入口脚本**）：
> 热修通道覆盖不到，只能随安装包到达用户。

### 同批到达：这一个包也是 FT-891 和「键控了却没有声音」到达用户的那个包

上面那句「只能随安装包到达用户」，说的就是这一次 —— `server.py` 与 `cloud_hub.py` 在此之前已经
改过两轮，两轮都不是热修通道够得着的东西：

- **FT-891**（SDD V2.72）：第 11 个注册键、Yaesu 家族第 5 个 profile。**实验性、仅接收** ——
  `MRRC_RADIO_MODEL=ft891` 可选，无真机验证（AD-019），发信另需 `MRRC_ALLOW_UNVERIFIED_TX=1`，
  不出频谱流。
- **发射时「键控了却没有声音」**（SDD V2.71）：会话令牌是 30 天 Cookie，一个令牌名下可以同时有
  多条 `/WSaudioTX`（页面重载留下的半开旧 socket、同一登录的两个标签页），而认领取的是**迭代顺序
  里的第一条** —— 可能正是那条已经不再送音频的旧 socket。现在按会话取**最后连接**的那条，并在收到
  第一个语音帧时把上行交给同 token 的活 socket。

判据是两条链都钉住，不是靠版本号推断：本版构建用的源码包 `dist/mrrc_modern_src.zip` 里的
`server.py`、`cloud_hub.py` 与工作树**逐字节相同**（`_claim_tx_owner_for_token`、
`_same_session_uplink_takeover` 都在里面），`backends/yaesu/yaesu_profiles.py` 也在包里；
构建机上再把安装包内 `server` 入口与源码比对，`lifespan` 的 `co_code`、`co_consts`、
`co_firstlineno` 全部一致。

### 测试

`CertificateReloadClockTests` 那两条一直是**空转**的，`tests/README.md` 还把它记成「pre-existing 失败」。
`_configured_ssl_cert()` 先读配置文件、只在文件里没有该键时才回退 `os.environ`，而它们只 patch 了
环境变量 —— 判的是开发机真实的 `mrrc_modern.env`。把 `time.monotonic()` 那个 bug 塞回去，其中一条
照样通过，而拦住它正是这条测试存在的理由。现在两条都把 `MRRC_CONFIG_FILE` 钉在临时文件上，
只判自己写下的那张证书。套件 **1642 项全绿**（1 skip）。

同一轮里还有**第二条**这样的闸门，它是被 Windows 门禁叫醒的：`CallSiteGuardTests`（v1.25.1 加的，
拦「新加的 `urlopen` 忘了带 `context=`」）用 `assertGreater(scanned, 50)` 来证明自己「确实在看出货
树」。那个 50 是照开发机 macOS 的 **53** 个模块挑的下界，而按 `win_pack.md` 的排除表装到构建机上
只有 **50** 个 —— 同一份代码在 macOS 上绿、在**出货树**上红。这不是缺陷：被排除的三个文件
（`FT710Android/` 的 meson 脚本、`promo/build.py`）里一个 `urlopen` 都没有。是闸门自己标错了，
而它红在边界上（`50 not greater than 50`）谁也看不出真伪。改成内容对照 —— 出货树里必定存在的
模块必须在扫描集里 —— 并让 `_SKIP_DIRS` 与源码包排除表对齐。变异验证：`REPO_ROOT` 指到空目录
→ 红（`'server.py' not found in set()`）；往 `session_metrics.py` 塞一处裸 `urlopen` → 红
（点名 `session_metrics.py:217`）。

## [v1.25.3] — 2026-10-05 — 按键之后的 20–70 毫秒里，自己的存活闸门可能把这次发射掐掉

Cloud Hub 打开的远端会话存活闸门（V2.63，`MRRC_REMOTE_SESSION_TX_HEARTBEAT_S`）是为了兜住
「连接没断、但人已经不在了」的半开链路。它的心跳是**按键时**发的：浏览器先发 `ptt:true`，
再回一条 `txhb`；而服务端的接收循环要等按键处理（CAT 写 + `start_tx`，几十毫秒）返回之后才会读到
那条心跳 —— 落在这一小段窗口里的检查看到的是一个「既是持键者、又已经沉默了很久」的会话，于是把
操作者**刚刚按下的这一键**当成链路失效放开。2026-10-04 的 hub 实例现场日志里记了 **7 次**这样的
误放开，每次都发生在按键后 **20–70 ms**，间隔 9.3–654 秒 —— 那些间隔恰好是那位操作者**上一次按键**
以来的时间（所以它只在相隔较久的两次发射之间出现，越像真实通联越容易撞上）。

### 修好：按键本身就是活着的证明

- `ptt:true` 的处理里，对**已经声明过能力**（发过 `txhb`）的会话刷新其存活时钟，然后再去做 CAT 写。
  这样窗口内的检查看到的是刚更新的时间，不会误判成「持键者已失联」。
- **按键仍然不等于声明能力**：从未发过 `txhb` 的会话不会被写进 `_tx_hb_capable`，保持不被门控 ——
  这是 V2.63 有意留下的负例（旧原生客户端与自带 watchdog 的 LAN 客户端不该被误杀）。
- 心跳阈值、释放路径（单次 fire-and-forget `set_ptt(False)`、无 verify 循环）与释放提示均未改动。

> 本次修复在 `server.py` —— **冻结入口脚本**，热修通道覆盖不到，只能随安装包到达用户。

## [v1.25.2] — 2026-10-04 — Windows 上每启动一次就残留一个隧道进程（hub 侧表现为日志刷屏）

装了 MRRC Modern 的 Windows 机器，**每启动一次就多留一个 `frpc` 进程**：回收上一个的代码用的是
`wmic`，而 **Windows 11 已经不再自带它**，加上那段 `except` 什么都不说，这一步就静默失效了。
两天里累积到 **六个** 进程（五个是孤儿），全都去注册同一个代理名 —— frps 只允许一个，其余每 30 秒
重试一次，于是 hub 的日志一天被刷了 **7143 行** `proxy [ba4eg] already exists`，而**这台机器
自己看不到任何异常**（症状只出现在 hub 那一侧）。

### 修好：启动时真的会回收上一个隧道进程

- 枚举改用 PowerShell 的 `Get-CimInstance Win32_Process`（强制 UTF-8 输出、不弹控制台窗口、
  非零退出即抛），不再依赖已被移除的 `wmic`。
- 路径比较按 Windows 的规则：**大小写不敏感、正反斜杠等价**（原来是大小写敏感的子串判断，
  仅大小写不同的路径会匹配不到）；且只看命令行里属于**本实例自己那份配置**的进程，
  同一台机器上的第二个实例不受影响。
- **查不到就出声**：枚举失败会记一条 WARNING，不再静默返回 —— 这个故障漫了两天没人发现，
  唯一原因就是它当时什么都不说。

### 修好：两个启动器不会再各起一个服务器

启动器原有的「端口已有人在听就不启动」探测只看得见**已经启动完成**的服务器；两次启动落在它
0.4 秒的窗口内时，双方都会认为端口是空的（现场那台机器上正好有 **2 个 launcher、2 个 server**，
各带一个 frpc）。现在启动器持有一个命名互斥（内核在进程退出时自动释放，不会像 pid 文件那样
把用户锁在外面）；探测失败或互斥不可用时**照常启动**，不会因为守卫本身坏了而拒绝服务。

> 本次修复在**冻结包内**（`cloud_hub` 在 PyInstaller 的 hiddenimports 里、启动器是入口脚本），
> 因此只能随安装包到达用户，热修通道覆盖不到。

## [v1.25.1] — 2026-10-04 — 打包版两处「只有构建机看不见」：信任库为空、真频谱找不到库

同一台 Mac 报了两件事，形状一样：**构建机上有、用户机上没有的东西被当成了常驻假设**。
两处都不影响源码运行，也不影响 Windows，因此只有「拿打包产物到别的机器上跑」才会暴露。

### 修好：所有外发 HTTPS 都在失败（接入云端 / 🐞 诊断包上传 / 软件更新）

现场报错 `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate (_ssl.c:1032)`，
而 portal 侧完全正常（`curl` 200、证书链完整）。根因在包里那份 OpenSSL：它的**编译期默认 CA
路径是构建机的 MacPorts 目录** `/opt/local/libexec/openssl3/etc/openssl/cert.pem`，用户机没有
`/opt/local` ⇒ 信任库为空。同一个原因还让 🐞 诊断包上传失败三次（日志
`Support bundle upload failed: …`）—— 那份报告包是人工递过来的，本身就是这个故障的证据。

- 新增 `net_tls.py`：默认 store 为空时依次加载 `MRRC_CA_BUNDLE` → 随包 `vendor/ca/cacert.pem`
  （Mozilla 派生，119 根）→ 平台系统 bundle；Windows 走系统证书库，源码运行行为不变。
- `cloud_hub`（接入云端）、`upgrade_core`（升级检查）、诊断包上传三处统一走 `net_tls.urlopen`，
  并有 AST 守卫：**任何直接 `urlopen` 必须带 `context=`**，否则套件红。
- 两个 build 脚本随包 `vendor/ca/cacert.pem`（缺文件即构建失败），并跑新的构建闸门
  `dev_tools/tls_trust_gate.py` —— 它**故意把 CA 环境打空**（构建机是唯一看不见这个故障的地方），
  先断言未修法确实为空，再要求与 portal / `latest.json` 真握手。

### 修好：真 FT4222 频谱从未启动，界面一直画 S 表合成曲线

现场日志 42 次 `scope_pipe exited (frames=0, connected=False)`、`Spectrum broadcast active:
S-meter fallback`，而 `scope_pipe: first frame received — spectrum active` **一次都没有** ⇒
自安装起真频谱从未工作。硬件与库都没问题（FT4222 在 USB 总线上、两个 arm64 dylib 在包内，
手工用正确目录运行立刻得到 94 帧 / 11 fps）。

- 根因：`macos/launcher.py` 只放行绝对路径 —— 随包 `default.env` 的相对值 `vendor/ftdi/macos`
  被锚到 `Contents/MacOS/`，而 v1.18.0 为可签名把数据树搬进了 `Contents/Resources/`
  （只留 `MacOS/_internal` 链接）。同一函数上方那行 `setdefault` 用的正是会回退 `_internal`
  的 `runtime_path()`，**只有这一处漏了** ⇒ scope_pipe 报 `FTDI libraries not found` 退出，
  而父进程把非 `STATUS:` 的 stderr 只记 DEBUG，现场只看得到「无输出地退出」。
- 相对值改走 `runtime_path(*parts)`，三个回归测试（`_internal` 解析 / 同级副本优先 / 绝对路径不动）。

### 别的东西

- 答复页新增**已知问题卡**（`support_answers.KNOWN_ISSUES`）：按现象检索、不带编号、仍过同一套
  隐私过滤，本次两个故障各一张。
- 套件 **1587 → 1604**（+17）；`support_bundle.detect_version()` 的 `resource_dir` 类型标注顺带修掉。

**边界**：macOS 侧只随新版 DMG 到达用户（本轮修的是应用代码 + 构建闸门）；Windows 与源码运行不受影响。

## [v1.25.0] — 2026-10-03 — 装完就能用：首次探测不会再卡死，批准之后自己接入

三条现场报障（装完黑屏、云入口 404、刷新按钮像禁用）各自追到根因；另外两处判据缺陷也是实测出来的。

- **首次启动的串口探测不再可能永久卡死。** 现场机（Windows，主机名 `MRRC`）装完 1.24.8 后启动器
  开着一块**全黑的窗口**：没有服务、没有证书、没有 `launcher.log`，进程却活着并**持着 COM3**。
  实测根因三段：① `_key()` 想靠关键词 `"cp210x"`/`"slab"` 把电台口排前面，而电台自报的描述是
  `Silicon Labs Dual CP2105 USB to UART Bridge` —— **两个都不命中**（cp2105 不是 cp210x；
  "silicon labs" 里没有 slab），于是候选保持注册表顺序 COM3/COM4/COM5；
  ② COM3 是 `Intel(R) Active Management Technology - SOL`：**open 正常、却一个字节也写不进去**
  （持口进程被杀掉后实测写入超时）；③ `probe_ft710()` 用 pyserial 的默认 `write_timeout=None`
  写 `AI0;` —— **永久阻塞**，而第一个被探测的恰恰是这个口。现在：探测传 `write_timeout=1.0`
  （写不动就跳过）；关键词改成硬件真正会写的字（`cp210`/`silicon labs`/`ftdi`/`prolific`/`ch340`/
  `usb vid:pid`…）；Intel AMT SOL 与 PnP 标识为 PCI 的口**直接不进候选**（电台一定是 USB 转串口）；
  自动生成的口令**在探测之前就落盘**（实测那次留下的配置是原封不动的模板，口令只存在于内存里）；
  探测前先打印要探哪些口（黑屏之所以无解，正是因为探测之前一行输出都没有）。
- **批准之后客户端自己接入。** 客户报障"批准了但客户端还停在'已提交申请'"：hub 侧一切就绪（用它自己
  的令牌打 `/status` 直接返回 `granted` 与全部接入信息），而 nginx 日志显示客户端**提交之后一次都没再问过**
  —— 当时唯一的轮询循环住在设置对话框里（`open()` 起 20 秒定时、`close()` 就清掉），而等批准的人不是给
  批准的人，没有理由把那个窗口开上几小时。现在轮询搬到服务端：有申请令牌就每 30 秒自己问一次，批准后
  当场完成登记（签证书 → 登记 → 写 frpc 配置 → 起隧道），不需要对话框、不需要点击；`/api/cloud/state`
  新增 `autoconnect` 字段报告"上次何时问的、结果如何"，让"根本没问"和"问了没批"不再长得一样。
- **证书判据按事实判断：进程正在服务的那张 vs 配置现在要求的那张。** 实测登记成功后
  `/api/cloud/refresh` 返回 `cert_reload_required=false`，而配置里已经是 `fullchain.pem`、进程服务的
  却是启动时的 `server.crt`。原因：`_cloud_settings()` 的键白名单里没有 `MRRC_SSL_CERT`（恒为 `None`），
  另一处读的是 `os.environ` —— 而环境是**进程启动那一刻**的，登记发生在启动之后。后果不是少一句提示：
  hub 拿登记证书校验上游，**入口会一直 502 而没有任何东西会去重启**。顺带修掉同一条判据里的时钟混用
  （`st_mtime` 的 epoch 秒与 `time.monotonic()` 直接比较，导致任何已配置证书都判成"刚写入"）。
- **「刷新状态」不再看起来像禁用。** 租户原话"这个是灰色的"，于是没点 —— 它其实能点（无 `disabled`、
  有 `cursor:pointer`），但底色与正上方的输入框相同（`#333`），读起来像不可操作的字段；而 hub 日志显示
  这个按钮发出的 `/status` 从来没到过。该面板**没有别的出路**（v1.24.0 起接入只在应用里完成，租户没有
  命令可跑）。改成描边强调色；并给 `api()` 加上 `.catch()`：非 JSON 响应现在带着**地址、状态码与重定向
  目标**报错，而不是一句没有地址的 `Uncaught (in promise) SyntaxError`。
- **裸路由不再让 API 打到 SPA 回退上。** 上面那句 SyntaxError 的根因：`basePath()` 把裸路由当成目录
  （注释却写着"与根同底"），于是页在 `/login` 时所有接口变成 `/login/api/...`，而 SPA 回退**对任何路径
  都回 index.html**（实测 200 `text/html` 36483 字节 = index.html 本身），`JSON.parse` 必然失败。
  更糟的是它会自我加深：登录页的 `next=` 能把浏览器停在 `/login/api/cloud/state`，此后每次调用多嵌一层。
  现在裸路由解析为根（顺带拆掉那个陷阱）。
- **Windows 默认监听所有接口（`0.0.0.0`）。** 原先随包模板与启动器兜底写的是 `127.0.0.1`，与
  SDD/12 的记载（`Uvicorn on 0.0.0.0:8888`）、`config.py` 的 `::`、macOS 模板和 Linux 安装脚本**全都相反**
  ⇒ 装完只有本机能打开（实测：Mac → `192.168.1.53:8888` 一直 refused，改完立刻通）。代价写在模板注释里：
  绑所有接口时 **Web 口令是唯一一道门**，而这个应用能按下发射键 —— 想只本机可达就写回 `127.0.0.1`。

## [v1.24.8] — 2026-10-03 — 重启后入口自己就通；已申请的人在界面里也能填口令

两条都是端到端实测/客户反馈逼出来的用户可见修复。

- **隧道在应用启动时就拉起来，不再等有人打开设置对话框。** 端到端验收时发现：`_cloud_start_tunnel`
  全仓只有一个调用点（`/api/cloud/state`，即打开设置对话框时），于是一台已接入的机器**重启之后**，
  入口会一直 502，直到有人点一下设置。现在应用启动时若已接入就直接把隧道拉起来（失败只记日志、
  不阻塞服务，对话框仍会重试）。
- **待批面板里补上"登记口令"输入与「用登记口令直接接入」按钮。** 客户反馈"找不到登记口令的页面"：
  口令框原先只在申请表单里，而表单一旦"已申请过"就隐藏 ⇒ 已经点过申请的人只剩一个刷新按钮，
  没地方粘运维发的口令。现在待批面板里也有（这条今天先用静态补丁 p1 下发过，1.24.8 把它焊进包里，
  新装的用户直接就有）。
- 附带：`tests/test_writable_defaults.py` 闸门进了套件 —— 任何"运行时可写"的默认路径落在程序目录里
  就让测试变红，封死 v1.24.5 那类"只在构建机上成立的默认值"。

**验证**：干净 VM 上从线上包装 → 走启动器 → 应用启动即自拉隧道（不再需要手点设置）→ 入口 302/200/401 ✓。

## [v1.24.7] — 2026-10-02 — 重启提示按事实判断（证书写入时间 vs 进程启动时间）

端到端实测（撤销 → 申请 → 批准 → 接入 → 重启）时抓到：**应用先重启、之后才完成登记**这种顺序下，
`cert_reload_required` 报 false ✗ —— 因为它比的是"导入时的文件身份快照"，而那条路径上文件确实变了、
进程也确实还在服务旧证书 ⇒ **入口 502 却没人提示重启** ✓。

改成按**事实**判断：证书文件的写入时间晚于本进程启动时间 ⇒ 必须重启才能启用 ✓。
（本地全量测试通过；线上 1.24.6 里仍是旧判据，本版修正。）

## [v1.24.6] — 2026-10-02 — 黑屏不止一个原因：启动器改为「问服务器要哪个地址」

v1.24.5 修的是「缺证书就自己签一张」。现场那台机器（主机名 `MRRC`，操作员账号 `cheen`，装的是 1.24.5）**仍然黑屏**。这次先把远程通道打开（`install_remote_access.ps1`：OpenSSH Server + RDP，公钥进 `C:\ProgramData\ssh\administrators_authorized_keys`），再拿发布产物本身取证，结论是：**同一个"黑屏"现象下叠着四条独立成因**，而 v1.24.5 那条已经修好了 —— 证据是 `C:\Users\cheen\AppData\Local\MRRC-Modern\logs\server.log` 与用包内 `MRRC-Modern-Server.exe` 的实跑：

- HTTP `/login` **200**（`text/html; charset=utf-8`，1726 B）—— 应用是**健康**的；
- 对同一端口做 TLS 握手 ⇒ uvicorn `Invalid HTTP request received` —— 浏览器拿到的是协议错误空白页；
- `could not save the generated password ([Errno 13] Permission denied: \'C:\\Program Files\\MRRC Modern\\mrrc_modern.env.tmp\')`；
- `Recording disabled: C:\\Program Files\\MRRC Modern\\recordings is not writable`；
- `open http://:::8888/ in the browser (NOT https://)`，而用户配置文件明明写着 `MRRC_WEB_HOST=127.0.0.1`；
- 日志**每一行都成对**出现，相差 1–10 ms。

**① 启动器不再猜，改成问。** 启动器按**自己**能不能生成证书决定 `https://`，服务器按**自己**能加载到哪些文件决定 TLS —— 两次独立决策、一个 socket，不一致时浏览器就被送到没人监听的 scheme 上。新增 `launcher_net.py`（探 `/api/health`，TLS 由 URL scheme 决定，`served_url()` 先问首选再问另一个），`windows/launcher.py` 与 `macos/launcher.py` **共用**（macOS 有完全相同的盲 `webbrowser.open(url)`）；切换 scheme 必须打印/通知，绝不静默 —— 证书坏了是运维需要知道的事。

**② 端口被占不再"照样成功"。** Windows 的 `SO_REUSEADDR` **不是** POSIX 那个含义：它允许第二个进程绑到**正在监听**的端口上，于是两个 MRRC Modern 同时 `Server ready!`，由 OS 把连接分给它们 —— 浏览器可能落到那个**没拿到电台**的实例。日志成对正是这个画面（两套栈各自枚举音频设备、各自开 CAT 口）。现在 Windows 用 `SO_EXCLUSIVEADDRUSE`（POSIX 保留 `SO_REUSEADDR`，启动器改配置就地重启要靠它），冲突重试约 3 s 后**抛错并说清"另一个 MRRC Modern 还在跑"**；启动器 spawn **之前**先探一次（两种 scheme 都问），已有实例就复用并说明，不再叠第二个。**这一条曾被洁净室验收抓出漏网**：守卫最初只在 `host in ("::", "")` 的预绑双栈 socket 那条路上，而显式 host 走的是 `uvicorn.run(host=...)`，于是 `MRRC_WEB_HOST=127.0.0.1`（**正是现场机的配置**）完全没有守卫 —— 打包实测第二个实例先打 `Server ready!`（app 的 startup 事件在 uvicorn 绑定之前跑）、再死于 uvicorn 的裸 `[Errno 10048]`。现在**所有 host 都走 `_bind_listener_socket()`**，绑定发生在 uvicorn 启动之前 ⇒ 绑不上端口的服务器不可能再自称就绪。

**③ 裸启动不再往安装目录写。** `_runtime_dir()` 在打包版就是 `C:\\Program Files\\MRRC Modern`（普通用户只读）。启动器会下发 `MRRC_MEM_FILE`/`MRRC_RECORDINGS_DIR`，但服务器 exe **自己也是入口**（安装菜单里就有 "MRRC Modern Server" 快捷方式，且 `_ensure_strong_password` 的帮助文本还教用户这么干）—— 于是它把可写默认值全指向自己装身的目录：每次启动生成一个新密码且存不下（⇒ **"换了新包还是登不上"**），录音整体关闭。新增 `_writable_runtime_dir()`：不可写就回落 `default_user_dir()`（`LOG_DIR`/`certs` 早就这么做了 ✓），`MEM_FILE`/`RECORDINGS_DIR`/`RECORDINGS_INDEX` 走它，`_config_file_path()` 随 `MEM_FILE` 一起搬走 ⇒ 密码真的落盘了，也终于读得到用户自己那份配置。**验收又逼出这条规则的后半截：「可写」不等于「该写」。** macOS 洁净室实测发现，裸启动会把 `recordings/` 建在 `MRRC-Modern.app/Contents/MacOS/` 里 —— 属主当然写得进去，而**往里放一个文件就让代码签名失效**（`a sealed resource is missing or invalid` / `file added: …/Contents/MacOS/recordings/probe.mp3`，删掉后又恢复 `valid on disk`）⇒ 录一段 QSO 就会让应用下次启动过不了签名校验，与 v1.18.1「数据文件放进 `Contents/MacOS` 导致 codesign 拒签」同一类事故。Windows 是镜像问题：装到可写前缀下时，状态会被重装或漫游配置文件悄悄丢掉。所以现在 **`sys.frozen` 时一律走 `default_user_dir()`，连 `os.access` 都不问**；源码检出与 Linux/Pi 安装不受影响（仍放在代码旁边）。这也消掉了裸启动与启动器启动**对同一批文件位置各执一词**的最后一种可能 —— 两个启动器本来就 `setdefault` 了 `MRRC_MEM_FILE`/`MRRC_RECORDINGS_DIR` 指向用户目录（`windows/launcher.py:153-156`、`macos/launcher.py:208-210`）。

**④ 裸启动开始读用户配置。** `config.load_user_config_into_environ()` 在任何常量计算之前跑（为此把 `default_user_dir()` 上移）。**只在** `sys.frozen` 或显式 `MRRC_CONFIG_FILE` 时生效，且只做 `setdefault` —— 显式环境变量仍然赢（Pi/systemd/CI 不受影响），`MRRC_NO_CONFIG_FILE=1` 可整个关掉。这条限制同时保住测试隔离：开发者 home 里那份真实配置**不可能**改变套件看到的值。

**⑤ 文件日志幂等。** root logger 是进程级的，冻结包会把本模块当 `__main__` 与 `server` 各加载一次，两次 `_setup_file_logging()` 就是两个 handler 指向同一个文件 ⇒ 每行写两遍（上面"成对"的另一半成因）。新增 `_already_logging_to()` 按**已解析路径**比对，同一文件只挂一个 handler；换 `MRRC_LOG_DIR` 仍照常新建。

**⑥ 常设守卫落地**（v1.24.5 条目里"建议但本次未加"的那条）。`tests/test_undefined_app_module_names.py`：纯标准库 **AST** 检查「应用模块被 `name.attr` 使用却在文件里从未绑定」，覆盖根模块与 `windows/`、`macos/`、`backends/`。它**不是**泛化的 pyflakes（名字限定在应用模块集合内，避免误报被关掉），也**故意不引入** `pyflakes`/`ruff` —— `requirements-build.txt` 现在只有 PyInstaller，加依赖会迫使构建 VM 重装 venv，而发版中途不引入新构建依赖。有效性是**实测**的：把 9f03868（装进 1.24.5 包的那版 `server.py`）喂给它 ⇒ `\'ssl_bootstrap\'`，喂 HEAD ⇒ 干净；v1.24.1 的 `cloud_hub` 同样命中。**这是同一类缺陷第二次进发布包**，守卫必须在门禁里，不能只靠 review。

**验收（本轮真正的把关环节）**：两端都**拿打包出的可执行文件跑洁净室**，而不是走查文件清单 —— 因为 v1.24.5 的教训正是"符号在包里、却没被 import"。空的 per-user 状态、不给启动器环境变量（等同安装菜单里那个 "MRRC Modern Server" 快捷方式的裸启动）：

- **证书真的签出来了**：`signed a self-signed certificate for 127.0.0.1` → `SSL enabled with a self-signed certificate just generated: …/MRRC-Modern/certs/fullchain.pem`；原始 TLS 握手报 **TLS 1.3 / Aes256 / 证书 `CN=127.0.0.1`**；`https://…/login` **200**、`/api/health` **401**，而**对同一端口发明文 HTTP 返回 0 字节** —— 这一条就是"黑屏"的机制复现。
- **裸启动读到了用户配置**：绑 `127.0.0.1:18892`（用户文件里写的），而不是默认的 `:::8888`。
- **写的是用户目录**：`Recording ready: …/MRRC-Modern/recordings`（修前 macOS 是 `…/MRRC-Modern.app/Contents/MacOS/recordings`、Windows 是 `…\dist\windows\MRRC-Modern\recordings`）；安装目录/bundle 里**没有**多出 `mrrc_modern.env`、`.tmp`、`certs\`、`recordings\`，`.app` 一次运行后 **0 个文件被改动**、签名仍 `valid on disk`。
- **日志不再每行写两遍**：单实例 26 行 / 25 distinct（Windows 19/18），唯一的 x2 是 `Opening serial port`——代码本来就打两次（初次连接 + scope-init），**不是重复 handler**。
- **第二个实例明确失败**：退出码 1，traceback 穿过 `main → _bind_listener_socket → _bind_with_retry`，报 `RuntimeError: cannot listen on port 18892: it is already taken …  Another MRRC Modern is most likely still running — close its server window (or exit it from the tray) and start it again.`，**且不再打 `Server ready!`**；`netstat`/`lsof` 上只剩 **1 个**监听者。
- **符号级走查**（`grep`/`strings` 看不进压缩的 PYZ，只能反序列化归档）：server 入口的 `co_names` 里有 `_writable_runtime_dir`/`_already_logging_to`/`_is_addr_in_use`/`_already_running_hint`/`_bind_listener_socket`/`_bind_with_retry`/`_set_bind_exclusion`/**`ssl_bootstrap`**，常量池里有 `SO_EXCLUSIVEADDRUSE`（它经 `getattr` 读取，所以是字符串常量而不是名字）；PYZ 里 `config` 含 `load_user_config_into_environ`/`boot_config_file`/`MRRC_NO_CONFIG_FILE`；launcher 入口含 `url_to_open`/`running_instance_url`/`served_url`/`other_scheme`，其 PYZ 含新模块 **`launcher_net`**（`answers`/`first_answering`/`served_url`/`other_scheme`/`/api/health`）。

**本版一共作废了三个构建**，每次都不是编译失败、而是"某一步静默地不对"：b248 把 macOS 元数据打进了包（`_internal\static\.DS_Store` + AppleDouble `._.DS_Store`，是历次源码 tar 留在 VM 树上的残渣；spec 把 `static/`、`vendor/` **整目录**塞进 `datas`，所以它们真会发给用户，且 FastAPI 的静态处理器会照请求发出去）；b249 干净了，但洁净室暴露**显式 host 绕过端口守卫**；b250 又因 macOS 洁净室暴露**冻结包往签名 bundle 里写状态**。**`Successful compile` 三次都没说明任何问题。** 顺带清掉的还有构建机上的历史遗留：VM 的 `C:\mrrc_modern` 里躺着操作员的 `certs\radio.vlsc.net.key`、含网页密码的 `.env`、**63 个真实 QSO 录音（125.9 MB）**和运行日志（都是以前的 tar 带过去的，对构建毫无用处）—— 已全部删除并核实，源码 tar 现在排除 `certs/`、`.env`、`recordings/`、`logs/`、`promo/` 与 macOS 元数据（tar 从 855 MB 降到 36.6 MB），产物内**私钥形状文件 0 个**。

**发布决定（重要）**：修复后的那次 Windows 构建（54,087,234 B `28ac7743…`）**已经以 1.24.5 的号在线上**，`latest.json` 也指过去。升级通道比的是版本串 ⇒ 那台 04:03 装了 1.24.5 的机器**永远拿不到它**，点"升级"只会反复重放同一版本。所以本轮改动**必须以 v1.24.6 发**，不能只补文档 —— 顺带说明：`server.py`/`windows/launcher.py` 是冻结入口脚本，**不在热修通道能覆盖的范围内**（`mrrc-release` 技能里那条判据），重建安装包是唯一出路。

**测试** macOS 1467 → **1533**（+66：三个新文件 47 = `test_launcher_net.py` 13 + `test_server_startup_guards.py` 25 + `test_undefined_app_module_names.py` 9；既有文件 +19 = `test_windows_launcher.py` 7、`test_macos_launcher.py` 5、`test_config.py` 7）。Windows VM 门禁 **1530 项 OK（17 skip）**。**十三处变异验证**（逐条把修复改回坏行为，对应测试必须红）：config 装载器停用 ⇒ 3 红；不可写目录不回落 ⇒ 2 红；换回 `SO_REUSEADDR` ⇒ 1 红；允许重复 handler ⇒ 1 红；启动器改回盲开自己的 scheme ⇒ win 2 / mac 1 / net 1 红；守卫的应用模块集合缩小 ⇒ 2 红；`main()` 改回 `uvicorn.run` 的 else 分支 ⇒ 1 红；显式 host 不问平台独占语义 ⇒ 1 红；显式 host 不重试不给提示 ⇒ 1 红；显式 IPv6 不设 `V6ONLY` ⇒ 1 红；去掉 `sys.frozen` 分支 ⇒ 2 红；把 frozen 判断取反 ⇒ 4 红（连两个既有可写性测试一起红，说明这组测试互相咬合而不是各守一行）；frozen 时仍按可写性返回安装目录 ⇒ 2 红。

**边界与未做**：① 安装菜单里那条 "MRRC Modern Server" 快捷方式**保留**（裸启动现在已经是正确的，但它仍不是该递给普通用户的入口；删它要动 `.iss` 的 `[Icons]`，与站点清单/文档一致后再做）；② `certs` 命名仍不统一 —— `config.py` 期望 `fullchain.pem`/`localhost.key`，`ssl_bootstrap.ensure_self_signed` 的默认是 `server.crt`/`server.key`（`sign_for()` 默认才是 `fullchain.pem`），本版**未改**，因为它不影响当前自签路径，但值得统一，已在 `win_pack.md` 记录；③ KVM 构建机无声卡，**TX 话音仍须物理 Windows 机验收**；④ 本机黑屏的真机复验（洁净安装 + 真实浏览器加载 UI）在 v1.24.6 装完后执行，结果回填本条目。

## [v1.24.5] — 2026-10-02 — 没有证书就自己签一张，而不是悄悄退回 HTTP

现场报障："装完之后黑屏、不启动"。复现出来了，是两个"只在构建机上成立"的默认值凑在一起：

- **`config.py` 把证书指向打包目录**（普通用户只读 ✗），文件名还是开发机上的
  `radio.vlsc.net.key` ✗ —— 换句话说，包里带的是一条**在任何人机器上都不存在**的路径。
- **`server.py` 找不到证书就静默降级为纯 HTTP** ✗，而启动器打开的是 **https://** 地址
  ⇒ 浏览器报协议错误 ⇒ 界面一片黑 ✓。

修法：证书目录改为**用户可写的运行目录**（Windows = `%LOCALAPPDATA%\MRRC-Modern\certs`，
macOS = `~/Library/Application Support/MRRC-Modern/certs`，Linux = `$XDG_DATA_HOME` 或
`~/.local/share`），**缺证书时当场签一张自签证书**（首次运行本来就这么做 ✓），纯 HTTP 只保留给
显式的 `--no-ssl`，并且在日志里说清楚。

- 另外：`cert_reload_required` 现在按**文件身份**（路径+时间戳+大小）比较，并且
  "启动时没有证书、之后才有"也算需要重启 —— 这正是重新登记后的情形 ✓。

**发布验收时抓到：这个修复本身在冻结包里是坏的。** `server.py` 调用
`ssl_bootstrap.sign_for()` 却**从未 import `ssl_bootstrap`** ⇒ 打包版每次启动都是 `NameError`，
被那段宽泛的 `except Exception` 吞成一条日志后**照样退回纯 HTTP** —— 也就是本版要修的黑屏
原封不动地留在了发布包里。它通过了所有既有门禁：VM 上 1460 项测试 OK、三个 PyInstaller 目标、
`Successful compile`、`version.txt` 对、SHA-256 三处一致；模块本来就在
`mrrc_modern_server.spec` 的 hiddenimports 里（**在包里，只是没被 import**），而启动器自带
一份能用的同款逻辑，所以装好的应用看起来是健康的。唯一暴露它的手段是**拿发布产物跑洁净室**：
干净的 `LOCALAPPDATA` + 不存在的证书路径启动打包出的 `MRRC-Modern-Server.exe`。

修法：补 import，并把这段逻辑从 `main()` 抽成 `_resolve_ssl_kwargs()`（内联在 `main()` 时测试
根本够不着），钉住四条契约：缺证书必须签出来（除 `--no-ssl` 外绝不返回空）、通配绑定地址要签给
`localhost`、既有证书（运维自装或 hub 登记的）绝不替换、`--no-ssl` 是唯一的纯 HTTP 入口。
套件 macOS 1463→1467、Windows 1460→1464；两端产物**重建**后才发布。

> ⚠️ 这是同一文件里**第二次**出现同一类缺陷 —— 上一版（v1.24.1）修的是「`server.py` 从未导入
> `cloud_hub`」⇒ 打包版按「申请」即 500。两次都是「模块在包里、名字没绑定」，且都被宽 `except`
> 或 SPA 兜底掩盖。**建议对入口模块常设一遍未定义名检查（pyflakes/ruff）**；本版未加，因为
> venv 里没有该依赖，而改 `requirements-build.txt` 会迫使构建 VM 重装依赖。

顺带修掉两处：`config.default_user_dir()` 在**被清空的环境**下会抛（`tests/test_config.py` 用
`patch.dict(clear=True)` reload 本模块，Windows 上 `Path.home()` 抛
`RuntimeError: Could not determine home directory`，已在 VM 实测复现）—— 路径助手不该让启动失败，
改为直接解析 `LOCALAPPDATA`/`USERPROFILE` 并兜底到 `<repo>/user-data`；
`tests/test_ssl_bootstrap.py` 用了 `unittest.mock` 却没显式 import，只在**整套跑**时靠别的模块
顺带导入才不报（单跑即 `AttributeError`）。

## [v1.24.4] — 2026-10-02 — 一个 hub、一个地址、入口就是呼号

hub 与 <www.vlsc.net> 合并到同一台机器（hub.vlsc.net）之后，"两条路"的设计没有存在理由了。

- **门户只有一个地址**：`https://portal.mrrc.vlsc.net/`（根，不再带 `/mrrc_portal` 路径）。
  配置里写着旧写法（`portal…:8899`、`www.vlsc.net/mrrc_portal`、或带路径的同名地址）的实例
  会被**自动改道**到新地址，不必逐台改配置。实测：`:8899` 其实**从未**对公网开放过——这正是
  "申请能提交、状态一直刷新不出来"的根因（申请走了边缘兜底，其余请求直连 8899 全部失败）。
- **入口就是呼号，不再挂产品后缀**：`https://bg9aaa.mrrc.vlsc.net/`。
  一个呼号 = 一台设备 = 一个入口。此前应用把产品名发成 `mrrc_modern`，与主产品名 `modern` 不等，
  于是每个入口都长了一截（`bg9aaa-mrrc-modern`）；现在两种写法都归一到裸呼号。
- **入口不再带 `:9988`**：实例 vhost 与其余服务一起在 **443** 上（`https://<呼号>.mrrc.vlsc.net/`）。
- **启动前清理本实例残留的 frpc**：实测中被杀死的应用会留下 frpc 占着同名代理，下一次启动
  注册不上，界面却看不出任何异常。
- hub 模板、部署脚本与文档同步：`:9988`/`:8899` 与 `/mrrc_portal` 全部收敛。

**验证**：干净 VM 上从线上包安装 → 申请 → 运维批准 → 刷新 → 应用自己起隧道 → 入口 302/200/401 ✓。

## [v1.24.3] — 2026-10-02 — 走 443 边缘；接入后如实告诉你何时重启；同呼号不再换入口

三处在真机上查出来的问题，都是"看起来完成了、其实没有"的那一类。

- **默认 portal 改成 `https://www.vlsc.net/mrrc_portal`（443 边缘），`:8899` 退为第二选择。**
  实测：某些链路上到 `:8899` 的 **TLS 握手会被干扰**（TCP 连得上、握手死掉），于是应用
  卡在超时里。之前"申请"能成功只是因为代码里对 8899 有回退，而状态轮询/接入同样走这条路
  却一直失败——界面就永远停在"等待运维批准"。
- **接入成功后如实告知需要重启。** TLS 上下文是 uvicorn 启动时建好的，新证书签出来也**不会**
  被正在服务的进程采用 ⇒ hub 按登记证书校验上游 ⇒ 入口 **502**（实测：服务中的指纹在重启前
  一直是启动时那张自签）。现在回执与状态里带 `cert_reload_required`，界面显示
  「还需重启应用以启用新证书」并给出**重启按钮**（`POST /api/cloud/restart`，退出后由启动器
  以新配置重新拉起——启动器本来就会在配置变化/进程退出时重启）。
- **同一呼号再次申请复用原 label 与端口。** 注册表是 `label -> port`，hub 的 nginx 路由由它
  生成；原先无条件取下一个空闲端口 ⇒ 重新申请会把已有入口指到没人监听的端口。
- **hub 模板修正**：入口到上游的证书校验必须用 `/etc/mrrc-hub/trust-bundle.pem`（系统 CA +
  各实例证书），而不是只有系统 CA —— 否则每个实例都在上游握手上报 error 18。

**验证**：干净 VM 上从线上包安装 → 申请 → 运维批准 → 刷新 → 应用自己起隧道（父进程 = server，
无任何计划任务）→ 重启后服务已登记证书 → 入口 302/200/401 ✓。

## [v1.24.2] — 2026-10-02 — 界面接入真的会把隧道起来；TOML 里的 Windows 路径

v1.24.1 让设置里的接入走到了"签证书、登记、写配置"，但**隧道从界面接入时永远不启动** —— 现场
（VM 实测）表现为入口一直 502，而租户侧看起来一切都对。

- **端点里第一次用 `TunnelProcess` 是 `None`，而没人创建它** ⇒ `connect()` 拿到 None 就跳过启动。
  现在 refresh 前先确保它存在，接着由 `connect()` 启动并托管（退出自动重启）。
- **隧道 TOML 里的 Windows 路径写了反斜杠**：TOML 的双引号串把 `\` 当转义 ⇒ `\U`（`C:\Users`）
  被当成 Unicode 转义 ⇒ frpc 报 `toml: line 7, column 15: non-hex character` 并拒绝启动 ⇒
  入口 502，而**别处没有任何错误**。改为写**正斜杠**（frpc 在 Windows 上接受，且租户脚本一直这么写）；
  新增测试断言 TOML 里不得出现未转义的反斜杠。
- **实测补充**：同一配置在"计划任务里跑脚本、由脚本拉起 frpc"的形态下会被 job object 回收
  （任务结束 ⇒ 子进程死）——应用自己托管就没有这个问题，这正是本版的做法。

**验证**：VM 上手工把这两处按同样方式修正后，`frpc verify` 通过、`login to server success`、
`proxy added`、`start proxy success`，入口 `https://bg9aaa-mrrc-modern.mrrc.vlsc.net:9988/` 返回
**401/302/200** ✓。

## [v1.24.1] — 2026-10-02 — 接入云端第一次真按就 500：那个模块谁也没导入

v1.24.0 把接入搬进了设置菜单，但**真按「申请」只会得到一个 500**。现场（打包版）的日志：

    File "server.py", line 4035, in api_cloud_apply
    File "server.py", line 3987, in _cloud_portal
    NameError: name 'cloud_hub' is not defined

`server.py` 从 `_cloud_portal()` 到 `api_cloud_refresh()` 一路调用 `cloud_hub.*`（并在 refresh 路径上
引用 `config.WEB_PORT`），却既没有 `import cloud_hub`，也只绑定了裸名 `WEB_PORT`。单测没拦住的原因是
**测试自己把那一行导入写在了开头** —— `tests/test_cloud_hub.py` 顶部 `import cloud_hub`，恰好就是
server 缺的那一行；它只驱动模块，从不驱动端点。本版因此新增 `tests/test_cloud_endpoints.py`：直接调
`api_cloud_apply` / `api_cloud_refresh`（伪造 request、打桩 portal），并把 `cloud_hub` 写进
`mrrc_modern_server.spec` 的 `hiddenimports`，让冻结包不可能再缺这个模块。

- **默认入口改回 hub 主路** `https://portal.mrrc.vlsc.net:8899`，海外边缘降为**退化路**。2026-10-01 晚
  实测（国内家宽）：主路 3/3 通、0.30–1.40 s；边缘 6 次里 3 次挂到客户端放弃 —— 这正是 hub SDD §12.8
  记录的间歇故障（边缘 → hub:9988 的 IPv6 上游超时），而应用此前默认就走它。
- **只有"没送达"才换路**：DNS/TCP/TLS 失败、超时、代理 502/504 → 回落边缘；portal 只要答复过（含拒绝）
  绝不重发 —— 重试不会把一次重复申请变成两条。第一跳预算 8 s（可达时 ~1.4 s 即答），因此只放行
  80/443 的网络不会把整个超时耗在主路上。
- **`GET /api/cloud/state` 被 SPA 兜底吞掉**：`@app.get("/{path:path}")` 注册在云端点之前，于是这条 GET 被
  首页接走（200 + HTML）—— 设置对话框因此永远读不到自己的状态；POST 不受兜底影响，所以只有"申请"报 500。
  改为在所有 API 路由**之后**用 `app.add_api_route` 注册兜底，并加两条路由顺序守卫（一条针对 state，
  一条对任意 `/api/` 路由通用）。**这条是冻结包真跑冒烟抓到的**：包起来后 `GET /api/cloud/state` 回了 HTML。
- `connect()` 把 portal 发来的非数字端口变成一句可显示的错误，而不是未捕获的 ValueError。

**hub 侧同一批修复（`../mrrc_hub`，已部署）**：`POST /apply` 的应答此前**从不交出申请令牌**，
于是应用拿不到它、`/status` 也就无从开始 —— 真机联调时在这一步报 "portal did not return a request
token"。原因与本次客户端同源：portal 的测试从 store 直读令牌，绕过了唯一真实的取令牌路径（HTTP 应答）。
修法见 hub SDD V0.18（含部署与公网实测记录）。

**验证**：套件 1461 项全绿（本版新增：端点 2、路由顺序 2、路径回退 4，另把 `_RecordingTunnel` 改成真继承
`TunnelProcess` 以消掉三条类型告警）；`release_check.py` 离线 0 failing；**macOS 产物级**：`codesign --verify`
通过、`version.txt = 1.24.1`、麦克风权限键在、DMG 经典布局，且**走查冻结包字节码**证明 `server` 入口引用
`cloud_hub`（PYZ 1070 个模块里 `cloud_hub` 在）—— 最后把包**真跑起来**：登录后 `GET /api/cloud/state`
回 200 + JSON（修复前回的是首页 HTML）、server 输出 0 个 Traceback。

## [v1.24.0] — 2026-10-02 — 接入云端搬进应用：设置里申请 → 后台批准 → 应用自己接好

租户侧过去是一份 shell 脚本：把令牌和一次性口令粘进终端、跑脚本、再把一条 root 命令交给运维。
本版把它变成设置菜单里的三个按钮 —— **填呼号 → 申请 → 等批准**，批准一到应用自己完成接入。

- **设置 → 接入云端（Cloud Hub）**：填呼号（+ 可选联系方式）提交申请；界面显示等待状态并每 20 秒
  轮询；批准后自动完成，界面给出入口地址与隧道状态。
- **应用自己做这些**（`cloud_hub.py`，只用标准库、可单测）：用内置 `cryptography` 签
  `<标签>.mrrc.vlsc.net` 自签证书 → 登记公钥 → **把证书路径写进启动器每次都会读的那个配置文件**
  （`MRRC_SSL_CERT/KEY`，因此重启后依然生效）→ 写隧道配置并托管 frpc（退出自动重启）。
- **Portal**：新增 `POST /status`（申请方凭申请令牌查询自己的申请）；批准后随接入信息一并下发
  **frps 令牌**（租户拿不到运维密钥；令牌来自服务账号可读的一份副本，服务读不到 root 的文件）。
  未批准时接入字段一律为空，不泄露半个字段。
- 顺带把今晚在真机上查出来的客户端问题一并发布：登记默认走 **443 边缘**（实测国内家宽到 hub IP 的
  TLS 在所有端口都失败）、脚本的 **UTF-8 BOM**（无 BOM 时 PS 5.1 按 GBK 读会吃掉续行）、
  应用未运行时由脚本用带环境的方式启动、以及"变量名紧跟全角字符"的两处 shell 修复。

**验证**：新增 4 个单测覆盖"证书名字必须是入口名""隧道 TOML 不许有 BOM""配置文件要保留原有行"
"未批准前什么都不许写"；本仓全量测试在本机通过。

## [v1.23.3] — 2026-10-02 — 接入脚本对"真租户"友好：重启应用、重启隧道、说清权限错误

三处都是"装完真跑"才会遇到的，来自一次真实的**重装**验证：

- **脚本写完环境变量后重启应用**。已经在运行的应用继承的是启动时的环境块（从开始菜单启动 =
  Explorer 的环境）⇒ 它继续用自己那张 `localhost` 证书 ⇒ hub 报
  `upstream SSL certificate verify error`、入口永远 502，而租户侧一切"看起来正常"。
- **重跑脚本会重启隧道任务**。升级应用时安装器会关掉 frpc（它住在应用目录里），而任务是登录时
  启动 ⇒ 不自己回来。脚本本来就承诺"可重跑"，现在这句承诺成立。
- **`$FleetDir` 不再取 param 默认值里的 `$PSScriptRoot`**：从 PowerShell 窗口里调用它时该变量为空
  ⇒ `Join-Path $FleetDir "frpc.exe"` 报"参数 Path 为空字符串"，指向一行看起来无辜的代码。
  改为在脚本体里逐级回退（`$PSScriptRoot` → `$MyInvocation` → 当前目录）。

**hub 侧**：登记端点的 `PermissionError` 不再返回 **409**（会被理解成"你提交的东西有冲突"），
改为 **500** 并在响应体里写明是 hub 侧写入失败 —— 这个误导在 2026-10-01 的排障里花掉两轮。

## [v1.23.2] — 2026-10-02 — macOS 安装包也带上接入件（与 Windows 的 fleet\ 对等）

v1.23.1 的 Windows 包里有 `fleet\`（frpc + openssl + 接入脚本 + openssl.cnf），macOS 的 DMG 里
**什么都没有** —— 也就是说 macOS 租户**拿不到**接入脚本，除非自己去 hub 取。本版把它补齐：

- `build.sh` 现在把 `packaging/payload/darwin-arm64/` 装配进 `Contents/Resources/payload/`
  （**不放 `Contents/MacOS`**：那里只许有可执行文件和符号链接，否则 codesign 会把数据目录当作
  未签名的代码对象而拒绝签整个 bundle —— 这是本仓实测过的红线）。
- 缺 payload 即**拒绝出包**（`MRRC_ALLOW_MISSING_PAYLOAD=1` 可显式放行，与 Windows 同规矩）。
- 目录里附一份 `README.txt`，直接告诉租户跑什么命令。
- 用户指南新增 §11.5「接入 Cloud Hub」，写明接入件在包内的位置与幂等重跑。

验证：装配后四个脚本与 `mrrc_hub/deploy/` 的源**逐字节一致**，且 `codesign --verify` 仍为
`valid on disk`（数据放 `Resources/` 没有破坏签名）。

## [v1.23.1] — 2026-10-02 — 一键接入真机上跑通：5 个只在"装完真跑"才现形的修复

v1.23.0 的包**装得上，但接不进任何入口** —— 单元测试、构建门禁、产物哈希当时全绿。以下 5 个
缺陷全部由"在干净 Windows VM 上装线上包、按租户的方式跑一遍"发现，并已在真机验证修复：

- **内置 openssl 找不到自己的配置**（`Can't open …/etc/ssl/openssl.cnf`）：msys2 的 openssl 按
  **编译前缀**找默认配置，租户机上没有那个前缀 ⇒ 签不出实例证书。现在随包带 `openssl.cnf` 并由
  安装脚本显式 `-config`；缺文件时明确报错，不再回退。
- **shell 侧用了 `-addext`**：OpenSSL 3 有、**LibreSSL 没有**，而 stock macOS 的 `/usr/bin/openssl`
  就是 LibreSSL ⇒ 改用两边都认的 `-config` 形式。
- **PowerShell 5.1 把原生程序的 stderr 当致命错误**（openssl 的进度点 `+++…`）⇒ 脚本在签名一步
  中断。原生调用周围降为首选项 Continue，成败仍由 `$LASTEXITCODE` 判定。
- **计划任务主体写成 `USERDOMAIN\USERNAME`**：非域机器上等于 `WORKGROUP\user` ⇒
  `HRESULT 0x80070534`。改用 `COMPUTERNAME\USERNAME`。
- **隧道配置带 BOM**：PowerShell 5.1 的 `Set-Content -Encoding utf8` 会写 BOM，而 frpc 的 TOML
  解析器直接拒绝（`invalid character at start of key`）⇒ 隧道永远起不来、入口永远 502，且**别处
  没有任何错误**。改用 `-Encoding ascii`（TOML 本就是纯 ASCII）。

**同时修复的还有 hub 侧一处配置默认值**（写错会让每个新租户都 502）：`gen_hub_routes.py` 过去在
注册表未写 `tls_name` 时按固定旧名 `radio.vlsc.net` 校验，而新式自签租户的证书是签给**自己的入口名**的
⇒ nginx 报 `upstream SSL certificate does not match`。现在缺列即用自己的入口名，老实例显式写明旧名。

**验收证据**（在一台干净 VM 上，从零开始）：签出 `CN=<呼号>.mrrc.vlsc.net` → 登记 200 → hub 落盘 →
信任包与 map 正确 → frpc `login success` / `start proxy success` → 应用 TLS 出示的证书指纹与登记的一致
→ 公网入口 `401`（= hub 认了这张自签证书）。前 7 项全绿也**不足以**说明包能用，这一条已写进
`packaging/README.md` 的验收表。

## [v1.23.0] — 2026-10-02 — 多客户端 PTT 仲裁 + Cloud Hub 前置件齐备（一键接入可用）

- **修复两个全控客户端互相掐键**：现场日志（2026-09-25 20:00–20:05）显示 5 分钟内 75 次 TX 会话、
  16 次一个麦克风帧都没有、三次释放间隔仅 30ms —— 每个浏览器标签页的 PTT 看门狗只看本地
  `tx_status`，分不清「我的释放没生效」和「别的客户端刚合法键控」，空闲标签页的看门狗会把
  正在发射的标签页 unkey 掉。现在服务端记录键控者（`_ptt_key_ws`)：持键期间只接受它自己的释放，
  外来 `ptt:false` 被忽略并回推权威 `tx_status` + `ptt_keyed_by_other`，浏览器看门狗收到即停
  （`PTTManager.cancelWatchdog()`)；键控者掉线时即使还有其他客户端在线也立即强制 RX（防僵尸键控）。
  接管仍然允许：任何客户端 `ptt:true` 即成为新键控者。
- 缓存版本：`ft710_main.js?v=34`、`ptt_manager.js?v=14`、sw `mrrc-v37`。

## [v1.22.0] — 2026-09-30 — Cloud Hub 前置能力（路径前缀 / 令牌传输 / 会话遥测 / PTT 活性闸门）

### ☁️ Cloud Hub 前置能力（实例可被云端入口接入）

- **路径前缀**：`FT710Settings.basePath`/`.url` 成为唯一前缀来源；`index.html` 资源相对化、内联 API/WS 前缀化，
  以及 **TX 编码 Worker 的前缀逃逸修复**（此前症状是 `frames=0`，表现为"按下不发射"，很容易误判成音频问题）。
  守卫：`tests/test_path_prefix.py`（断言规则：文档资源相对、`sw.js` 预缓存绝对）。
- **令牌不再进 URL**（AD-024）：cookie/Bearer 优先，query 形式仅兼容并会告警；URL 会进访问日志与浏览器历史。
- **会话遥测**（AD-023）：`GET /api/session_metrics` + 周期日志，供 Hub 侧容量决策（RX 扇出）用真实数据而非估计。
- **PTT 活性闸门**：`MRRC_REMOTE_SESSION_TX_HEARTBEAT_S`（默认 0 = 关闭；Hub 模式建议 3–5s），与
  `MRRC_PTT_MAX_TX_SECONDS` 构成两条独立防线，用于客户端失联/假死时自动释放 PTT。
- **打包注意**：新增了 Python 模块（遥测）并改动 `server.py`/`config.py`，**落在 PYZ 里 ⇒ 必须重发安装包**，
  不能只发热修；若希望它可热修，需把新模块加进 `packaging/pyinstaller/mrrc_server.spec` 的 `_APP_MODULES`。
- **缓存版本**：`index.html` 各资源 `?v=` 全部 +1、`listen.html` +1、sw `mrrc-v42`（前端有改动，不升缓存号则已装用户看不到变化）。

## [v1.21.0] — 2026-09-25 — iPhone 开机锁屏竞态修复 + 收听页增强（FFT 迹线 / 频率步进 / 公网缓冲）

**修掉 iPhone 开机后仍约 30 秒黑屏的最后一处竞态；收听页补上 FFT 迹线、频率步进与公网抖动缓冲。**

### 📱 iPhone 主控界面锁屏竞态修复

- 修复开机后 wake lock 被麦克风权限框冲掉：开机时 iOS 系统级权限弹窗会遮挡页面并
  释放刚拿到的屏幕锁，而无手势的自动重申请在 iOS 上必被拒（表现为开机 ~30 s 仍黑屏，
  手动点 ☀ 后才正常）。现在权限框结束后立即用残余激活窗口重申请，并新增 window
  `focus` 事件兜底重申请；`WakeLockMgr.enable()` 已持锁时直接返回不再重复申请。

### 🎧 收听页增强（`/listen`）

- **FFT 迹线**：瀑布上方新增频谱曲线（网格 + EMA 平滑 + 琥珀迹线与渐变填充，无频率刻度——
  收听角色本就不能改 span）。
- **频率步进**：◀/▶ 单步、◀◀/▶▶ 五倍，步进钮循环 10 Hz–25 kHz（30 kHz–75 MHz 边界内）。
- **公网抖动缓冲**：RX jitter buffer 由局域网取向的 120/300 ms 加大到 500/250/1500 ms，
  公网链路收听不再卡顿。
- 公网入口后端由 IPv6 字面量改为 DNS 名 `radio.vlsc.net`（AAAA）：nginx 每 300 s 自动
  重解析，家中 IPv6 变化不再断服务（`deploy_listen_proxy.sh` 重跑即生效，已部署）。

## [v1.20.0] — 2026-09-25 — 收听专用界面（独立收听密码）+ iPhone 主控锁屏修复

**给访客开一个「只能听」的入口：可调频率与模式、能听音频看瀑布，但发射与设备设置全部被服务端拒绝；同时修掉 iPhone 用主控界面约 30 秒自动锁屏。**

### 📱 iPhone / iOS 主控界面修复

- 修复 iPhone 主控界面约 30 秒自动锁屏：自动申请 Wake Lock 之前只监听
  `touchstart`/`pointerdown`/`keydown`，而 WebKit 不把这些算作有效用户激活，
  `wakeLock.request()` 被静默拒绝（`/listen` 正常是因为它在「开始收听」的 click 里申请）。
  自动申请增加 `click`/`touchend` 监听（点 ⏻ 开机即触发），请求被拒时用静音媒体兜底，
  `visibilitychange` 与 30 s 周期刷新路径同样补兜底。
- 诊断主屏幕图标（PWA）模式防锁屏失效：WebKit bug 254545 —— 主屏幕 Web App 里
  `wakeLock.request()` 必被拒绝，直到 iOS/iPadOS 18.4 才修复。申请被拒时控制台记录
  具体错误名/原因；iOS <18.4 的主屏幕模式下弹出一次性提示，建议改用 Safari 直接打开
  或升级系统（静音视频兜底在该模式下也不可靠，见 bug 内 2025 年现场报告）。
- 主控界面开机即激活 iOS 音频会话：手机端点 ⏻ 开机时借一次麦克风权限（立即释放，不录音）
  把 iOS Safari 的音频会话切到 play-and-record，RX 不再需要等第一次 PTT 才出声；
  同时提前拿到麦克风权限，首次发射不会再中途弹权限框。仅 iOS 触发，带 10 s 超时防卡死。

### 🎧 Listen-only 模式 `/listen`

- 新增可选环境变量 `MRRC_LISTEN_PASSWORD`（默认空 = 不启用）：用收听密码登录后进入独立的
  `/listen` 收听界面 —— 大频率显示、直接输频/频段快捷键、模式切换、记忆频道调用、S 表、
  频谱瀑布、RX 音频与浏览器端音量。
- **只允许调整频率和模式**：发射（PTT/TUNE/CQ）、录音、设备设置、记忆写入等全部被
  **服务端**拒绝（`/WSradio` 角色门 + `/WSaudioTX`/`/WSatr1000` 对收听 token 直接断开 +
  REST API 只读），不依赖前端隐藏按钮。
- 收听密码与操作员密码互不影响；两密码相同时按操作员（全控）处理。
- 公网入口：`https://www.vlsc.net/mrrc_modern/listen` —— www 主机 nginx 反代到电台服务器
  （DNS 名 `radio.vlsc.net` 走 AAAA/IPv6，无 SSH 隧道），由 `deploy_listen_proxy.sh` 幂等部署；
  nginx 每 300s 自动重解析，家中 IPv6 变化不再影响服务。
- **iPhone/iOS 支持**：点击「开始收听」激活音频；iOS 上借一次麦克风权限激活扬声器输出
  （不录音）；Wake Lock 防止收听中自动锁屏断音；页脚显示在线人数；
  单屏紧凑布局，记忆频道 3×2 网格一键直达。

## [v1.19.0] — 2026-09-23 — ATR-1000 驻波超阈值自动调谐 + QRP 学习（对齐兄弟项目 mrrc V5.8.0/V5.8.5）

**大驻波天线上发射时，天调会自己动手了。** 之前只有手动 TUNE 按钮；现在操作者不必停下正在进行的 QSO。

### ⚡ 驻波超阈值自动完整调谐

- 发射中（**实测功率 ≥5 W**）SWR 严格 >2.0 持续 ≥1.5 s → 自动向 ATR-1000 发一次完整调谐（`mode=2`）；
  30 s 冷却；同一频点连续 3 次无改善则放弃，直到频率变化或 SWR 回落到阈值以下。
- **绝不自行键控电台**：守卫只发天调帧，除操作者已在发射外不做任何动作（模块内不存在 CAT/PTT 引用，
  有源码护栏测试钉住）。
- 调谐完成后比对：**SWR 改善 ≥0.02 且终值 ≤1.8** → 把继电器值写回学习库（下次回该频点直接可用）；
  无改善**不回滚**（回滚到已知差的匹配比调谐结果更糟）。
- 前端复用既有 toast 通道：触发时「ATR: SWR x.x 自动调谐中…」，结束报成功/无改善/超时/已放弃/中断；
  期间 TUNE 按钮显示 `···` 并禁点，与手动 TUNE 互斥。

### 🎯 学习门限改为实测功率（QRP 友好）

- 学习入口由「服务端知道 TX」改为「**实测功率 ≥3 W**」（旧门限 5 W）—— 用**面板直发 PTT 或外部软件发射**
  也会学习；idle 漏读约 1–2 W 不会误学。

### 🔧 其他

- 服务端：自动调谐事件转发到 `/WSatr1000`；手动 TUNE 增加「天调正在调谐」前置检查（关掉 `tx_status`
  轮询 ≤500 ms 滞后的竞态窗口）。
- 前端 `atr1000.js` 缓存版本 +1（`?v=2`）。
- 测试 1299 → 1330（+31）；SDD §9.8 新增第 4 条联动行为、第 15 章补不键控边界、版本历史 V2.57。

## [v1.18.1] — 2026-09-18 — macOS 装机两处致命修复：「已损坏」与 RX 无声

**这是一个应当升级的补丁版本。** v1.18.0 的 macOS 包有两个只在**安装后**才暴露的问题：应用报
**「已损坏，无法打开」**（右键打开也绕不过去），以及装好之后**远程接收完全没声音**。
两者都不是电台或配置问题，而是**打包层面的缺陷**，本版修掉并加了防回归门禁。

### Installers / macOS

- **签名从来没成功过**：`Contents/_CodeSignature` 始终缺失，`codesign --verify` 报
  `code has no resources but signature indicates they must be present`。根因是 codesign 会把
  `Contents/MacOS`、`Contents/Frameworks` 下的**数据文件与目录**当成"必须已签名的嵌套代码"，从而拒绝签整个 bundle；
  而构建脚本把这次失败写成了**警告**（`non-fatal`），于是坏签名一路发出去 —— **v1.17.0 的 DMG 实测同样如此**。
  现在数据树放在 `Contents/Resources/`（资源位置会被封存而非被当作代码检查），只保留
  `Frameworks -> Resources` 与 `MacOS/_internal -> ../Resources` 两条符号链接；**签名/校验失败即中止构建**，
  `spctl` 报 `damaged` 也中止（对 ad-hoc 包，`rejected（无 Developer ID）`是正常结果 —— 右键打开即可）。
- **音频输入权限缺失 → RX 静音**：打包的 `Info.plist` 没有任何权限说明键，系统日志原文
  `tccd: Refusing authorization request for service kTCCServiceMicrophone … without NSMicrophoneUsageDescription key`。
  macOS 把**音频输入**（电台 USB CODEC）归入麦克风权限类，缺键时 **CoreAudio 照常让捕获流打开成功、却把缓冲填零** ——
  日志里只有 `peak=0.0%` 和"检查电台 AF 增益"，最难察觉的一类故障。现在 `Info.plist` 带
  `NSMicrophoneUsageDescription`（构建期断言，缺键即中止），近静默警告也会在打包版 macOS 上直接指向
  `系统设置 → 隐私与安全性 → 麦克风`。
- **首次启动需要你点一次「允许」**：旧包连询问都不会弹，所以**必须换新包**。ad-hoc 签名下授权绑定当次构建，
  今后每次升级都会重新询问（要免除需 Developer ID 签名）。
- **两个启动器**新增 `runtime_path()`（先 `app_dir()`，再回退 `_internal/`），使上述运行时文件可以住在资源树里。
  Windows 包同步重建（启动器改动跨平台共享）。

### Fixed

### Fixed — macOS 签名（发布阻断级）

- **打包版 macOS 应用签名实际从未成功**：`Contents/_CodeSignature` 缺失，Gatekeeper 因此对下载到的应用报
  **「已损坏，无法打开」**（该提示**不能**用右键打开绕过）。**v1.17.0 的 DMG 实测同样如此**，即这不是本版引入，
  而是长期存在、随每次发布发出的缺陷。根因是 codesign 会把 `Contents/MacOS`/`Frameworks` 下的**数据文件与目录**
  当嵌套代码，从而拒绝签署整个 bundle，而 `build.sh` 把这次失败写成了警告。
- **已定位可用布局**：数据树放 `Contents/Resources/`，仅保留 `Frameworks -> Resources` 与
  `MacOS/_internal -> ../Resources` 两个符号链接；该布局下签名通过、`spctl` 只报"无 Developer ID"（可右键打开）、
  冻结服务实跑正常。**剩余一步**：启动器对 `macos/`、`version.txt`、`mem_channels.json`、`vendor/`
  需回退到 `_internal/` 查找，之后重建 DMG。
- **build.sh 已加硬门禁**：签名/校验失败或 `spctl` 报 damaged 即 `exit 1`（此前是静默警告）。
- **用户侧立刻解封**（v1.17.0/v1.18.0 均适用）：`sudo xattr -dr com.apple.quarantine "/Applications/MRRC Modern.app"`。

### Fixed — macOS 装机后 RX 无声（音频输入权限缺失）

- **症状**：本地装好应用后，网页里"打开远程接收"**完全没声音**。日志里 RX 捕获流**打开成功**（`RX audio started: [3] USB Audio Device … 44100Hz`），
  却报 `peak=0.0%`，并提示"检查电台 AF 增益 / USB 连接"——把人引向电台，而电台是好的。
- **根因（系统日志原话）**：`tccd: Refusing authorization request for service kTCCServiceMicrophone … without NSMicrophoneUsageDescription key`。
  打包的 `Info.plist` **没有任何权限说明键**。macOS 的"麦克风"权限管理的正是**音频输入**（电台 USB CODEC 在系统里就是输入设备）；
  缺键时 CoreAudio **照常允许打开流、但把缓冲填零** —— 不报错、只是静音，所以最难察觉。
- **修复**：`packaging/macos/Info.plist` 加 `NSMicrophoneUsageDescription`；`build.sh` 加断言（缺键即 `exit 1`，防止回归）；
  `server.py` 的近静默警告在打包版 macOS 上追加提示"请在 系统设置 → 隐私与安全性 → 麦克风 中允许 MRRC Modern"。
- **需要用户动作**：首次启动会弹一次权限询问，**必须点"允许"**（旧版连询问都不会弹，所以必须换新包）；
  ad-hoc 签名下授权绑定当次构建的 cdhash，**今后每次升级都会重新询问**（要免除需 Developer ID 签名）。

## [v1.18.0] — 2026-09-17 — 支持链路（诊断包 + 自动分诊 + 更新检查）

**一条链：开发发版 → 问题诊断 → AI 分析 → 回复解决。** 本版把这条链从"人工来回追问"做成产品能力：
用户点三下拿到脱敏诊断包，维护者侧自动分诊把日志现象对到代码位置并发布结论，客户端只读检查新版本。支持链路第 4 期（热修通道）与第 3 期的下载/安装半片仍在路上。

### New — 「🐞 遇到问题」

- **菜单新增「🐞 遇到问题」**（新标签页打开，不打断当前电台连接）：写下现象 → **生成诊断包** →
  **上传给维护者**（拿到一个编号），或 **只保存到本地**（脱网机器/树莓派走这条路）。
  包由**服务端**生成：日志、脱敏配置、环境/电台/音频状态快照、浏览器侧上下文，
  以及一份 `diagnostics/summary.txt` 自动体检结论（先看它）。
- **永不入包**：登录密码、证书私钥、任何令牌、录音、记忆频道、天调学习值 —— 按 env 键白名单裁剪 +
  值替换，替换次数写进 `manifest.json`。
- **服务端终于有日志文件**：`MRRC_LOG_DIR` 下的轮转 `server.log`（2 MB × 2）覆盖所有启动方式；
  启动器另写 `server-stdout.log`（只在"日志系统起来之前就死了"这段窗口写文件，之后仅排空管道）。
  桌面版路径在用户数据目录（Windows `%LOCALAPPDATA%\MRRC-Modern\logs`，macOS
  `~/Library/Application Support/MRRC-Modern/logs`）。
- **专属接收端**：同机独立实例（systemd `support-receiver-modern`，端口 8098，存储
  `/var/www/support-modern`，nginx `/mrrc_modern/support/`），`./deploy_support_receiver.sh` 幂等部署。
- **`version.txt`** 随三平台产物一起打包（macOS `Contents/MacOS`、Windows 安装目录、
  rpi64 `/opt/mrrc_modern`；旧镜像的 `VERSION` 仍被识别），诊断包 manifest 与后续一键升级都读它。

### Documentation

- SDD：**AD-021**、§5 **NFR-068**（用户数据仅在脱敏且由操作员发起的包中离开本机）、§10 `SupportService`、
  §12.5.1（如何部署接收端 / 如何读包）、§12.6 日志与产物清单、§13 **R13**（脱敏尽力而为 + 接收端
  create/PUT 设计上不鉴权）、版本表 V2.51；SDD 落地页与产品页同步到 V2.51。
- 操作指南新增 §6「遇到问题怎么报（诊断包）」；菜单编号图补画「🐞 遇到问题」一行（仍为 40–52 编号体系），
  并修正菜单表此前的三处不一致（缺 `连接设置…`/`录音` 两行、44 号标成了 Logout）。
- `docs/PROJECT_MAP.md`、`README.md`、`AGENTS.md`（测试数由陈旧的 1055/53 修正为实测值）、
  `tests/README.md`、`constraints.json`（新增隐私守卫 `support-bundle-privacy`）、
  发布 skill 与三个打包手册（产物抽查须含 `version.txt`）。

### New — 自动分诊与答复页（支持链路第 2 期）

- **维护者侧 autopilot**：`dev_tools/support_autopilot.py` 每 10 分钟轮询接收端，取包解包、组装摘要，
  交给 `pi`（只读工具、仓库为工作目录）按固定 JSON 契约产出结论。默认**只出草稿**
  （`dist/support_answers/`），`--publish` 才更新答复页；`need_more_info` **不发布**。
- **答复页**：`website/answers/index.html` 由结论卡生成（可搜编号/关键词、`#编号` 直达），
  公开页对**邮箱/手机号/设备路径/串口/内网地址/本机与临时路径**做过滤。
- 运维命令：`--inspect <编号>`（不调模型的预检）、`--status`、`--force <编号>`、`--install-cron`。
- **答复页上线方式**：docroot 属 `www-data`，所以发布是两步（传到家目录 → `sudo install -o www-data`）。
  直接 rsync 会被拒绝，**且在文件未变化时返回 0** —— 这一点差点让"发布已通"的错误结论通过，已用带标记的真实文件验证过。

### New — 更新通道（支持链路第 3 期 slice 1：只读检查）

- **生成式清单**：`dev_tools/make_latest_json.py` 从**真实产物**算出 size/SHA-256 生成
  `website/downloads/latest.json`；installer 版本必须等于 CHANGELOG 顶版本、`previous` 必须更旧，
  缺任一条件**拒绝生成**（并用与客户端同一套 `parse_manifest` 复验）。
- **客户端只读检查**：`GET /api/update/check`（需登录）返回 `{available, current, latest, url, sha256, size, …}`；
  清单拉取失败只返回原因，不会 500。
- **成功判据（为 slice 2 定死）**：`state.json.lastResult.status == "ok"` 只能由**新版本启动时**写下；
  `installing` 明确不等于成功（测试直接断言旧版本无法宣称胜利）。
- **为何分两片**：下载/安装会修改运行中的机器，半成品升级器比没有升级器更糟；slice 2（下载 → SHA 校验 →
  发射/录音中拒绝 423 → 交接 → 自证）单独一轮交付。

### Verification

- 套件 **1260 项全绿**（基线 1103：第 1 期 +83、第 2 期 +40、第 3 期 slice 1 +34）。
- `release_check.py`：**29 ok / 0 failing**（含全部图与生成副本规则）。
- 第 3 期 slice 1 的清单生成器与客户端共用同一套 `parse_manifest` 校验，因此发布一个客户端不接受的清单在测试里就会被拦住。
- **第 2 期真机冒烟**：合成诊断包 → 接收端 → `--inspect`（摘要正确命中 3 条录音证据）→ 真调模型
  **4m12s** 跑完并出草稿卡，结论引用了 `server.py:_rec_enqueue`（`REC_QUEUE_MAX=200`）与
  `recorder.py:383` 的补静音逻辑；合成包与其接收端副本事后已删除。冒烟抓到 3 个 mock 测不出的缺陷
  （提示词字段名带空格、`pi` 继承 stdin 等 EOF、无预算探查导致超时）与 2 个展示缺陷（标题取到 markdown 头、
  `/var/folders` 临时路径进入公开页），均已修并有负例测试。
- **接收端已上线并端到端验收**：真机上传 → 清单可见（`product=mrrc_modern`）→ 下载 SHA-256 与本地一致
  （本地 `e31fba81…` == 远端）；本地/公网 `/api/list` 无口令均为 401；验收用的测试包已从接收端删除，清单回到空。
- **规格 §13 本地验收**（自动化，含负例数据）：包内 `logs/server.log` 非空且 `summary.txt` 含
  `启动次数：1 次`；`LEAK-CHECK`（密码）、`PRIVATE-KEY-MARKER`（私钥）、`QSO-AUDIO`（录音）三者
  **在 zip 字节流中均无命中**，记忆频道/天调文件不在清单里；无网络路径下包完整落在磁盘
  （2602 B / 7 个文件 / 脱敏 2 处）。

### Platform Status

- **macOS**：`MRRC-Modern-v1.18.0-arm64.dmg` — **55,639,405 bytes，SHA-256 `799efeb9…`**（重新构建：修复了①长期存在的签名失败、②**音频输入权限缺失导致 RX 无声**；签名 `valid on disk`、冻结服务实跑正常）
- **Windows**：`MRRC-Modern-v1.18.0-Windows-x64-Setup.exe` — 45,990,451 bytes，SHA-256 `938384ad…`（VM 内 1261 项测试绿、三个 PyInstaller 目标 + Inno Setup 编译成功；包内 FTDI DLL、`static/support.html`、`cq.wav`、`version.txt=1.18.0` 均在位；服务器侧 SHA 与本地一致）。
- **rpi64**：**未重建** —— 外部构建卷（`/Volumes/MRRCBuild`）在构建中途消失，脚本要求 ≥20 GB 而根盘只剩 3.8 GB；命令已备（见验证边界）。
- **更新通道已上线**：`https://www.vlsc.net/mrrc_modern/downloads/latest.json`（`latest=1.18.0`，installer size/SHA 与产物一致，`previous=1.17.0`），线上文件与本地逐字节一致；1.17.0 客户端检查即得 `available: true`。

### Verification Boundary

- **rpi64 镜像未重建**（外部卷消失）：树莓派实机验收仍待执行。
- **端到端升级未验证**：slice 2（下载 → 校验 → 发射门禁 → 安装 → 自证）尚未实现，因此 `latest.json` 目前只支撑只读检查。
- **三个安装包与本版镜像未重建**：本次只到源码与网站，因此「从已安装的桌面版点一次生成/上传」、
  树莓派实机、以及 Windows 真机路径尚未执行（`version.txt` 的写入代码已就位并有源码级测试守护）。
- 答复页**首次上线需一次站点部署**（autopilot 发布时只 rsync 该页；全站部署仍是交互式的）；cron 连续运行与真实用户包的结论质量待观察（第 2 期的质量结论目前只来自一个合成包）。
- 脱敏是**尽力而为**且被明确记录为风险（§13 R13）：白名单 + 值替换 + 负例测试，但不断言"绝无遗漏"。
- 接收端 `api/create` 与 `api/<id>/bundle` **设计上不鉴权**（上传端无法持有服务器密钥），
  靠限速、不可猜 ID、清单 Basic 鉴权与人工删除兜底。

## [v1.17.0] — 2026-09-13 — 一键 CQ 按键（服务端一次性自动化发射）

### New — CQ 键

- **底部 PTT 区新增 CQ 键**：单击即由**服务端**按下 PTT、播送内置 CQ 录音、播完自动松开；
  按钮转为绿色 **STOP**，再点一次立即中止（不排空尾音，直接松载波）。发射期间按钮显示播放进度，
  所有已连接客户端（浏览器 / iOS / Android）看到同一个 `cqState`。
- **音频从磁盘直接进声卡**：整段录音不走网络，网络抖动与丢包不影响发出去的内容；
  只在设备队列低于 4 帧时投喂下一帧（20 ms/帧），因此呼叫本身**不会**制造 `queue_drops`。
- **替换录音**：`MRRC_CQ_FILE=/path/to/cq.wav`（任意 16-bit WAV，单/双声道、任意采样率，
  启动时归一化为 48 kHz 单声道，上限 30 秒）。默认资产 `static/audio/cq.wav`（≈6.1 秒）。
  文件缺失/损坏/超长时启动日志打印 `CQ key disabled: <原因>`，按键失效但**绝不静默**。
- **每次发射都有明确终点**：播完即止；任何外部松键（`MRRC_PTT_MAX_TX_SECONDS` 看门狗、TUNE、
  另一端松 PTT）都会被识别为 `aborted/unkeyed` 并立即终止。

### Safety — CQ 与既有 PTT 链路的互锁

- 一次呼叫**只有一个音频来源**：CQ 进行中浏览器麦克风帧被丢弃（日志 `mic_drops`），
  PTT 与 TUNE 的请求被服务端拒绝并给出可操作提示。
- **发起端断开即中止**（`client_gone`）：不会留下"别人的载波"；最后一个控制端断开、
  服务端退出同样强制结束。
- 未验证机型（TX 门禁）下 CQ 与 PTT 一样被拒绝，且**先报门禁原因**再考虑资产是否可用。
- 新增 `tests/test_cq_player.py` + `tests/test_cq_server.py`（45 项）：资产解析/长度上限/损坏文件、
  键控→投喂→排空→松键全链路、背压、中止语义、麦克风互斥、断线中止、`cqState` 广播、
  前端契约（按钮/渲染/门禁禁用）与**真实 player + 真实回调 + 真实打包资产**的端到端用例。

### Fixed

- **启动崩溃（本次实现期发现）**：CQ 资产就绪日志对帧数误用 `len()`，在资产有效时反而让
  `Application startup failed`（单元测试全绿也发现不了，真机启动才暴露）。已改为 `frames`/`duration_s`
  属性并补回归测试。
- **门禁提示顺序**：TX 门禁检查原先排在资产检查之后，未验证机型会看到"资产未加载"而非门禁说明。
- `config._env_int/_env_float`：环境变量写错时回退默认值并打印警告，不再让服务**起不来**。
- 界面编号图与 CSS 不一致（底部 TUNE/REC 画成上下叠放，实际是横排）：本次随 CQ 键一并重绘，
  菜单编号顺延 40–52；操作指南中仍是"浏览器 lame.js 128 kbps"的旧 REC 行也已更正为服务端录音。

### Docs

- SDD：**AD-020**（服务端一次性自动化发射的选型对比与后果）、§9.2 `cqState` 协议行、
  §15 第 8 层防线（唯一自动化发射源）、§12 运维流程（含"如何替换 CQ 录音"）、
  版本表 V2.49；12 张设计图版本戳同步，`audio-chains` 与 `ptt-safety` 补画 CQ。
- README / AGENTS / 操作指南 / tests/README（1103 项、55 模块）与网站指南页（中英）同步。

### Platform Status

- **macOS**：`MRRC-Modern-v1.17.0-arm64.dmg` — 56,298,417 bytes，SHA-256 `5bbb363d6db36d354b4570dfcf2c1d1cadd10dd6aa27bb562e7418475603f270`。
- **Windows**：`MRRC-Modern-v1.17.0-Windows-x64-Setup.exe` — 45,970,364 bytes，SHA-256 `f378ab6d1a7ca6d8b93a928376ed3e69429b3d8fd45f1a52d0fa943fee2b371d`。
- **树莓派 rpi64**：`MRRC-Modern-v1.17.0-rpi64.img.xz` — 551,282,340 bytes，SHA-256 `a56e5658e200d2c8fa0eac147299b8533757934009b776f3f2340cb55944dc1b`。

### Upgrade Notes

- 依赖无变化；覆盖安装即可。**静态资源缓存版本已 bump**（`ft710_main.js?v=30`、`ft710_ui.js?v=32`、
  `ft710.css?v=25`、Service Worker `mrrc-v33`），因此旧安装不会继续使用没有 CQ 逻辑的缓存脚本。
- 首次使用前建议按操作指南「一键 CQ 呼叫」一节核对：真机点 CQ → 起载波、播放、自动解除。

### Verification Boundary

- 本版 CQ 功能的具体验证记录见 `SDD/14-version-history.md` V2.49 条目；真机（电台 + 监听手段）
  的端到端验收在发布后由现场执行，结果回填该条目。

## [v1.16.0] — 2026-09-13 — Yaesu SDR 机型族（FTDX10 / FTDX101D / FTDX101MP / FTX-1F）+ 发布工程化

### New — Yaesu SDR 机型族（实验性，仅接收）

- **四款新机型**：`MRRC_RADIO_MODEL=ftdx10 | ftdx101d | ftdx101mp | ftx1`。与 FT-710 同族的
  八重洲 ASCII-CAT，但**每一处差异都由 profile 表驱动**（`backends/yaesu/yaesu_profiles.py`）：
  模式寄存器与**独立的 CAT 字符表**（FTX-1 的 `H`/`I` 是 C4FM 码，不是十六进制）、滤波槽位、
  频段、衰减/前置步进、功率格式（`PC1`/`PC2`/auto；FTX-1 自动识别 Field 头与 SPA-1 形态）、
  S 表曲线（取自 Hamlib `newcat.c` / `ftdx101.h` / `ftx1.h`，逐项标注溯源）。
- **传输层是移植而非新写**：`cat_core.py` 沿用 FT-710 已验证的 `;` 帧、AI 帧前缀过滤、写-only set、
  PTT/TUNE 优先级抢占、ENXIO 与瞬时错误分类、重连，并按 profile 参数化；`backends/ft710/` **零改动**（AD-018）。
- **默认只收不发**：四款均为 `verified=False`，PTT/TUNE 被服务端拒绝并回给可操作原因；在真机核对 `ID;` 后
  设 `MRRC_ALLOW_UNVERIFIED_TX=1` 解开（与三款 Icom 预览机型同一门禁）。
- **没有真机频谱数据源**（这些机型不输出 FT4222/CI-V 波形）：UI 继续用既有的 S 表合成频谱，不伪造瀑布数据。
- 测试 926 → **1055**（机型注册、profile 表、CAT 字符表、TX 门禁、抽象面守卫等）。

### New — 发布工程化

- `release-artifacts.json`（产物登记表）+ `harness/release_check.py`（离线版本一致性；`--online` 校验线上页面/下载/字节数，
  `--deep` 下载比对 SHA-256），并由 `tests/test_release_artifacts.py` 在套件内强制执行 —— 文档版本号漂移会让套件直接失败
  （v1.13.0「文档落后一整轮」教训的工具化）。
- `docs/PROJECT_MAP.md`：改什么该同步哪些文档的单一入口。
- 部署 `prune`：`sdd/`、`images/` 中已从仓库删除的页面不再永久残留在线上；`downloads/` 与 `videos/` 仍归服务器管理。

### Docs

- 网站落地页补齐 v1.15.0 的功能内容：服务端 QSO 录音功能卡、IC-705 / IC-7610 / IC-7760 预览机型、
  技术栈 `lameenc`、测试指标修正；指南 intro 由 v1.11.x 升到当前版本，并新增预览机型与 TX 门禁说明、
  以及「装好双击没反应」的 FAQ（`launcher.log`）。
- SDD 手写落地页（`sdd.html` / `zh/sdd.html`）同步 SDD 版本；设计图校对（V2.47）。

### Platform Status

- **macOS**：`MRRC-Modern-v1.16.0-arm64.dmg` — 56,001,051 bytes，SHA-256 `a3b35f4843fc178306e67fc8e2bd732dd05bfecff6bea9a3c3d1b1f508cdfe38`。
- **Windows**：`MRRC-Modern-v1.16.0-Windows-x64-Setup.exe` — 45,532,589 bytes，SHA-256 `e453446bfc82072be703279c69edc8c34cc40ff99841e3a0239dc83fc97ceae4`。
- **树莓派 rpi64**：`MRRC-Modern-v1.16.0-rpi64.img.xz` — 543,966,776 bytes，SHA-256 `c8f3c3fd2e0f9dd050d998c8351a9cba0999f21e6994e4b9fe2caea09fd8dcb8`。

### Upgrade Notes

- 依赖无变化（沿用 v1.15.0 的 `lameenc`）；覆盖安装或 `pip install -r requirements.txt` 后重启即可。
- 新机型要发信必须显式设 `MRRC_ALLOW_UNVERIFIED_TX=1`（默认拒绝），并先在真机核对身份与 CAT 行为。

## [v1.15.0] — 2026-09-12 — 服务端 QSO 录音 + 录音面板（修复回放颤抖）

### New — 录音改在服务端进行

- **服务端录制**：RX 取声卡的**设备域 PCM**（44.1 kHz FT-710 / 48 kHz Icom），TX 取服务端
  已解码的**麦克风 PCM**（48 kHz），落在**一条单调时钟轴**上 —— 用时间戳定位、50 ms 连续性
  容差吸收调度抖动、真实停顿补静音；发射期间不录 RX（避免自监听重复）。
- **增量 MP3（`lameenc`）**：每个 20 ms 块立即编码并 `flush()` 落盘 —— 内存恒定（编码器
  实测约 1900 倍实时），**进程崩溃/断电时磁盘上仍有可播放的前缀**。16 kHz 单声道、
  默认 64 kbps（≈28.8 MB/小时）。
- **「录音 Recordings」面板**（☰ 菜单）：列表含频率/日期/时长/大小与总占用、**内嵌播放器
  （可拖动 seek，服务端响应 Range 请求）**、下载、删除（正在录制的那份返回 409 且按钮禁用）。
  REC 按钮显示**服务端会话状态**，所有客户端一致；**电台 CAT 断线时依然可录**（此时文件名
  频率段为 `00000kHz`，与兄弟项目 `mrrc` 一致）。
- 文件命名 `<频率>kHz_<日期>_<时间>.mp3`，存放于 `MRRC_RECORDINGS_DIR`；索引
  `recordings.json` 与目录合并，**用户自己放进目录的 mp3 也会出现在列表里**。
- 新增环境变量：`MRRC_RECORDINGS_DIR`、`MRRC_RECORDINGS_BITRATE`（64）、
  `MRRC_RECORDINGS_MAX_SESSION_MIN`（240；0 = 不限）。
- **移除浏览器录音器与 `lame.js`（530 KB）** —— 编码只发生在服务端一次。

### Fixed

- **装好却完全打不开（启动器崩溃且无任何提示）**：启动器按 UTF-8 严格读取用户可编辑的
  `mrrc_modern.env`，被 ANSI/GBK 编辑器保存过的文件（模板的 `—` 变成 `e2 80 3f`）会让它抛
  `UnicodeDecodeError` 并立刻退出，控制台一闪而过 —— 现场（Win11 VM）只能报「装了运行不起来」。
  现在 `macos/first_run.py: read_env_text` 按 BOM → UTF-8 → 本地代码页(cp936) → latin-1 兜底解码，
  `update_env_file` 回写时统一为 UTF-8（下次启动即自愈）；两个启动器都加了 `guarded_main()` +
  `report_fatal()`：失败会写 `<用户数据目录>/launcher.log` 并弹消息框，不再静默消失。
- **树莓派首启可能直接失败（同类编码坑）**：`/boot/firmware/mrrc.env` 预置文件是操作者在**自己 PC 上**
  写好拷进 SD 卡的，用 ANSI/GBK 编辑器保存即非 UTF-8 字节，而 `linux/first_run.py` 与
  `firstboot_wrapper.py` 都以 UTF-8 严格读取 —— 会抛 `UnicodeDecodeError` 让 `mrrc-firstboot.service`
  在**第一次上电**就失败。现在两者共用 `read_env_text()`（BOM → UTF-8 → cp936 → latin-1 兜底），
  预置文件被规范化写成 UTF-8；+7 项回归测试。
- **同一进程内第二次录音全静音**：MP3 writer 任务是**每会话一次性**的（它在 MP3 收尾后返回，
  这正是关停时能 `await` 到它的原因），但原先**只在进程启动时创建一次**。因此首次 REC/STOP 之后
  任务已结束、无人消费队列 → 200 块积压瞬间灌满、后续每次录音的音频**全部被丢弃**，`stop()`
  再按时间轴补出静音 —— 得到一个长度正确、内容 100% 静音的 MP3（现场 22:26 报告
  "Recording dropped 950 block(s) so far"）。现在 `_ensure_rec_writer()` 在每次 `add_audio`、
  stop 入队与每次 REC 时幂等重建 writer（并在发现 writer 已死时告警），队列满时改为丢弃最旧块
  以腾出位置给 stop 哨兵（而不是在事件循环里同步 stop）。3 个新测试（含启动器修复，本轮发布共 919 项）。
- **回放"颤抖/哆嗦"（录音根本问题）**：旧浏览器录音器把到达的帧**无时间戳顺序拼接**，
  网络抖动与播放端 jitter buffer 的补帧被永久写进文件。服务端录制从结构上消除了这一类故障。
- **按 REC 导致 WebSocket 1006 重连循环**：单条命令的异常会拆掉整个控制通道（接收循环用了
  一个 `except` 包住整圈）。现在每条消息独立隔离、失败回一条 `error` 消息并保留通道；
  缺编码器或目录不可写会给出**可操作**的错误（含 `sys.executable` 与确切 pip 命令），
  启动日志也会打印 `Recording ready: <dir>` 或明确原因。
- **录音文件 100% 静音**：写入端原用共享默认线程池，CAT 重连风暴时被串口/音频占满，
  writer 抢不到线程 → 队列灌满、所有音频被丢弃。现在录音**自备单线程池**；丢弃计数改为
  **每会话**并在 REC 提示与面板行显示（`⚠ 丢失 N 块`）。
- **CAT 掉线后恢复要 62 秒**：watchdog 重连后跑的 24 条全量状态同步会占住串口锁约 62 秒
  （实测 17:10:23→17:11:25，期间日志空白、用户命令排队）。这些字段全部由轮询分层在数秒内
  覆盖，现在重连只恢复连接标志并重跑频谱初始化；未读字段保留上次已知值。
- **日志噪声**：重连尝试首次 INFO、后续 DEBUG；掉线超 15 秒只发一条带硬件提示的 WARNING；
  `connect()` 失败仅首次打印可用端口列表；ENXIO（macOS "Device not configured"）明确提示
  "USB 串口桥重枚举，检查线缆/供电/勿用无源 HUB"；2026-08-15 的 `serial_connected` 诊断降为 DEBUG。

### Upgrade Notes

- **必须同步依赖**（新增 `lameenc`）：`venv/bin/pip install -r requirements.txt` 后重启。
  缺少时启动日志会明确告警，REC 会拒绝并给出命令，**不影响 CAT/音频/频谱**。
- 已烧录的树莓派镜像不含该依赖：设备上执行 `venv/bin/pip install lameenc && sudo systemctl restart mrrc-modern`。
- 录音目录**默认不自动清理**（可在面板看到总占用）；单次录音超过 240 分钟会自动停止（只停，不删）。

### Platform Status

- **macOS v1.15.0 已发布**（DMG 55,976,374 bytes，SHA-256 `d66cb2adff34a5f0a4d85c64d20d97d448eed7eb278a58acffdb4852aa55099e`）。
- **Windows v1.15.0 已发布**（Setup.exe 45,494,587 bytes，SHA-256 `74d04b84ab7b3d0b85314efff304fccb1494f60d95f07c24c0758bee6f13ee0c`）：打包宿主恢复后
  从同一 commit 重建（919 项测试 + 3 个 PyInstaller 目标 + Inno Setup 全部通过），并且**按字节码
  校验**包内确实含本次修复（`MRRC-Modern-Server.exe` 的 `server` 脚本条目含 `_ensure_rec_writer`；
  `strings`/grep 看不见压缩的 PYZ，不能作为证据）。
- **树莓派 rpi64 镜像 v1.15.0 已发布**（`MRRC-Modern-v1.15.0-rpi64.img.xz`，546,128,812 bytes，
  SHA-256 `c9936a3befb780c17133851330d901d43885c181eb86d68e9eb903f1ee3a0773`）：本机 Docker Desktop
  原生 aarch64 重建，**镜像内首次自带 `lameenc` aarch64**（v1.14.3 早于录音功能，完全没有服务端录音），
  并含 Linux 首启 env 容错修复。`verify-image.sh` + `debugfs` 包内抽查（VERSION=1.15.0、
  `_ensure_rec_writer`、`read_env_text`、`lameenc.cpython-311-aarch64-linux-gnu.so`）通过。
- **产物来源**：Windows/macOS 安装包由 919 项测试的树构建；树莓派镜像由最终 926 项测试的树构建
  （+7 为 Linux 首启 env 容错测试；该修复只影响 `linux/`，不在 Windows/macOS 包的运行路径内）。

### Verification Boundary

- 已在真机（FT-710 + macOS）验证：录制可回放、有声音、CAT 掉线后恢复不再有 62 秒空窗。
- **未验证**：长时间连续录制（>8 h）、树莓派 SD 卡上的长时间录制；Windows 真机上的 **TX 音频**
  （KVM 等时 OUT 限制，见 `windows-installer` gotcha 4）仍需物理机验收。

## [v1.14.3] — 2026-09-12 — 树莓派镜像重建（含 v1.14.2 全部修复）

### Raspberry Pi

- **rpi64 镜像重建**：`MRRC-Modern-v1.14.3-rpi64.img.xz`（588,677,000 bytes，
  SHA-256 `2894c895685c72d27e6c97d997d51cf2835ddb018e813375c15950da733a2509`）
  自 `main`（含 v1.14.2 全部修复：IC-7300 波特率联动、音频重复恢复、
  S 表闪烁哨兵）重建，并包含 v1.14.1 的电台设置面板与 RX 录音质量修复。
  构建/验证/发布流程见 `pi_pack.md`（本机 Docker Desktop 原生 aarch64，
  约 8 分钟）。

## [v1.14.2] — 2026-09-10 — IC-7300 baud linkage + audio duplicate recovery

### Fixed

- **IC-7300 频谱不工作（S-meter 合成回退）**：连接设置保存与首启探测现在自动按型号
  对齐 `MRRC_BAUD_RATE`（IC-7300/MK2 = 115200；FT-710 = 38400）。旧安装模板预填的
  38400 曾静默覆盖型号默认值并饿死 CI-V 频谱数据流（日志特征：
  `CI-V scope stream stalled` → S-meter fallback）；安装模板 `MRRC_BAUD_RATE`
  改为留空（按型号自动）。电台菜单 CI-V 波特率请保持 Auto（或与服务器一致）。
- **RX/TX 音频 -9999 打不开（每次 PTT 重复 6 次失败后放弃）**：设备名匹配改为
  收集全部 host-API 重复条目并优先非 WDM-KS（同名声卡在 MME/WASAPI 下可正常
  打开，WDM-KS 独占模式在部分 Windows 机器上 -9999）；-9999 重试改用排除列表
  轮换候选，WDM-KS 锁定的配置名会回退到同硬件的 MME 条目。设备选择日志现在
  附带 host API 与其余候选。
- 无 CAT/PTT/协议变更；电台侧验收（IC-7300 频谱 @115200、现场机音频恢复）
  留待操作员检查。
- **IC-7300 S 表闪烁跳跃**：IC-7300 的 CI-V 频谱段不带 S 表字节，`ScopeHandler`
  初始值 0（合法的 S0）被 `_on_scope_frame` 的 `>= 0` 门槛当成真实值，每个
  频谱帧（~30 fps）把 `radio.s_meter` 强推回 0，与 10 Hz CAT 轮询的真实读数
  交替打架 → UI S 表疯狂闪烁。无数据哨兵改为 -1（`>= 0` 门槛自动跳过；
  FT-710 逐帧真实值与合成回退路径不变）。

## [v1.14.1] — 2026-09-09 — Radio settings panel with RF power slider (web UI)

### Web UI

- **Radio Settings panel**: the ☰ menu "Settings" action now opens a
  "Radio Settings" modal instead of scrolling to the hidden DSP sliders
  block. It exposes an **RF PWR slider (5–100)** — FT-710 = watts (`PC`),
  IC-7300 = percent (CI-V level 0x0A, pct↔raw) — reusing the existing
  `rf_power` server route (no server changes). `input` updates the readout
  only; `change` (release) sends the command so a drag cannot flood the
  serial port, and the poll echo does not fight an in-flight drag.
- Panel and Memory Manager are DOM-built (`createElement`/`textContent`,
  no `innerHTML`); the two scope-selector clears use `replaceChildren()` —
  memory-channel labels come from external JSON, so this also closes an
  injection vector.
- Cache-bust: `ft710_ui.js?v=29`, service worker `mrrc-v30`
  (`ft710_main.js?v=27` unchanged).

### Installers

- Windows installer version bumped to **1.14.1**; macOS DMG rebuilt as
  `MRRC-Modern-v1.14.1-arm64.dmg`. Frontend-only release: no
  CAT/audio/PTT/scope/protocol changes.

## [v1.14.0] — 2026-09-07 — RX recording quality: capture restart + no dropped frames (SDD V2.31/V2.32)

### Audio

- **RX capture reopened after every TX→RX transition (all platforms)**
  (SDD V2.31): field analysis of 2026-09-06 `mrrc-qso-*` browser recordings
  showed intermittent 20 ms RX frames with low-frequency/attenuated energy
  while TX mic frames stayed clean. The field-consistent failure mode is a
  long-lived PortAudio RX capture stream degraded after TX playback on the
  same USB codec (previously documented only for Windows).
  `AudioHandler.restart_rx()` now reopens the RX capture stream on every
  TX→RX transition, still off the asyncio loop; extends the full-duplex
  recovery guard to macOS/CoreAudio-like stacks.
- **RX broadcast no longer drops catch-up frames** (SDD V2.32):
  `_audio_rx_loop` trimmed multi-chunk bursts to the newest 2 Opus frames,
  leaving permanent holes in the client jitter buffer (audible flutter) and
  in browser recordings. The trim is removed — every encoded frame is sent;
  the burst stays bounded by the read-side cap (~80 ms) and the client's
  time-based jitter buffer absorbs it.

### Installers

- Windows installer version bumped to **1.14.0**; macOS DMG rebuilt as
  `MRRC-Modern-v1.14.0-arm64.dmg`. Both packages carry the two audio fixes
  above; no CAT/PTT/scope/protocol changes.

## [v1.13.0] — 2026-08-29 — macOS zero-config installer + security hardening (SDD V2.28)

### Security

- **I8 — static path traversal fixed**: `serve_static` now resolves the
  requested path and rejects anything that escapes `STATIC_DIR`
  (`GET /../server.py`, absolute request paths, symlink escapes → 404).
- **I9 (part 1) — constant-time login comparison**: password check uses
  `hmac.compare_digest` (`_password_matches`); non-ASCII/None input can no
  longer raise. A loud startup WARNING now fires while the well-known default
  password is active. (Forced first-login change remains future work.)

### Reliability

- **I10 — web subchannel self-heal**: `/WSspectrum`, `/WSaudioRX` and
  `/WSaudioTX` each reconnect independently with exponential backoff
  (1 s→30 s) after a transient drop; a transient no longer leaves controls
  alive but audio/spectrum dead until reload. Power-button OFF suppresses
  self-heal via a dedicated flag.
- **I12 — opt-in stuck-keyup watchdog**: new `MRRC_PTT_MAX_TX_SECONDS`
  (default 0 = off) forces RX after continuous transmit beyond the limit,
  covering zombie-but-connected clients that client watchdogs and the
  disconnect dead-man switch cannot see.

### iOS

- **I11 (part 1) — PTT release race fixed** (docs/IOS_APP_ANALYSIS.md §2.1):
  release is sent unconditionally on gesture end with optimistic local state
  (same pattern as the TUNE button), so WAN-latency fast taps can no longer
  leave the radio keyed up. Device verification pending; watchdog/scenePhase
  layers remain open.

### Housekeeping

- Removed stale `.bak` files from the repo root and Xcode project.
- Fixed an uptime-dependent power-script test (fixed monotonic threshold
  expired on long-running hosts).

### macOS Installer

- **First-run zero-config**: the menu-bar launcher auto-generates a random web
  password, scans `/dev/cu.*` for the radio's serial port, and probes FT-710
  (ASCII `ID;`) vs Icom CI-V (0x19) to pick the radio model — no terminal, no
  config editing. The generated password is shown in a login-page banner and a
  menu-bar **Show Password…** item.
- **FT4222 true spectrum bundled**: `libft4222.dylib` / `libftd2xx.dylib` now
  ship inside the installer, so FT-710 gets a real FFT waterfall out of the box.
- Ad-hoc signed (no Developer ID) — first launch is right-click → Open once.
- Package renamed to `MRRC-Modern-v1.13.0-arm64.dmg`.
- **HTTPS by default (matches Windows)**: the launcher now resolves a TLS
  cert/key pair via `ssl_material` — honours explicit `MRRC_SSL_CERT` /
  `MRRC_SSL_KEY`, otherwise auto-generates a self-signed certificate
  (`ssl_bootstrap.ensure_self_signed`, stored in
  `~/Library/Application Support/MRRC-Modern/certs/`); `MRRC_SSL=off` reverts
  to plain HTTP. Browsers show a one-time "untrusted" warning (Advanced →
  Continue) on first visit.
- **Installer-layout fix**: the DMG now ships the classic "drag MRRC Modern
  onto Applications" layout (the bare-app DMG had no Applications shortcut).
  Rebuilt for the corrected layout + HTTPS: SHA-256
  `4dfd0a63360b0d9f671d2faaf5fe665664f5a126767f13c3c3490bc0bcf698cb`
  (55,881,750 bytes).

### Windows Installer (v1.13.0, aligned with macOS)

- First-run zero-config now on Windows too: the launcher auto-generates a web
  password and auto-detects the radio model and serial port (COM) — no manual
  config edit needed.
- Web **连接设置** (Connection Settings) dialog (radio / serial / RX+TX audio /
  password + save-and-restart) and the login-page auto-password banner are
  shared with macOS; the Windows launcher auto-restarts the server on config
  change (exit code 42).
- Built on Win11: 681 tests, three PyInstaller targets, Inno Setup — installer
  `MRRC-Modern-v1.13.0-Windows-x64-Setup.exe`, 45,433,215 bytes, SHA-256
  `15ab8f9b6ddbabda0308cff041f1f5e48547d91c000724198a0b903549a808b0`.

### Tests

- Merged suite **651 tests** across 33 modules (this work adds 18): static-path containment,
  constant-time compare, default-password warning, max-TX watchdog, and a
  subchannel-reconnect contract test.

## [v1.12.1] — 2026-08-28 — Chronological RX+TX QSO recording (web UI)

### Added

- The web MP3 recorder now captures the whole QSO in time order instead of
  RX audio only. While PTT is held, the recorder mutes the RX feed (the radio
  only returns sidetone/duplex audio during TX, which the UI already dims to
  silence) and feeds the local microphone into the same lamejs mono 48 kHz
  stream. Mic frames are tapped in all three TX capture paths — AudioWorklet
  (copied before the zero-copy transfer to the Opus worker), ScriptProcessor
  fallback, and Int16 PCM fallback. Downloads are named
  `mrrc-qso-<timestamp>.mp3` (was `mrrc-rx-`); the REC button tooltip notes
  the new behavior.

### Tests

- Suite remains **633 tests across 31 modules**, green on macOS. Cache-bust
  guard assertions re-pinned: `ft710_main.js?v=26`, `ft710_ui.js?v=28`,
  service worker `mrrc-v28`.

### Packaging

- Windows installer version bumped to **1.12.1**
  (`packaging/windows/MRRC-Modern.iss`). All three PyInstaller targets and Inno
  Setup 6.7.3 passed on the Windows 11 build VM; the 45,329,503-byte installer
  has SHA-256 `ba5fb7a9fd952e9c92508cf6b159c1d92b9292a3b03925f855f55166d5954e47`.

## [v1.12.0] — 2026-08-26 — IC-7300 runtime reliability and official CI-V conformance + Windows installer

### Added

- Official IC-7300/IC-7300MK2 CI-V byte vectors and virtual-serial regression
  coverage for scope initialization, SCROLL-C metadata, model-specific
  Transceive settings, power commands, ALC calibration, and scope speed limits.
- Audio startup/open diagnostics now include device index and name, PortAudio
  host API, default rate, actual rate, and channel count.

### Fixed

- Backend-aware serial defaults now keep FT-710 at 38400 baud while selecting
  115200 baud for IC-7300 and IC-7300MK2 unless explicitly overridden.
- CI-V scope data uses a bounded 44-segment newest-data queue; spectrum
  scheduling runs at 30 Hz and sends real data only when the hardware frame
  counter advances, avoiding stale-frame catch-up and duplicate broadcasts.
- `_diag_ic7300_scope.py` now reuses the production checksum-free codec/parser,
  validates baud/address input, reads PTT without keying the radio, and disables
  scope data output on exit.
- Scope initialization sends display ON (`27 10 01`) before data output ON
  (`27 11 01`), with SCROLL-C decoded as low/high frequency edges.
- IC-7300 and MK2 select their documented Transceive items (`0071` / `0089`)
  by model rather than CI-V address. Online health uses documented frequency
  query `03`; power-on `18 01` uses the baud-dependent Icom `FE` preamble.
- IC ALC raw value 120 now maps to 100%; FT-710 keeps its raw/255 mapping.
- IC scope speed capabilities and UI are limited to FAST/MID/SLOW.

### Tests

- Hardware-independent suite expanded to **633 tests across 31 modules** and
  passes on macOS and the Windows 11 build VM. These tests verify software
  protocol and state behavior; real USB enumeration, radio ACK timing, RF
  operation, tuner behavior, power cycling, and RX/TX audio quality still
  require physical-radio acceptance.

### Packaging

- Windows installer version bumped to **1.12.0**
  (`packaging/windows/MRRC-Modern.iss`). All three PyInstaller targets and Inno
  Setup 6.7.3 passed; the 45,339,501-byte installer has SHA-256
  `e7d1e460c408a6da2c0f66f23002d48429fa0b46bfd933305b4f150cbcefade2`.

## [v1.11.0] — 2026-08-23 — User-configurable spectrum and waterfall heights + v1.11.0 Windows installer

### Added

- Off-canvas menu Settings now has `Spec H` and `WF H` sliders to adjust the
  FFT spectrum plot and waterfall canvas heights independently. Values are
  persisted in cookies (`ft710_fftHeight`, `ft710_wfHeight`) and applied to
  both the CSS display height and the canvas drawing buffer. Responsive
  defaults remain: mobile 22 px FFT / 45 px waterfall, desktop 40 px / 80 px.
- Drawing buffers are cleared when the height changes to avoid waterfall scroll
  artifacts.

### Frontend

- `static/index.html`: added slider rows and bumped cache-busters
  (`ft710.css?v=24`, `ft710_ui.js?v=26`).
- `static/ft710_ui.js`: `_getFftHeight()`, `_getWfHeight()`,
  `applyScopeHeights()` helpers; resize handler respects user settings.

### Fixed

- `tests/test_ft710_power.py`: `test_off_rejected_during_boot_window` was
  flaky/host-dependent because it compared `time.monotonic()` against a
  hardcoded 1_000_000 s boot window. Now `time.monotonic()` is mocked in
  `PowerOffTests.setUp` and the window is set relative to the mocked value,
  so the test passes regardless of host uptime.

### Packaging

- Windows installer version bumped to **1.11.0** (`packaging/windows/MRRC-Modern.iss`).

## [v1.10.1] — 2026-08-17 — Add MRRC_RADIO_MODEL to launcher config template

### Fixed

- The `windows/default.env` and `macos/default.env` launcher config templates
  were missing the `MRRC_RADIO_MODEL` key that selects the radio backend
  (`ft710` / `ic7300` / `ic7300mk2`). The installer copy and docs referenced
  it, but the template generated on first run did not expose it. Now included
  at the top with a comment; default remains `ft710`.

## [v1.10.0] — 2026-08-17 — MRRC Modern rebrand + MRRC_* env migration + macOS packaging fix

### Changed

- **Environment variables `FT710_*` → `MRRC_*`** with automatic backward
  compatibility: `config.py` now reads `MRRC_*` first and falls back to the
  legacy `FT710_*` prefix, so existing deployments and config files keep
  working unchanged. Affected vars: serial/baud, web host/port/password,
  SSL cert/key, audio device, scope, FTDI lib dir, clock divider, ATR1000,
  memory file. Launchers (`windows/`, `macos/`) write `MRRC_*` keys and read
  both.
- **Branding cleanup**: server title/login/argparse, `AUTH_COOKIE`
  (`ft710_auth`→`mrrc_auth`, frontend synced), logger namespaces
  (`ft710.*`→`mrrc.*`), static frontend fallback strings, `ft710-rx-`→`mrrc-rx-`
  recording filenames, scripts/installer/README/website copy — all updated to
  MRRC Modern. `static/ft710_main.js` etc. filenames kept for stability.
- **macOS packaging fixed and rebranded**: `packaging/macos/build.sh` was
  broken (referenced renamed specs); now builds `MRRC-Modern-Server` +
  `MRRC-Modern-Launcher` + `MRRC-Modern.app`/dmg; launcher/config/Info.plist
  rebranded to MRRC Modern.
- **Web**: guide/fde/SDD pages + env references updated; website redeployed to
  `https://www.vlsc.net/mrrc_modern/`.

### Tests

- Suite **596 tests** (592 + 4 new env-compat fallback tests).

## [v1.9.0] — 2026-08-17 — Multi-Radio Backend: FT-710 + IC-7300/IC-7300MK2

### Added

- **Pluggable radio backends** (`backends/ft710/` and `backends/ic7300/`):
  - `RadioBackend` ABC in `backends/base.py` with `RadioCapabilities` exposure.
  - Backend factory in `backends/__init__.py` registered for `ft710`, `ic7300`, and `ic7300mk2`.
- **Icom IC-7300 / IC-7300MK2 support**:
  - New `civ_codec.py` CI-V framing/BCD/scope-segment codec.
  - New `civ_controller.py` async CI-V demux with 3-tier priority and reconnect.
  - New `civ_scope.py` CI-V `0x27` 475-bin scope producer scaled/upsampled to 850 points.
  - New `config_ic7300.py` for Icom-specific mode/band/filter tables.
- **New environment variables**:
  - `MRRC_RADIO_MODEL` selects the backend (`ft710` default).
  - `IC7300_CIV_ADDR` sets the IC-7300 CI-V address (`0x94` default).
- **Per-backend audio rates**:
  - FT-710: 44.1 kHz USB audio with 960→882 resample before TX.
  - IC-7300: 48 kHz USB audio native, no resample.
- **Capability-driven frontend**: full state message now includes `radioModel`, `radioDisplayName`, and `capabilities`; UI adapts controls (e.g., hides AN/Vd-Id on IC-7300, cycles FIL1–FIL3 filters).

### Changed

- `server.py`, `poll_scheduler.py`, and `radio_state.py` are now backend-agnostic.
- Moved FT-710-specific modules into `backends/ft710/`: `cat_controller.py`, `scope_pipe.py`, `scope_frame.py`, `scope_libraries.py`, `config_ft710.py`.
- Updated root compatibility shims to point to the new backend locations.

### Tests

- Suite expanded to **592 tests** covering backend factory, CI-V codec, controller, and existing FT-710 regressions.

## [v1.8.1] — 2026-08-16 — 界面精简（紧凑瀑布 + 页面滚动 + RF Gain 移入菜单）

### Changed

- **瀑布/FFT 画布紧凑化**：移动端 67→45 px / 33→22 px，桌面 120→80 / 60→40 px。
- **页面随内容滚动**：移除 `body {height:100%; overflow:hidden}` 固定视口，`.app-container` 由 `height` 改为 `min-height:100dvh`，内容超屏时可滚动。
- **RF Gain 滑块移入菜单**：从主控制区（RF PWR 旁）移入菜单「设置」（原「Scope Display」更名「Settings」）。
- **缓存版本同步**：css v23 / main v23 / ui v24，sw.js CACHE `ft710-v24` + ASSETS 列表同步；钉住缓存版本的测试同步更新。

### Tests

- 套件 439 项全绿。

## [v1.8.0] — 2026-08-15 — RF Gain 滑块 + 稳定性修复

### Added

- **RF Gain 滑块（UI）**：FT-710 射频增益（RG 0-255）映射为 0-100% 滑块，置于 RF PWR 旁。
  拖动实时跟随、松开生效；外部改动经 `rf_gain` 脏集合回同步到滑块。

### Fixed

- **消除串口超时导致的"电台未连接"误报**：调谐/切频等指令争用下 IF 轮询超时
  曾被每 2-6s 锁存为 `serial_connected=False`，频谱闪烁"电台未连接"横幅，实则电台健康。
  现在 `serial_connected` 仅由看门狗（`cat.connected`）置 off，IF 轮询失败不再直接判离线，
  轮询成功仍恢复。
- **switch/stop 脚本大小写不敏感匹配 + 串口持有者兜底（AD-008）**：MacPorts 解释器命令行
  大写 `'Python server.py'` 导致 `pgrep 'python.*server\.py'` 匹配不到 → 误判未运行 → 切换漏停、
  与 ft8 侧 rigctld 抢同一 CAT 串口 4 小时。`pgrep` 改 `-if` 大小写不敏感；串口被非 rigctld
  进程持有即视为残留运行（切换前必须清理）；`stop.sh` 增加串口持有者释放段。
- **website 部署改为 tmpfs 外暂存**：stage 目录移出 tmpfs，避免重启丢文件。

### Tests

- 本机与 VM 上各 439 项全绿。

### Release

- 构建于 Windows 11（Python 3.12.4 / PyInstaller 6.21.0 / Inno Setup 6.7.3），提交 `4ce4d26`。
- 产物 `MRRC-FT710-v1.8.0-Windows-x64-Setup.exe`，36,888,086 bytes，SHA-256
  `36a48a5f3f325d112937751bddcdebc581039d0484a40c95c1b00fd4bcc170ea`。
- 构建级验证完成：VM 上 439 测试、三个 PyInstaller 目标、Inno Setup 编译均通过，产物打包内容
  （FTDI DLL / opus.dll / static / mem_channels.json）与哈希核对无误。未在 VM 上重跑静默安装冒烟
  （避免干扰常驻 HTTPS 服务）；射频语音验收仍为操作员现场确认项。

## [v1.7.8] — 2026-07-31 — Stable — Windows TX Restored to 44.1 kHz Device Audio

### Fixed

- **Windows TX now keeps the FT-710 USB device domain at 44.1 kHz**
  (SDD V2.14). Browser capture and Opus remain correctly fixed at 48 kHz
  with 960 samples per 20 ms; every decoded frame is now unconditionally
  resampled to 882 samples before PyAudio opens/writes the radio at
  44.1 kHz. The same rule applies after PortAudio reinitialization.
- Removed the Windows policy that promoted a same-name WASAPI endpoint's
  advertised 48 kHz `defaultSampleRate` into the FT-710 device rate and
  bypassed SRC. That value is the Windows shared-mode mix rate, not proof
  of the radio's USB hardware clock. The earlier KVM pacing result remains
  useful incident evidence but is not a valid hardware-rate decision.
- Preserved the Windows TX→RX capture reopen workaround and the v1.7.7
  PortAudio terminate/reinitialize/device-name re-resolution recovery.

### Tests

- Replaced the obsolete WASAPI-selection contract with regressions for
  fixed 44.1 kHz stream opening, exact 960→882 conversion, 44.1 kHz byte
  budgets, and rate preservation after device re-enumeration.

### Follow-up — 2026-07-31 TX Audit

- Fixed the frontend intentional-disconnect flag (`const` → `let`), which
  could throw before closing the audio sockets and leave a stale TX owner.
- A replacement `/WSaudioTX` connection from the same authenticated session
  now takes ownership; a different session still cannot steal on connect.
- TX jitter-buffer oldest-frame drops are now counted and logged as
  `queue_drops` on PTT release, exposing Windows output pacing regressions.
- Added four regressions and made source-contract tests formatting-agnostic;
  suite is 439 tests.

### Stable Release Verification — 2026-07-31

- Built from commit `8629f0c` on Windows 11 with Python 3.12.4,
  PyInstaller 6.21.0, and Inno Setup 6.7.3. All 439 Windows tests passed and
  all three PyInstaller targets plus the installer compiled successfully.
- Silent install, required bundled-file inspection, server-listen check,
  authenticated health-boundary check (expected HTTP 401), and silent
  uninstall all passed.
- Published artifact: `MRRC-FT710-v1.7.8-Windows-x64-Setup.exe`,
  36,820,041 bytes, SHA-256
  `c1e474b58f9948206990efbc9f8bdb5b183d03e4f462828b56d2d3f8c0b493bb`.
- Classified as Stable for public distribution. The release VM did not provide
  an authoritative physical FT-710 RF speech/noise path, so over-the-air audio
  monitoring remains an operator acceptance check rather than claimed build
  evidence.

## [v1.7.7] — 2026-07-28 — Audio Survives Radio Power Cycles (Power Switch Withdrawn)

### Fixed

- **TX/RX audio survives radio power cycles** (SDD V2.12): every
  power-off/on re-enumerates the FT-710's USB sound card, invalidating
  the CoreAudio device IDs cached inside PortAudio at `Pa_Initialize`
  time — every subsequent stream open failed with `-9999` until the
  server was restarted (field report: "TX audio device unavailable" after
  radio restarts). `audio_handler` now re-initializes PortAudio once and
  retries with a freshly resolved device index when TX/RX stream opens
  fail. Note: index-locked `FT710_AUDIO_RX/TX_DEVICE=<n>` configs are
  inherently fragile across re-enumeration — lock by **name**
  (e.g. `USB Audio Device`) instead.

### Added

- `PS;` is polled in the Tier-3 settings loop, so power changes made at
  the radio's front panel are reflected in `power_on` state.

### Withdrawn (after field reliability testing, SDD V2.13)

- **The header power switch (CAT `PS0;`/`PS1;`) was removed before
  release.** Two days of live testing proved the FT-710's CAT power
  control too fragile for a remote UI button: (1) a `PS0;` landing
  seconds after `PS1;` (mid-boot) wedged the radio's CAT MCU — serial/
  audio/scope USB all enumerated but CAT permanently deaf until a
  physical power cycle; (2) `PS1;` wake-up proved unreliable even with
  retry+verify (3 attempts over 36 s failed to wake a healthy radio).
  The `power` WS command remains for the maintenance scripts
  (`_power_cycle*.py`), hardened with the lessons learned: 15 s boot
  window rejecting `PS0` after `PS1`, `PS1` retry ≤3× with `FA;`
  read-back verification, `PS0` double-send, power-off refused while TX.

### Tests

- New `tests/test_power_switch.py` (9 tests: boot-window rejection,
  TX-while-off rejection, PS0 double-send, PS1 retry/verify/give-up,
  error reporting) and `PortAudioReinitTests` in `tests/test_audio.py`
  (3 tests: reinit-then-succeed for RX and TX, give-up path). Cache-bust
  css v20 / main v23 / ui v22 / sw `ft710-v23`. Suite 435 tests.

## [v1.7.6] — 2026-07-26 — HTTPS by Default on Windows (Self-Signed Bootstrap)

### Changed

- **The Windows app now starts on HTTPS by default** (SDD V2.10): the
  launcher no longer hardcodes `--no-ssl`. On first run it generates a
  throwaway self-signed certificate (ECDSA P-256, 10-year, SANs for
  localhost / hostname / LAN IPs) into `%LOCALAPPDATA%\MRRC-FT710\certs\`
  via the new `ssl_bootstrap.py`, and starts `ft710-server` with
  `--ssl-cert/--ssl-key`. HTTPS matters off-localhost: plain HTTP on a
  LAN address is not a browser secure context, which disables
  AudioWorklet and `getUserMedia` (RX/TX audio). The browser shows an
  "untrusted" warning once — accept it, or point
  `FT710_SSL_CERT`/`FT710_SSL_KEY` at a real certificate. Escape hatch:
  `FT710_SSL=off` restores the old HTTP behaviour. Launcher URL probe
  skips TLS verification for the self-signed bootstrap cert.

### Tests

- New `tests/test_ssl_bootstrap.py` (6 tests) and launcher SSL tests
  (6 tests); suite 421 tests. `cryptography>=41` is now a hard
  dependency (was commented out).

## [v1.7.5] — 2026-07-26 — Hotfix: NameError in start_tx (v1.7.4 Regression)

### Fixed

- **`name 'sys' is not defined` on PTT** (v1.7.4 regression): the
  WASAPI selection branch in `start_tx()` referenced `sys.platform`
  without importing `sys` at module level, so every PTT on the v1.7.4
  build failed with NameError. Added the import plus two end-to-end
  `start_tx` regression tests (`StartTxWindowsTests`: win32 opens the
  WASAPI 48 kHz entry, darwin stays at 44.1 kHz) — the previous tests
  only exercised `_wasapi_tx_variant` in isolation. Suite 409 tests.

## [v1.7.4] — 2026-07-26 — Windows TX Crackle Fix (WASAPI 48 kHz Output)

### Fixed

- **TX audio crackles into noise on Windows** (SDD V2.9): the C-Media
  codec's MME 44.1 kHz playback path paces ~1.4× slow (measured on the
  Win11 KVM rig: 50×20 ms frames block 1.36–1.42 s instead of 1.00 s),
  so the TX drain loop falls behind, the 400 ms queue cap drops 24–34 %
  of voice frames, and the transmitted audio is chopped into crackle.
  The codec's WASAPI entry at its native 48 kHz mix rate paces
  correctly (ratio 0.96). `start_tx()` now prefers the same-name WASAPI
  entry on Windows and opens the stream at that entry's native rate;
  `feed_tx_audio()` passes 48 kHz PCM through unchanged at 48 kHz
  (no 48→44.1 resample) and uses per-rate byte budgets for the
  pre-buffer/cap/graceful-drain. macOS behavior is unchanged (CoreAudio
  device domain stays at 44.1 kHz). AD-011 amended: the device-domain
  rate is host-API-dependent, not universally 44.1 kHz.

### Tests

- New `WindowsWasapiTxTests` (5 tests: WASAPI variant selection,
  other-device/WASAPI-absent guards, 48 k feed passthrough, 44.1 k feed
  resample); suite 407 tests.

## [v1.7.3] — 2026-07-26 — Windows RX Audio Dies After First PTT (Full-Duplex Wedge)

### Fixed

- **RX audio silent after the first PTT on Windows** (SDD V2.8): opening
  the TX playback stream on the FT-710's C-Media USB codec silently
  wedges the RX capture stream (MME/DirectSound full-duplex driver
  quirk — the stream stays open and error-free but delivers silence;
  macOS CoreAudio is unaffected). `AudioHandler.restart_rx()` now
  reopens the capture stream on every TX→RX transition (hooked in
  `_broadcast_state` on `tx_status`, covers PTT/TUNE/physical PTT),
  Windows-only, no-op elsewhere. Field symptom: audio perfect after
  server restart, gone after one PTT; hardware capture verified healthy
  (max 43% FS) with the server stopped.
- **Scope resync actually works now** (SDD V2.8): the byte-by-byte
  `sync_stream` resync could never succeed on the FT4222 — every 1-byte
  `SingleRead` is its own SPI transaction (CS toggles per call), so a
  contiguous multi-byte sync pattern is unobservable. It only consumed
  the stream and churned recovery into `fatal:too_many_reinits` after
  every PTT (even with the V2.7 TX pause, whose resume used it).
  Replaced with `resync_device()`: close → 1 s idle-bus settle → reopen
  — the pattern that reliably realigns (same as a pipe restart).

### Tests

- New `RestartRxTests` (4 tests: Windows stop→start order, non-Windows
  no-op, RX-not-running guard, failed-reopen path); suite 402 tests.

## [v1.7.2] — 2026-07-26 — TX-Safe Spectrum (Scope Pipe TX Pause)

### Fixed

- **Spectrum wrecked for 30–45 s after every PTT** (SDD V2.7): the
  FT-710 garbles its scope stream during TX, but `scope_pipe` kept
  reading it — sync_lost → stall reinit → more sync failures →
  `fatal:too_many_reinits`, then a full pipe restart before real FFT
  data returned. The pipe is now TX-aware: the server pushes `TX:1` /
  `TX:0` over the pipe's stdin on every `tx_status` transition
  (PTT/TUNE, any source); while TX is active the pipe pauses SPI reads
  and freezes all sync/stall recovery counters, and runs one clean
  re-sync when RX resumes. Post-PTT recovery: ~40 s → ~1 frame.
- **Zombie scope_pipe held the FT4222 on Windows**: killing the
  PyInstaller onefile bootloader (`proc.terminate()`) never reached the
  real worker, so the next pipe failed `FT_OpenEx` with
  FT_DEVICE_NOT_FOUND for ~10–15 s. The server now kills the pipe via
  `taskkill /PID <pid> /T /F` on Windows; the pipe additionally treats
  stdin EOF (parent died) as a shutdown signal.
- **Waterfall during TX**: now shows "TX 发射中 — 频谱暂停" instead of
  stale/garbled fallback rows (`ft710_ui.js`).
- **Windows package now ships libopus**: `vendor/opus/windows/bin/x64/opus.dll`
  (x64, from the PyOgg wheel) added to the repo and to `ft710_server.spec`
  datas. Previously the installer carried no libopus, killing server-side
  Opus (RX fell back to raw PCM, TX audio dead) and requiring a manual
  DLL drop into the install dir after every reinstall.

### Tests

- New `tests/test_scope_pipe_tx.py` (13 tests: control-line parsing,
  server TX-notify transitions/force/dead-pipe guard, Windows taskkill
  vs POSIX SIGTERM); suite 398 tests.

## [v1.7.1] — 2026-07-26 — Windows Audio Device Lock & Installer Diagnostics

### Fixed

- **Windows RX/TX audio broken after install** (SDD V2.6): the FT-710's
  built-in USB sound card enumerates on Windows under generic names —
  `USB Audio CODEC` or `USB Audio Device` depending on driver/OS build —
  with no "FT-710"/"YAESU" substring, so auto-detection fell through to
  the channel heuristics and grabbed the laptop microphone (RX) or PC
  speakers (TX). `audio_handler.py` adds a generic USB-audio name tier
  (`USB_AUDIO_NAME_HINTS`) to both RX and TX device selection, ranked
  below the FT-710-specific names and above the mono/full-duplex
  heuristics; multi-match (per-host-API duplicates) warns and points at
  the env-var lock.
- **CAT connect failure now logs the serial ports actually visible**
  (SDD V2.5), so a wrong default `COM3` is diagnosable from the console.
- **Launcher health probe**: `FT710_WEB_HOST=::` now maps to
  `http://localhost:<port>` instead of a false 15 s startup warning.
- **Frozen-app Opus**: `opus_rx.py` searches packaged `opus.dll`
  locations (`opus.dll`, `_internal\opus.dll`,
  `vendor\opus\windows\bin\x64\opus.dll`); `build.ps1` warns when
  `vendor\opus\windows` is absent; PyInstaller specs ship the
  platform-matched FTDI tree.

### Changed

- **`windows/default.env` pre-locks the audio devices**:
  `FT710_AUDIO_RX_DEVICE` / `FT710_AUDIO_TX_DEVICE` = `USB Audio` (the
  common substring of both Windows enumeration forms; name locking is
  reboot-stable, indices are not).
- **New "Audio (RX/TX) Setup" section** in the Windows installer guide:
  device identification from the startup PortAudio list, env locking,
  sound-panel guidance (never make the radio's USB audio the default
  playback device), and the radio-side modulation routing
  (`RADIO SETTING` → per-mode `MOD SOURCE` = `USB`) verified against the
  FT-710 Operation Manual; four new troubleshooting rows.

## [v1.7.0] — 2026-07-26 — ATR1000 Tuner Linkage & Frontend Settings in Cookies

### Added

- **Optional ATR1000 tuner linkage** (SDD V2.4; default disabled, enable
  with `FT710_ATR1000_HOST`/`FT710_ATR1000_PORT`): asyncio-native client
  for the networked ATR1000 (`atr1000_client.py`) with the LC-learning
  store ported from the mrrc project (`atr1000_tuner.py`). Three linkage
  behaviors: frequency change auto-applies learned relay LC; TX state sync
  (device push mode + stability-window learning); server-side tune assist
  (TX2 carrier → skip when SWR ≤ 1.6 → full tune → rollback when no
  improvement, carrier always dropped). New token-gated `/WSatr1000`
  channel; compact ATR meter row (power/SWR/relay/tuning) with an ATR TUNE
  button appears in the web UI only when the feature is enabled and
  connected. Radio-internal TUNE is unchanged. When disabled there is no
  client, no task, no network — zero impact on installs without the tuner.
- **Device-side mic gain (🎙 Vol)**: software GainNode on the browser mic
  capture graph (0–200 slider → 0–2×, 100 = unity), persisted in a cookie;
  independent of the radio's CAT mic gain.

### Changed

- **All frontend settings now persist in cookies** (SDD V2.3): unified the
  previous localStorage/sessionStorage mix behind `settings_manager.js`
  cookie helpers with a one-time legacy migration. Memory channels now
  survive browser restarts; the radio-side mic gain slider persists and is
  re-applied to the radio on every connect.
- Frozen Windows app: the ATR1000 learned-data store honors
  `FT710_ATR1000_STORE` (the launcher points it at the user data dir so
  learned data stays writable and survives reinstalls); the PyInstaller
  spec lists the new modules explicitly.

### Fixes (previously uncommitted, SDD V2.1/V2.2)

- TX uplink ownership promotion/claim + per-session TX observability.
- Windows packaging chain: frozen `_internal` resource resolution,
  scope_pipe stdout heartbeat, hardened `build.ps1`, launcher
  self-spawn guard.

Suite: 373 tests.

## [v1.6.3] — 2026-07-25 — Windows Installer Robustness Fixes

Deep audit of the Windows packaging chain (`windows/`, `packaging/`); all
fixes verified hardware-free, suite now 271 tests.

### Fixes

- **Packaged web UI 404 (P0)**: PyInstaller 6 onedir puts datas under
  `_internal/`, but `STATIC_DIR` pointed next to the exe — the installed app
  served only the inline fallback login page and "Static files not found".
  `server.py` now resolves bundled resources via `_resource_dir()`
  (`sys._MEIPASS`-aware); the launcher's starter-channel seeding also checks
  `_internal/mem_channels.json`.
- **scope_pipe orphan holding FT4222 (P1)**: on Windows, terminating the
  onefile bootloader never reached the real child process, which kept the
  FT4222 device open forever. `scope_pipe.py` now emits the documented len=0
  stdout heartbeat every 1 s — a dead parent closes the pipe, the next write
  raises EPIPE, and the pipe exits cleanly instead of orphaning.
- **Silent build failures (P1)**: `build.ps1` relied on
  `$ErrorActionPreference`, which does not cover native commands — failed
  tests or PyInstaller runs no longer slip through into an installer
  (`Invoke-Checked` wrapper checks `$LASTEXITCODE`).
- **Launcher self-spawn chain (P2)**: with `ft710-server.exe` missing (e.g.
  antivirus quarantine), the frozen launcher used to "fall back" to
  `[sys.executable, server.py]` — i.e. spawn another launcher, recursively.
  It now reports the missing exe and exits.
- **Version drift (P2)**: installer `AppVersion` 1.6.0 → 1.6.3; new
  `packaging/windows/requirements-build.txt` pins `pyinstaller==6.21.0`
  (PyInstaller 6 already changed the onedir layout once).
- Installer no longer ships `windows/__pycache__`; stale cache-bust test
  assertions updated (v17 → v18).

## [v1.6.2] — 2026-07-21 — Spectrum Freeze After USB Reconnect

### Fixes

- **Spectrum survives serial hiccups**: the connection watchdog's reconnect
  path now re-runs the scope-init CAT sequence (`EX040101`/`EX040200`) via a
  new `PollScheduler(on_reconnected=...)` hook wired to `_init_scope_cat`.
  Previously a USB re-enumeration reset the radio's scope output, CAT
  reconnected fine, but no FFT frames ever resumed — the waterfall sat frozen
  on stale data (and, with `serial_connected=true`, without even the
  "radio disconnected" hint). Hook failures are logged and non-fatal.

## [v1.6.1] — 2026-07-21 — Web Frontend Safety & UX Overhaul

### Safety

- **PTT watchdog actually armed**: PTT/TUNE buttons and Space-bar PTT now
  route through `PTTManager` (previously bypassed — watchdog, pagehide
  force-RX and unload beacon were dead code); broken `sendBeacon` removed
- **TUNE is press-and-hold** (was latch-on-click — accidental TX path)
- **Keyboard guards**: ignore `e.repeat` and events from inputs

### Fixes

- Silent `renderFreqScale` crash (missing `range` arg) that skipped
  VFO/PTT renders every update cycle
- Server `error` messages now show a toast banner
- 🔊 Vol slider is browser-local volume (localStorage), no longer fought
  by the CAT `af_gain` poll
- S-meter label: relative `dB` (S9=0) instead of misleading `dBm`

### Features

- Waterfall/FFT click-to-QSY (8 px drag threshold)
- Desktop layout ≥768 px (720 px container, 120 px waterfall, larger controls)
- Filter tables server-authoritative (`fullState.filterTables`)
- `lame.js` lazy-loaded on first REC click; asset cache bust v17

## [v1.6.0] — 2026-07-21 — Windows Desktop Installer

### Windows Package

- **Desktop installer**: `MRRC-FT710-Setup.exe` (28.3 MB, x64) built with
  PyInstaller 6.21 + Inno Setup 6.7.3 — embedded Python 3.12 runtime, no
  manual Python install required
- **Launcher app** (`MRRC-FT710.exe`): seeds `%LOCALAPPDATA%\MRRC-FT710\ft710.env`,
  starts the server, waits for `/api/health`, opens the browser;
  CTRL_BREAK-based graceful stop
- **Frozen scope worker**: `scope_pipe.exe` bundled for FT4222 true
  spectrum (requires `vendor\ftdi\windows\bin\x64` FTDI DLLs, otherwise
  S-meter fallback)
- Download: <https://www.vlsc.net/mrrc_ft710/downloads/MRRC-FT710-Setup.exe>
  or GitHub Releases

### Build Fixes

- **PyInstaller specs**: `ROOT = Path(SPECPATH).parents[1]` — `SPECPATH`
  is the spec directory in PyInstaller 6, `parents[2]` escaped the repo
  root and broke the build entirely
- **Frozen server start**: `uvicorn.run(app)` with the app object instead
  of the `"server:app"` import string, which a frozen exe cannot import

### Verified

- End-to-end on a clean Windows 11 VM: silent install → launcher →
  server start → web login → `/api/health` + 4 WebSocket channels OK

## [v1.1.0] — 2026-07-14 — iOS App Enhancement

### iOS App Features

- **Complete Opus Codec Implementation**: Full libopus integration via C bridge
- **Unified Audio Session Management**: Consistent TX/RX audio handling
- **Error Handling UI**: User-friendly error alerts and recovery options
- **Performance Monitoring**: Real-time connection and audio quality metrics
- **Comprehensive Testing**: Unit tests for core components
- **Documentation**: Complete iOS development guides

### Technical Improvements

- Optimized spectrum rendering with performance monitoring
- Enhanced PTT button implementation (removed duplication)
- Added audio session route change handling
- Improved error propagation and user feedback
- Pre-allocated buffers for memory efficiency

### Security & Stability

- Robust error handling for audio operations
- Graceful degradation on connection failures
- Thread-safe audio processing
- Memory leak prevention through proper cleanup

## [v2.0.0] — 2026-07-14 — Stability & Security Hardening

### Security

- **Login rate limiting**: Max 5 attempts per 5 minutes per IP (`_check_login_rate_limit`)
- **Strong default password**: Changed from `ft710` to `changeme_please_use_strong_password!`
- **Password strength warnings**: Client-side feedback for weak passwords
- **Health check endpoint**: `/api/health` returns uptime, radio connection status, and degraded state
- **Startup time tracking**: Monitored via health endpoint

### Critical Fixes

- **Race condition fix**: `_cancel_polls` changed from `bool` to `asyncio.Event` in `cat_controller.py` and `poll_scheduler.py` — eliminates TOCTOU race between priority commands (PTT/Tune) and background pollers
- **Python 3.10+ compatibility**: Added `from __future__ import annotations` to `config.py` and `server.py`; removed `asyncio.Lock` from `radio_state.py` dataclass field (was causing RuntimeError on Python 3.9)
- **Removed duplicate `rf_gain` handler** in `server.py`

### Performance Optimizations

- **Initial sync speed**: `initial_state_sync` sleep reduced from 50ms to 20ms (60% faster connection)
- **Log noise reduction**: IF poll debug threshold raised from 50→1000 consecutive errors; TX meter logging throttled to first 5 seconds
- **Class-level state cleanup**: `_tx_meter_first_logged` moved from class-level to instance-level in `poll_scheduler.py`
- **Module-level `import time`**: Added missing import in `poll_scheduler.py`

### Code Quality

- **Debug cleanup**: Removed verbose `_dbg_*` flags and associated logging from `audio_handler.py`
- **Docstring fix**: Corrected misleading sample rate description in `opus_rx.py` (16kHz → 48kHz)
- **Test compatibility**: Updated `FakeCat` mock in `tests/test_poll_scheduler.py` to use `asyncio.Event()` for `_cancel_polls`

### Testing

- **206/206 tests passing** (was 35 failing before fixes)
- Full pytest and unittest coverage maintained

### Documentation

- Created `SECURITY_GUIDE.md` — complete security configuration guide
- Created `QUICKSTART.md` — step-by-step setup guide
- Created `FIXES_SUMMARY.md` — detailed fix documentation
- Created `FINAL_VERIFICATION.md` — verification report
- Created `EXECUTIVE_SUMMARY.md` — executive summary (Chinese)
- Created `COMPLETION_REPORT.md` — completion report (Chinese)
- Updated `DEPENDENCIES.md` — Python version requirement clarified
- Updated `README.md` — reflects current state
- Created `docs/TX_LINK_ANALYSIS.md` — TX audio chain deep analysis report

---

## [v2.1.0] — 2026-07-14 — TX Link Analysis Complete

### Analysis Completed

- **TX audio chain deep review**: Full stack analysis from browser → WebSocket → radio
- **Issues identified**: 2 high-risk, 3 medium-risk, 3 low-risk
- **Key findings**:
  - PTT control path inconsistency (high risk)
  - TX meter polling condition error (high risk)
  - AudioWorklet SAB path not implemented (medium risk)
  - TX Opus availability not checked (medium risk)
  - Unused TxJitterBuffer (medium risk)

### Recommendations

- Fix PTT button to use PTTManager immediately
- Clean up AudioWorklet SAB code within 1 week
- Add TX Opus availability check within 1 week
- Upgrade frontend Opus library within 1 month
- Develop TX end-to-end tests within 1 month

**Status**: Analysis complete, fixes pending implementation

---

## [v2.2.0] — 2026-07-14 — iOS App Analysis Complete

### Analysis Completed

- **FT710Mobile iOS app deep review**: Full stack analysis from SwiftUI → WebSocket → radio
- **Issues identified**: 2 high-risk, 3 medium-risk, 3 low-risk
- **Key findings**:
  - Opus encoder/decoder not implemented (high risk)
  - Dual PTT button implementation (high risk)
  - Audio session configuration incomplete (medium risk)
  - Error handling insufficient (medium risk)
  - Memory management risks (medium risk)

### Recommendations

- Implement Opus codec support immediately
- Unify PTT button implementation
- Add comprehensive error handling
- Implement unit tests
- Consider internationalization

**Status**: Analysis complete, fixes pending implementation

---

## [v1.2.0] — Previous Release

### Features

- Bidirectional Opus audio (RX/TX) with jitter buffers
- Real-time FFT spectrum + waterfall (FT4222 SPI + S-meter fallback)
- PTT safety: dead-man switch, triple verify, forced RX on disconnect
- Graceful TX audio drain before RF drop
- Mobile-first responsive UI (iPhone/iOS Safari optimized)
- Multi-meter telemetry (PWR/ALC/SWR/Id/Vd)
- Memory channels with persistent storage
- 5-tier adaptive background polling
- Dirty-state broadcasting (only changed fields sent to clients)
- PWA support (manifest + service worker)

---

## [v1.0.0] — Initial Release

- Basic FT-710 web control server
- Serial CAT communication via pyserial
- WebSocket-based real-time state updates
- S-meter display
- Frequency/mode/band control
