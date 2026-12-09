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
