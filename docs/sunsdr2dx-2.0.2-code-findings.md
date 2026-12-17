# ExpertSDR3 2.0.2 代码定位：真正的硬件层在哪

- 日期：2026-12-09
- 工具链：Ghidra 12.1.4（REA 认可的版本）+ JDK 25 + **现场编译的 arm64 原生 decompiler**
  （发行包只带 linux/win；`os/mac_arm_64/decompile` 由 `ghidra_opt` 目标构建，
  需要 `brew install binutils` 提供 `bfd.h`，链接用 Homebrew 的 `libbfd-2.47.*.dylib`）
- 目标：`/Applications/ExpertSDR3.app`

## 1. 之前的定位是错的

| 二进制 | 符号 | 结论 |
| --- | --- | --- |
| `Contents/MacOS/ExpertSDR3`（13.6 MB） | 已剥离，无 UDP 相关未定义符号 | 只是启动器/GUI |
| `Contents/MacOS/SdrApplication`（1.4 MB） | 已剥离，557 个未定义符号里**没有任何 socket/UDP/QtNetwork** | 只做 UI + 与父进程的 `proclifecycle::ChildProcess::sendCommand` |
| `Frameworks/libesdr_control_interfaces.dylib` | 1958 个导出符号，但只有 `ControlObserverAbstract::…` | 抽象控制模型，只发 Qt 信号 |

**真正的硬件层**：`Contents/MacOS/device/libSunSDR2dx.dylib`（1.68 MB，**未剥离，6683 个符号**），
未定义符号里有 `QUdpSocket::writeDatagram` / `receiveDatagram` / `bind`。同目录还有
`libSunSDR2.dylib`、`libSunSDR2pro/qrp/3.dylib`、`libMB1`、`libColibri*`、`libRemote`、`libIQPlayer`
—— 每个机型一个插件。

## 2. 已读出的关键函数（Ghidra 地址 → 反编译）

| 函数 | 地址 | 行为 |
| --- | --- | --- |
| `HardwareSunSDR2dx::setRxFrequency(uint32_t, double)` | `0x5e840` | `writeRetry<ee::sdr::Cmd<uint64_t>>(ctx+0x3c8, trx, (long)(freq*10), 100 ms)`；失败时打 `failed to send cmd`（日志里带 `0x157`） |
| `HardwareSunSDR2dx::stopIQ()` | `0x5e598` | `writeRetry<ee::sdr::Cmd<start_data_t>>(ctx+0x260, …, 100 ms)`，然后 `QThread::quit/wait` |
| `HardwareSunSDR2dx::startIQ(uint32_t, SampleRate)` | `0x5dfac` | 同上模板，`Cmd<start_data_t>` |
| `FrequencyControl::setVfo(trx, vfo, freq, mode)` | `0xdb68` | 窗口判据 `0.4 × 带宽`；窗口内只 `onHeterodyne`（改 VFO），越界则 `onDds`（迁移 LO）+ `onHeterodyne` |
| `FrequencyControl::setDds(trx, dds)` | `0xde0c` | LO 迁移 |
| `FrequencyTimeoutSunSDR2dx::setDds` | `0x825d0` | 超时兜底 |

## 3. 结论（对 MRRC 的意义）

1. 厂商**不是**用我们那套 `0x0005`（LO）/`0x000F`（VFO）两条明文表命令调频的；它走
   `ee::sdr::Cmd<T>` 模板，命令号是**模板参数**，在构造/序列化处写进帧。
2. `setVfo` 的窗口判据（0.4×带宽）与我们的实现思路一致 —— 差别只在**下发的命令**。
3. 所以下一步是**找到 `Cmd<T>` 的 id 编码**（构造/`toBytes` 处），把每个功能对应到实际命令号；
   这比继续猜 `0x0005/0x000F` 可靠。

## 4. 复现方法

```bash
# 一次性：建工程 + 分析（约 90 秒）
analyzeHeadless /tmp/ghsd2 proj -import .../device/libSunSDR2dx.dylib -scriptPath /tmp/ghscripts
# 之后：直接反编译指定函数（地址或 mangled 名）
analyzeHeadless /tmp/ghsd2 proj -process libSunSDR2dx.dylib -noanalysis \
    -scriptPath /tmp/ghscripts -postScript DecompileTune.java
```

REA 侧：`GHIDRA_INSTALL_DIR` + `JAVA_HOME=/opt/homebrew/opt/openjdk@25`，`rea decompile <dylib> --procedure <mangled>`。

## 5. 命令号表（从构造函数里读出来的，2026-12-09）

`HardwareSunSDR2dx` 的构造函数给每个 `Cmd<T>` 成员写入一个 32 位字，低 16 位是 cmd、高 16 位是 magic `0xFF32`
（小端字节即 `32 FF <cmd>`）：

```c
*(u32 *)(this + 0x298) = 0x01FF32;   // cmd 0x0001
*(u32 *)(this + 0x2F8) = 0x1DFF32;   // cmd 0x001D
*(u32 *)(this + 0x350) = 0x06FF32;   // cmd 0x0006
*(u32 *)(this + 0x3A8) = 0x0DFF32;   // cmd 0x000D
*(u32 *)(this + 0x400) = 0x05FF32;   // cmd 0x0005  ← setRxFrequency 用的那个
*(u32 *)(this + 0x460) = 0x0FFF32;   // cmd 0x000F
*(u32 *)(this + 0x4C0) = 0x1AFF32;   // cmd 0x001A
*(u32 *)(this + 0x548) = 0x09FF32;   // cmd 0x0009
*(u32 *)(this + 0x5B0) = 0x08FF32;   // cmd 0x0008
*(u32 *)(this + 0x610) = 0x28FF32;   // cmd 0x0028
*(u32 *)(this + 0x678) = 0x27FF32;   // cmd 0x0027
*(u32 *)(this + 0x6D0) = 0x3CFF32;   // cmd 0x003C
*(u32 *)(this + 0x728) = 0x0CFF32;   // cmd 0x000C
```

**结论：`docs/sunsdr2dx-protocol.md` §3 的老命令表在 2.0.2 里依然成立** —— 我们的命令号一直是对的。

## 6. 仍未解释的差异（下一步）

即使 cmd（0x0005）、载荷（`freq × 10`）、`arg`（0 / 2 都试过）、`seq`（0 / 自增）都与厂商一致，
真机仍然**不换频**：切到 1.000 / 1.500 MHz 的 AM 广播段，频谱统计与 7 MHz 完全相同
（mean≈86.7、p99≈113、max≈133），而那里必然有强载波。

⇒ 差异只可能在**内层帧的字节布局**或 **SEC 封装本身**。下一步：反编译
`ee::sdr::Cmd<u64>::exchange()`（它负责把 Cmd 变成线上字节）与 SEC 封装函数，逐字节对比我们发的帧。

### 6.1 已排除（全部实测，IQ 统计不变）

判据：切到 1.000 MHz（AM 广播段，必有强载波）与 7.050 MHz，比较频谱统计 —— 每次都**完全一致**
（mean≈69.6–69.7、p99≈97–99、max≈119–122），即电台**从未真正换频**。

| 变量 | 试过的值 | 结果 |
| --- | --- | --- |
| DDS 符号 | `vfo + 24.1k` / `vfo − 24.1k`（厂商 TCI 用的是后者） | 都不换频 |
| 参数块 | 调频前重放 boot 的 `0x0007/0x0008/0x0031/0x0016` | 不换频 |
| 内层 `arg` | 0 / 2 | 都不换频 |
| 内层 `seq` | 恒 0 / 逐帧自增 | 都不换频 |
| 传输层 | SEC 封装（0x0002 AEAD）/ 明文 `32FF 05 …` | 都不换频 |

而同一台电台、同一条 `vfo:0,0,<Hz>` 命令，**EESDR3 通过 TCI 执行时继电器会响**（用户确认）。

⇒ 剩下唯一没对过的地方：`ee::sdr::Cmd<u64>::exchange()`（Cmd → 线上字节）与 SEC 封装函数。
下一步反编译这两个，把厂商的线上字节与我们逐字节比。

## 7. 定论（2026-12-09 19:30）：厂商调频走**明文内层帧**，不套 SEC 信封

`writeRetry<Cmd<u64>>` 的汇编把帧直接铺在对象里：

```asm
ldr  w8, [x0, #0x38]     ; cmd 字（0x??FF32）
str  w8, [x0, #0x44]     ; +0x44 magic+cmd
mov  w8, #0x8
strh w8, [x0, #0x48]     ; +0x48 载荷长度 = 8
stur w1, [x0, #0x4a]     ; +0x4a arg（接收机号）
stur xzr,[x0, #0x4e]     ; +0x4e 0
stur x2, [x0, #0x56]     ; +0x56 载荷（freq × 10）
add  x0, x0, #0x44
mov  w1, #0x1a           ; CRC 覆盖 26 字节 = 18 头 + 8 载荷
bl   0xa4dd8             ; CRC32
```

**这与 `sec_boot.inner_frame()` 的 18 字节头完全一致**，而且**没有 SEC 的 0x0002 封装**：
`writeRetry` 直接把这段字节写给 `QUdpSocket::writeDatagram`。

我们之前把调频帧套进了 SEC 信封（`sec.build_sec_frame(channel.wrap(...))`），
设备会对信封 ACK，但里面的命令不执行 —— 这就是「频率/波段不跟」的根因。
（§10.8 的「受保护通道建立后是否仍接受明文 setter」由此得到答案：**接受**。）

### 修复与验证

`engine.set_frequency` 改为发送明文 `0x0005`(RX 频率) + `0x000F`(VFO)，载荷 `freq × 10`，
并把 `_if_offset` 归零（LO = VFO）。真机验证（同一会话内逐波段测量噪声底）：

```
80m: mean=82.6  p95=99  max=152
20m: mean=73.8  p95=89  max=105
10m: mean=57.7  p95=73  max= 89
6m : mean=43.5  p95=58  max= 69
```

**噪声底随频率单调下降**（80m 热、6m 静）—— 这是电台真的在换频才会有的现象。
`tests/test_sunsdr*.py` 287 项全绿。

## 8. 采样率栅格（手册 §7.7）与我们实测的落差

**手册原文**（ExpertSDR3 2.0 User Manual, §7.7 "Sample rates and number of receivers"）：

| 设备 | 采样率 | 接收机 |
| --- | --- | --- |
| **SunSDR2DX / PRO / MB1** | **48, 96, 192, 384, 768 kHz** | RX1–RX3 |
| ColibriDDC | 48, 96, 192, 384, 768 kHz | RX1–RX4 |
| SunSDR2QRP | 48, 96, 192, 384 kHz | RX1, RX2 |
| SunSDR2 / ColibriDDC2023 | 39, 78, 156, 312 kHz（旧栅格） | RX1, RX2 |

> "the former 39, 78, 156 and 312 kHz are no longer used" —— 旧栅格在 DX 上已经取消。
> 另外：**接收机数量随采样率变化**（1 个到 768 kHz、2 个到 384、3–4 个到 192），
> 768 kHz 时 RX2/RX3 不可用；2.0 起 SunSDR2DX 支持**全双工**（发射时接收不停）。

**已按手册改到代码里**：`SPAN_RATE_KEYS` / `SCOPE_HALF_SPANS`（5 档：24/48/96/192/384 kHz 半宽）、
`protocol.DEFAULT_RATE = "96k"`、`config.SUNSDR_SAMPLE_RATE` 默认 96000、相关测试同步（287 绿）。

**实测落差（必须记住）**：切 span 会让引擎重新走一遍 SEC 起流（51 帧成功、日志 `sample rate now 192k/768k`），
但**电台的 IQ 包率完全不变**：

```
span=1 (96k)   3 秒 1236 包
span=4 (768k)  3 秒 1236 包
span=3 (384k)  3 秒 1236 包
```

1236/3s × 200 samples ≈ 82 kS/s ≈ **78.125 kHz** —— 设备还在用起流模板里的固定采样率。
SEC 模板里的 HW_INIT 只有 10 字节（`40E06CF840E001010101`），**2.0 的采样率编码位置未知**：
旧协议的「word[11] = 0/1/2/3」是 1.x 的 50 字节 HW_INIT，不适用。

⇒ 下一件事：找出 2.0 HW_INIT / 起流序列里采样率字段的位置（可变索引试 0…4，用包率判定）。

## 9. 停流 / 日志 / 起流判据（2026-12-09 晚，已修）

| 项 | 结论 |
| --- | --- |
| **停流** | **明文 `0x0001`（HW_INIT）+ 10 个零字节**。逐一试过：`0x0002(u32)` 不停、`0x0020`+52B 不停、`0x0001`+10B **立刻停**（停服 4 秒后抓包 0 包，重启后恢复 824 包/2 秒）。与协议表 §3「0x01 startIQ，rate=0 即停」一致 |
| 掉线日志 | `error_received` 原来每 0.5 s 一条（一天 1278 行）。改为同键 30 s 一次，折叠条数以 `(+N 条同类已折叠)` 附带 |
| 起流判据 | SEC 模式失败后**不再静默回落明文**：MCU 97 只会得到「29 帧 + boot complete」的假成功（电台掉线时现场日志里出现过）。现在失败即失败，交给重连/退避；旧固件请关掉 `MRRC_SUNSDR_SEC` |

## 10. 发射为什么没功率（2026-12-09 晚，已修）

> **2026-12-11 样本范围修正**：本节的 810 B/int16 结论来自当时的另一份抓包。
> 当前厂商 `cell` 的 sess4 含 2597 对请求/回复，全部为 1210 B、1200 B 24-bit I/Q。
> 生产实现以 `docs/sunsdr2dx-command-table.md` 与协议 §11.8 为准，不再做 int16 降转换。

`ee::sdr::TxStream::sendFrame()` 反编译（0xa6e4c）给出了 2.0 的 **TX 帧载荷格式**：

```c
bzero(buf, 0x12c0);
local_50[1] = 200; uStack_58 = 200; uStack_68 = 200;   // 200 个样本
do {
    d = float_sample * 32767.0;
    *(u16*)(frame + 0x1faa + k) = clamp16(d_I);        // I 是 int16
    *(u16*)(frame + 0x1fac + k) = clamp16(d_Q);        // Q 是 int16
    k += 4;
} while (k != 800);                                    // 200 × 4 字节 = 800
```

也就是说 **TX 载荷 = 200 个 int16 I/Q 对 = 800 字节**（我们之前是 200 × 24-bit = 1200 字节，
1.x 的格式）。PTT/DRIVE 都被设备 ACK，唯独 TX 数据一个字节都不吃 —— 所以没有功率。

修法：SEC 模式下把调制器输出的 24-bit I/Q 取高 16 位降到 int16（`_to_int16_iq`），
TX 帧变成 10 字节头 + 800 字节载荷 = **810 字节**，速率仍是 240 帧/秒（48 kHz / 200）。
真机抓包确认：`us->radio 810` × 1456 帧，其余 1210 帧是 keepalive。

## 11. 厂商 TX 抓包定案（2026-12-09 22:31，EESDR3 真机发射）

| | 厂商 | 我们（修前） |
| --- | --- | --- |
| subtype | **`0x0041`** | `0x0040` |
| 帧长 | **810** = 10 头 + 800 | 810（已改） |
| 头布局 | `32ff 4100 2003 c006 0000` = magic / subtype / **len(u16)** / 序号(u16) / flags | `<HHIH`：magic / subtype / **序号(u32)** / flags |
| 速率 | **240 帧/秒** | 240 帧/秒 ✓ |

**根因**：1.x 的头是 `<HHIH`（+4 是 u32 计数器），而 2.0 是 5×u16（+4 是**载荷长度**）。
旧代码里计数器初值 0x04B0 = 1200，正好等于 1200 字节载荷长度 —— 所以以前「碰巧」合法；
换成 800 字节后长度字段仍是计数器，设备直接丢帧 → 按键有 ACK、发射没功率。
修后我们的帧与厂商逐字节同形：`32ff 4100 2003 0100 0000`。

## 12. 驱动与 PA 的成员偏移被我们搞反了（2026-12-09 定案）

反编译两个 setter 的 `writeRetry<Cmd<u8>>` 目标成员，再用构造函数表换算命令号：

| 函数 | Cmd 成员 | id 存放 | **命令号** |
| --- | --- | --- | --- |
| `HardwareSunSDR2dx::setDrive(u8)` | `this + 0x850` | `0x888` | **0x0011** |
| `HardwareSunSDR2dx::setPa(bool)` | `this + 0x8a8` | `0x8e0` | **0x0017** |

我们一直把**驱动字节发到 `0x0017`**（那是 PA 使能），真正的驱动 `0x0011` 从来没发过 ——
所以按键有灯、PA 有电、**输出 0 W**。修后按键序（真机抓包，状态全 0）：

```
32ff 1700 0100 … 01      PA on
32ff 1100 0100 … ff      驱动 255 = 100%
32ff 1000 0100 … 01      Trx = TX
```
