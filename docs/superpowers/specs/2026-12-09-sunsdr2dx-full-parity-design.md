# SunSDR2 DX 功能全量对等（A+B+C 全上）设计规格

- 日期：2026-12-09
- 状态：**待审查**（审查通过后写实现计划）
- 关联：`docs/sunsdr2dx-protocol.md`（协议事实来源）、`docs/SUNSDR2DX_USER_GUIDE.md`（操作手册）、
  SDD AD-019（未验证机型发射闸门）、SDD 15（PTT 安全）、AD-033（SunSDR 后端落地记录）、AD-038（PCM16）
- 机器：SunSDR2 DX 序列号 `EED06422520078`，MCU 97 / ExpertSDR3 2.0.2，`192.168.16.200`

## 1. 目标

把 MRRC 的 SunSDR2 DX 后端做到**不再需要打开 ExpertSDR3**：协议层把 §3 里每一条已定名的命令都接上（含 MCU 97 的
受保护通道），DSP/UI 侧把 EESDR3 日常用到的处理补齐，对外提供 TCI / TS-2000-TCP / rigctld 三个第三方接口，
最后把 §7 与 §10.8 的未解项挖平。

## 2. 非目标（硬件不允许，如实上报为不支持）

| 项 | 原因 | 处理 |
| --- | --- | --- |
| VFO-B / SPLIT | DX 是单接收机（`dual_rx=False`），没有第二个本振 | 能力位保持 `has_split=False` / `has_vfo_b=False`，UI 隐藏，绝不假装 |
| 内置天调 | DX 无 ATU；`0x5a` 实测回 `10×0xFF` | `has_atu=False`（表述改为「无内置 ATU」）；软件层仍保留外接天调的可能（2.0.2 有 `setUseExternalAtu`，见 `docs/sunsdr2dx-2.0.2-control-surface.md`）；`ATU info` 只做**如实上报** |
| 电台电源开关 | 协议表里没有电源命令 | `has_radio_power=False` 保持 |

## 3. 基线（已实现，不能再动坏）

线上下发的命令（`grep CmdID` 实测）：`0x01 startIQ`、`0x06 PTT/Trx`、`0x08`/`0x09` 频率、`0x17 drive`、
`0x05 前放/ATT`、`0x18 心跳`；SEC 通道 51 帧起流模板（`0x0001 0x0005 0x0007 0x0008 0x000F 0x0016 0x0018
0x001A 0x001F 0x0020 0x0027 0x0028 0x0029 0x002E 0x0031`）+ 运行时调谐四帧（`0x0007 ×2 → 0x0005 → 0x000F`）。

DSP：7 种解调、宽度表滤波、AGC 四档、WDSP NR2/ANF、软件 NB、850 bin 频谱、FT8、录音、Cloud Hub、手机端。

## 4. 关键现实：两套命令空间

MCU 97 的受保护通道用的是**另一套命令号**（`0x0005` = LO、`0x000F` = VFO、`0x0027/0x0028/0x0029` = 初始化轮询），
而 1.x 明文表里的 `0x1e 天线`、`0x18 MON`、`0x26 VOX`、`0x54 PA 信息` 等**在 SEC 空间里对应哪个号，目前未知**。
§10.8 也留着一句「受保护通道建立后是否仍接受明文 setter —— 未测」。

因此本规格的第 0 步是**测量**，不是写代码：对每条功能，先用真机确定它在 MCU 97 下的三种可能形式之一
（① 明文仍有效；② SEC 空间里另有一个号；③ 通过那 79 帧密文的配置块下发），再接线。

> 判据统一用 §11.3 的方法：发一条、等对应 ACK、再用 `_diag_sunsdr.py` 或面板读数回读验证。

### 4.1 已知编号冲突（M1 必须首先解决）

代码与协议表对**同一个号**给出了两种含义，接线前必须先测清，否则会「修一个功能弄坏另一个」：

| 号 | `backends/sunsdr/protocol.py` 里叫 | `docs/sunsdr2dx-protocol.md` §3 里是 | 现状 |
| --- | --- | --- | --- |
| `0x18` | `HEARTBEAT`（每 0.5 s 发一帧，载荷 0） | **MON 使能**（`setMonEnable` @0x5bdc4） | 若表对，我们的“心跳”其实在每 0.5 s 把监听关掉一次；SEC 模式下已不发这帧 |
| `0x20` | `STREAM_CTRL`（起流，52 B 载荷，trailing=100） | **CW 参数块**（SdrCw 52 B） | 起流确实用它且工作，故表里这一行大概率标错，M1 顺带改文档 |

处置：M1 用「发 `0x18=1` 看是否听到自己的发射」与「发 `0x20` 不同载荷看流是否重启」两实验定论，结论写回
`docs/sunsdr2dx-protocol.md`，再谈 L1-6/L1-12 的实现。

## 5. 需求清单

### L1 协议命令接线（每条：命令 → 能力位 → UI → 验收）

| ID | 功能 | 明文命令 | 载荷 | 能力位/字段 | 验收 |
| --- | --- | --- | --- | --- | --- |
| L1-1 | **stopIQ** | `0x02` | u32 | —（生命周期） | 停服后抓包：电台 5 s 内停止发 IQ；EESDR3 可立即连 |
| L1-2 | **启动前踢掉残留会话** | `0x02`（先发） | u32 | — | MRRC 启动时若 :50002 仍在收包，先 stopIQ 再起流 |
| L1-3 | 天线选择 | `0x1e` | u32 | 新字段 `antennas: tuple`、`rx_ant`、`tx_follows_rx` | 2.0.2 的真名是 `setRxAnt` / `setRxAntEnable` / `setRxAntInput` / `setTxLockRxAnt` / `setTxAntVisible`（符号证据见 `docs/sunsdr2dx-2.0.2-control-surface.md`）；切换后底噪/S 表变化，回读一致 |
| L1-4 | HF 低通 | `0x1b` | u32 | `has_hf_lpf` | 开/关后广播频谱可见变化 |
| L1-5 | 外部 10 MHz 参考 | `0x1d` | u32 | `has_ext_ref` | 开/关，面板值回读 |
| L1-6 | MON 开关/音量 | `0x18`/`0x19` | u32 | `has_monitor`, `mon_level` 0…255 | 发射时本地能听到自己 |
| L1-7 | VOX 开关/参数 | `0x26`/`0x27` | u32 / 16 B | `has_vox`, `vox_threshold_ms`, `vox_delay_ms` | 不按 PTT 说话能起发射（**走发射闸门**） |
| L1-8 | 麦克风选择 | `0x21` | u32 | `mic_sources: tuple` | 切换后 TX 音频源变化 |
| L1-9 | PA 开关 | `0x24` | u32 | `has_pa_switch` | PA 关时功率表跌落（**走发射闸门**） |
| L1-10 | PA 信息 | `0x54` | — | `has_vd_id_meters=True`、`meters.pa` | 温度/电压/正向功率与面板一致；**不虚构 SWR** |
| L1-11 | 天调信息 | `0x5a` | — | `has_atu` 保持 False | 返回 `10×0xFF` 时面板显示「无天调」 |
| L1-12 | CW 参数块 | `0x20` | 52 B | `has_cw`, `cw_speed_wpm`, `cw_pitch_hz` | 参数回读；键控见 L1-13 |
| L1-13 | **CW 键控** | `0x23` + 推送 `0x1f03/0x1f04/0x1f06` | u32 | `has_cw_keyer` | 发 `TEST` 能听到等幅报；**每次发报必须成对收尾** |
| L1-14 | 出厂校准读写 | `0x0d`–`0x10`/`0x12` | 468 B | 维护页（只读+导出） | 读回 468 B，写回后值不变（校验） |
| L1-15 | 未解 `0x15`/`0x61` | — | — | — | 定名或明确记为「不需要」 |
| L1-16 | **电台地址自动发现**（已完成） | 广播 `32 FF 00 1A …` + MAC/ARP | 24 B 探测 | `MRRC_SUNSDR_HOST=auto`、`MRRC_SUNSDR_MAC`、`MRRC_SUNSDR_SERIAL` | 换 DHCP 地址后仍能起流；`tests/test_sunsdr_discovery.py` 17 例 |

### L2 DSP / UI（EESDR3 的日常处理）

| ID | 项 | 能力位 | 说明 |
| --- | --- | --- | --- |
| L2-1 | squelch（SQL） | `has_squelch=True` | 在 48 kHz 域做门限+迟滞，阈值以 dBFS 标定；静音时仍发静音帧而不是断流 |
| L2-2 | RF gain | `has_rf_gain=True` | IQ 增益（dB），作用于解调前；与 ATT/前放正交 |
| L2-3 | AF gain | `has_af_gain=True` | 解调后增益，与既有 box-level `rx_db` 串联，二者语义要在 UI 上区分 |
| L2-4 | mic gain | `has_mic_gain=True` | TX 侧，复用 `audio_levels.tx_mic_db`（AD-032），不新开一套 |
| L2-5 | compressor | `has_compressor=True` | 48 kHz 域 soft-knee，阈值/比率/补偿增益 |
| L2-6 | 手动 notch | `has_notch` | 单点 biquad，频率/宽度可调 |
| L2-7 | CW 侧音 | — | 与 `CW_FILTER_CENTER_HZ` 同源，音量独立 |
| L2-8 | 频谱平均/缩放 | — | 前端显示项，不动协议 |

### L3 对外接口（决定第三方软件能不能接）

| ID | 项 | 交付物 | 验收 |
| --- | --- | --- | --- |
| L3-1 | **TCI 服务端**（WebSocket，`vfo`/`modulation`/`trx`/`rx_filter`/`ready` + `spot`） | `tci_server.py` | **RUMlogNG 以 Expert El. TCI 连上后，QSO 窗口跟随频率/模式**（这是用户最初的诉求） |
| L3-2 | TS-2000 TCP CAT 服务端 | `ts2000_server.py` | RUMlogNG Kenwood+TCP 追随；SkookumLogger 可用 |
| L3-3 | rigctld 兼容（NET rigctl 协议） | `rigctld_server.py` | WSJT-X/JTDX/fldigi 以 `NET rigctl` 连上 |
| L3-4 | 三者共用一套「set 通道」 | 复用 `LOCAL_CONTROL_FIELDS` 执行器 + `poll_scheduler` skip-on-command | 任一接口调频后网页、遥控器、日志软件三处一致 |

> L3 的安全边界：三个服务默认**只监听回环**，且**一律拒绝 `TX`/`KY`**（TS-2000 的 `TX;` 等于给无认证端口一个发射键）。
> 要 LAN 暴露必须显式 `MRRC_CAT_SERVER_BIND=0.0.0.0` 且仍然无 TX。

### L4 逆向收尾（把黑盒挖平）

| ID | 未解项 | 目标 |
| --- | --- | --- |
| L4-1 | SEC 空间里各功能命令号 | 一张「功能 → SEC 帧」对照表，写回协议文档 |
| L4-2 | 79 帧密文的明文语义（推测=整份配置+feature 授权） | 解出后确认是否需要它才能开某些功能 |
| L4-3 | `Identity` 的 A/B/C 与 `label`/`confirm` 来源 | 让 SEC 握手不再依赖硬编码素材 |
| L4-4 | `PaInfo`/`AtuInfo`/`ManufactureCoeff` 字段语义 | 表里每个字段有名字和单位 |
| L4-5 | CW 键控完整时序 | 可脚本化发报（`setCwState`/`setCwPtt`/`setCwExtKey`） |
| L4-6 | 状态帧 `u16#1..#3`、`float#2..#4` | 定名，接进遥测 |

## 6. 架构

```
                      ┌──────────────── engine.py ───────────────┐
UI/WS ─ backend.capabilities + state tables ─►│ set_xxx() ─┐              │
                                              │            ├─► _sec_set() ─┬─ SEC 封装（加密, arg）
第三方（TCI/TS-2000/rigctld）─► set 执行器 ──►│            └─► _send_control() ─┴─ 明文帧（1.x 兼容）
                                              └───────────────────────────┘
```

- **`_sec_set(cmd, payload, arg=…) -> bool`**（新增，engine 内）：`inner_frame → channel.wrap → sec_frame → send →
  await _await_sec_cmd(cmd, timeout)`，失败回落到明文并记 `degraded` 计数。**所有 L1 的新命令只走这一个入口**，
  不允许各自拼帧（否则又是七个广播函数那种事故）。
- **能力位是唯一真话**：新功能一律先在 `RadioCapabilities` 上开位，Web/Android 按位隐藏控件。
- **协议文档同步**：每接一条命令，`docs/sunsdr2dx-protocol.md` 对应行从「未定/未接」改成实测结论。

## 7. 发射安全（所有新增可发射入口）

现有闸门：AD-019 未验证机型 + `MRRC_PTT_MAX_TX_SECONDS` + `MRRC_REMOTE_SESSION_TX_HEARTBEAT_S` + 每个释放路径。

新增的四个入口必须同样满足「**有键必有释放**」：

| 入口 | 风险 | 措施 |
| --- | --- | --- |
| L1-7 VOX | 没人按键也会发射；链路断了继续发 | VOX 开启要求 `MRRC_ALLOW_UNVERIFIED_TX=1`；断线/无客户端时**先关 VOX 再关流** |
| L1-9 PA 开关 | 关 PA 而仍在发射 → 无功率但有载波 | PA 关闭前强制 `PTT=0` 并等 ACK |
| L1-13 CW 键控 | 发报到一半断线 → 常发载波 | 键控状态机只在 `TxSession` 内运行；任何 abort 路径发 `0x23=0` |
| L1-6 MON | 仅音频回放，不发射 | 无 |

## 8. 测试

| 层 | 做法 |
| --- | --- |
| 协议单测 | 每条命令一组**字节向量**（帧头/载荷/CRC/arg），放 `tests/test_sunsdr2dx_protocol.py`；SEC 侧放 `tests/test_sunsdr2dx_sec.py` |
| 状态机单测 | 伪设备（已有）扩展应答 `0x54/0x5a/0x1a`，钉住「无天调如实上报」「PA 关先 PTT=0」 |
| 能力位 | 每个 `has_*` 都有测试：置 True 必须真有一条发送路径，置 False 必须没有 |
| 真机 | `_diag_sunsdr.py` 扩成逐项自检：`--feature antenna,mon,vox,cw,pa-info`，每项回读校验后打印表 |
| 对外接口 | TCI/TS-2000/rigctld 各一个回环端到端（伪客户端），并为「拒绝 TX」写负向用例 |
| 回归 | 全量 `python -m unittest discover -s tests`；`tests/README.md` 计数更新 |

## 9. 切片（每片独立可交付、可回滚）

| 片 | 内容 | 判据 | 依赖 |
| --- | --- | --- | --- |
| **M0** | stopIQ（L1-1）+ 启动踢残留会话（L1-2） | 停服 5 s 内电台静音；EESDR3 立刻能连 | 无（今天已实测复现） |
| **M1** | 测量：每条 L1 在 MCU 97 下的形式（明文/SEC/密文） | 一张对照表进协议文档 | M0 |
| **M2** | L1 协议接线（按 M1 结论）+ 能力位 + UI 控件 | 真机逐项回读 | M1 |
| **M3** | L2 DSP（SQL/RF/AF/COMP/NOTCH/侧音） | 听感 + 频谱/电平截图 | 与 M2 并行 |
| **M4** | L3 对外接口（TCI 优先，接 RUMlogNG） | RUMlogNG 跟随频率/模式 | M2 的 set 执行器 |
| **M5** | L4 逆向收尾 | 协议文档 §7/§10.8 清零 | 全程 |
| **M6** | 验收 + 文档同步（SDD AD/CHANGELOG/AGENTS/手册/官网） | 全绿 + 真机验收表 | 全部 |

## 10. 风险

1. **SEC 空间未知**：若 M1 结论是「新功能只能走那 79 帧密文」，M2 的排期会被 L4-2 卡住 → 先把 M4（对外接口，
   不依赖新命令）做在前面。**这是本规格最大的不确定性，已写进 M1 出口条件。**
2. **DSP 对等没有客观判据**：「像 EESDR3 一样好听」无法验收 → 每个 L2 项改成可测指标（门限 dBFS、
   压缩比、notch 深度 dB、侧音频率）。
3. **VTX 门禁与 VOX/CW 冲突**：两者都能在无人按键时发射，须由 `MRRC_ALLOW_UNVERIFIED_TX` 统一把关，
   并在机型 `verified=True` 之前保持默认关。

## 11. 文档同步清单（照 `docs/PROJECT_MAP.md`）

`docs/sunsdr2dx-protocol.md`（命令表逐条）、`docs/SUNSDR2DX_USER_GUIDE.md`、SDD `08-architecture-decisions.md`
（新的 AD）、`14-version-history.md`、`CHANGELOG.md`、`AGENTS.md`（后端段落）、`tests/README.md`、
`website/`（若有功能页）。
