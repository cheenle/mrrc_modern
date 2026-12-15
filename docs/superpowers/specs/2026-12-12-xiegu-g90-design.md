# 协谷 G90 后端 — 设计（2026-12-12）

把**协谷 G90**（Xiegu G90，20 W HF SDR，内置天调）加成可选机型 `g90`。
**手上没有真机**：按 G7250 那一轮走离线规格路线（`verified=False`、发射默认闸门关、
每张表标证据等级），第一次真机用 `_diag_civ.py --model g90` 回填。

G90S 不单独建模：它与 G90 共用同一套 CI-V（Hamlib 只靠 `1D 19`/`19 00` 的 ID 区分
型号名），配置层面没有任何差别。

## 1. 目标 / 非目标

**目标**：`g90` 能出现在连接设置的机型列表里；能调谐、换模式、读 S 表与功率/驻波、
用内置天调、在闸门放开后发射；**发射音频真的能上去**（见 D5）；瀑布走 S 表合成。

**非目标**：把 `USB-D`/`LSB-D` 做成独立 UI 模式（D5）；CI-V `0x27` 频谱（G90 没有）；
网络链路（G90 没有）；G90S 差异。

## 2. 证据

| 事实 | 值 | 出处 / 等级 |
| --- | --- | --- |
| CAT 链路 | 电台自己的 USB **只跑 CAT**，无内置声卡；音频走 ACC/IO 口 + 独立 USB 声卡（Digirig / CE-19） | Digirig 的 G90 接线说明（产品事实） |
| 串口 | **19200 8N1**，`serial_rate_min == serial_rate_max == 19200` | Hamlib `rigs/icom/xiegu.c` `g90_caps`（2026-12-12 取自 master）；Digirig 说明同值 |
| 超时 / 重试 | `timeout = 1000 ms`，`retry = 3` | 同上 |
| CI-V 地址 | 手册写 **0x70 默认**；Hamlib 用 **0x88** 当默认并注明「有些机器也答 0x70 / 0xa4」 | 官方《Xiegu G90 User Manual V4.32》CAT 章；Hamlib `g90_priv_caps` |
| 频率 | 收 0.5–30 MHz；发 HF（含 60 m），**无 6 m** | Hamlib `rx_range_list1` / `tx_range_list1`（`FRQ_RNG_HF` + `FRQ_RNG_60m`） |
| 功率 | SSB/CW 2–20 W，AM 类 1–20 W ⇒ 额定 **20 W** | Hamlib `tx_range_list1` 的 `W(2)..W(20)` |
| 模式 | LSB / USB / AM / CW / CW-R / FM(=FMN) / LSB-D / USB-D；**无 RTTY / WFM** | Hamlib `G90_ALL_RX_MODES`；手册 Table 2-3 |
| data 模式 | 只有 data 模式下 **ACC LINE IN 才被当作发射输入、手咪被屏蔽**，LINE OUT 才经 ACC 输出 | 手册 v1.79b02 更新说明（「New data mode: U-D / L-D … In data mode: ACC port LINE IN is selected as audio in and the hand mic is muted; LINE OUT via the ACC socket is enabled」） |
| 模式/数据命令 | `26 <vfo> <mode> <data> <filter>`，**byte3 滤波被忽略、恒用 0x01**；`LSB-D`/`USB-D` 用 `06` 读回来与 LSB/USB **同码** | 手册 Table 2-3 及其注；FLRig 社区配置里 USB-D 的原文命令 `FE FE 70 E0 26 00 01 01 FD` |
| `0x25`/`0x26` | 固件 **v1.8（2023-05-12）** 才加入 | 手册「Firmware upgrades」列表 |
| 衰减器 | `0x11` **开关**形式（`01` / `00`），12 dB；不是 Icom 的 dB 值 | Hamlib `g90_set_level`（`icom_transaction(rig, C_CTL_ATT, want_on ? 0x01 : 0x00)`）；`attenuator = {12}` |
| 前放 | 1 档（10 dB，Hamlib 自注「guess」） | Hamlib `.preamp = { 10 }` |
| 天调 | 内置，`1C 01 02` 起动调谐 | 手册 CAT 表（ATU start tuning）；与现有 `set_tune` 同形 |
| 表 | S 表 `15 02`、功率 `15 11`、驻波 `15 12` | 手册 Table 1；Hamlib `G90_LEVELS` 含 `RIG_LEVEL_RAWSTR` / `RIG_LEVEL_SWR` |
| S 表曲线 | 14 点，`0 → −54` … `255 → +63`（相对 S9） | Hamlib `X108G_STR_CAL`（`g90_caps.str_cal` 直接引用它） |
| 没有的东西 | NR、ANF、ARO、RTTY、WFM、`0x27` 频谱、CAT 关机 | Hamlib `G90_FUNCS` 注释逐条说明；`set_powerstat` 被注释掉 |
| 慢固件 | 开机后**第一次模式查询要 4–5 秒**，之后正常 | 第三方实测记录（G90 固件 V1.79，19200 / 0x70） |

## 3. 决策

**D1 — 复用共享 CI-V 核，落在 `backends/xiegu/`。**
G90 与 G7250 同属「协谷方言 = Icom CI-V」，所以只加一个画像 + 一个子类，不新建包。
目录边界＝协议族，与 2026-11-07 那一轮的判断一致。

**D2 — 地址探测，候选表进画像。**
`connect()` 依次试 **0x70**（厂商手册的默认值，优先）→ **0x88**（Hamlib 的默认值），
留下第一个能答频率读的；`MRRC_G90_CIV_ADDR` 钉死。
候选表从模块常量升级成画像字段 `civ_addr_candidates`（空 = 只用 `civ_addr`）：
`address_candidates()` 现在无论哪个协谷机型都套 G7250 的四个候选（`0xA4/0x88/0x70/0xA0`），
G90 上 0xA4/0xA0 是白试两轮 —— 19200 下每轮都是真金白银的时间。
否决：写死一个地址（错的地址表现为「连上了、没人应答、也不解释」，正是 FT-891 波特率阶梯要消灭的形态）。

**D3 — 波特率 19200，查询超时 1.0 s。**
`_DEFAULT_BAUD_BY_MODEL["g90"] = 19200`（Hamlib 把速率上下限都钉在 19200）。
画像加 `query_timeout_s`，G90 取 **1.0 s**（Hamlib `timeout=1000` 是有据的，不是猜的）；
默认 `None` = 控制器现状 0.3 s，其余机型字节与时序一个不变。
否决：全局把 0.3 s 调大（IC-7300 的轮询节拍与 PTT 抢占都建立在 0.3 s 上）。

**D4 — 衰减器开关形态由画像声明。**
`CivModelProfile.att_is_on_off: bool = False`；为真时 `set_attenuator(index)` 发
`11 01`（任意非零档）/ `11 00`（0 档），不再发打包 BCD 的 dB。
默认 False ⇒ IC 家族（`11 20` / `11 15` …）**逐字节不变**。
否决：在 G90 子类里覆盖控制器 —— 那等于按机型分叉 wire 层，`CivModelProfile`
存在的全部理由就是让「这台机器的字节」是数据而不是分支。

**D5 — data 模式是默认，不是选项。**
两个画像字段各管一件事：`mode_set_with_data` 决定「设模式走 `26` 还是 `06`」，
`ssb_data_mode` 决定「LSB/USB 的 data 位填 1」。G90 两个都开：

| 动作 | 其余 CI-V 机型（不变） | G90 |
| --- | --- | --- |
| 设模式 | `01 <mode> <fil>` | `26 00 <mode> <data> <fil>` |
| 选滤波 FIL1-3 | `01 <mode> <fil>` | `26 00 <mode> <data> <fil>` |
| 衰减器 | `11 <BCD dB>` | `11 01` / `11 00` |

`<data>` = `01` 当模式是 LSB/USB（这台机器上就是 USB-D/LSB-D），其余模式 `00`；**G90 的每一个模式都走 `26`**（Hamlib 的 `data_mode_supported=1` 就是这么做的），不回落到 `01` —— 那条路只在旧固件上走（D5b）。
**读**仍走 `06`：手册明说 data 模式与普通模式回同一码，UI 的 `USB` 因此不需要多一种模式，
前端零改动。

理由：G90 只有在 data 模式下才把 ACC 的 LINE IN 当发射输入。若 UI 用 `06` 设模式，
电台被踢回普通 USB —— 症状是**按了发射、电台有载波、一点声音都没有**，而日志里没有任何痕迹。
否决「做成 USB-D/LSB-D 两个 UI 模式」：模式表要从 `名字→寄存器` 变成 `名字→(寄存器, data 位)`，
读回也要区分 data 位（G90 用 `06` 读两者同码，只能改用 `26` 读），前端模式环、FT8 流程一起动，
而收益只是让面板显示与网页标签字面一致。
否决「让操作员自己在面板上选 USB-D」：UI 任何时候切一次模式（换波段、点模式按钮）就把它踢出 data 模式。

**D5b — 旧固件兜底。**
`26` 第一次被拒（FA 或超时）时：记下 `_mode_with_data_ok = False`、回落到 `01`、
**只警告一次**并说清「这台固件没有 CI-V 0x25/0x26（需要 v1.8+ 固件），发射音频需要它设 data 模式」。
否决：静默降级 —— 症状与 D5 相同（有载波没声音），而操作员拿不到任何线索。
实现上这是**连接时探一次 `26 00` 读**，不是靠写回执：本仓的写命令是 fire-and-forget，被拒的 `26` 从来不会出现在返回值里。

**D6 — 没有 `0x27`，瀑布走 S 表合成。**
`scope_type="none"`（与 FT-891 同形），`init_scope()` 不动作、`set_scope_*` 不发。
`_diag_civ.NO_CIV_SCOPE_MODELS` 收 `g90` —— 否则诊断脚本会去等一条永远不会来的波形流。

**D7 — 表与功率。**
`MeterCal(rated_power_w=20.0, s_meter=X108G_STR_CAL)`：S 表用 Hamlib 给这台机器的
14 点曲线（不是 IC-7300 那条 7 点表）；功率曲线沿用共享的百分比曲线乘 20 W。
`unverified_meters=("s_meter", "power", "swr")`，`has_vd_id_meters=False`（无 Vd/Id）。

**D8 — 能力位照实报。**
`has_noise_reduction=False`、`has_nr_level=False`、`has_nb_level=False`（NB 只有开关）、
`has_auto_notch=False`、`has_radio_power=False`（CAT 关不了机）、`has_mic_gain=False`、
`has_compressor=True`（Hamlib 列了 COMP，未实测）、`has_atu=True`、`tune_via="atu"`、
**`has_vfo_b=False`、`has_split=False`**。
最后两条是刻意的：Hamlib 确实列出了 A/B 与 split，但底下的 `0x25`/`0x0F` 形式
只有 v1.8+ 固件才有，而这台机器上一条都没验过。报 `False` ⇒ UI 不显示按不动的按钮；
真机验通后在画像里翻一位即可（记进 §7）。

**D9 — 轮询项跟着命令面走。**
`settings_poll_items()` 被 G90 覆盖：去掉 `noise_reduction`（`16 40`）与 `scope_on`（`27 10`）。
这两个命令这台机器**没有**，而共享控制器把 FA 记成 `logger.error`：留着就是每 2 秒一条 ERROR，
正是仓库里反复记录过的那类「日志洪水把真故障埋掉」。
`power_on` 项保留（它读频率，不碰 `18`）。

**D10 — 发射闸门照旧。**
`verified=False` ⇒ `tx_gated=True`；`MRRC_ALLOW_UNVERIFIED_TX=1` 才允许键控，
**释放永不拦**（第 15 章分层）。`packaging/common/profiles/g90.env` 显式写 `=0`。

**D11 — 模式环去掉 RTTY。**
`ui_modes` = `LSB / USB / CW-U / CW-L / AM / FM`（CW-L 不在环里但能读能设，
与 G7250 同一约定）。

**D12 — 探测循环抽成共享 mixin。**
`_connect_serial()` 的「逐个候选地址探频率」在 G7250 里已经写了 40 行，
G90 需要一模一样的东西。抽到 `backends/xiegu/base.py` 的 `AddressDiscoveryMixin`
（`_address_candidates()` + `_connect_serial()`），两个后端共用，日志文案一处维护。
否决：复制一份（第二个副本就是下一次要同步的债）。

## 4. 落地清单

| 文件 | 改动 |
| --- | --- |
| `backends/ic7300/civ_profiles.py` | `CivModelProfile` 加 `civ_addr_candidates` / `att_is_on_off` / `mode_set_with_data` / `ssb_data_mode` / `query_timeout_s`，默认值保持现状 |
| `backends/ic7300/civ_controller.py` | `set_mode` / `set_filter_width` / `set_attenuator` 按画像字段选 wire form；`26` 被拒时回落 `06` 并记一次；构造函数接受 `query_timeout` |
| `backends/xiegu/base.py`（新） | `AddressDiscoveryMixin` |
| `backends/xiegu/xiegu_profiles.py` | 加 `g90` 画像（含 `X108G_STR_CAL` 常量与逐条出处） |
| `backends/xiegu/backend.py` | `G90Backend`（无 LAN 分支）、`G7250Backend` 改用 mixin |
| `backends/__init__.py` | 注册 `"g90"` |
| `config.py` | `_DEFAULT_BAUD_BY_MODEL["g90"]=19200`、`G90_CIV_ADDR`（`MRRC_G90_CIV_ADDR`） |
| `_diag_civ.py` | `NO_CIV_SCOPE_MODELS` 收 `g90`；候选地址改读画像；探测表加 `1D 19`（协谷机型 ID）与 `26 00` |
| `packaging/common/profiles/g90.env`（新） | `MRRC_RADIO_MODEL=g90` / `MRRC_ALLOW_UNVERIFIED_TX=0` |
| `tests/test_xiegu_g90.py`（新） | 见 §6 |
| `docs/G90_USER_GUIDE.md`（新） | 接线（CAT 在显示屏单元的 IO 口，后背口不支持）、必须 data 模式、闸门、诊断命令 |

## 5. 失败模式与日志（必须点名）

- **两个地址都不应答**：点名试过的地址、端口、波特率（默认 19200），并直接写出
  「G90 的 CAT 在显示屏单元那个 3.5 mm IO 口，后背 IO 口不支持 CAT」—— 这是这台机器上手第一坑。
- **`26` 被拒**：见 D5b，一次警告，点明固件版本要求。
- **没有频谱**：与 G90 无关（`scope_type="none"` 是正常状态），但 `_diag_civ` 的
  「本机型没有 CI-V 波形」一行要在报告里可见。
- **首次模式查询超时**：不改日志级别（轮询会自愈），只进 `_diag_civ` 的观察项。

## 6. 测试（`tests/test_xiegu_g90.py`）

1. 注册表：`known_models()` 含 `g90`；`model_verification()` 名字正确且 `verified=False`。
2. 画像：地址候选 `(0x70, 0x88)`、`civ_addr == 0x70`、波特率 19200、`query_timeout_s == 1.0`、
   bands 无 `6m`/`2m`/`70cm`、模式集合 = `{LSB, USB, AM, CW-U, CW-L, FM}`。
3. 能力位：`scope_type == "none"`、`has_atu`、`tune_via == "atu"`、`has_noise_reduction/auto_notch/radio_power/mic_gain` 全 False、`rated_power_w == 20.0`。
4. wire form（**字节级**，用假控制器记录发出的帧）：
   - G90 设 USB ⇒ `26 00 01 01 <fil>`；设 CW ⇒ `26 00 03 00 <fil>`；
   - 选 FIL2 ⇒ `26 00 <mode> <data> 02`；
   - 衰减器 index 1 ⇒ `11 01`，index 0 ⇒ `11 00`；
   - **回归钉子**：`ic7300` 画像设 USB ⇒ `06 01 <fil>`、衰减器 ⇒ `11 20`（默认值必须逐字节保持旧行为）。
5. `26` 被拒 ⇒ 回落 `06`、只警告一次、后续仍用 `06`。
6. 地址探测：第二个候选才应答时被采纳；全都不应答时日志点名每个候选；钉死地址时只试一个。
7. 轮询项不含 `noise_reduction` / `scope_on`，含 `filter_width` / `s_meter` 等。
8. TX 闸门：默认拒键且不写任何帧；释放永不被拦。

## 7. 未验证项（第一次真机要回答的）

地址到底是 0x70 还是 0x88；`26` 是否接受 4 字节（`26 00 mode data fil`）形式；
`11` 开关是否 `01/00`；前放是否 `16 02 01`；天调 `1C 01 02` 是否自发射载波；
S/功率/驻波三条曲线；ACC 声卡在系统里的名字；data 模式下 RX/TX 音频双向是否通；
19200 的稳定性和首次模式查询的真实延迟；`0x25`（VFO-B / split）与 `0x0F` 是否真如
Hamlib 那样在 v1.8+ 上可用（验通才把 `has_vfo_b`/`has_split` 翻 True）；
FIL1-3 在 data 模式下到底生不生效
（手册说 byte3 被忽略 —— 若不生效，把 `filter_model` 降级，而不是留一排按不动的按钮）。

## 8. 文档同步

`README.md` 机型表、`SDD/08` 决策补充（复用共享 CI-V 核 + 两个 wire-form 画像字段）、
`SDD/14` 版本条目、`SDD/README` Quick Facts、`AGENTS.md` 的 `backends/xiegu/` 行、
`CHANGELOG.md`、`tests/README.md` 计数。

## 9. 风险

- **`26` 的 VFO 字节**：依据是 Hamlib（`26 <vfo> <mode> <data> <filter>`）与 FLRig 的
  4 字节实例；若真机拒答，D5b 的回落保证电台仍可用，`_diag_civ` 留下 FA 原文。
- **旧固件回落用哪条命令**：`01`（本仓所有 CI-V 机型都在用、G7250 已现场验证）
  而不是 Hamlib 的 `06`。若第一次真机发现 `01` 被拒，改的是一个常量。
- **滤波可能失效**：手册明写 `26` 的 byte3 被忽略；第一版照发，真机回答后再决定是否降级。
- **慢固件 × 19200**：1.0 s 超时是按 Hamlib 的 `timeout=1000` 取的；若真机更慢，
  画像里只有一个数要改。
