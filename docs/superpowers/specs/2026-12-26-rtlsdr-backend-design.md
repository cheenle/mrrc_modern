# RTL-SDR 电台后端（`rtlsdr`，RX-only）— 设计（2026-12-26）

把插在 W103D 盒子上的 **RTL-SDR**（RTL2832U）做成 MRRC 的一个**电台后端**：注册键 `rtlsdr`，
`MRRC_RADIO_MODEL=rtlsdr` 选中后，主控制页（`/`）和手机端照常用它 —— 瀑布、S 表、调谐、
模式/带宽、RX 音频；**没有发射**（这块硬件本来也不能发）。

不是 AD-029 的 `/sdr` 公共接收页（那条线走 `sdr_pipe.py` + SDRplay RSP1，原样不动）；
这里走的是「电台」那一套：`/WSradio` + `/WSspectrum` + `/WSaudioRX` 与 `backends/` 抽象。

## 1. 目标 / 非目标

**目标**

- `rtlsdr` 出现在 `backends.known_models()` 与连接设置机型列表；`MRRC_RADIO_MODEL=rtlsdr` 可起。
- 主界面能做的事：调谐（频率 = 设备中心频率，VFO 恒居中）、换模式、换带宽、SPAN（=采样率）
  阶梯、静噪、RF 增益、AF 增益、S 表、瀑布；RX 音频走既有的 Opus/PCM16 扇出、录音、FT8 tap、
  local speaker。
- **RX-only 是硬语义**：`tx_gated` 恒真（`MRRC_ALLOW_UNVERIFIED_TX=1` 也打不开）、
  `set_ptt(True)/set_tune(True)` 永远返回 False、`tx_audio_available=False`、不打开声卡。
- 在 `w103d.vlsc.net` 盒子上落地：停用 OpenWebRX+，盒子切到 `MRRC_RADIO_MODEL=rtlsdr`，
  硬件验收通过（选 B）。

**非目标**

- 不做发射、不做 WFM 立体声、不做 RDS / 数字模式解调、不做多 SDR / 多调谐器。
- 不改 `/sdr`（AD-029）与 SDRplay 厂商栈，不复用它的 `sdr_pipe` 进程模型。
- 不改客户端（Web / Android / iOS）协议；它们靠 fullState 的表驱动（`modes`、`bands`、
  `filterTables`、`scope_spans`、capabilities）。
- 不做桌面安装包（PyInstaller 线）：`librtlsdr0` 只进盒子镜像；桌面上该后端连不上设备，
  照「设备缺失」降级（UI 显示未连接 + 原因）。

## 2. 证据：盒子、设备与已有事实

全部来自 `~/HAM/w103d-deploy/DEPLOYMENT.md`（2026-12-25 OpenWebRX+ 部署记录）与本轮现场核对：

| 事实 | 值 |
| --- | --- |
| 盒子 | `MRRC-BG1SB` / `w103d.vlsc.net` / `192.168.1.57`，Armbian aarch64 4 核 2 GB，MRRC 1.29.38 |
| 设备 | `0bda:2832` RTL2832U + **Fitipower FC0013**，序列号 `77771111153705700`，`Bus 001 Dev 004` |
| 库 | Debian `librtlsdr0` 0.6.0（`/usr/lib/aarch64-linux-gnu/librtlsdr.so.0`，osmocom 标准 API）；`/usr/include/rtl-sdr.h` 未装（ctypes 不需要） |
| 内核 | `dvb_usb_rtl28xxu` / `rtl2832` / `rtl2832_sdr` 已加载（librtlsdr 会自动 detach；黑名单见 §6） |
| 权限 | `60-librtlsdr0.rules` = `MODE=0660 GROUP=plugdev`；`mrrc` 用户**不在** plugdev ⇒ 必须有自己的 udev 规则或组（§6 选 udev 0666，照 `66-sdrplay.rules` 的先例） |
| 采样率 | RTL2832U 只接受 **225001–300000** 与 **900001–3200000**；512 k 被拒（实测）；1.024/2.048/2.4/3.2 M 可用 |
| 调谐极限 | FC0013 tuner 只能 **≥13.5 MHz**（13.4 M 及以下 `no valid PLL combination found`）；以下要走 direct sampling |
| direct sampling | 这块板的 ADC 输入没引出：`direct_sampling=2` 只出 1-LSB 直流（I/Q 都试过）⇒ 13.5 MHz 以下只有噪底 |
| 增益 | FC0013 增益寄存器不响应（`g 19.7` 与 `-30` 收到逐位相同）；驱动层照常调 API，见 §8 限制 |
| 现状 | `openwebrx.service`（OpenWebRX+，8073 端口）占着这颗 dongle：`rtl_connector -d 77771111153705700 -s 1024000 -e 2 -g 19.7 ...` |
| MRRC 现有 | `/sdr` 404（`MRRC_SDR_PASSWORD` 未设）；`/usr/local/lib/libsdr_dsp.so` 与 SDRplay 栈已装（AD-029） |

**`sdr_dsp.c` 的硬约束**（复用它的前提，读 `sdr_dsp.c:76-90,180-200`）：

- `sdr_dsp_create(fs_in, fs_out, max_ch)` 要求 `fs_in / 96000` 是整数（`dec1`，2..512）；
- WFM 第三条管线要求 `fs_in / 480000` 是整数；
- 非 WFM：`bw_hz < fs_out`（48 kHz）；WFM：`bw_hz < fs_in * 0.5`。
- 本设计的采样率阶梯 **0.96 / 1.44 / 1.92 / 2.4 / 2.88 MHz** 全部满足（见 §4/D4）。

**sdr_dsp 的 `rms` 输出在 AGC 之后**（`sdr_dsp.c:455-465`：`v *= c->agc` 后才算 RMS）
⇒ 它只能当「有没有信号」的静噪/电平指示，**不能当绝对 S 表**（D9）。

## 3. 决策

**D1 — 新包 `backends/rtlsdr/`，注册键 `rtlsdr`。**
`_BACKENDS["rtlsdr"] = ("backends.rtlsdr.backend", "RTLSDRBackend")`；
`DISPLAY_NAME = "RTL-SDR (RTL2832U)"`，`VERIFIED = False`（未做整机验收前照 AD-019 的惯例标）。
不动 `/sdr`、`sdr_pipe.py`、SDRplay 栈。

**D2 — 设备访问走 ctypes 直接调 `librtlsdr.so.0`，不写 C shim、不起子进程。**

- 与 SDRplay 不同（`sdr_api_shim.c` 的存在是因为 `DeviceParamsT` 嵌套十几层、ctypes 镜像布局
  必错），librtlsdr 的 API 是 ~15 个扁平函数（`rtlsdr_open/close/set_sample_rate/
  set_center_freq/get_tuner_gains/set_tuner_gain_mode/set_tuner_gain/set_freq_correction/
  set_direct_sampling/reset_buffer/read_sync/get_tuner_type/get_device_name`）。
- 不需要编译：镜像只多一个 `apt` 包 `librtlsdr0`；`mrrc_update.sh` 不必重建新 `.so`。
- 否决 `rtl_tcp` 子进程：多一个进程 + TCP 回路 + 无效帧格式，收益为零；`rtlsdr_read_sync`
  阻塞读一个块就够（D5 的工作线程里）。
- 库路径：`ctypes.CDLL("librtlsdr.so.0")`（`ldconfig` 认识）；可用 `MRRC_RTLSDR_LIB` 覆盖便于单测。
  `rtl.py` 接受注入的库对象（测试用假库，不需要硬件）。

**D3 — 解调复用 `sdr_dsp.so`（单通道、offset 0），频谱自算 FFT。**

- 与 `/sdr` 同一份 C 库、同一套 `MODE_AM/USB/LSB/CW/NFM/WFM` 编号（`sdr_dsp_binding.py` 的
  `Channelizer`）。`Channelizer(fs_in, 48000, max_ch=1)`，通道 0 = VFO（offset 0）。
- 频谱：numpy `rfft`，块 8192 点（Hann）→ 4096 个幅度 bin → 折叠补零对齐到 850 个
  （`WF_SIZE`）取**平均**（不是最大值：单点尖峰会把整列拉亮）→ dB → 0..255（高 = 强）。
  约 10 fps 更新（与 FT-710 ~11 fps 同量级；`/WSspectrum` 的 30 Hz 调度与 AD-025 档位不动）。
- 否决：在 `sdr_pipe.py` 里加个 rtlsdr 分支然后想办法把它的帧转成电台帧 —— 那是两条
  协议硬接在一起，且 `/sdr` 页面的「多听众共享一个调谐器」语义和电台的「一个 VFO」不同。

**D4 — SPAN = 采样率，阶梯 `{0: 960k, 1: 1.44M, 2: 1.92M, 3: 2.4M(默认), 4: 2.88M}`。**

- 每个都是 librtlsdr 合法率（900001–3200000）且满足 sdr_dsp 两条整数约束：
  `fs/96k` = 10/15/20/25/30，`fs/480k` = 2/3/4/5/6。
- `scope_spans` 的形状照 Flex（`{index: {"name", "freq"}}`），`scope_type="rtlsdr"`，
  `scope_axis_from_pan=False`（VFO 恒居中，前端按居中轴画即可）；`scope_start_freq = center − fs/2` 仍写，供一致性。
- 切 SPAN：`rtlsdr_set_sample_rate` → 重建 `Channelizer(new_fs)`（旧通道滤波器历史作废）→
  重设当前 mode/bw → 更新频谱轴。失败（库拒绝/读回不一致）回滚旧率并返回 False。
- 默认取 `MRRC_RTLSDR_SAMPLE_RATE`（2400000）；能在阶梯里找到就作为初始 `scope_span`。

**D5 — 线程模型：一个引擎工作线程 + 事件循环只读快照。**

- `RTLSDRService`（engine）持有设备与 `Channelizer`；**工作线程**循环：
  `rtlsdr_read_sync`（一次一块 = `fs × 20 ms` 个复样本）→ [每 ~100 ms] FFT 快照 →
  `Channelizer.process(iq, 1)` → 48 kHz PCM 20 ms 块进 `deque(maxlen=…≈255)`（丢旧不阻塞）
  → 通带功率（pre-AGC）更新 S 表/静噪测度。
- 控制都在**命令队列**里由工作线程在块边界应用（set frequency/mode/bw/gain/squelch/
  sample_rate），事件循环的 asyncio 方法只入队并等结果（不持有 DSP 状态锁）；
  配置与重配不能在 `sdr_dsp_process` 中途发生（它的滤波器历史不是线程安全的）。
- 事件循环侧：`ScopeProducer` 的 emit loop（10 fps）读快照写 `ScopeHandler` 并调 `on_frame`；
  `AudioHandler.read_rx_chunk()` 从队列取块（非阻塞）；`PollScheduler` 的 getter 读快照。
- **`keeps_running() → True`**：RX 音频与频谱同源，最后一个 `/WSspectrum` 断开不能停引擎
  （照 `backends/yaesu/scu_lan/scope.py:113` 的先例，`ws_spectrum` 会读它）。
- 设备打开/关闭、reopen 都在工作线程做（`connect()` 里 `asyncio.to_thread`）。

**D6 — RX-only 是硬语义。**

- `capabilities.tx_gated = True` **无条件**（不读 `config.ALLOW_UNVERIFIED_TX`；`VERIFIED=False`）。
- `set_ptt(True)` / `set_tune(True)` → False；`set_ptt(False)` / `set_tune(False)` → True（放手永远允许）。
- `tx_audio_available = False` ⇒ `_pcm16_tx_supported()` 自动拒绝 PCM16 TX；
  `start_tx()` → False、`feed_tx_audio()` 丢弃并计数、`stop_tx()` 无操作。
- `create_audio_handler()` 返回自己的 handler（不构造 PyAudio ⇒ 不碰声卡、不依赖 USB 声卡）。
- 其余发射相关能力位全 False（见 §4 表）。

**D7 — `model_connection("rtlsdr") = {"transport": "usb", "host_required": False}`。**

- 现有只有 `serial | network` 两种 transport，所有 `== "network"` 的分支在没有第三种时会把
  usb 当串口（要求 `MRRC_SERIAL_PORT`、启动日志印 `serial port:`、`first_run` 去探串口）。
- 改动点（逐处改为「只对 serial 要求端口 / 只对 network 要求 host」）：
  - `server.py::_serial_port_problem()`：`transport == "serial"` 才报；
  - `server.py` 启动日志：加 usb 分支（印设备标识，不印串口/主机）；
  - `server.py::/api/setup` 校验与保存：usb 不要求串口也不要求 host，不清空既有音频设备字段；
  - `macos/first_run.py::_uses_network` / `needs_first_run`：usb 视为 link_ready（无端口可等）；
  - `static/modules/connection_settings.js::update()`：usb 把串口与网络两组字段都藏掉；
  - `static/index.html` 的机型 `<select>` 加 `<option value="rtlsdr">RTL-SDR（仅接收）</option>`。
- `model_verification()` 加 `backends.rtlsdr.backend` 分支（像 sunsdr/flex 一样 import 取
  `DISPLAY_NAME`/`VERIFIED`）。
- `diag_tool_for()`：`model == "rtlsdr"` → `_diag_rtlsdr.py`（§9）。

**D8 — 打包：`librtlsdr0` 进 `packages.txt`；`libsdr_dsp.so` 的构建移出 `MRRC_SDR` 门；新增 udev + DVB 黑名单。**

- `packages.txt` 加 `librtlsdr0`（69 KB，两条镜像线都装；桌面线不受影响）。
- `libsdr_dsp.so` 是**本项目自有**的纯 C 库（无厂商许可证），现在又被 `rtlsdr` 后端解调依赖；
  `MRRC_SDR=off` 仍然跳过 SDRplay 厂商栈（`libsdrplay_api`、`sdrplay_apiService`、
  `66-sdrplay.rules`、`mrrc-sdrplay.conf`、`sdr-api-shim`），但 `libsdr_dsp.so` **总是**构建。
  对应的 `tests/test_sdr_packaging.py::test_off_switch_skips_everything` 随之改为
  「off 跳过厂商栈全部件、但 dsp 库仍在」（有意变更，不是放过）。
- 新增 `/etc/udev/rules.d/66-rtlsdr.rules`（照 `66-sdrplay.rules` 先例，`MODE:="0666"`，
  `0bda:2832` 与 `0bda:2838`）；`mrrc` 用户不在 `plugdev`，不开组。
- 新增 `/etc/modprobe.d/mrrc-rtlsdr.conf`：`blacklist dvb_usb_rtl28xxu`、
  `blacklist rtl2832`、`blacklist rtl2832_sdr`（避免内核 DVB/`swradio0` 抢设备；
  librtlsdr 虽会 detach，但内核模块会反复 re-probe）。
- `linux/mrrc_update.sh` 幂等补：写以上两个文件（`udevadm control --reload` + trigger，
  已有不覆盖用户改动）、`libsdr_dsp.so` 在 `sdr_dsp.c` 存在时总是重建（不再看 `MRRC_SDR`）。
- 这两件事**都不碰 SDRplay 厂商栈**（`mrrc_update.sh` 的既有守卫不变）。

**D9 — S 表与静噪共用一个绝对测度：FFT 通带功率（原始 IQ，pre-AGC）。**

- 从频谱 FFT（或单独对通带做块均方）取当前解调带宽内的功率 → dBFS；
  映射到 Flex 同口径的 −140…−20 dBm（`raw_to_dbm` / `raw_to_s_unit` 同 Flex：S9 = −73 dBm，
  6 dB/S 单位）。换算偏移是**估计**（无绝对校准）⇒ `unverified_meters=("s_meter",)`，文档写明。
- 静噪：UI 0–100 → 该测度的阈值；低于阈值时输出**等长静音块**（节拍不变）。
- 否决：用 `sdr_dsp` 的 `rms`（D 证据：它在 AGC 后，随增益/信号自适应，不是绝对电平）。

**D10 — direct sampling 自动切换（`MRRC_RTLSDR_DIRECT_SAMPLING`: `auto`(默认) / `off` / `i` / `q`）。**

- `off`：只用 tuner；`i`/`q`：一直用 direct sampling 1/2；
- `auto`：`set_center_freq` 失败（tuner PLL 锁不上，返回值≠0 或读回不符）时：
  **先** `set_direct_sampling(2)` 再 `set_center_freq`；调回 tuner 可覆盖的频率时
  **先** `set_center_freq` 再 `set_direct_sampling(0)`（openwebrx 那两处补丁的同一条教训：
  顺序反了会在 PLL 失败时把 connector 杀掉）。仍失败 → 保持旧频率、返回 False、日志一行。
- 对这块 FC0013：13.5 MHz 以下 `auto` 会切 Q 支路（实际只有 1-LSB 直流 ⇒ 噪底）。
  文档写明「这块板收不到 13.5 MHz 以下；换 R820T2/V3 就真能收」。

**D11 — W103D 部署（选 B）。**

1. 部署新代码到 `/opt/mrrc_modern`（rsync / `mrrc_update.sh`），`systemctl restart mrrc-modern`。
2. `sudo systemctl disable --now openwebrx`（释放 dongle，且不再被客户端连接拉起）。
3. `env` 里 `MRRC_RADIO_MODEL=rtlsdr`（其余 `MRRC_RTLSDR_*` 走默认）。
4. 重启并验收（§9）。
5. 回滚：`MRRC_RADIO_MODEL=ft710` → 重启 → `systemctl enable --now openwebrx`。

## 4. 能力面对照（后端表 → 主界面）

| 项 | 取值 |
| --- | --- |
| `ui_modes` | `["LSB","USB","CW-U","AM","FM","WFM"]` |
| `MODE_NUMBERS` | LSB=1, USB=2, CW-U=3, AM=4, FM=5, WFM=6（内部映射到 sdr_dsp：AM=0,USB=1,LSB=2,CW=3,NFM=4,WFM=5） |
| `filter_tables()` | `voice=[(0,1800),(1,2400),(2,3000),(3,3600)]`、`narrow=[(0,200),(1,500),(2,1000)]`、`narrowModes=["CW-U"]`、`voiceCycle=[0,1,2,3]`、`narrowCycle=[0,1,2]`、`fixed={"AM":6000,"FM":12500,"WFM":200000}` |
| `BANDS` | 160m/80m/60m/40m/30m/20m/17m/15m/12m/10m/6m/2m/70cm + `FM 广播`（88–108 MHz，默认 97.4 M）+ `航空`（118–137 MHz，默认 121.5 M）；形状同 FT-710（name/start/end/default_freq） |
| `scope_spans` | 阶梯 D4；默认 `MRRC_RTLSDR_SAMPLE_RATE` 对应档（2400000 → index 3） |
| `capabilities` | `model_name="rtlsdr"`、`audio_rx_rate=48000`、`audio_tx_rate=48000`、`audio_name_hints=()`、`scope_type="rtlsdr"`、`scope_spans=…`、`verified=False`、`tx_gated=True`、`unverified_meters=("s_meter",)`、`filter_model="width_table"`、`has_squelch/has_rf_gain/has_af_gain=True`；其余 `has_*=False`（atu/auto_notch/noise_reduction/noise_blanker/compressor/split/vfo_b/radio_power/mic_gain/nr_level/nb_level/agc_threshold/monitor/vd_id_meters/swr_scan） |
| `state_tables()` | `mode_num_to_name`、`get_band_for_frequency`、`get_filter_hz`、`raw_to_dbm`、`raw_to_s_unit`（−140…−20 dBm / S9=−73） |

行为语义：

- `set_frequency(hz)` / `get_frequency()`：设备中心频率（VFO A；`active_vfo` 恒 "A"）。
  范围 `10 kHz – 2 GHz`（与 SdrHub 同界，硬件再收窄）。
- `set_mode(mode_num)`：切 `sdr_dsp` 模式 + 该模式的默认带宽（AM 6k / FM 12.5k / WFM 200k；
  SSB/CW 保留当前档位，越界则回默认 3.0k / 500 Hz）。
- `set_filter_width(index)` / `get_filter_width()`：按当前模式的表（voice/narrow/fixed）映射到
  `sdr_dsp` 带宽；`fixed` 模式拒绝改（返回 False）并保持固定值。
- `set_squelch(0..100)`、`set_rf_gain(0..100)`（→ 最近合法 tuner 增益档；`get_rf_gain` 返回当前档）、
  `set_af_gain(0..100)`（引擎 PCM 缩放，默认 100）。
- `set_scope_span(index)` → D4；`set_scope_mode(0)` 接受、其余 False；`set_scope_speed` 存储不回放。
- `get_s_meter()`：D9 的 raw 0..255。
- `get_ptt()` 恒 0；`get_info()` / `get_radio_info()` 返回设备名/调谐器/采样率/增益。
- `initial_state_sync()`：`vfo_a_freq`、`active_vfo="A"`、`mode`、`filter_width`、
  `af_gain`、`rf_gain_raw`、`squelch`、`scope_span`、`s_meter`；其余走 RadioState 默认。
  （键名取自 `RadioState.from_sync_result` 的字段名，与 SunSDR 的 `initial_state_sync` 同形。）
- 没有实机的控制（AGC/DNR/contour/compressor/tuner/VFO-B/split/power/RIT/XIT/monitor/…）
  一律 `False`/`None`（与 Flex 的「不撒谎」做法一致），由能力位隐藏按钮。

## 5. 模块清单

| 文件 | 职责 |
| --- | --- |
| `backends/rtlsdr/__init__.py` | 包标记（薄） |
| `backends/rtlsdr/rtl.py` | 唯一接触 `librtlsdr.so.0` 的 ctypes 层：`RTLDevice`（open/close/set_sample_rate/set_center_freq/get_tuner_gains/set_tuner_gain_mode/set_tuner_gain/set_freq_correction/set_direct_sampling/reset_buffer/read_sync/get_tuner_type/get_device_name/get_tuner_gain）；纯函数 `pick_gain_step(gains, want_db)`、`valid_sample_rate(fs)`、`span_ladder_fs(index)`、`direct_sampling_for(fs/auto)`；库加载可注入（测试假库） |
| `backends/rtlsdr/engine.py` | `RTLSDRService`：设备 + 工作线程 + 命令队列 + `Channelizer`（max_ch=1）+ 频谱快照 + PCM `deque` + S 表/静噪测度；`start()/stop()`、setter（频率/模式/带宽/静噪/增益/AF/采样率）、`read_pcm()`、`spectrum_snapshot()`、`s_meter_raw`、`connected`、`last_error` |
| `backends/rtlsdr/audio.py` | `RTLSRDAudioHandler`：AudioHandler 同形表面（见 §5.1） |
| `backends/rtlsdr/scope.py` | `RTLSDRScopeProducer`：`ScopeProducer` + `keeps_running()→True`；10 fps 写 `ScopeHandler`（`spectrum_rx1` 850 bin、`spectrum_rx2` 0、`scope_mode=0`、`scope_span`、`scope_start_freq`、`last_update`、`_frame_count`、`s_meter=-1`）+ `on_frame` |
| `backends/rtlsdr/backend.py` | `RTLSDRController`（cat 代理，实现全部抽象面）+ `RTLSDRBackend(RadioBackend)`（`_make_delegate` 补齐，同 Flex）；表/能力/工厂（`create_audio_handler`、`create_scope_producer`）；`DISPLAY_NAME`/`VERIFIED`/`MODEL_KEY` |
| `_diag_rtlsdr.py` | 只读体检（D11 验收 + 现场）：设备列表/名称/调谐器/增益表/采样率读写、各频点调谐与 30 ms RMS、直采开关往返、出可粘贴 Markdown 报告；**不发射**（本来也没有发射通路） |
| `tests/test_rtlsdr_*.py` | §9 |

### 5.1 `RTLSRDAudioHandler` 表面（与 Flex/SunSDR 同形）

`start_rx()→True`、`stop_rx()`、`restart_rx()`、`read_rx_chunk()->bytes|None`（20 ms 48 kHz int16，
非阻塞，丢旧保新）、`note_rx_chunk(pcm)`、`rx_silent_seconds()`、`encode_rx_audio(pcm)`
（Opus 标签帧 / PCM 回退，布局与 `AudioHandler` 逐字节一致）、`device_rates` 属性
（`{"rx":48000,"tx":48000}`，与 Flex 一样是 property，`server.py` 按属性读）、
`tx_audio_available=False`、`start_tx()→False`、`stop_tx()`、`feed_tx_audio()`（计数丢弃，不抛）、
`write_tx_chunk()`、`tx_stats()`（同键）、`tx_queue_frames()→0`、`has_pending_tx_audio()→False`、`close()`。

## 6. 配置（新增 env，全部只读一次；`config.py`）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `MRRC_RTLSDR_SAMPLE_RATE` | `2400000` | 初始采样率（= SPAN）；必须落在阶梯里，否则回落 2400000 并告警 |
| `MRRC_RTLSDR_GAIN_DB` | 空 = 自动增益模式 | 设了数字 → 手动模式 + 最近合法档（`rtlsdr_get_tuner_gains`） |
| `MRRC_RTLSDR_PPM` | `0` | `rtlsdr_set_freq_correction` |
| `MRRC_RTLSDR_DIRECT_SAMPLING` | `auto` | `auto` / `off` / `i` / `q` |
| `MRRC_RTLSDR_DEVICE` | 空 = 第 0 个 | 序号或序列号；空 = 第一个设备 |
| `MRRC_RTLSDR_LIB` | `librtlsdr.so.0` | 库路径覆盖（测试/非标准安装） |

`packaging/common/profiles/rtlsdr.env`：只写 `MRRC_RADIO_MODEL=rtlsdr`（照 g90.env 的做法）。

## 7. 降级 / 错误处理

| 情况 | 行为 |
| --- | --- |
| 没插设备 / 没权限 / 被占用（如 OpenWebRX 还在跑） | `connect()` → False，日志点名原因（`rtlsdr_open` 返回 / `librtlsdr` 缺失）；server 照常起 UI（`serial_connected=false`），`reconnect_loop()` 1→30 s 退避重试直到设备出现 |
| 读失败 / 拔出 | 工作线程退出 → `connected=False` → PollScheduler 的 watchdog 走 `reconnect_loop()`；恢复后回到上次频率/模式/SPAN |
| 调谐失败（如 FC0013 <13.5 MHz 且 direct sampling 也失败） | 保持旧频率，`set_frequency` 返回 False → 既有 `frequency` 错误路径回 toast |
| 采样率切换失败 | 回滚旧采样率 + 重建旧 Channelizer，返回 False |
| 库缺失（桌面包） | `connect()` False，原因 `librtlsdr not found`；其余功能不受影响 |
| 设备忙（另一个进程占着） | `rtlsdr_open` 失败/`usb_claim_interface` 失败 → 原因里带「设备被占用」 |

## 8. 已知限制（写进操作手册）

- 这块 FC0013 增益寄存器不响应（§2 证据）⇒ RF 增益滑块对**这块** dongle 没有可听变化；
  换 R820T2/V3 正常。
- 这块 FC0013 tuner 只能 ≥13.5 MHz，direct sampling 未引出 ⇒ 160m–15m 收不到真信号（只有噪底）；
  文档给出「换 dongle 或加 HF 上变频器」的说明。
- S 表是估计值（D9，未校准）。
- WFM 单声道；无 RDS。
- 同时只支持一个 RTL-SDR 设备（`MRRC_RTLSDR_DEVICE` 选一个）。

## 9. 测试与验收

**离线单测（进 `python -m unittest`，不需要硬件）**

- `tests/test_rtlsdr_rtl.py`：纯函数（`pick_gain_step` 边界/空表、`valid_sample_rate` 各档/非法值、
  直采决策、阶梯映射）；`RTLDevice` 用**假的 librtlsdr 库对象**验证调用序列与参数
  （如 direct sampling 的顺序：先 DS 再设频 / 先设频再关 DS）。
- `tests/test_rtlsdr_engine.py`：假设备（可控 IQ 生成器）→ 频谱快照 850 bin / 值域 0..255；
  PCM 队列 20 ms 块；`sdr_dsp` 参数（mode/bw/offset 0）随 set_mode/set_filter_width 变化；
  调谐 → 设备收到新频；静噪门；SPAN 切换重建 Channelizer；读错误 → `connected False`。
- `tests/test_rtlsdr_backend.py`：`known_models()` 含 `rtlsdr`；`model_verification()` 条目；
  `model_connection("rtlsdr") == {"transport":"usb","host_required":False}`；capabilities
  （`tx_gated is True` 即使 `MRRC_ALLOW_UNVERIFIED_TX=1`）；`set_ptt(True)`/`set_tune(True)` False；
  表（bands/modes/filter_tables/state_tables/scope_spans）；`diag_tool_for` → `_diag_rtlsdr.py`；
  `RTLSDRController` 进 `tests/test_backend_controller_contract.py::CONTROLLERS`。
- `tests/test_rtlsdr_scope.py`（或并入上面的 backend 测试）：producer 写 ScopeHandler 字段、
  调 `on_frame`、`keeps_running()` True；audio handler 表面（`tx_audio_available=False`、
  `encode_rx_audio` 布局、`read_rx_chunk` 丢旧保新）。
- `tests/test_server_rtlsdr.py`：`_serial_port_problem()` 对 usb transport 静默；
  `/api/setup` 对 `rtlsdr` 不要求 serial_port / host；`_serial_port_problem` 与日志分支。
- `tests/test_sdr_packaging.py` 更新：`MRRC_SDR=off` 仍跳过 SDRplay 厂商栈全部件，
  但 `libsdr_dsp.so` 仍构建；新增断言 `librtlsdr0` 在 `packages.txt`、`66-rtlsdr.rules`、
  `mrrc-rtlsdr.conf` 在服务层与 `mrrc_update.sh`。

**硬件验收（w103d.vlsc.net，§D11 部署后）**

| 项 | 判据 |
| --- | --- |
| 连接 | 日志 `Radio model: rtlsdr …`、`/api/health` connected、`/WSradio` fullState `serial_connected=true`、`model=rtlsdr` |
| 瀑布 | `/WSspectrum` 帧在动（1701 B / 851 B 均正常），调谐 106.04 MHz 能看到 FM 台峰 |
| 音频 | `/WSaudioRX` 解出 106.04 MHz WFM 可听；切 14.27 MHz USB/AM 等各模式有输出（纯噪底也应有电平） |
| 控制 | 改频率/模式/带宽/SPAN/静噪/RF增益/AF增益 → 状态与音频跟随；SPAN 阶梯 5 档切换成功 |
| RX-only | PTT/TUNE 被拒（UI 显示门禁）、`/api/health` 无 TX、无 TX 音频上行协商成功 |
| 恢复 | 拔插 dongle → 不可用 → 自动重连 |
| 记录 | `_diag_rtlsdr.py` 报告存档（`docs/rtlsdr_backend.md` 写明日期/机器/结论） |

## 10. 文档同步

| 改动 | 同步项 |
| --- | --- |
| 新 AD | `SDD/08` **AD-047：RTL-SDR 只收电台后端（`backends/rtlsdr/`，usb transport，RX-only 硬语义）** |
| transport 第三种形状 | `SDD/12`（连接/配置表）、`SDD/07`（设备面） |
| 环境变量 | `SDD/12` §12.2 表（`MRRC_RTLSDR_*`） |
| 模块职责 | `AGENTS.md` 模块表（`backends/rtlsdr/` 行 + 打包行）、`README.md` |
| 打包 | `packaging/box/README.md`、`docs/w103d_pack.md`（udev/blacklist/`librtlsdr0`） |
| 操作手册 | **`docs/rtlsdr_backend.md`**（限制 §8、`_diag_rtlsdr.py`、增益/直采说明、部署与回滚） |
| 测试 | `tests/README.md` 模块与用例数 |
| 版本历史 | `SDD/14` 新条目 + `SDD/README.md` Quick Facts；`CHANGELOG.md` 条目（发版时随版本行） |

## 11. 风险

| # | 风险 | 处置 |
| --- | --- | --- |
| R1 | 这块 FC0013 接收质量差（增益失效、低频段盲区）→ 验收「听不到」被误判成后端问题 | 先用频谱/电平/S 表等客观量验收；文档写清硬件限制 |
| R2 | `rtlsdr_read_sync` 在工作线程阻塞；断开/关设备时线程卡住 | `close()` 走 `rtlsdr_cancel_async`/close 强制返回；工作线程 daemon + 超时日志 |
| R3 | 2.4 MSPS 的 CPU 开销叠加 FT-710/FT8 老负载 | 验收时测 CPU；阶梯里还有更低采样率（0.96/1.44 M）可退 |
| R4 | 切 SPAN（采样率）在 librtlsdr 内部会 reset 流，可能短暂丢样 | 切换后清空 PCM 队列（避免陈旧帧混入）；失败回滚 |
| R5 | `usb` transport 的新分支漏改（某处仍当串口） | 单测钉住 `_serial_port_problem`/`/api/setup`/`first_run`；grep 里搜 `== "network"` 的每一处改成显式判定 |
| R6 | OpenWebRX+ 仍在跑时 `rtlsdr_open` 被占 | 部署步骤先 `disable --now openwebrx`；错误原因里点名「设备被占用」 |
