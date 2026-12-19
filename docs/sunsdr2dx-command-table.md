# SunSDR2 DX 2.0（MCU 97）命令表（反编译 + 真机解密抓包双重验证，2026-12-10）

推导方法：每个 `HardwareSunSDR2dx::set*` 里都有一次
`writeRetry(this + MEMBER, value, 100)`；该 Cmd 成员的 id 字段位于 `MEMBER + 0x38`，
小端 32 位值形如 `0x0005FF32`（内存 `32 FF 05 00`），低 16 位 `0xFF32` 是 magic，
高 16 位才是命令号。所有条目均已用 `sec.py` 解密 ExpertSDR3 2.0.2 真机会话
（`/tmp/hs6.pcap`、`/tmp/vendor_tx.pcap`）逐条核对。

2026-12-18 REA 复核锁定了同一应用副本：plist 证据
`ev_38d389c9ffac2510890eee5a9f4d0568c0055f154452de21b03842d61aa71e63` 报告 2.0.2；
`libSunSDR2dx.dylib` 的 SHA-256 为
`040024c75f6e19825ef3812c43a88405be14d069366e35c1bf636f39b9706a39`，Mach-O/符号证据为
`ev_5e9e5c631d5031daf976c719785f9e007557e70c7a2e6f1ebf43dac76430fd12`。`setRxFrequency` /
`setTxFrequency` 的完整路径是 `writeRetry → Cmd::exchange → Link::execute`；不能只读
`writeRetry` 的内层帧构造就断定线上为明文。当前 MRRC 调谐也统一复用 `_send_runtime_cmd()`，
不再有启动 10 秒时间窗或明文替代分支；该修订为离线证据，未重新做 RF 验收。

## 封装规则（`ee::sdr::Link::execute` @ `0xa5b74`）

- SEC 通道建立后，**`cmd <= 0x3F` 且 `cmd != 0x0002` 一律套 SEC `0x0002` AEAD 信封**
  （外层 `len = 4 + 18 + len(inner) + 16`，外层 `arg = 2`）；`cmd > 0x3F` 走明文。
- 内层统一为 18 字节头：`magic(2) cmd(2) len(2) arg(4) status/seq(4) crc32(4)` + 载荷。
  设备 ACK 的内层 `len = 0`，状态码在 `+10`（`0` = 接受，`-2` = 会话未打开/计数器回退，`-4` = 拒绝）。

| 命令号 | setter / 来源 | member | 载荷 | 说明 |
| --- | --- | --- | --- | --- |
| `0x0001` | `startIQ` / `stopIQ` | 0x260 | `start_data_t` (10 B) | **起流/停流**（全零 10 B = 停流）。布局见下 |
| `0x0005` | `setRxFrequency` | 0x3c8 | u64 freq×10 | RX 频率（三条分别带内层 `arg = 0, 1, 2`） |
| `0x0006` | `setPreamp` | 0x318 | u8 | 前放（厂商 boot 发 `01`） |
| `0x0007` | `setAntenna` | 0xa10 | u16 `ant_data_t` | bit0 = RX ANT2，bit8 = TX ANT2（两条带 `arg = 0, 1`） |
| `0x0008` | `setExtCtrl` | 0x578 | u32 | 外部控制口 |
| `0x0009` | `setBandscope` | 0x510 | 11 B `bs_ctrl_t` | 全景频谱开关/中心频率 |
| `0x000A` | `setExternalReference` | 0xb30 | u8 | **外部 10 MHz 参考开关**（无外部源必须发 `0`） |
| `0x000C` | `setHfLpf` | 0x6f0 | u8 | HF 低通滤波器 |
| `0x000D` | `setPreamp` | 0x370 | u8 | 前放 2（厂商 boot 发 `00`） |
| `0x000F` | `setTxFrequency` | 0x428 | u64 freq×10 | **发射频率** |
| `0x0010` | `setTrx` | 0xa68 | u8 | **PTT**：`1` = 发射，`0` = 接收（`0x0006` 在 2.0 被拒绝 `-4`） |
| `0x0011` | `setDrive` | 0x850 | u8 | **驱动功率** `round(255 × √(pct/100))` |
| `0x0012` | `setMonEnable` | 0x7a0 | u8 | 监听开关 |
| `0x0013` | `setMonVolume` | 0x7f8 | u8 | 监听音量 |
| `0x0014` | `setMicrophone` | 0x748 | u8 | `(MicrophoneSource != 0)`：**`1` = PC/网络音源**，`0` = 面板麦克风 |
| `0x0015` | `setVoxEnable` | 0x900 | u8 | VOX 开关 |
| `0x0016` | `setVoxThreshold` | 0x958 | 8 B | VOX 门限/延时 |
| `0x0017` | `setPa` | 0x8a8 | u8 | PA 开关（厂商 boot 发 `00`） |
| `0x001A` | `getInformation` | 0x488 | 空 / 44 B | 设备信息读取（内层 `arg = 1`） |
| `0x001D` | `open` / `close` | 0x2c0 | u8 | **会话开关**：握手后发 `1` 打开会话，停服发 `0` 关闭（电台回 `0x000B`） |
| `0x001E` | `PingPong` | 0x1678 | u8 = `01` | **1 Hz 保活**：电台每 1 s 发 `01`，客户端必须回 `01`，约 2 s 不应答会话降为 `-2` |
| `0x001F` | `readUserCalibrations` | 0xdb8 | 空 / 468 B | **读用户校准**（不是起流！盲试发它无害但无用） |
| `0x0020` | `readRootCalibrations` | 0xb88 | 空 / 468 B | **读工厂校准** |
| `0x0022` | `getPaInfo` | 0x1398 | 空 | PA 信息读取 |
| `0x0027` | `setNetworkMode` | 0x640 | u8 | 网络模式（boot 读网络前先查） |
| `0x0028` | `readNetwork` | 0x5d8 | 空 / 14 B | 读网络配置（IP/掩码/网关/端口） |
| `0x0029` | 初始化轮询 | 0x13f8 | 空 | HW_INIT 前 30 条（10 ms 间隔），不可删 |
| `0x002E` | `getAtuParam` / `setAtuParam` | 0x14b0 | 6 B | **天调参数**（无内置天调的 DX 回 `-2`，**禁止阻塞等 ACK**） |
| `0x0031` | `setCwParams` | 0xac0 | 20 B `cw_param_t` | **CW/Tune/语音核参数**：`byte[0]` = `isCwCoreEnable`（**SSB 语音 PTT 必须为 `0`**，boot/Tune 为 `1`；`byte[6:8]` = 单音 Hz，如 700） |
| `0x0032` | `setKeyer` | 0x9b8 | u8 | **CW 键控**（盲试发 `1` 会打出满功率无调制载波，严禁用于 SSB） |
| `0x0034` | `setTrx` 收尾 | 0x1570 | u32 = 4 | TX→RX 且特定状态时的 22 B 帧 |

## `start_data_t`（`0x0001`，10 字节）

由 `SunSDR2dx::toStartData(rx_port, tx_port, channels, rate, duplex)` @ `0x71708` 构造：

| 偏移 | 类型 | 含义 |
| --- | --- | --- |
| `[0:2]` | u16 LE | `rx_port`（客户端接收 RX IQ `0x0040` 的本地端口） |
| `[2:4]` | u16 LE | **`tx_port`（客户端接收 410 B `0x0041` 请求的专用本地端口，必须 ≠ `rx_port`）** |
| `[4:6]` | u16 LE | `rx_port`（重复） |
| `[6]` | u8 | 接收通道数（1..3，768 kHz 时只能为 1） |
| `[7]` | u8 | 采样率索引：`0`=48k, `1`=96k, `2`=192k, `3`=384k, `4`=768k |
| `[8]` | u8 | 双工标志；ExpertSDR3 直连样本为 `1`，当前 `cell` 模板为 `0`（2026-12-19 实测单独改为 `1` 不恢复 TX，默认保留 `0`） |
| `[9]` | u8 | 固定 `0x01` |

## SSB 语音发射的完整工作条件（2026-12-11 真机 ATR-1000 验收通过）

1. SEC 握手（`arg=0` → `arg=1`）后立即发 **`0x001D = 1`** 打开会话。
2. 绑定**三个本地 UDP socket**：控制 `50001`、RX `50002`、**独立 TX `50003`**；
   所有上行流（`0x0040`/`0x0041`）目的端口均为**电台 `50001`**，源端口分别为 `50002`/`50003`。
3. 默认按当前厂商 18 帧 boot；显式 `MRRC_SUNSDR_VENDOR_BOOT=0` 才回退旧 51 帧模板。
   `start_data_t.byte[7]` 按 `MRRC_SUNSDR_SAMPLE_RATE` 写入对应索引，双工位保留模板值。
   **每一帧在发送时才做 SEC 封装**，保证计数器严格递增。内层头为 18 字节：
   标量命令体 1 B、频率 8 B、`0x0031` 20 B，不得把序号/CRC 的 10 个零填进命令体。
4. 稳态每 1 s 回复电台的 **`0x001E(01)`**。
5. 语音按键先 **`0x0032(0)`** 清除跨会话 CW 键控，再按厂商序列设置监听、驱动、
   **`0x0031(byte[0]=0)`** 与 **`0x0010(1)`**。两条 `0x0011` 都使用当前 RF Power 的
   平方根映射，不照抄厂商满功率样本的 `0xFF`。`0x0032=1` 是 CW 键控，严禁用作 SSB 的“RF 闸门”。
   常驻 `0x0040` pacer 不代表 TX 音频已开始；首次 `start_tx()` 仍须清队列、重置调制器并武装斜坡。
6. 电台以 **240 次/秒**向 `tx_port` 发 **410 B `0x0041`**（`32 ff 41 00 90 01 <seq:u32>` + 400 B），
   客户端从 `tx_port` 回 **1210 B `0x0041`**（`32 ff 41 00 b0 04 <相同 seq:u32>` +
   1200 B）。前 800 B 为 200 个交错小端 int16 I/Q @ 48 kHz，后 400 B 为附加区；
   MRRC 将内部 24-bit I/Q 取高 16 位，并补 400 B 零。ExpertSDR3 直连另有 810 B
   分支，但 2026-12-19 实测它不适用于当前 `cell` 启动状态。
7. 松键：`0x0010(0)`（电台停止 410 B 请求，功率立即归零）。

2026-12-19 当前格式复核：厂商原始样本在 1210 B 布局下实测 73.73 W；正式 MRRC CQ 在 20% 驱动下前向最高 1.01 W、峰值 7.07 W，0 丢帧/欠载，监听端确认语音正常。

历史实测（2026-12-11，SunSDR2 DX @ 192.168.1.53 + ATR-1000 @ 192.168.1.6，旧格式）：
- 静音 PTT：**0 W**；
- 随后 CQ：峰值 **84 W**、均值 **79.8 W**、SWR 约 **1.58**；松键归零，再次 CQ 正常。

## `sdr_sens_t`（`0x0018` 遥测，28 字节内层载荷）

会话打开（`0x001D=1`）后，电台以 **50 Hz** 主动推送密封 `0x0018`。
布局经 `HardwareSunSDR2dx::onSensors`（`libSunSDR2dx.dylib:0x62584`）反汇编与真机 RX/TX 抓包双重确认：

| 偏移 | 类型 | 含义 | 实测（RX / TX） |
| --- | --- | --- | --- |
| `[0:2]` / `[2:4]` / `[4:6]` | u16 LE ×3 | 辅助传感器原始值（写入遥测 Recorder，UI 未直接用） | `0` / `0` / `0x0CBB` |
| `[6:8]` | u16 LE ×0.1 | **供电电压 V** | 13.4 V / 12.9 V |
| `[8:10]` | u16 LE ×0.1 | **PA 漏极电流 A** | 0.8 A / 9.7 A |
| `[12:16]` | f32 LE | **PA 温度 °C** | 37.0 / 38.0 °C |
| `[16:20]` | f32 LE | **前向功率 W** | 0.0 / 13.13 W |
| `[20:24]` | f32 LE | **SWR**（厂商加 `swrCorrection` 后钳位 1.0…11.0） | 1.0 / 1.0 |
| `[24:28]` | f32 LE | **峰值功率 W**（厂商功率表取 `max([16:20], [24:28])`） | 0.0 / 13.13 W |

注意：1.x 的心跳命令也叫 `0x0018`，但那是客户端→电台的明文控制包；这里是 2.0 电台→客户端的密封传感器流。

## 上行背压与预充契约（一键 CQ / FT8 / 浏览器麦克风）

- 96 kHz RX 采样率下 TX IQ 为 48 kHz；内部打包单元为 **200 复样本 = 1200 B 24-bit I/Q = 4.167 ms**，SEC 发送边界再转换为 800 B int16 I/Q + 400 B 附加区。
- `SunSDRAudioHandler.tx_queue_frames()` 必须返回 **20 ms 帧等效值**（只计 `_tx_queue` 中已打包、可立即被 `0x0041` 拉走的样本），不能返回原始包数（否则 4.8 倍虚高，一键 CQ 在第 3 帧即停喂）。
- SEC 初始预充门限为 **4 包（~17 ms）**、欠载再预充 **2 包（~8 ms）**；1.x 保持 60 / 8 包不变。
  若沿用 60 包（250 ms），低水位生产者（CQ/FT8 只保留 ≤4 帧 ≈ 80 ms）永远达不到预充门限，电台只收到全零 IQ（0 W）。
- `stop_tx(graceful=True)` 由 240 Hz `0x0041` 拉取排空，排空结束属于正常完成，不计 `underruns`。
