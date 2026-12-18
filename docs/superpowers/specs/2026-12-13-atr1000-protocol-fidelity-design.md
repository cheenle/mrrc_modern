# ATR-1000 集成按协议重做（准 / 省 / 稳 / 执行到位）

- 日期：2026-12-13
- 状态：已实施（真机待验收）
- 触发：用户提供厂商协议浏览器 `dev.html`（`SCMD` 表 + 每命令字节表 + 厂商 `_parse()`），要求「全面深入、更准确、更高效率、减少对 ATR-1000 的负载影响、更稳定、执行更到位」
- 约束：**不新增功能面**（不做天线管理/校准写入/ROM 备份/天调自身网络配置），只把已有集成做对
- 相关：AD-025/AD-038 的「纯协议模块」先例（`spectrum_profile.py` / `audio_profile.py`）

## 1. 研究结论（证据）

`dev.html` 不是散文手册，是协议浏览器：60 条 `SCMD`、每条命令的 `reqShape`/`respShape` 字节表、以及厂商自己带 `REPLY_SIZES` 白名单的 `_parse()`。现有集成只用了 `1..7`，且三处语义与文档不符：

| # | 事实 | 旧实现 | 后果 |
| --- | --- | --- | --- |
| 1 | `METER.fwd = u16 / 10`（十分之一瓦），`swr = u16/100`，另有 `maxFwd` / `rvs` / `fwdAdc` | 把 `fwd` 当瓦特，丢弃后三个字段 | 所有功率门限差 10 倍：`LEARN_MIN_POWER=3`、`SWR_RETUNE_MIN_POWER=5` |
| 2 | `RELAY` 帧偏移 3/4/5 = sw/ind/cap，**6..7 = L/100 µH，8..9 = C pF** | 读 7..8 与 9..10 | `ind_uh`/`cap_pf` 一直是噪声（UI 只用索引，所以没人发现） |
| 3 | `0x03` = `TUNE_BYPASS`（是否入路），`0x04` 第 5 字节 = 触发来源（手动/驻波） | 把 `0x03` 当「正在调谐」 | 协议**根本没有**调谐进度字段；为糊住这个错模型叠了 4 重启发式，而学习门与自动重调谐被那个位挡掉 |
| 4 | `REPLY_SIZES`：`METER∈{10,12,14}`、`RELAY=10`、`TUNE_MODE∈{4,5}`… | 只校验首字节 `0xFF` | 旧测试夹具 `FF 02 07 00 + <H + <H` 是 8 字节却写 LEN=7，照样通过——半帧能被读成貌似合理的数值 |
| 5 | 保活用 `PING(0xFE)`：3 B ↔ 3 B；`SYNC(0x01)` 回 **7 帧**（≈142 B） | 用 SYNC 当保活，300/600 s 一次 + 55 min 主动重连 | 每 5 分钟让 ESP32 做一次全量状态构建 |
| 6 | 继电器写入是唯一会机械磨损的命令 | 每次 VFO 变脏就写一次 | 旋钮转一圈 = 每格一次继电器动作 |

## 2. 设计

### 2.1 分层

```
atr_frames.py        纯编解码：SCMD、长度白名单、build_*/decode_*   （可独立单测，零 I/O）
atr1000_client.py    连接 / 保活 / 写策略 / 调谐会话 / 学习            （唯一的 socket 所有者）
server.py            调谐辅助流程（载波、比较、回滚确认）、广播
_diag_atr1000.py     现场自检：单位判决、偏移交叉验证、拒帧、PING RTT
```

`atr1000_client` 对旧名字保持兼容：`SCMD_*`、`build_sync_frame`、`build_set_relay_frame`、`build_tune_frame` 仍可从它导入。

### 2.2 「调谐中」是会话，不是字段

```python
session = {mode, started, moves, last_move, origin}
```

- `start_tune(mode)` 写 `TUNE_MODE` 并开会话；
- 每帧 `RELAY`：参数变化 → `moves += 1; last_move = now`；
- 关闭条件：`moves > 0 且静止 ≥ TUNE_SETTLE_S(1.5 s)` / `moves == 0 且 ≥ TUNE_NO_MOVE_S(3 s)` / `TUNE_HARD_TIMEOUT(45 s)`；
- 关闭后照旧触发 SWR 比较与自动调谐收尾；断电/断链直接关闭会话（不报警）。

`read_state()["tuning"]` 保留键名，语义改为「会话进行中」，前端无需改。

### 2.3 写入策略（负载）

| 路径 | 规则 |
| --- | --- |
| 保活 | `PING` 每 20 s；8 s 无应答记一次 miss，连续 2 次即断开重连（ESP32 半开 TCP 不会自己关） |
| 全量同步 | 连接/重连 + 每 10 min 一次慢同步 |
| 频率联动 | 拖尾防抖 0.4 s；发射中 / 调谐中 / 直通时不写 |
| 状态推送 | 源头合并 ≤5 Hz；连接、会话开关、旁路等事件 `force=True` |
| 重连 | 指数退避 5→30 s |

### 2.4 执行到位

- 手动 TUNE 前置读 `in_line`：直通时**拒绝**，不把载波发进继电器已离线的天调；
- 读回确认回滚：`set_relay` 是 fire-and-forget，唯一证据是下一帧 `RELAY`；
- `ATR_TUNE_MIN_S` 5.0 → 1.0：完成信号不再是猜的，最短等待只作防抖。

### 2.5 可观测

`read_state()` 只增字段：`in_line`、`tune_mode`、`tune_trigger`、`power_raw`、`rvs`、`max_fwd`、`version`、`model`、`hw_version`、`memory_id`、`rejects`。`SYS_INFO` 随 SYNC 免费到手。

## 3. 单位问题的安全方向

文档 `/10`，参考代理说「watts」。两种可能都保留证据（`power_raw`），并在自检里给判决。

选 `/10` 作为默认是**安全方向**：若真实是瓦特，门限变难触发（5 W 变为需 50 W）——安静失败；反之若默认瓦特而真实是 `/10`，0.5 W 的噪声就会被当成 5 W 触发调谐。

## 4. 验证

- `tests/test_atr_frames.py`（39）：以文档的 `testFrame` 为准的字节级断言、长度白名单、三处回归；
- `tests/test_atr1000_diag.py`（13）：捕获、单位判决三分支、偏移交叉验证、报告渲染；
- `tests/test_atr1000_client.py`（74→77）：夹具改为合法帧，启发式用例换成会话用例；
- 全套件：唯一新增的失败已修（`tests/README` 计数、SDD 版本一致性）；
- **真机未验**：本机 `192.168.1.6:60001` 超时，`_diag_atr1000.py` 待现场跑一次。

## 5. 明确不做

天线列表/切换、`MEM_*` 原生信道、`CALIBRATE_*` 写入、`ROM_DATA` 备份、天调自身的 WiFi/热点/路由器配置。它们都需要真机反复验证，属于下一期；本期的目标是把地基读对。

## 6. 真机验收（2026-12-13，`192.168.1.6`）

设备：`ATR-1000`，固件 `v2.26.alpha6`，`sys_main/sys_sub/hardware/config = 2/20261212/2047/3`，天调自述电台 `YAESU`（brand 1 / jack 0 / power level 2），天线 `Antenna1`，信道 id 1 / max 30。

| 结论 | 证据 |
| --- | --- |
| **`fwd = u16/10` 确证** | 一次真实按键：`raw 10 → 946 → 933 → 850 → 65 → 0`（约 1.2 s），`max_fwd = 100`（100 W 档）⇒ 94.6 W。旧代码会显示 946 W |
| **`RELAY` 偏移确证** | `ff 05 07 00 04 32 28 00 f4 01` → 文档读法 L 0.40 µH / C 500 pF；旧读法 624.64 µH / None |
| **长度白名单与固件一致** | 46 s / 39 帧，`rejects = 0`；`SYNC` 实际回 **8 帧**（多一帧 `ANT_INFO`），METER 为 14 字节 |
| **`0x03` 从不上报** | `in_line = None` 贯穿整个会话 —— 旧的「调谐中」位只可能由本地 `start_tune()` 置起，正是那个卡住位的来源 |
| **保活可用** | `PING` 往返中位 215 ms（min 50 / max 306），20 次全应答 |

### 6.1 顺带发现：SYNC 突发的 METER 是未测量占位帧

`ff 02 0b 00 00 00 c8 56 64 00 00 00 ff 07`：`fwd_adc = 0x7FF`（11 位全 1）、`fwd = 22216`（= 2221.6 W）。所有发射窗口里都**没有**这个值，说明它是未测量占位，不是读数。自检第一版把它当峰值，于是安静的窗口报出「2221.6 W 已确认」——结论碰巧正确、数字荒谬。现在 `ADC_UNMEASURED` 排除并单独计数；判决需要至少一帧真实载波。

### 6.2 仍未验的

`TUNE_MODE` 写入是否真的启动一次调谐、以及继电器在调谐期间的运动形态 —— 需要一次实际 TUNE（会动继电器、会发载波），留给操作员在场时做。

## 7. 真机复核（2026-12-17，`192.168.1.6`，盒 `MRRC-BG1SB` 三天日志）

三天日志（`server-stdout.log` / `.1`）加一次现场 ICMP 观测，把「设备过一段时间就反应迟钝」拆成三件独立的事：

1. **设备的整点掉线是设备/网络侧的事件，不是连接的年龄。**
   70 次 `connection error` 里 64 次发生在每小时 `HH:25–26`，相邻间隔中位 **3594 s**（≈ 59m54s）；
   掉线前后 `ROM_RECORDER.powerOnTimes` 都是 20（不是重启）。
   10:25:55–59 的 0.5 s ICMP 探针记录到 **2 次 LOSS（约 4–5 s 整机不可达）**，随后 10:26:13 盒子的 WS
   连接被关闭（`no close frame received or sent`）——是一次网络层闪断 + 设备端重置连接。
   **旧设计的 55 分钟主动刷新（`REFRESH_THRESHOLD=3300`）恰好落在它前 5 分钟**：每轮先在 `HH:21`
   主动断/重连一次，再在 `HH:26` 被设备断一次 → 每小时 2 次重连、每次 UI 离线 5–10 s。
   现在删掉主动刷新，重连起始延迟 5→**2 s**（厂商 UI 的 `RECONNECT_MS`）。
2. **SYNC 突发里的两帧 METER 是未测量占位（`fwd_adc = 0x7FF`、`fwd = 22216`）。**
   自检 (`_diag_atr1000.py`) 已排除它，但 `atr1000_client._handle_meter` 没有 → 每次 SYNC（连接/重连 +
   每 10 min）都拿「2221.6 W、SWR=1.00」喂 `LearningBuffer`，窗口满后把**当前继电器**当成 SWR=1.00
   学进 `atr1000_tuner.json`（3 天 332 次学习里 222 次落在 SYNC 分钟，58 次在连接后 3 s 内），完全不需要发射。
   现在 `atr_frames.METER_ADC_UNMEASURED` 标出该值，`_handle_meter` 直接丢弃：不更新状态、不发事件、
   不进学习窗、不触发守卫。
   （实拍 SYNC 回包是 **9 帧**：`SYS_INFO / TUNE_MODE / METER(占位) / MEM_STATUS / METER(占位) / RELAY /
   ANT_STATUS / ANT_INFO / RADIO_STATUS`，另约 0.7 s 后设备再补一帧真实 `METER` `fwd=0`。）
3. **负载与保活对齐厂商自己的客户端。** 厂商浏览器页面（`atr_index` 的 `checkConnection`）在无数据
   60 s 才发一次 `SYS_PING`（30 s 超时），协议浏览器 `dev.html` 是 `heartbeatMs=30000`；浏览器
   WebSocket 不发协议层 ping。我们把应用层 PING 20→**30 s**，`websockets.connect(..., ping_interval=None)`
   关掉库自带的 20 s ping（此前每 20 s 设备要答 2 个 ping），miss 后**立即**重发而不是再等一个完整间隔
   （检测从最多 ~48 s 缩到 ~17 s）。
4. **同一时刻只能有一条 WS 连接。** 现场读到：盒子保持连接时用 `_diag`/短读（共 2 条）正常；再加第
   3 条并发连接（5 分钟 RTT 监控 + 轮询）约 10 s 后设备从局域网消失 23 分钟（ICMP 也不通，之后自愈）。
   与旧项目「多进程同时连接 ATR-1000 导致挂起」一致 —— 不要让设备自带网页/手机 App/其它工具同时连它。
5. **待验证假设（进行中）**：设备的 `internet.enable=1` 但 `status=1`（未连接，`atr.antuner.cn`，
   用户名/密码为空）——固件可能按小时重试联网并阻塞主循环。2026-12-17 10:31 已通过
   `atr_config_tool.py set internet --enable 0` 停用（备份 `/tmp/atr_cfg_backup_20261217.json`，
   `atr_config.py` / `atr_config_tool.py` 仍为未提交 WIP），观察 11:26 是否仍有整点 ICMP 闪断。

验证：`tests/test_atr_frames.py`（40）、`tests/test_atr1000_client.py`（87：`PlaceholderMeterTests` 3、
`KeepaliveTests` 2→3、`GuardSourceTests` 7）；ATR 套件 199 项全绿。

### 7.1 2026-12-17 傍晚：设备复位清空继电器 → 「过一段时间不响应」

17:19:13 盒子按 14270 的记忆参数写了 `CL L=6 C=14`；17:20:18 设备把连接断掉
（`no close frame received or sent`）→ 17:20:22 重连后 SYNC 回报 **`RELAY 0/0/0`**
（17:21:14 独立读取确认）；同一时段 `ROM_RECORDER.powerOnTimes` 从上午的 20 变成
23（当天设备开机次数 +3）。对照：整点网络闪断（10:26、12:26 等）**不会**清空
继电器（重连后的占位学习日志里仍是 `CL, L=6, C=14`），所以「清空」只出现在
**真正的设备复位/重启**之后，而复位后的 `0/0/0` 因为 VFO 没动，我们从不重写 →
调谐器停在不匹配状态，表现为「过一段时间就不响应」。

修法（`atr1000_client.py`）：每次连接后的**第一条 RELAY 帧**（= SYNC 回包）若为
`0/0/0` 且当前有频率，就解除继电器节流并对该频率重新走 `_apply_pending_freq`
（把学到的参数写回）；若当时正在发射则挂起，`notify_tx(False)` 时再补写
（不能在载波下动继电器）。测试 `RelayResetRecoveryTests` 5 项。

### 7.2 2026-12-18：负载护栏 + 链路健康检测 + 自动重启 ATR-1000

**目标**：日常业务永远压不死设备；设备变慢/无响应时能检测出来并自动重启它。

**负载护栏（默认状态远低于阈值）**

- 单连接、单 worker（既有）。保活只用应用层 `PING`（30 s，仅空闲）；连接/重连与每 10 min 一次 `SYNC`；
  发射中不发任何东西（设备自己推 METER）；频率联动 0.4 s 拖尾防抖。
- **出站令牌桶**（`_send`）：`OUTBOUND_RATE=4 帧/s` 持续、`OUTBOUND_BURST=6`。无论哪个调用方出 bug
  都刷不出 >4 帧/s 的命令流；正常业务（PING 0.03/s、SYNC 0.002/s、继电器切换 ≤2/s）从不等待。
- **继电器写入最小间隔** `RELAY_MIN_GAP_S=0.5 s`：即使参数变化且被快速连续调用（遥控器连续切频道），
  也至少间隔 0.5 s 才发下一帧；相同参数仍是 5 s 节流。

**健康指标（零额外流量：全部来自既有 PING/SYNC 回包与连接事件）**

- `PING` 回包算出 RTT，保留最近 20 个；取最近 5 个的中位数；
- `_miss_times`（PING 超时未答，10 min 滑窗）与 `_drop_times`（连接异常断开，10 min 滑窗）；
- 解析 `ROM_RECORDER`（0xFB）的 `power_on_times`（开机次数）作为重启是否成功的证据。
- `read_state()["health"]`：`rtt_last_ms/rtt_median_ms/ping_misses/drops/degraded/reboots/
  last_reboot_reason/boot_count`（只增字段，前端忽略）。每 10 min 的 SYNC 打一行
  `ATR-1000 link: rtt median … ms, 10m faults drops=… misses=…, reboots=…`。

**判定与动作**

1. **无响应**：连续 2 次 PING 超时（约 38 s 无响应）→ 若允许，先发 `FF 13 01 01`（设备自己的重启命令，
   厂商 UI 的「重启设备」）再断开重连（2 s 起）。
2. **性能劣化**：`(drops + misses) ≥ 3`（10 min 窗）或 `RTT 中位数 ≥ 1000 ms`（正常中位 ~130 ms）
   → 进入 degraded；**持续 120 s** 才重启（恢复即清零计时，避免瞬时抖动误伤）。
3. **安全闸门**（`_can_reboot`）：发射中 (`_tx`) / 调谐会话中 (`_tuning`) 绝不重启；
   两次重启至少间隔 5 min（`REBOOT_COOLDOWN_S`）；每小时最多 3 次（`REBOOT_MAX_PER_HOUR`）；
   刚重启后有 60 s 宽限期不判健康；重启时清空故障窗并标记 `_pending_boot_check`，
   重连后发一次 `ROM_RECORDER` 读开机次数，`count > previous` 才写「reboot confirmed」。
4. **重启后的继电器恢复**：设备重启会让继电器回到 `0/0/0`（见 §7.1）。重连后第一条 RELAY 若为 `0/0/0`
   走既有自愈：优先学到的参数；**没有学习记录时回落到重启前本频点的继电器快照**
   `_pre_reboot_relays = (freq, sw, ind, cap)`，恢复成功后清除。

**测试**：`test_atr_frames.py`（42，`build_reboot_frame`/`decode_rom_recorder` +2），
`test_atr1000_client.py`（110：`HealthAndRebootTests` 15、`SendPacingTests` 2、`RelayThrottleTests` +1）。

### 7.3 2026-12-18 14:36：固件 v2.26.alpha7 改了 PING_REPLY 长度

现场升级 `v2.26.alpha7`（2026-12-18 13:45，changelog「调整网络通信指令，增加网络延迟检测」）后，
`PING` 的回复从 `FF FD 00` 变成 **`FF FD 01 FF`**（1 字节 `from_id`：`0xFF`=设备，`0x01`=平台；
厂商 UI 的延迟测试按这个字节区分）。旧白名单 `{3}` 把它当坏帧丢掉 → 每次 PING 都被算 miss →
`keepalive lost` → 新加的健康监控在 14:37:34 触发了一次设备重启（当时误判为「无响应」），
之后 `_can_reboot` 冷却阻止了继续重启，但重连/心跳循环一直持续。

修法：`REPLY_LENGTHS[SCMD_PING_REPLY] = {3, 4}`（兼容新旧固件）；同时注意到 alpha7 开机
会「恢复最后一次继电器状态」（可能不是当前频段的），因此 `_handle_relay` 的自愈条件从
「=0/0/0」扩为「=0/0/0 **或** 本次连接是客户端自己重启后的第一条」（`_pre_reboot_relays is not None`），
重连后把当前频段的学习参数写回。alpha7 的 SYNC 突发不再带未测量占位 METER（8 帧）。
测试 +3（43 / 112）。

### 7.4 2026-12-18 晚：reboot 继电器快照必须一次性消费

`_pre_reboot_relays`（重启前的 `(freq, sw, ind, cap)`）在 17:56 那次重启后没被清掉
（重连时 VFO 已切到 7050，而快照是 14270 的）→ 之后 18:26 / 19:26 / 20:26 的整点闪断
重连都被误判为「reboot 后」，日志写着 `relays reset by reboot after connect` 并重排队一次
学习参数写回。修法：`_handle_relay` 只在该快照的频段 == 当前 `_freq` 时才认作 reboot 后状态，
否则立即丢弃；`_apply_pending_freq` 只在快照频段与本次 freq 相同时消费，恢复/已一致后清零。
`test_atr1000_client.py` +1（113）覆盖「快照不跨频段复用」。
