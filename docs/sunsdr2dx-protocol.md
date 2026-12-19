# SunSDR2 DX 局域网协议笔记（逆向记录）

> 用途：MRRC 若要原生驱动 SunSDR2 DX（像 FT-710 那样），按本文的字节直接实现即可。
> 本文只记录**可从证据复现**的部分，并把未定项单独列出，不要把「推断」当「结论」引用。

| 项 | 值 |
| --- | --- |
| 分析日期 | 2026-11-08 |
| 目标产物 | `/Applications/ExpertSDR3.app` **1.2.1**（arm64，Qt 6.11.2） |
| 主分析对象 | `Contents/MacOS/device/libSunSDR2dx.dylib`，sha256 `543d574e2c42a296a45631b653355fbd643578c85710af61d042bc64861213e1` |
| 线上取证 | W103D 盒子（192.168.16.201）eth1 上的 `AF_PACKET` 抓包，电台 192.168.16.200，固件序列 `EED06422520078` |
| 工具 | REA 6.7.0（Ghidra 12.1.4 provider；macOS 无预编译反编译器，需自建 `ghidra_opt`/`sleigh_opt`）+ 被动抓包 |

约定：**「实测」**=抓包看到；**「反编译」**=从 libSunSDR2dx 读出；**「推断」**=两者交叉但仍有缺口。

---

## 1. 发现（UDP 广播）

客户端向每个网卡的**广播地址**发 24 字节（端口 = 本地随机端口，即发给对方的同号端口）：

```
偏移  内容
0     产品码   0x32 = SunSDR2 DX（其它型号不同；抓包中 Starter 会轮询 0x32/0x03/0x01/0x42/0x22/0x01/0x12）
1     0xFF
2     0x00
3     0x1A
4..21 全 0
22..23 校验和（小端 u16）
```

校验和 = 对 24 字节按**小端 16 位字**求反码和（末尾回卷进位），对结果取反（网际校验和的同一算法）。
实测：`32 FF 00 1A` + 18×`00` + `CC E6`，手算 `0xE6CC` —— 逐位吻合。

**应答**（电台 → 客户端，24 字节）：

```
32 FF | 01 | 1A | <u16 尾号> | 00 00 | <u16> | <u32 IP> | <u32 IP> | <u16 端口> | <u16> | <u16 变化值>
        ↑方向=应答
```

- `<u16 尾号>` 实测 `0x4E6E` = 20078，是 Starter 显示序列号 `EED06422520078` 的尾数（推断：序列号低 16 位）。
- `<u32 IP>` 出现两次，实测均为 `192.168.16.200`（C0 A8 10 C8）。
- `<u16 端口>` = `0xC351` = **50001**（小端 `51 C3`）。
- 末尾两字节**每次应答都变**，与请求的校验和公式对不上 —— **不是校验和**，含义未解。
- 请求校验和验证通过；**应答不做校验和**（至少 Starter 与电台都不校验）。

---

## 2. 命令通道（UDP 50001）

### 2.1 帧格式（实测 + 构造函数取证）

```
偏移 宽  字段
0    2   魔数 0xFF32（线上字节 32 FF）
2    2   命令号 cmd
4    2   载荷长度 len
6    4   arg（接收机/通道索引：0x08 的 arg=1 即第二接收机）
10   4   序号 seq（ExpertStarter 与 ExpertSDR3 都恒为 1）
14   4   CRC32（两边都没启用：实测 216 个 ExpertSDR3 请求全为 0）
18   ..  载荷
```

- **CRC** = 标准 **CRC-32/ISO-HDLC**（zlib 同款）：查表法、`init=0xFFFFFFFF`、`xorout=0xFFFFFFFF`；
  校验表在 dylib 文件偏移 `0xB4838`，表头 `00000000 77073096 EE0E612C 990951BA`，与标准表逐字节相同。
- 覆盖面 = **头 + 载荷**（`crc(len + 0x12, buf)`，其中 `0x12`=18 字节头）。
- **CRC 是每个命令对象的开关**（对象 `+0x60` 字节）。**实测两家都关**：ExpertStarter 与 ExpertSDR3 1.2.1
  直连抓包里的 `crc` 字段全为 0（E12 已更正早期的“推测开启”）。

### 2.2 请求/应答

- 请求由客户端发往电台；电台回一个**回显头**（同 `cmd`/`arg`/`seq`，通常不带载荷）。
- **`len` 字段不可信**：应答里它会回显请求值，但实际数据报可能没有载荷 —— **载荷长度一律按 UDP 数据报长度算**（减去 18）。

### 2.3 重试

每个 setter 都是「**失败重试 3 次，每次等 50 ms**」（反编译 `setRxFrequency`/`setPreamp` 等可见 4 次调用）。
这就是抓包里「同一帧发两遍」的来源：第一次收到 ACK 就停。

---

## 3. 命令号表

命令号在 `HardwareSunSDR2dx` 构造函数里随对象初始化写进帧头模板（`32 FF <cmd> 00` + 载荷长度 + `seq=1`），
用 setter 的 `setValue(this+偏移, …)` 与之对齐得出。

| cmd | 类型 | 载荷 | 含义 | 依据 |
| --- | --- | --- | --- | --- |
| `0x01` | StartParam | 50 B | **startIQ**（rate 在 +38/+40，0=停；见 §5） | 构造函数 + 实测 |
| `0x02` | u32 | 4 | **stopIQ** | `stopIQ` @0x5a2b4 → `this+0x230` |
| `0x05` | u32 | 4 | **前放**：`(enable ? 0x80 : 0) \| PreampID` | `setPreamp` @0x5afc8 → `this+0x298` |
| `0x06` | u32 | 4 | **收发通道使能**（Trx） | `setTrx` @0x5cb34 → `this+0xa20` |
| `0x07` | ExtCtrl | 26 | ExtCTRL 输出口 | 构造函数 |
| `0x08` | i64 | 8 | **RX 频率 = Hz × 10**，`arg` = 接收机号 | `setRxFrequency` @0x5aa3c：`(long)(freq*10.0)` |
| `0x09` | i64 | 8 | **TX 频率 = Hz × 10** | `setTxFrequency` @0x5ae6c → `this+0x368` |
| `0x0d` `0x0e` `0x0f` `0x10` | ManufactureCoeff | 468 | **出厂校准**（四段，读/写） | 构造函数 |
| `0x12` | AddressParam | — | 地址/校准写入 | 构造函数 |
| `0x15` | u32 | 4 | **未定**：实测恒为 `1`，且总是在**每次流（重）启动之后**发出 | 见 §7 |
| `0x17` | u32 | 4 | **发射功率 drive**（0…255） | `setDrive` @0x5bfa8 → `this+0x740` |
| `0x18` | u32 | 4 | **监听（MON）使能** | `setMonEnable` @0x5bdc4 → `this+0x670` |
| `0x19` | u32 | 4 | **监听音量**（实测 51…208） | `setMonVolume` @0x5be54 → `this+0x6d8` |
| `0x1a` | Info | 32 | **读设备信息**（请求无载荷，回复 32 B，见 §4.2） | `getInformation` @0x5b128 → `this+0x3d0` |
| `0x1b` | u32 | 4 | **HF 低通 LPF 开关** | `setHfLpf` @0x5bb1c → `this+0x5a0` |
| `0x1d` | u32 | 4 | **外部参考（10 MHz）开关** | `setExternalReference` @0x5d2bc → `this+0xb20` |
| `0x1e` | u32 | 4 | **天线选择** | `setAntenna` @0x5c8f8 → `this+0x950` |
| `0x20` | SdrCw | 52 | **CW 参数块**（700 Hz / 300 Hz / 30 / 7 / 100 …） | 构造函数 + 实测 |
| `0x21` | u32 | 4 | **麦克风选择** | `setMicrophone` @0x5bc70 → `this+0x608` |
| `0x22` | BandscopeParam | 12 | **瀑布参数**（实测 `00000000 0084d717 00000000`） | 构造函数 + 实测 |
| `0x23` | u32 | 4 | **键控（Keyer）**：bit1=CW、bit3=？ | `setKeyer` @0x5c84c → `this+0x8e8` |
| `0x24` | u32 | 4 | **PA 开关**（实测 1/0） | `setPa` @0x5c0fc → `this+0x7a8` |
| `0x26` | u32 | 4 | **VOX 使能** | `setVoxEnable` @0x5c250 → `this+0x810` |
| `0x27` | Vox | 16 | **VOX 参数**（阈值/延迟，实测 `dc460300 b6d20000`×2） | 构造函数 + 实测 |
| `0x54` | PaInfo | — | **读 PA 状态** | `getPaInfo` @0x5f2c4 → `this+0x1468` |
| `0x5a` | AtuInfo | — | **读天调信息**（无天调时回 **10 × 0xFF**） | `getAtuInfo` → `this+0x14d0` |
| `0x5f` | AtuParam | 6 | **写天调参数**（实测全 0） | 构造函数 |
| `0x61` | u8 | 1 | **未定** | 构造函数 |

**电台 → 客户端的推送类帧**（同样带 18 字节头，但方向相反）：

| cmd | 类型 | 含义 |
| --- | --- | --- |
| `0x1f03` | CwStateId | CW 状态 |
| `0x1f04` `0x1f06` | HwCwSigns | CW 键控信号 |

> 构造函数的 34 个命令对象里有 31 个已定名；`0x15` 与 `0x61` 仍未知（见 §7）。

### 3.1 重要结论：**模式不是电台命令**

USB/LSB/CW 等**不下发给电台**。SunSDR2 DX 只输出 IQ，解调在 PC 侧完成
（`Contents/Frameworks/libDsp.dylib` / `dsp/libDsp.dylib`），`HardwareSunSDR2dx` 里根本没有 `setMode`。
对 MRRC 的意义：接 SunSDR **不需要实现模式命令**，本地解调即可。

### 3.2 频率单位

`i64 = 频率(Hz) × 10`（0.1 Hz 分辨率）。
实测：20 m 时 `142507500` → 14.250750 MHz；40 m 时 `70280400` → 7.028040 MHz。

---

## 4. 数据通道（UDP 50002）

端口关系在 `StreamSunSDR2dx::open` 里是硬编码的：**流端口 = 命令端口 + 1**。
客户端与电台都用同一个端口号（`ShareAddress` 绑定），并设置 1 MB 收发缓冲、低延迟、MTU 1500。

帧头 10 字节：

```
0  2   0xFF32
2  2   帧类型：0xFFFE = IQ 数据；0x1F00 = 状态/传感器上报
4  2   数据字节数 n
6  2   序号（递增）
8  2   标志（实测 1）
```

**IQ 帧**（实测 45k 包/55 s）：`n = 1200`，之后是 **200 组 (I, Q)**，各 **24 位有符号小端**：

```
I = int24_le(b[10..12])   Q = int24_le(b[13..15])
每包 200 组 = 1200 字节，总计 1210 字节
```

**状态帧**（34 字节，实测 ~50 帧/s）：`32FF 001F 0100 0000 0000` + 24 字节载荷，
载荷 = `u16 × 4` + `float × 4`：

```
0000 fe0f 0a00 8600 | 00001c42 00000000 0000803f 00000000
      ↑4094/4095(12位ADC满量程)      ↑39.0f(温度℃)   ↑1.0f
```

实测 3257 帧：前一列在 4094/4095 间跳，float#2 在 38.0/39.0 间跳（板温），
其余字段保持不变 —— 具体语义（S 表 / ALC / 电压）**待定**。

### 4.2 `Info`（cmd 0x1a）回复的 32 字节

实测（`EED06422520078` 那台）：

```
u16: 238(0x00EE) 2 88 8 9538(0x2542) 0 2020 780 | float 8.985 | 20078(0x4E6E) 0 2519 0 11 0
                                        ↑生产年     ↑温度/电压?  ↑序列号尾
```

- `0x2542` 与 `20078` 两个值同时出现在**发现应答**里（字节 8-9 与 4-5），
  所以发现应答嵌的正是 Info 的字段。
- Starter 终端显示的序列号 `EED06422520078` 是 **64 位值的十六进制写法**
  （`0x00EE_D064_2252_0078`），可由这些字段拼出，但逐字段对应关系未完全确认。

---

## 5. 起流时序（实测）

实测完整序列（ExpertSDR3 换波段/改带宽时）：

```
0x02 stopIQ
0x5f AtuParam(6×00)  0x1d 外部参考  0x1b LPF  0x19 MON 音量  0x21 MIC
0x5a 读天调信息(回 10×0xFF)
0x01 startIQ(rate)   0x08 RX 频率
0x07 ExtCtrl  0x24 PA  0x20 CW 参数  0x26 VOX 使能  0x27 VOX 参数  0x22 瀑布
```

换波段时只重发“该波段自己的设置”：`0x1e`(天线) `0x15`(未定) `0x17`(drive) `0x05`(前放) + 频率 ——
实测 40m 带 drive=255/前放=1，20m 带 drive=0xDC/前放=2，说明这些是**按波段记忆**的。

**StartParam（cmd 0x01）50 字节布局**：

```
[0..31]  8 × u32 默认值（构造函数模板，实测下发时多为 20 或 50）
[32..35] u32 0
[36..37] u16  IQ 通道数（1 或 2）
[38..39] u16  采样率枚举 rate      ← 实测 1 / 2；0 = 停
[40..41] u16  同上（重复写一次）
[42..49] 0
```

采样率枚举 **实测换算**（用第 §6.3 的最小客户端逐档测量）：

| rate | 实测 | 标称 | 公式 |
| --- | --- | --- | --- |
| 0 | 39.11 kSa/s | 39.0625 kHz | `fs = 39.0625 kHz × 2^rate` |
| 1 | 78.23 kSa/s | 78.125 kHz | 同上 |
| 2 | 156.35 kSa/s | 156.25 kHz | 同上 |
| 3 | 312.59 kSa/s | 312.5 kHz | 同上 |

`rate=3` 时 1563 帧/s × 1210 B ≈ **15 Mbps**，百兆链路仍有余量。

---

## 6. 复现方法

### 6.1 静态

```bash
# Ghidra（macOS 需自建原生反编译器）
cd ghidra_*/Ghidra/Features/Decompiler/src/decompile/cpp
make -j8 ghidra_opt sleigh_opt ARCH_TYPE="-arch arm64"
mkdir -p ../../../os/mac_arm_64
cp ghidra_opt ../../../os/mac_arm_64/decompile
cp sleigh_opt ../../../os/mac_arm_64/sleigh
export GHIDRA_INSTALL_DIR=$PWD/../../../..
rea doctor --json      # ghidra: available=true

LIB=/Applications/ExpertSDR3.app/Contents/MacOS/device/libSunSDR2dx.dylib
rea inspect "$LIB" --provider ghidra --format json
rea decompile "$LIB" --procedure 0x57b98 --provider ghidra --format json   # 构造函数：命令号模板
```

关键地址：`0x57b98` 构造函数、`0x5afc8` setPreamp、`0x5aa3c` setRxFrequency、`0x5ae6c` setTxFrequency、
`0x70abc` Stream::open、`0x5a070` startIQ、`0x9b66c` CRC。

### 6.2 线上

在盒子（或任何与电台同网段的 Linux）上被动抓包，不干扰业务：

```python
import socket, struct
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(3)); s.bind(("eth1", 0))
# 过滤 UDP 50001（命令）/ 50002（数据），打印时间、方向、长度、hex
```

---

### 6.3 验证：照本文写的最小客户端（已跑通）

`/tmp/sunsdr_probe.py`（约 130 行，只用一个本文件里的字节，无任何厂商代码）在 Mac 上直接驱动了电台：

```
== 1. Info 读设备 (cmd 0x1a)      → 50 B 回复，序列尾 20078 / 生产年 2020 / float 8.9849
== 2. 写 RX 频率 (cmd 0x08)        → 18 B 回显应答
== 3. 起流 (0x02 → 0x01(rate) → 0x15)  → 2 秒收到 782 个 IQ 帧
      头部签名 {(0xff32, 0x1f00, 1, 0), (0xff32, 0xfffe, 1200, 1)}  ← 与 §4 完全一致
      I 路 156 400 样本，RMS 9e-5，FFT 峰比中位数高 12.2 dB
```

结论：**这份笔记是完整的实现规格**，第三方客户端可以只靠它上手（MRRC 后端需要的正是这套字节）。

## 7. 未解清单

1. `cmd 0x15`（u32）的静态归属：对象在 `this+0x9b8`，载荷位 `this+0xa06`。已排除 `setCwPtt`/`setCwExtKey`/
   `setAtuTune`/`open`/`close`/`setAddress`（都不引用该偏移）。**行为已明确**：实测 14 帧全部为 `1`，
   全部紧跟在 `0x01 startIQ` 之后 —— 按“流启动后置位”实现即可，不必知道它叫什么。
   `cmd 0x61`（u8，对象 `this+0x1538`）也未知，实测未出现。
2. 发现应答末尾 2 字节的含义（每次变化，非校验和）。
3. `PaInfo`(0x54) / `AtuInfo`(0x5a) / `ManufactureCoeff`(468 B) 的字段语义（只拿到原始值）。
4. 状态帧里 `u16#1..#3` 与 `float#2..#4` 的具体含义（`u16#1` 随信号变化，其余恒定）。
5. CW 键控的完整时序（`setCwState`/`setCwPtt`/`setCwExtKey` 只发 Qt 信号；命令侧只有 `0x20` 参数块）。

> 已解决（2026-11-08，ExpertSDR3 1.2.1 直连抓包）：CRC **两边都不启用**、`seq` **恒为 1**——
> 之前那条“直连时推测开启”的待验证项可以划掉。

---

## 8. 附：ExpertStarter（1.1.9）的已知缺陷

盒子上的 `expert-starter`（Go 二进制，cgo 调 `libftd2xx`）会周期性崩：

```
fatal error: invalid pointer found on stack
  ... eesdr.com/Starter/pkg/libftd.ReadProduct
  ... eesdr.com/Starter/internal/scanner.(*Udp).sendBroadcast
```

`Restart=always` 会把它拉起，但每次断流。已把 `RestartSec` 从厂商默认 15 s 改为 2 s
（drop-in：`/etc/systemd/system/expert-starter.service.d/restartsec.conf`）。

**2026-11-08 已定位触发条件（自然实验 + 日志对齐）**：崩溃只发生在 **FT-4222 被另一个进程打开或刚重新枚举** 之后的一两分钟里。

| 触发事件 | 崩溃时刻 | 间隔 |
| --- | --- | --- |
| MRRC 启动 `scope_pipe`（首个瀑布客户端，`libs_loaded:ft4222 + ftd2xx`） | 08:32:10 → 08:33:53 | +103 s（随后 08:35:25、08:37:04 又连崩两次） |
| FT-710 USB 重新插回（FT-4222 重新枚举） | 10:20:59 → 10:21:46 | +47 s |
| MRRC 再次启动 `scope_pipe` | 10:34:34 → 10:35:58 | +84 s |

两边都加载 **同一份 `libftd2xx.so`**：MRRC 的 `scope_pipe` 用它打开 FT-4222，Starter 用它做
`ReadProduct` 枚举。枚举撞上「设备正被另一进程打开」或「设备刚枚举完」时，libftd2xx 回一个坏指针，
Go 运行时的 cgo 指针检查直接 `fatal error`（不是 panic，进程当场退出）。

**「设备存在」不是条件**：FT-710 连着跑了近 8 小时零崩溃；拔掉 55 分钟零崩溃。

缓解：`RestartSec=2` 把断流压到 2 秒。根治要么让 Starter 看不见 FT-4222（非 root 运行 + udev 规则
把该设备放进 scope_pipe 独占的用户组），要么让 MRRC 不再使用 FT-4222 —— 后者不可行（那正是 FT-710 的瀑布数据源）。

---

## 9. MRRC 后端实现补充（2026-11-08，参考实现移植）

以下不是新协议，而是 `~/HAM/sunsdr` 已验证实现里、MRRC `backends/sunsdr/` 原先缺的行为：

- **频谱 VFO 居中**：设备流是 LO 居中（VFO 在 `-IF_OFFSET`）。`iq_to_spectrum()` 现在接受
  `if_shift_hz`，`engine.get_spectrum()` 固定传 `IF_OFFSET_HZ`（30500）。否则瀑布与点击调谐
  整体偏 30.5 kHz。RX 解调器本来就有同一个 +IF 混频，这次只是把频谱半边补齐。
- **TX 起始斜坡**：`TX_RAMP_SAMPLES = 200`，`TXModulator.reset()`（引擎 `start_tx()` 调用）
  重新上膛；首个真实 IQ 包 0→1 淡入，不再从静音垫直接跳到满幅。
- **PTT ON 确认重发**：旧固件保留 2 s / `0x1F01` 路径；MCU 97 SEC 使用厂商
  `writeRetry` 的 100 ms 时限与 `0x0010` ACK，并由独立、可取消的定时任务重发一次
  `DRIVE + PTT1`，不再等待 500 ms 保活 tick。`ptt_confirm_retries` 默认 1，释放/停机
  会取消。2026-12-18 真机为 103 ms 确认、108 ms 出现首包，1468 包零丢帧/欠载。
- **功率表取值**：实时 `forward_w > 0` 时主表显示它；只有其低功率量化到 0 时才回退
  `peak_w`，避免峰值长期把主表顶到 100 W，也避免低功率发射完全不可见。
- **TX 欠载重灌注**：`tx_reprime_packets` 默认从 20 降到 8（约 41 ms），与参考实现一致；
  首次 60 包（约 307 ms）深缓冲不变。
- **TX 模式映射**：USB/LSB 原样，DIGI→USB；CW/AM/FM/NFM/WFM 置 `_tx_blocked_mode`，
  `set_ptt(True)` / `start_tx()` 拒绝。采样率切换重建调制器后会重新应用，避免 LSB 在
  切档后静默变 USB。
- **macOS scipy/DUCC**：`server.py` 在导入 numpy/scipy 前设 `DUCC_NUM_THREADS=1`，
  规避 `subprocess` fork 时 DUCC atfork 线程池 join 崩溃（参考实现现场结论）。

未移植：参考实现的 per-band power 表/API（MRRC 用全局 RF Power 滑块）与可选 WDSP
NR2/NB/ANF（`capabilities` 仍报 unsupported，避免新增原生依赖）。

---

## 10. MCU 97 / ExpertSDR3 2.0：受保护通道（2026-12-06 实测 + 反编译）

> 现场：本机 ExpertSDR3 **2.0.2**（`/Applications/ExpertSDR3.app`），电台 SunSDR2DX
> 序列 `EED06422520078`，固件从 **88.8 刷到 97.27**（PA 18，ATU 未变）。
> 抓包：`~/HAM/sunsdr/device/captures/sunsdr2dx_mcu97_handshake_2026-12-06.pcap`
> （sha256 `49d27c92…`，6000 包，含一次完整成功握手 + 768 kHz 稳态流）。

### 10.1 固件门槛（实测）

ExpertSDR3 2.0 要求 SunSDR2DX **MCU 97（FPGA 27）**；低于此值**不打开设备**，
卡片不给 `Start`，实例窗口的「开始工作」保持灰色，且**不发任何 UDP 包到电台**
（en0/en1/lo0 三接口抓包确认）。诊断用厂商工具的命令行（§8.9）：

```bash
/Applications/ExpertSDR3.app/Contents/MacOS/Firmware --check \
  --model SunSDR2DX --address <IP> --port 50001
# {"event":"check","mcu":97,"version":"97.27","required":97,
#  "mcuOutdated":false,"pa":18,"paOutdated":false,"outdated":false,...}
```

刷机用同一条命令换 `--update`；`--service_mode=true` 可无条件重刷（含 PA/ATU）。
**不可逆**：官方不提供旧固件镜像，1.3.2 不支持 MCU ≥ 93。

### 10.2 CRC32 已启用（实测，**修正 §2.1**）

§2.1 记的「两边都没启用 CRC，实测 216 个请求全为 0」**只对 1.2.1 成立**。
MCU 97 起**应答帧全部带 CRC**，且算法可逐位复现：

```python
crc = zlib.crc32(frame_with_crc_field_zeroed) & 0xFFFFFFFF   # 覆盖整帧
```

实测：`INFO_QUERY` 应答 `0xE32A54CB`、`CALIB_QUERY` 应答 `0xA4AC16B4`，
同法计算完全吻合。Dylib 内实现符号：`ee::sdr::crc32(std::span<const u8>)`。

### 10.3 最小帧应答（实测）

未完成受保护通道握手时，电台只给最小回复：

| 命令 | 88.8 | 97.27 |
| --- | --- | --- |
| `INFO_QUERY 0x000E` | 486 B（468 B 校准表） | **22 B**（`len=4`，载荷全 0） |
| `CALIB_QUERY 0x0010` | 486 B | **19 B**（`len=1`） |
| `STATUS 0x005A` | 28 B（FF×10） | **完全不应答** |

### 10.4 会话建立整个换掉（实测）

一次成功打开设备，App→电台的**控制帧只有 81 个，全部 `cmd=0x0002`**，
没有任何 `HW_INIT` / `STREAM_CTRL` / `PRE_CONFIG` / `SET_PARAM_*` / 频率帧：

| `arg` | 帧数 | 载荷 |
| --- | --- | --- |
| `0` | 1 | 空（与旧 `START_OPS` 同形） |
| `1` | 1 | `u32 0` + **16 字节随机块** |
| `2` | 79 | `u32 计数器`(1…0x4F) + 34–54 B 密文，合计 2840 B |

结论：**采样率/频率/增益/feature 授权全部在这 79 帧密文里**，§5 的明文起流时序在 MCU 97 上失效。

### 10.5 密码学栈（反编译，符号表直读）

`libSunSDR2dx.dylib` 静态链接了整套 **Monocypher**：`crypto_blake2b*`、
`crypto_chacha20_*`、`crypto_poly1305*`、`crypto_aead_*`、`crypto_x25519*`、
`crypto_argon2`、`crypto_eddsa_*`、`crypto_elligator_*`。

实际**用到**的只有三样：

| 用途 | 实现 |
| --- | --- |
| KDF | keyed **BLAKE2b-512**（`crypto_blake2b_keyed_init` + 6×`update` + `final`） |
| 帧加密 | `crypto_aead_init_ietf` + `crypto_aead_write` → **ChaCha20-Poly1305 IETF**（12 B nonce / 16 B tag） |
| 校验 | `crypto_verify16` |

**`crypto_x25519` 在 `ee::` 代码里零调用点** —— 没有 ECDH，握手是**纯对称**的。

### 10.6 密钥是二进制常量（反编译 + 文件取证）

`ee::sdr::sec::productKey(u16 product)` 按产品码选一对 32 字节常量，
再经 `halves()`（**逐字节 XOR**）合成 32 字节产品密钥：

```
0xFF32 → 组0（SunSDR2DX）   0xFF01 → 组1
0xFF22 → 组2                0xFF12 → 组3        其它 → 全 0
```

常量位于 `__TEXT` 只读段（文件偏移 = vmaddr）；DX（`0xFF32`）取值：

```
a = 95d47d51b451eb4051fb79285efd561594539c6f465e48af37a49d657c6eefaf   @0xD4E1D
b = ad65dcc885ebf0f72a64f8ca271745b756cb1a603e346832efe4be19759cd2f8   @0xD4E3D
productKey = a ^ b
           = 38b1a19931ba1bb77b9f81e279ea13a2c298860f786a209dd840237c09f23d57
```

KDF 标签常量（同段）：`Label = "ESDR3-SEC-v0"`（12 B，@0xD4E00）、
`ConfirmLabel = "ESDR3-SEC-confirm"`（17 B，@0xD4E0C）。

**这条最关键**：密钥是**每机型静态**的客户端常量，不涉及设备私钥或硬件认证。
所以第三方客户端在密码学上是可实现的；门槛只在协议语义（§10.8）。

### 10.7 帧与 KDF 构造（反编译）

`ee::sdr::sec::seal(key[32], u32 a, u32 b, plaintext)`：

```c
out_len   = plaintext_len + 20            // +4 计数器 +16 tag
out[0..4) = b                             // 线上那 4 字节计数器
nonce[12] = { u32 a (LE), u32 b (LE), 0u32 }
crypto_aead_init_ietf(ctx, key, nonce); crypto_aead_write(ctx, out+4, plaintext)
```

`ee::sdr::sec::derive(shared[32], Identity const& id, label[16], confirm[16])`：

```c
D[64] = BLAKE2b-512(key = shared,
                    msg = "ESDR3-SEC-v0"(12)
                        || id.product(u16) || id.A(u32)
                        || id.B(u32) || id.C(u16)
                        || id.nonce(16)
                        || label(16) || confirm(16))
Keys.ch_low [0..32) = D[0..32)            // 两个 32 字节通道密钥
Keys.ch_high[32..64)= D[32..64)
Keys.confirm(16)   = BLAKE2b-128(key = D[32..64), msg = "ESDR3-SEC-confirm"(17))
```

`Handshake::open()` 从 `[obj+0x148]` 取 16 字节 nonce（即 arg=1 那块的对应值）、
`[obj+0x158]/[obj+0x15c]/[obj+0x15e]` 取 A/B/C，随后 `crypto_verify16(&Keys.confirm, peer+0x14)`
验证对端标签；`Channel::start(Keys, product)` 装载 80 字节（64 密钥 + 16 确认）。

### 10.8 未解清单（MCU 97）

- **`Identity` 的 A/B/C 三个数值**由握手过程填充，具体来自哪条应答字段未定；
- **`label` / `confirm` 两个 16 字节参数**是 `Handshake` 对象里的运行时值（构造函数只清零），
  来源未定；
- **79 帧密文的明文语义**未知（推测是整份配置 + feature 授权）；
  解出需完整重放握手（上述两项定死后即可写解密器）；
- 受保护通道建立后是否仍接受明文 setter（频率/PTT 等）——未测。

### 10.9 IQ 流格式**未变**（实测）

| 项 | 实测值 |
| --- | --- |
| 包长 | **1210 B** = 10 B 流头 + 200 样本 × 6 B（24-bit I + 24-bit Q） |
| 包速率 | 3842 包/秒 |
| 样本率 | 3842 × 200 = **768,400 ≈ 768 kHz** |
| 带宽 | 4540 KB/s，每样本 6.05 B |
| 端口 | App 用**随机本地端口**：`60823` 控制、`54479` 收 IQ（非 50001/50002） |

结论：`parse_rx_packet()` / `unpack_iq_24bit()` **可原样复用**；失效的是会话建立与采样率表。

### 10.10 采样率栅格（实测 + 手册 §7.7）

SunSDR2DX 在 2.0 固件上是 **48 / 96 / 192 / 384 / 768 kHz**；旧的 39/78/156/312
「no longer used」。`config.py` 的四档与 `protocol.py::HW_INIT_RATE_INDEX` 均需重做——
实测旧索引 0–5 在 MCU 97 上**全部 0 个 IQ 包**。

### 10.11 握手时序（实测，已完整解出）

全部是明文帧（`cmd=0x0002`，`arg` = 阶段），密文帧从 `arg=2` 才开始：

| # | 方向 | `arg` | 载荷 | 含义 |
| --- | --- | --- | --- | --- |
| 1 | App→电台 | 0 | 空 | 开始 |
| 2 | 电台→App | 0 | **30 B** | 身份素材：`[4:20]` = Identity[14:30]，`[20:26]` = hw_id，`[26:30]` = 序列号 |
| 3 | App→电台 | 1 | `u32 0` + **16 B 随机** | App 自选的 `label` |
| 4 | 电台→App | 1 | `u32 0` + **16 B** + **16 B** | 前 16 B = `confirm` 入参，后 16 B = 应校验的 tag |
| 5 | App→电台 | 2 | 79 帧密封 | 配置 + 校验（见 §10.7） |

App 侧 `Identity` 拼法（已验证）：

```
Identity[0:2]  = 产品码 0xFF32
Identity[2:4]  = 0x07CE（常量，含义未定；实测硬编码可用）
Identity[4:8]  = 序列号（来自设备第 2 帧 [26:30]）
Identity[8:14] = hw_id（来自设备第 2 帧 [20:26]）
Identity[14:30]= 16 B（来自设备第 2 帧 [4:20]）
```

派生密钥后 App 用 `crypto_verify16(Keys.confirm, 设备帧[+0x14..])` 校验设备。

---

## 11. 起流完整配方（2026-12-07 真机打通）

> 这一节是可复现的操作手册。下面 13 个坑逐一踩过，**每一个都只能靠
> 「抓包 → 解密 → 逐帧/逐字节 diff」发现**，靠推理或试参数全部失败过。

### 11.1 起流序列（51 帧，含初始化轮询）

```
0x0020 STREAM_CTRL   ← 载荷为空
0x001F
0x0029 ×30           ← 必需的初始化轮询，10 ms 间隔
0x0027 VOX
0x0028               ← 设备回 IP + 端口（C0A810C8 … 51C3）
   ⏸ 等 2.0 秒
0x002E ×3            ← 严格请求-应答，每条等设备回同一个 cmd
0x0001 HW_INIT       ← 10 字节：[IQ端口][控制端口][IQ端口][01 01 01 01]
0x000F / 0x0005      ← DDS = (VFO + IF) × 10
0x0007 ×2            ← 载荷 0000
0x0008               ← 载荷 00000000
0x0031               ← 010100006407BC021E0064002C01640032000000
0x0016               ← B6D20000DC460300
0x0005 / 0x000F / 0x0005 / 0x0005   ← 其余接收机/全景的 LO
```

剔除 `0x0018`（心跳）与 `0x001A`（PING），但 **不能剔除 `0x0029`**。
旧版 21 帧模板也能产生 IQ，却会让之后所有运行时 SEC 命令失去 ACK；
30 条轮询按官方 10 ms 节奏补回后，运行时调谐才恢复。

### 11.2 十三个坑

| # | 症状 | 真因 | 修法 |
| --- | --- | --- | --- |
| 1 | ExpertSDR3 打不开设备 | 固件 88.8 < 97 | 刷到 MCU 97（PA 18） |
| 2 | 握手无回音 | `arg=1` 帧的 `len` 用了载荷+1 | `len` = 真实载荷长度 |
| 3 | 设备丢弃全部配置 | `arg=2` 帧的 `len` 也用了 +1 | 同上 |
| 4 | CRC 对不上 | 只覆盖 14 字节头 | 覆盖整帧、CRC 字段置零 |
| 5 | IQ 推到无人监听的端口 | `HW_INIT[0:2]` 是 IQ 端口（模板里是旧会话的 57408） | 换成本机实际端口 |
| 6 | IQ 包全被判为非法 | subtype `0xFFFE` → `0x0040` | `parse_rx_packet` 两种都收 |
| 7 | 频谱刻度全偏 | 引擎按 78 kHz 解调，设备实际 96 kHz | 放开新栅格 + 设 96000 |
| 8 | 有频谱无声音（peak 1%） | 设备 IQ 只有满量程 1e-5，电平器上限 12× 不够 | 峰值自适应归一 + 上限 1000 |
| 9 | 只有噪音 | DDS 的 IF 与解调的 IF 不一致（差 35 kHz） | 两者用同一个数 |
| 10 | IQ 有流、运行时控制全丢 | 把 30 条 `0x0029` 初始化轮询误判为噪声删掉 | 补回，21 帧 → 51 帧 |
| 11 | `0x002E` 之后全静默 | `HW_INIT` 三个端口只换了第一个，控制回包发到旧端口 63596 | `[IQ][CTRL][IQ]` 三个都换 |
| 12 | 设备超时丢弃后续帧 | `0x0028` 后等 4.5 秒（实测应为 **1.98 秒**） | 改 2.0 秒 |
| 13 | 当时调谐有 ACK 但继电器不响、瀑布不换 | 旧模板/会话下把 `0x0005`/`0x000F` 套进 SEC `0x0002` 信封未产生预期动作 | 当时改发**明文 18 字节内层帧**（`26073d22`）属历史实验；2026-12-18 复核后的当前实现走统一 SEC，见 §11.5 |
| 14 | 启动后运行时命令全无 ACK | 21 帧模板删掉了 HW_INIT 前的 30 条 `0x0029` 初始化轮询 | 保留 30 条 `0x0029`（10 ms 间隔），恢复 51 帧模板 |
| 15 | 按键有灯但 0 W | `0x0006` 在 2.0 被拒绝（-4）；驱动与 PA 命令号搞反 | PTT=`0x0010`、驱动=`0x0011`、PA=`0x0017`、TX 频=`0x000F`；当时样本为明文，当前运行时统一走 SEC |

### 11.3 关键判据（屡试不爽）

- **`eth1` 入向速率**：`~595,000 B/s` = IQ 满载正常；`~100-1000 B/s` = 只有控制帧，流没起。
- **设备 ACK 的命令集**：`journalctl`/日志里看 `SEC ← 设备 cmd=0xXXXX`。
  只 ACK 到 `0x0028` 就是序列被截断；ACK 到 `0x0031` 才是完整起流。
- **`peak` 的模式**：`0%/100%` 方波式跳变 = 电平器在噪声上过冲；
  `20–60%` 自然起伏 = 真实音频。
- **IQ 幅度**：设备输出只有满量程 `1e-5` 量级（ExpertSDR3 实测同样如此），
  所以必须做自适应归一。

### 11.4 复现用密钥推导（无需 lldb）

握手四帧都是**明文**，可以直接从抓包里推密钥：

```python
# 1) 设备 arg=0 的 30 字节 → 身份素材
identity = pack("<H", 0xFF32) + pack("<H", 0x07CE) \
         + dev[26:30] + dev[20:26] + dev[4:20]
# 2) App arg=1 的 [4:20] = label ；设备 arg=1 的 [4:20] = confirm 入参、[20:36] = tag
keys = derive(product_key(0xFF32), identity, label, confirm_input)
assert keys.confirm == tag        # 四次独立会话逐字节吻合
```

### 11.5 运行时调谐定案（2026-12-18 SEC 调用链复核）

早期「改频率不生效」的 51 帧旧模板调查证明：HW_INIT 前 30 条 `0x0029`（10 ms 间隔）
不能删，否则 IQ/频谱/音频虽存在，运行时控制面却不工作。当前默认使用厂商 18 帧模板，
旧模板只在 `MRRC_SUNSDR_VENDOR_BOOT=0` 时回退。

2026-12-18 对同一 ExpertSDR3 2.0.2 二进制的复核补上了旧分析漏掉的一层：`writeRetry`
只构造 18 字节内层帧，随后 `Cmd::exchange()` 通过观察者虚调用进入
`ee::sdr::Link::execute()`（`0xa5b74`）。SEC 通道活动时，`cmd <= 0x3F` 且
`cmd != Channel::code()` 的命令进入 `Channel::wrap()`。因此当前厂商运行时 RX/TX 调谐走 SEC；
早期明文实验只保留为设备兼容观察，不再描述为厂商 2.0.2 的调用链。

2.0 固件的两条频率命令是 `0x0005` = RX 频率（`setRxFrequency`，成员 `0x3c8`）与
`0x000F` = TX 频率（`setTxFrequency`，成员 `0x428`）。MRRC 的 `set_frequency()` 复用
`_send_runtime_cmd()` 依次发送两者，载荷均为目标频率 ×10，成功后 `_if_offset` 归零。
通道建立后即可调谐，不再有 10 秒时间窗；通道缺失返回 `False` 且不更新本地频率，也不发送
旧格式或明文替代报文。发送返回值只表示报文交给传输层，不冒充电台已执行。本次修正经离线
解封/状态回归验证，新的真机调谐复核仍待做。

### 11.6 实现状态

| 文件 | 内容 |
| --- | --- |
| `backends/sunsdr/sec.py` | 产品密钥 / KDF / AEAD / 四步握手状态机 |
| `backends/sunsdr/sec_boot.py` | 当前厂商 18 帧起流模板（默认）+ 旧 51 帧模板（`MRRC_SUNSDR_VENDOR_BOOT=0` 回退）+ DDS 重算 |
| `backends/sunsdr/engine.py` | SEC 起流、统一封装的运行时调谐/PTT/驱动/PA、诊断日志 |
| `tests/test_sunsdr2dx_sec.py` | 真机向量、默认/回退启动模板、SEC 调谐与失败闭合、24-bit 内部 IQ→1210 B TX 与 PTT 回归 |

启用：`MRRC_SUNSDR_SEC=1`、`MRRC_SUNSDR_SAMPLE_RATE=96000`、
`MRRC_SUNSDR_IF_OFFSET=0`。

真机结果（2026-12-10 复验）：RX（IQ/频谱/音频/调谐/波段/天线）与 **TX（SSB 语音发射）均已验收**。
TX 的完整条件（独立 `tx_port`、`0x001D=1` 会话、`0x001E(01)` 1 Hz 保活、逐帧懒封装保证计数器递增、
`0x002E` 不阻塞、语音 PTT 时 `0x0031` byte[0]=0、410 B `0x0041` 请求-应答回显 `seq`）
详见 `docs/sunsdr2dx-command-table.md`。20% 驱动 1 kHz 单音 ATR-1000 实测 0 → 17 W → 0 W，
100% 驱动实测 75–76 W。

### 11.7 `0x0018` 传感器流与上行背压（2026-12-10 补）

SEC 会话进入稳态后，电台以 50 Hz 推送密封 `0x0018`（28 B `sdr_sens_t`），提供真实的
供电电压、PA 电流、PA 温度、前向/峰值功率与 SWR（字段表见 `docs/sunsdr2dx-command-table.md`，
由 `HardwareSunSDR2dx::onSensors` @ `0x62584` 确认）。引擎逐帧更新 `latest_telemetry`，
对 UI 的 `telemetry` 事件按 5 Hz 节流；SEC 模式下 `has_vd_id_meters=True`。

SEC 的上行 IQ 完全由电台 240 Hz `0x0041` 拉取驱动：初始预充 4 包（~17 ms）、再预充 2 包，
`tx_queue_frames()` 以 20 ms 帧等效值上报已打包 IQ 深度，使一键 CQ 与 FT8 的低水位泵
（≤4 帧）既能即时起振又不会因睡眠越过实际存量而欠载。

### 11.8 当前 TX 帧与 SSB 键控（2026-12-19 修订）

- **内层载荷边界**：内层头固定 18 字节。标量命令体为 1 字节、频率为 8 字节、
  `0x0031` 为 20 字节；解密打印必须从 `plain[18:]` 开始，不能把序号/CRC 的 10 个零
  当作载荷前缀。
- **当前 `cell` 会话的 `0x0041`**：头部为 `32 ff 41 00 b0 04 <相同 seq:u32>`，
  总帧长 1210 B。载荷前 800 B 是 200 个交错小端 int16 I/Q，后 400 B 是附加区；
  MRRC 内部仍由调制器生成 1200 B 24-bit I/Q，只在 `_sec_iq_payload()` 发送边界取
  高 16 位并补 400 B 零附加区。诊断回放文件继续按 1200 B 原始线上载荷透传。
- **810 B 分支的范围**：ExpertSDR3 直连抓包确实使用 810 B int16 I/Q，但在当前
  MRRC/`cell` 启动状态下，810 B 与旧 1200 B 24-bit 打包都实测为 0 W；
  同一批厂商样本改成 1210 B（800 B I/Q + 400 B 零）立即得到 73.73 W 前向峰值。
- **SSB 前清除 CW 键控**：`0x0032=1` 会产生跨会话残留的内部载波；每次 SSB 按键必须
  先发 `0x0032=0`。默认使用当前厂商 18 帧 boot，`MRRC_SUNSDR_VENDOR_BOOT=0`
  仅用于回退旧模板。
- **生产路径验收**：7.050 MHz LSB、20% 驱动播放 `static/audio/cq.wav`，前向最高
  1.01 W、峰值 7.07 W，307/307 源帧、0 丢帧、0 欠载，松键正常；监听端已确认
  CQ 语音工作正常。FT8、其他调制方式与整机型验证仍未签收，AD-019 门禁不变。
