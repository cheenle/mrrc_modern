# SunSDR2 DX 发射（TX）排查记录 —— 2026-12-10

**现象**：PTT 能点亮电台 TX、ATR-1000 量到 30–90 W，但发出去的是宽带噪音，
不是麦克风里的话。

**一句话结论（2026-12-19）**：当前 `cell` 会话的 `0x0041` 必须是
**1210 B = 800 B int16 I/Q + 400 B 附加区**。旧实现把 200 个内部 24-bit I/Q
样本原样放上线上，造成接收端语音异常；810 B 直连分支在当前会话中实测为 0 W。
生产发送边界现取内部 24-bit 样本的高 16 位并补 400 B 零附加区。

> 内层命令体必须从 18 字节头之后读取；真实标量为 1 B、频率为 8 B、
> `0x0031` 为 20 B。`0x0032=1` 是跨会话残留的 CW 键控，SSB 前必须写
> `0x0032=0`。2026-12-19 正式生产路径在 7.050 MHz LSB、20% 驱动下实测
> CQ 前向最高 1.01 W、峰值 7.07 W，307/307 帧、0 丢帧、0 欠载并正常松键；
> 监听端已确认 CQ 语音工作正常。当前实现以 `docs/sunsdr2dx-command-table.md`
> 与 `docs/sunsdr2dx-protocol.md` §11.8 为准，下文仅保留排查过程。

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

---

## 七、2026-12-11 **结案**：解密了厂商客户端自己的会话

### 7.1 怎么解开的（可复现）

1. `cell`（W103D 盒子上的厂商客户端）重启时**没有持久化密钥**，会重新握手；
2. 盒子上的抓包拿到握手三段：设备 30 B / 客户端 20 B / 设备 36 B；
3. 我们的 `sec.py` 的 KDF 输入**全在明文里**：
   `derive(productKey(0xFF32), identity(device30), label(client20[4:20]), confirm(device36[4:20]))`；
4. `confirm` tag 与设备回的 `device36[20:36]` **完全匹配** → 密钥正确；
5. 用 `unseal()` 解全部 `0x0002` 帧：**1433 帧全部成功**。

（关键布局：SEC 外层帧头是 **18 字节**，载荷从 `b[18:]` 开始；`len` 字段在 `[4:6]`。）

### 7.2 厂商客户端 PTT 的**完整明文序列**（09:45:57–09:46:10）

```
09:45:57.098  cli 0x001D  payload …0001                    起流
09:45:57.114  cli 0x0001  payload …658275b3658201000001    start_data_t(20 B)
09:45:57.211  cli 0x0011  payload …ff                      驱动 = 255
09:45:57.234  cli 0x0031  payload(30 B)                     ← 我们从来没发过这个长度
09:45:59.938  cli 0x0011  payload …ff
09:45:59.965  cli 0x0010  payload …01                      PTT 按下
09:46:10.331  cli 0x0010  payload …00                      PTT 松开
```

**`0x0031` 的 30 字节载荷**（PTT 前必发，且一字不差地重复）：

```
00000000000000000000 0001 0000 6407 bc02 1e00 6400 2c01 6400 3200 0000
按 u16 LE 解：0x0100=256, 0=0, 0x0764=1892, 0x02bc=700, 0x001e=30,
              0x0064=100, 0x012c=300, 0x0064=100, 0x0032=50, 0
```

其中 **700 / 30 / 100 / 300 / 100 / 50** 是明显的音频/ALC 参数组
（700 Hz 正是操作员当时说的单音频率）。这条命令我们此前只发过 `0x0031` + 1 字节，
**长度差 29 字节**。

### 7.3 结论

- 缺的**不是**音源开关，而是这条 **30 字节的 `0x0031` 配置**（发射链参数）；
- 我们之前的 `0x001F + 0x0032` 组合是错的（厂商会话里**根本没有这两条**）；
- 驱动应当是 **`0x0011 = 0xFF`**（我们发的是百分比换算值）。

### 7.4 下一步（很小）

1. `set_ptt(True)` 前依次发：`0x001D(…01)` → `0x0001(start_data)` → `0x0011(0xFF)` →
   **`0x0031`（30 字节，按上面原样）** → `0x0010(…01)`；
2. 松键：`0x0010(…00)`。

有了这份**逐字节的厂商参考序列**，剩下的只是照抄。
