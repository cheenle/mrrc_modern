# SunSDR2 DX 发射（TX）排查记录 —— 2026-12-10

**现象**：PTT 能点亮电台 TX、ATR-1000 量到 30–90 W，但发出去的是宽带噪音，
不是麦克风里的话。

**一句话结论（当前）**：电台在发射时**没有使用我们送上去的 IQ 流**，
它用的是自己的内部音源；让它改读网络流的那一步，至今没有找到命令。

---

## 一、已经**排除**的（每条都有实测证据）

| 假设 | 怎么排除的 | 证据 |
| --- | --- | --- |
| 我们的调制器在产生噪音 | 本地喂 200 ms 静音 → 输出 **RMS=0.0、峰值=0** | `TXModulator.feed_audio(zeros)` |
| 送的内容不对 | 回放**厂商自己发射的 379 KB 原始 I/Q**（474 帧，逐字节不改） | 声音与原现象一致 |
| 帧格式/长度错 | 抓包对比：厂商 `0x0041` = 810 B、200 样本、48 kHz int16 I/Q | 主峰 **1000.0 Hz**（EESDR3 Tune） |
| 采样率错 | 同上，48 kHz 解出来是干净的 1 kHz 单音 | 与我们的输出同形 |
| 流映射反了 | 厂商 `0x0040` = 1200 B **全零**（心跳）；`0x0041` 才是调制 | 已改正（提交 `89e35c01`） |
| `start_data_t` 结构/端口 | 反编译 `SunSDR2dx::toStartData` @ `0x71708` 还原公式，与我们逐字节对齐；RX/TX 端口本来就是分开的 | 见 `docs/sunsdr2dx-command-table.md` |
| 音源枚举 | `0x0014`（`setMicrophone`）的两个取值 `0` / `1` 都试过 | 都是噪音 |
| TCI 的 PTT | `trx` / `tx_enable` / `tx_footswitch` / `keyer` 全部无效（ATR 无功率） | 只有 `tune` 能发射 |
| 起流期有额外设置 | 反编译 `openSecure`：只有 productKey(0xFF32) + Handshake + Channel.start | 没有任何额外命令 |

## 二、已经**确认**的协议事实

```
0x0005  RX 频率      0x000F  TX 频率      0x0010  PTT        0x0011  驱动
0x0014  麦克风音源    0x0015  VOX          0x0017  PA         0x001D  起流/停流
0x000A  外部 10 MHz 参考（盲试时被误发为 1，已复位为 0）

起流回执：设备返回的状态字必须 高16位 = 0x0010 且 低16位 = 0，
          否则厂商客户端报 "Failed to open stream UDP port!" 并终止会话。
          我们的引擎目前**不校验**这个回执。
```

## 三、下次接手的第一件事（还没验证过的方向）

厂商的 TxStream **可能在按键时新建一个 socket**，而不是复用常驻的那一个。

验证方法（不需要解密）：

1. 让 EESDR3 正常连接并发射；
2. 抓 `192.168.1.53` 的全部 UDP，**按源端口分组**看 0x0041 帧在 PTT 前后
   是否换了源端口；
3. 若是 —— 我们的 `_tx_transport` 就必须在每次按键时重建并重新写进 `start_data_t`。

## 四、当时的现场参数

```
电台    SunSDR2 DX，序列号 EED06422520078，MAC 00:ee:00:00:4e:6e，192.168.1.53
固件    MCU 97 / ExpertSDR3 2.0.2
RF 闸门 0x001F + 0x0032（唯一能让设备出射频的补发组合，来源未知，慎用）
功率表  ATR-1000：ws://192.168.1.6:60001/（WebSocket，不是裸 TCP）
```

---

## 五、2026-12-10 晚追加：又排除两条

### 5.1 「按键时新建 socket」——否

厂商 2.9 GB 抓包（含一次完整 Tune 发射）按源端口分组：

```
0x0041 的 810 B 帧：20,959 帧，全部来自同一源端口 192.168.1.51.55988
目的：192.168.1.53.50001（不变）
区间：14:21:11 → 14:23:25（含发射的 8 秒）
```

厂商全程复用同一个 socket。我们 `_tx_transport` 常驻的实现是对的。

### 5.2 `0x0010`（PTT）载荷 ——对

反编译 `HardwareSunSDR2dx::setTrx(unsigned int trx, bool on)`：

```c
writeRetry(this + 0xa68, param_3, 100);   // param_3 = on 布尔，单字节
currentTransmitter(param_2);              // 通道号只进内部记录，不进命令
```

所以 `0x0010` 的载荷就是 `on` 一个字节（1 按下 / 0 松开），与 `_ptt_frame` 一致。

### 5.3 累计排除的假设（11 条）

调制器 · 内容 · 帧格式 · 采样率 · 流映射 · `start_data_t` · 端口 · 音源枚举 ·
TCI-PTT · 起流期额外设置 · 按键新建 socket —— 全部有实测或反编译证据。

**剩下的唯一未解释现象**：设备按键时不读我们送的 `0x0041`，改发自己的内部音源。
建议下一步换工具（lldb 断点 `TxStream::sendFrame` / 设备回执字段），而不是继续试命令。

---

## 六、2026-12-11：找到厂商自己的客户端 —— **它就跑在我们那台 W103D 盒子上**

### 6.1 拓扑（实测）

```
浏览器(本机) ──HTTP/WS──► 192.168.1.15:5531  /opt/expert-starter/starter work --http=5531
                                   │
                                   ▼
                          /opt/expert-starter/cell
                                   │  ESTAB 192.168.1.15:61992 → 155.212.166.83:443 (cloud-eesdr.com)
                                   ▼
                        UDP 192.168.1.15:32110 ⇄ 192.168.1.53:50001   （电台，明文局域网）
```

盒子上的 `tcpdump -i wlan0 host 192.168.1.53` 抓到 269 MB，含 25,840 个控制帧
（84 B 遥测、57 B 加密命令、24 B 广播 …），**厂商协议在局域网里明文跑**。

### 6.2 `cell` 是什么

```
ELF 64-bit aarch64, 静态链接, 12 MB, go1.24.5
module: eesdr.com/Cell
包结构（从二进制里恢复的函数名）：
  internal/device/commands/fields   ← 命令字段定义（StartParams / BandscopeLegacy / ExtCtrlData …）
  internal/device/streams           ← 流
  internal/device/drivers           ← 各机型驱动（ColibriDDC30 / DDC2023 / DxFw93 / ColibriNano）
  internal/dsp/{modem,filters,opus,flac,…}
  pkg/udpCommands                   ← UDP 命令层
```

驱动里公开的 setter 名（就是我们要的那张表）：

```
SetTxEnable   ← ！！！这是我们从没找到的那一条的直接候选
SetPAKey      SetExtRef      SetAntennaSwitchRx/Tx   SetReceivers
SetSampleRate SetFrequency   SetTxFrequency          SetTxPower   SetPreamp
SetLowNoiseAmplifier  SetLowPassFilterState  SetBandscope  SetCwParams  SetExtCtrl
```

### 6.3 下一步：拿到 `SetTxEnable` 的命令号

二进制被 `-s -w` 剥掉了符号表（`go tool objdump` 报 `no symbol section`），但
**Go 的 pclntab 还在**（函数名就是从那里来的）。两条路：

1. **解析 pclntab** 拿到 `(*ColibriDDC30).SetTxEnable` 的地址 → 反汇编 → 读紧跟在
   `NewCommand(...)` 里的 u16 立即数 = 命令号；
2. 或者直接**在盒子上调它**：`cell` 跑在我们完全控制的 Linux 上，没有反调试，
   `gdb -p` 断在 `NewCommand` 就能看到每条命令的 `(cmd, payload)` —— 比 macOS 那边容易一个数量级。
