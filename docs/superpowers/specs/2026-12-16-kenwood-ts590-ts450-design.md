# Kenwood TS-590S / TS-450SAT 后端 — 设计（2026-12-16）

把 **Kenwood TS-590S** 与 **Kenwood TS-450SAT** 加成两个可选机型
`ts590`、`ts450`，共享一个新的 Kenwood ASCII-CAT 家族包 `backends/kenwood/`。

两台真机都在操作员手上（TS-590S 一根 USB 线：虚拟 COM + 内置 USB 声卡；
TS-450SAT 走传统 6-pin CAT + 外置声卡），验证目标是 **W103D 盒子（Armbian）**。
实施顺序：离线规格 → 盒子上真机诊断 → 回填画像 → 翻 `verified` → 盒子线 FP 交付。

## 1. 目标 / 非目标

**目标**：`ts590` / `ts450` 出现在连接设置的机型列表里；能调谐、换模式、读 S 表、
用各自支持的面板控件（TS-590：功率/AF/RF/SQ/MIC/AGC/NB/NR/KS/KP/天调/天线/开关机/分频；
TS-450：可用的基础项）、在闸门放开后发射；RX/TX 音频经既有 `audio_handler`；
瀑布走 S 表合成（两机都没有频谱输出）。

**非目标**：频谱/瀑布数据源（`scope_type="none"`）；TS-590SG 或 TS-450S（无天调）
单独建模；数据子模式的独立 UI 模式（`DA` 见 D6）；桌面安装包重建（两条线独立编号，
桌面线下次例行发版顺带带上代码）。

## 2. 证据

### 2.1 Hamlib（master，2026-12-16 抓取；`rigs/kenwood/`）

| 事实 | 值 | 出处 |
| --- | --- | --- |
| 两机同属一个 Kenwood 核（同一文件，按 caps 区分） | `kenwood.c`，caps 在 `ts450s.c` / `ts590.c` | `local.mk` 源文件表 |
| ID | TS-450S=`010`、TS-590S=`021`、TS-590SG=`023` | `kenwood.c:112` / `:123` / `:125`（整数表 `:83` / `:93` / `:95`） |
| 串口（TS-450） | 1200–4800，8 data，**2 stop**，无校验，**硬件流控** | `ts450s.c` caps（`serial_rate_min/max`、`serial_stop_bits=2`、`serial_handshake=HARDWARE`） |
| 串口（TS-590S） | 4800–115200，8 data，1 stop，无校验，流控字段同标 HARDWARE | `ts590.c` caps（`serial_rate_min=4800`、`max=115200`、`serial_stop_bits=1`） |
| 超时 / 重试 | TS-450 1000 ms / 10；TS-590 500 ms / 3 | 两 caps `.timeout` / `.retry` |
| TS-450 **没有 `PS`** | `has_ps = 0` 的机型列表含 TS450S | `kenwood.c:1425-1436` |
| TS-450 首次 `ID` 不稳 | open 时失败会隔 200 ms 再试一次 | `kenwood.c:1545-1548` |
| 频率 | `F<A\|B><11 位>` 写、`FA`/`FB` 读（读回 13 字节） | `kenwood.c:2589`（写）、`:2742`（读） |
| 模式码 | `0` 无 / `1` LSB / `2` USB / `3` CW / `4` FM / `5` AM / `6` FSK / `7` CWR / `9` FSKR（`8`=DIG 仅 SDRPlay） | `kenwood.h:62-73` |
| 设模式 | `MD<digit>` | `kenwood.c:3236` |
| TS-450 读模式 | 走 `IF;`（`get_mode_if`），不是 `MD` 查询 | `ts450s.c` caps `.get_mode = kenwood_get_mode_if`；`kenwood.c:3595+`（`info[29]`） |
| TS-590S 读模式 | 走 `SF0`/`SF1`（15 字节，模式在末位），失败回落旧法 | `ts590.c:331-368` |
| TS-590S 宽度 | `FW`（CW/RTTY）或 `SH`+`SL`（SSB/AM） | `ts590.c:370-435` |
| PTT | `TX` / `RX`（另有 `TX0`/`TX1` 区分 mic/data；TS-2000 才加 `VX0`） | `kenwood.c:5780-5835` |
| S 表 | TS-590S/SG 用 `SM0`（len=3），其余（含 TS-450）用 `SM`（len=2）；`raw*4-54`（无曲线时） | `kenwood.c:4419-4490` |
| S 表曲线（TS-590） | `TS590_STR_CAL`：raw 0→−60、15→0、30→+60 dB | `ts590.c:64-74` |
| 功率（设定） | `PC%03d`（瓦特） | `kenwood.c:4061` |
| AF | `AG` 三种形态自动探测（`AG` / `AG0` / `AG0xxx`）；AF 范围 0–255 | `kenwood.c:4655+` |
| MIC 增益 | `MG%03d` | `kenwood.c:4118` |
| RF/SQL | `RG%03d`（×255）、`SQ0%03d`（或 `SQ%d%03d`） | `kenwood.c:4124-4150` |
| AGC | 通用 `GT%03d`；TS-590 覆盖为 `GT%02d`（0/1/5/10/20） | `kenwood.c:4152`；`ts590.c:617-640` |
| CW 音调 | 通用 `PT%02d`；TS-590 覆盖为 EX 菜单 40（`(pitch−300)/50`） | `kenwood.c:4262`；`ts590.c:673-679`、`:1075-1085` |
| CW 速度 | `KS%03d` | `kenwood.c:4267` |
| NB / NR | 开关 `NB0/1`、`NR0/1/2`；电平 `NL%03d`、`RL%02d`（TS-590） | `kenwood.c:4976-5060`；`ts590.c:552-560` |
| 压缩 | 开关 `PR0/1`、电平 `PL%03d%03d` | `kenwood.c:5009`、`:4287` |
| VOX / TONE / LOCK / AIP / ANF / RIT / XIT | `VX`、`TO`、`LK`（TS-590 `LK%c0`）、`MX`、`NT`、`RT`、`XT` | `kenwood.c:5021-5072`；`ts590.c:481-498` |
| 天调（TS-590） | 开关 `AC1<0\|1>0`（`AC100`/`AC110`），调谐 `AC111` | `ts590.c:489-495`、`:528-537`；`kenwood.c:6405` |
| 天线（TS-590） | `AN1`/`AN2`（读 `AN` 5 字节） | `kenwood.c:5592-5690` |
| 分频 / VFO | `FR<0\|1\|2>`、`FT<0\|1>`；`FB` 读 B 频 | `kenwood.c:2121+`、`:1866+` |
| 开关机 | `PS1`/`PS0`（TS-450 无） | `kenwood.c:6062+`；`:1425` |
| 数据子位 | `DA0/1`（TS-590S/SG 支持；读 `DA` 3 字节） | `kenwood.c:3084`、`:3536` |
| 滤波（TS-450） | `FL<f1><f2>` 码（250/500/2.7k/6k/12k） | `kenwood.c:2983-3008`（`FL010009`/`FL009009`/`FL007007`/`FL005005`/`FL002002`） |
| 静噪/拒收 | 命令被拒回 `?;` | `kenwood.c:636`（`question_mark_response_means_rejected`） |
| TX 表（TS-590） | 一条 `RM;` 回 `RM1<swr>;RM2<comp>;RM3<alc>;` | `ts590.c:691-740` |

### 2.2 官方手册（Kenwood）

| 事实 | 值 | 出处 |
| --- | --- | --- |
| TS-590S 波特率/停止位表 | 4800→**2 stop**；9600/19200/38400/57600/115200→1 stop；菜单 61（COM）/ 62（USB）；改后需重启电台 | TS-590S 日文手册「通信速度とストップビットの設定」（PC 控制章） |
| TS-590S USB 声卡 | USB 2.0，音频为 **USB Audio Class 1.0**；设备名 `USB Audio CODEC` | 同上手册「PCコントロール」准备章 |
| TS-590S 菜单 63 | 「データモード変調ライン選択」出厂 **ACC2**；USB 声卡发射音频须设为 **USB** | TS-590S KNS 运用手册 §4.3（「USBコネクターに入力されるUSBオーディオの音声を送信するためには…メニューをUSBに設定」） |
| TS-590S 菜单 64/65 | USB 音频输入/输出电平 0–9（出厂 4） | 同上 §4.3 表 |
| TS-590S 菜单 69 | DATA VOX 出厂 OFF（建议保持 OFF，避免误发） | 同上 §4.3 |
| TS-450S/690S CAT | 4800 baud，8 data，**2 stop**，**RTS/CTS 硬件流控**（TTL 电平，6-pin DIN；经 IF-232C 或兼容转换器） | TS-450S/TS-690S CAT programming manual（Hamlib 注释同引）；wsjt-devel 2021-02 讨论复述同值 |
| TS-450S 只有 RS-232C 需 IF-232C | 早期 Kenwood 的 6-pin CAT 是 TTL，RS-232C 电平要经 IF-232C（或第三方替代） | wsjt-devel 2021-02 讨论（"IF-232C module … needed on this and other early Kenwood rigs"） |

### 2.3 本仓既有约定（不改、只复用）

- 目录边界＝协议族（`backends/yaesu/` 是一个核 + 6 画像；`backends/xiegu/` 是 CI-V 核的复用）——G7250 设计 D1 / G90 设计 D1。
- 未验证机型 `verified=False` → `tx_gated=True`，**只拒键、永不拒释放**（AD-019，G7250 D6/D7、G90 D10）。
- 蜂鸣/调试/写命令 fire-and-forget + 读回校验的模式见 `backends/yaesu/cat_core.py`。
- `backends/known_models()`、`model_verification()`、`model_connection()` 驱动白名单、设置页、`_unverified_tx_state()`（服务器零改动的前提）。
- 每个注册机型一份 `packaging/common/profiles/<key>.env`（`tests/test_box_profiles.py` 强制）。
- `tests/test_backend_controller_contract.py::CONTROLLERS` 必须包含新控制器类。

## 3. 决策

**D1 — 新包 `backends/kenwood/`，协议族边界＝目录。**
四个文件：`kenwood_profiles.py`（画像）、`cat_core.py`（`KenwoodCatController`：传输 + 命令层）、
`backend.py`（`KenwoodBackend` + `TS590Backend` / `TS450Backend`）、`__init__.py`（PEP 562 惰性导出）。
不复用 Yaesu `cat_core.py`：Yaesu 核里 `FA` 9 位、`TX1/TX0`、`SH00`、`PC1nnn`、`AI` 前缀轮询
每条都是 Yaesu 的；Kenwood 每条都不同（`FA` 11 位、`TX;/RX;`、数字 `MD`、`SM0`）。
混改只会把 FT-710 的现场验证路径拖进风险。传输骨架（锁、`to_thread`、优先级抢占、
ENXIO 分类、重连）照抄结构，wire form 全新。

**D2 — 两个 model key：`ts590`（"Kenwood TS-590S"）、`ts450`（"Kenwood TS-450SAT"）。**
不做 ID 自探测的单 key：两台串口参数根本不同（115200 8N1 vs 4800 8N2 流控），
探测之前就得先猜串口参数；且画像/机型名现有约定是一机型一 key。

**D3 — 差异是画像数据，不是分支。**
`KenwoodModelProfile` 字段：`model_key`、`display_name`、`id_answer`、
`default_baud`、`stopbits_by_baud`、`rtscts`、`cat_rate_ladder`、`query_timeout_s`、
`mode_numbers` / `mode_codes` / `ui_modes` / `filter_widths`、`filter_mechanism`（`"sh_sl"` / `"fw"` / `"fl"`）、
`s_meter_cal`、`sm_query`（`"SM0"` / `"SM"`）、`mode_read_via`（`"sf"` / `"if"`）、
`has_ps`、`has_power_set`、`has_data_submode`、`has_monitor`、`tuner_on/off/tune_cmd`、
`att_steps`、`preamp_labels`、`power_max_w`、`bands`、能力位（`has_atu` 等）、
`audio_rx_rate` / `audio_tx_rate` / `audio_name_hints`、`verified`、
`unverified_meters`、`provenance`。

**D4 — 串口参数与波特率阶梯。**
- `ts590`：`115200 8N1 rtscts=False`；阶梯 `115200→57600→38400→19200→9600→4800`，
  **每档配对 stopbits**（`stopbits_by_baud={4800: 2}`，其余 1——TS-590 手册表）。
- `ts450`：`4800 8N2 rtscts=True`；阶梯 `4800→2400→1200`（Hamlib `serial_rate_max=4800`）；
  `stopbits_by_baud` 全档 2。
- 逃生口：`MRRC_BAUD_RATE` 覆盖起始档（`config._DEFAULT_BAUD_BY_MODEL` 默认值照旧被
  `baud_for_save()` 保护）；`MRRC_TS450_RTSCTS=0` 关 TS-450 硬件流控（转换线没接 CTS 时）。
- 沉默时才走阶梯（与 FT-891 同一判据：错波特率是**沉默**不是乱码）。

**D5 — 音频。**
- `ts590`：内置 USB 声卡。`audio_name_hints=("USB AUDIO CODEC", "USB Audio Device", "TS-590")`；
  `audio_rx_rate = audio_tx_rate = 48000`（UAC1 常见值，**TODO(hw-verify)**：真机
  `arecord --dump-hw-params` / PyAudio 设备表确认后写死）。
  **菜单 63 必须 = USB**（否则按键有载波没声音）；`_diag_kenwood.py` 用 `EX063/EX064/EX065`
  读回菜单值并在报告里点名；profile 注释与用户文档同写。
- `ts450`：无内置声卡。`audio_name_hints=()`（通用 USB 声卡探测层，操作员在设置页选设备）；
  `audio_rx_rate = audio_tx_rate = 48000`（外置 UAC 声卡通用值）。发射音频走外置声卡 →
  TS-450 ACC2 链路，接线在用户侧，文档写清。
- 两机音频路径一行不改 `audio_handler.py`（只传 rates/hints）。

**D6 — 数据子模式 `DA`：先不暴露成 UI 模式，真机定 FT8 用不用。**
TS-590S 的 `DA1` 是「数据子模式」（Hamlib 的 PKTUSB/PKTLSB）。首版 UI 模式不加 DATA-U/DATA-L，
FT8 走普通 USB（`ft8/platform/cat.py::_resolve_mode` 会把 `DATA-U` 回落到 `USB`）。
画像留 `has_data_submode` / `data_submode_cmd="DA"` 字段；真机验证若发现 FT8 发射必须
`DA1`（音频输入/滤波差异），再按 G90 的 `ssb_data_mode` 形制加一个字段。

**D7 — 两机都无频谱：`scope_type="none"`，瀑布走既有 S 表合成。**
`init_scope()` 不动作、`set_scope_*` 返回 False、`create_scope_producer()` 返回 None。
`_diag_kenwood.py` 不探 `0x27` 之类的东西（本来就没有）。

**D8 — 诚实边界：初始 `verified=False` / `tx_gated=True`，能力位照 Hamlib caps 保守起步。**
- `ts590`：`has_atu=True`、`has_noise_reduction=True`、`has_noise_blanker=True`、
  `has_nr_level=True`、`has_nb_level=True`、`has_compressor=True`、`has_monitor=True`、
  `has_radio_power=True`、`has_mic_gain=True`、`has_auto_notch=False`、`has_split=True`、
  `has_vfo_b=True`、`vfo_b_direct=True`、`att_steps=(0, 12)`、`preamp_steps=("OFF","AMP1")`、
  `tune_via="atu"`、`tuner_tune_cmd="AC111"`、`power_max_w=100`。
- `ts450`：`has_atu=False`（SAT 天调无 CAT）、`has_noise_reduction=False`、`has_noise_blanker=False`、
  `has_compressor=False`、`has_mic_gain=False`、`has_auto_notch=False`、
  `has_split=True`、`has_vfo_b=True`、`vfo_b_direct=True`；
  `has_squelch/has_rf_gain/has_af_gain/has_radio_power` 初值按保守 **False**，
  由 `_diag_kenwood.py` 真机只读探针（`AG;`/`RG;`/`SQ;`/`PC;`/`PS;`/`AC;` …
  Hamlib caps 未列）逐条证实后回填。
- 真机验通后：画像 `verified=True`、`tx_gated=False`、`unverified_meters` 清空；
  `static/index.html` 改名（去掉「实验性，仅接收」）；profile env 去掉
  `MRRC_ALLOW_UNVERIFIED_TX=0`。

**D9 — 注册与接线（全部走现成机制，`server.py` 零改动）。**
- `backends/__init__.py`：`_BACKENDS` 两条目；`model_verification()` 增加
  `backends.kenwood.backend` 分支（`kenwood_profiles.get_profile`）。
- `config.py`：`_DEFAULT_BAUD_BY_MODEL["ts590"]=115200`、`["ts450"]=4800`。
- `static/index.html`：`<select id="cs-model">` 手写两条 `<option>`（TS-590S：实验性，
  仅接收（USB 一根线）；TS-450SAT：实验性，仅接收，需外接声卡、4800 8N2）。
- `packaging/common/profiles/ts590.env`、`ts450.env`（`MRRC_RADIO_MODEL=` +
  `MRRC_ALLOW_UNVERIFIED_TX=0`；注释写菜单 63 / 8N2 流控两个坑）。
- `linux/mrrc_radio.py::unverified_models()`：改为从 `backends.model_verification()`
  派生（现在只抄了 icom+yaesu，`g90` 已漏；kenwood 不能再漏）。
- `_diag_kenwood.py`（仓库根，仿 `_diag_civ.py`）：只读探针 + TS-590 菜单读回 +
  音频设备枚举；不发射；报告 `PASS / FAIL / NOT_MEASURED`。
- `tests/test_backend_controller_contract.py::CONTROLLERS` 加
  `("backends.kenwood.cat_core", "KenwoodCatController")`。

**D10 — 轮询与命令面。**
`settings_poll_items()` 按画像裁剪（TS-450 没有的项不进表 —— G90 那轮立的规矩：
不存在的命令留在轮询里就是每 2 s 一条 ERROR）：
- 两机共有：`af_gain`（若支持）、`filter_width`、`power_on`
- `ts590` 才有：`rf_gain`、`rf_power`、`agc`、`squelch`、`mic_gain`、`nb_level`、`nr_level`
- `slow_poll_items()`：频率（`FA`）+ 模式（ts590：`SF0` / 失败回落；ts450：`IF;` 解析）
- TX 表（ts590）：`RM;` 一条解析 SWR/COMP/ALC；ts450 的 SWR/ALC 真机探明前不上报。

**D11 — 交付走盒子线 FP（操作员已选 B：W103D 盒子）。**
真机在盒子上就地验证；验通后发布盒子源码补丁（`CHANGELOG.md` 镜像线条目
`## [镜像线 v1.29.x · FPxxx]` → `dev_tools/make_box_source.py` / `make_box_patch.py` →
`latest.json` 的 `boxLine` → 线上 SHA-256 复核）。桌面安装包这次不重建（AD-022）。

## 4. 画像命令面（首版）

### 4.1 共用 wire form

- 帧：`;` 结尾；读回带命令回显（如 `FA00007074000;`）；命令被拒回 `?;`。
- 写：fire-and-forget（不回读）；读：命令 + 超时 + 重试。
- `?;`：记拒收计数 + 告警一次（不静默，同 FTX-1 的 `reports_rejected_sets`）。
- PTT：`TX;` / `RX;`；释放走最高优先级、不可丢。

### 4.2 ts590（TS-590S）

| 功能 | wire | 读 | 写 |
| --- | --- | --- | --- |
| 频率 | `FA` / `FB` | `FA;` → `FA<11 位>;` | `FA<11 位>;` |
| 模式 | `MD` | `SF0;`（15 字节末位数字）→ 回落 `MD;` | `MD<digit>;` |
| 数据子位 | `DA` | `DA;`（3 字节） | `DA<0\|1>;`（D6：暂不用） |
| 宽度 | `SH`/`SL`/`FW` | `SH;`/`SL;`/`FW;` | `SH%02d;` / `SL%02d;` / `FW%04d;` |
| S 表 | `SM0` | `SM0;` → 4 位 0–30（`TS590_STR_CAL`） | — |
| 功率 | `PC` | `PC;` | `PC%03d;`（5–100 W） |
| AF / RF / SQL | `AG` / `RG` / `SQ` | `AG;`（格式自探测）等 | `AG%03d;` 等 |
| MIC | `MG` | `MG;` | `MG%03d;` |
| AGC | `GT` | `GT;` | `GT%02d;`（0=OFF，1=SUPERFAST，5=FAST，10=MEDIUM，20=SLOW） |
| CW 速度/音调 | `KS` / `EX040` | `KS;` / `EX0400000;`（答案取后 2 位） | `KS%03d;` / `EX0400000%02d;`（xx=(pitch−300)/50） |
| NB/NR | `NB`/`NL`/`NR`/`RL` | 同名读 | `NB0/1;`、`NL%03d;`、`NR0/1/2;`、`RL%02d;` |
| 压缩 | `PR`/`PL` | 同名读 | `PR0/1;` / `PL%03d%03d;` |
| VOX/监视/LOCK | `VX`/`ML`/`LK` | 同名读 | `VX0/1;`、`ML00x;`、`LK%c0;` |
| 天调 | `AC` | `AC;`（5 字节，状态在第 4 字节） | 开 `AC110;` / 关 `AC100;` / 调谐 `AC111;` |
| 天线 | `AN` | `AN;`（5 字节） | `AN1;`/`AN2;` |
| 分频 | `FR`/`FT` | `IF;`（split 状态在 IF 帧） | `FR0/1;` + `FT0/1;` |
| 开关机 | `PS` | `PS;` | `PS1;`/`PS0;` |
| 表（TX） | `RM` | `RM;` → `RM1<swr>;RM2<comp>;RM3<alc>;` | — |
| 菜单 | `EX` | `EX<nnn>0000;` | `EX<nnn>0000<v>;` |

### 4.3 ts450（TS-450SAT）

| 功能 | wire | 读 | 写 |
| --- | --- | --- | --- |
| 频率 | `FA` / `FB` | `FA;` | `FA<11 位>;` |
| 模式 | `MD`（写）；读走 `IF;` 字段 | `IF;`（37 字节，模式 `info[29]`） | `MD<digit>;` |
| 宽度 | `FL` | `FL;`（8 字节） | `FL007007;` 等 5 档 |
| S 表 | `SM` | `SM;`（`SM` + 4 位） | — |
| 功率 | Hamlib caps 的 get 列表含 RFPOWER，写不在列表 | `PC;`（TODO(hw-verify)：TS-450 是否真回） | 首版不写（真机验通再开） |
| AF/RF/SQL/MIC/AGC/KS | TODO(hw-verify)：`AG;` / `RG;` / `SQ;` / `MG;` / `GT;` / `KS;`（Hamlib caps 未列） | | |
| CW 音调 | `PT`（通用） | `PT;` | `PT%02d;`（TODO(hw-verify)） |
| 分频 / VFO | `FR`/`FT` | `IF;` | `FR0/1;` + `FT0/1;` |
| 滤波 | `FL` | `FL;` | `FL...;` |
| 无 PS / 无 AC / 无 NR/NB/etc. | — | — | — |

## 5. 模块布局

```
backends/kenwood/
├── __init__.py            # PEP 562 惰性导出
├── kenwood_profiles.py    # KenwoodModelProfile + TS590_PROFILE / TS450_PROFILE + PROFILES/get_profile/known_models
├── cat_core.py            # KenwoodCatController（传输 + 命令层）
└── backend.py             # KenwoodBackend + TS590Backend / TS450Backend + make_backend 委托
_diag_kenwood.py           # 真机只读自检（仓库根）
```

`KenwoodCatController` 必须满足 `test_backend_controller_contract.CORE_SURFACE`：
`connected`、`connect`、`disconnect`、`set_ptt`、`set_frequency`、`set_mode`。

## 6. 验证与测试

**离线**
- `tests/test_kenwood_profiles.py`：注册、`model_verification`、波特率默认、串口参数、
  `stopbits_by_baud`、模式映射、S 表插值、能力位差异。
- `tests/test_kenwood_cat_core.py`：假 `SerialLike` 协议模拟 —— `FA`/`MD`/`SM`/`TX`/`RX` 收发，
  `?;` 拒收计数，截断/粘包/超时重试，ENXIO 分类 + 重连，波特率阶梯与 4800 配 2 stop bits，
  TX 门禁（`verified=False` 拒键、释放永不拒、`MRRC_ALLOW_UNVERIFIED_TX=1` 放行）。
- `tests/test_kenwood_wiring.py`（或并入 profiles）：`CONTROLLERS` 契约、`backend.capabilities`、
  `ui_modes`、`mode_name_to_num`、`filter_tables`、`settings_poll_items` 按画像裁剪、
  `scope_type="none"`、`create_scope_producer() is None`。
- 更新硬编码机型全集的测试：`test_backend_factory`、`test_box_profiles`、
  `test_server_ws_protocol`、`test_config`（如有）；`tests/README.md` 计数同步。

**真机（W103D 盒子，按顺序）**
1. `python3 _diag_kenwood.py --model ts590|ts450 --port /dev/ttyXXX`（只读）：
   枚举音频设备与采样率；读 `ID;`（`ID021` / `ID010`）；TS-590 读 `EX063/EX064/EX065`；
   逐条只读探针报告 `PASS / FAIL / NOT_MEASURED`。
2. 按报告回填画像/Capabilities（TS-450 的 AG/RG/SQ/PC/AC、TS-590 的采样率/菜单）。
3. 起服务验证：频率/模式双向（网页 ↔ 面板）、S 表合理、功率设定、
   PTT 假负载键控/释放 + 浏览器 RX/TX 音频（TS-590 确认菜单 63 = USB）、录音。
4. 两台验通 → `verified=True` / `tx_gated=False` / 清 `unverified_meters` / UI 去掉「实验性」。
   验不通的项保持未验证，记在 `provenance`。

## 7. 交付与文档同步

- 盒子线 FP：`CHANGELOG.md` 镜像线条目 `## [镜像线 v1.29.x · FPxxx]`（`make_box_source.version_of()`
  与 `BoxLineFixPackTests` 校验）→ `dev_tools/make_box_source.py` / `make_box_patch.py` →
  `latest.json` `boxLine` → 线上 SHA-256 复核。
- `SDD/`：新增 AD（Kenwood ASCII-CAT 家族）、§10.4 CAT 表、§14 version-history、
  SDD/README Quick Facts 版本 bump。
- `AGENTS.md`：后端表 + 模块表（`backends/kenwood/`、`_diag_kenwood.py`、`mrrc_radio` 修正）。
- `README.md`、`tests/README.md`、网站机型清单（如现有页面列机型）。
- 本设计文档。

## 8. 风险 / TODO(hw-verify)

| 项 | 状态 | 怎么关 |
| --- | --- | --- |
| TS-590S USB 声卡采样率（48000 假设） | TODO(hw-verify) | 盒子上 `arecord --dump-hw-params` / PyAudio 枚举 |
| TS-590S 菜单 63 必须 = USB | 手册已证；仍判 FAIL 时须为 NOT_MEASURED | `EX063` 读回 |
| TS-590S FT8 是否需 `DA1` | TODO(hw-verify) | 真机 FT8 发射 |
| TS-450 `AG/RG/SQ/MG/GT/KS/KP/PC` 是否存在 | TODO(hw-verify) | `_diag_kenwood.py` 只读探针 |
| TS-450 `IF` 帧长度与解析偏移 | Hamlib 默认 37；老机可能不同 | 真机原文抓回填 |
| TS-450 RTS/CTS（转换线是否接 CTS） | 未知 | 真机打开端口试；不行用 `MRRC_TS450_RTSCTS=0` |
| TS-450 首次 `ID` 应答不稳 | Hamlib 注释 | open 时重试一次 |
| TS-590S 的 `SM0`/`SF`/`SH`/`SL` 真机行为 | Hamlib + 手册 | 真机实测 |
