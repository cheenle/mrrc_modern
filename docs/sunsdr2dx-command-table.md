# SunSDR2 DX 命令表（从 libSunSDR2dx.dylib 反编译得到，2026-12-10）

推导方法：每个 `HardwareSunSDR2dx::set*` 里都有一次
`writeRetry(this + MEMBER, value, 100)`；该 Cmd 成员的 id 字段位于 `MEMBER + 0x38`，
其值就是命令号（已用实验交叉验证的锚点：`0x0005` RX 频 / `0x000F` TX 频 /
`0x0010` PTT / `0x0011` 驱动 / `0x0017` PA / `0x0014` 麦克风）。

| setter | member | id 字段 | 命令号 |
| --- | --- | --- | --- |
| `setRxFrequency` | 0x3c8 | 0x400 | **0x0005** ✔实验 |
| `setTxFrequency` | 0x428 | 0x460 | **0x000F** ✔实验 |
| `setTrx` | 0xa68 | 0xaa0 | **0x0010** ✔实验 |
| `setDrive` | 0x850 | 0x888 | **0x0011** ✔实验 |
| `setMicrophone` | 0x748 | 0x780 | **0x0014** ✔实验 |
| `setVoxEnable` | 0x900 | 0x938 | **0x0015**（我们以前误以为"参数设置"）|
| `setPa` | 0x8a8 | 0x8e0 | **0x0017** ✔实验 |
| `startIQ` / `stopIQ` / `open` / `close` | 0x2c0 | 0x2f8 | **0x001D**（= 起流/停流！不是外部参考）|
| `setExternalReference` | 0xb30 | 0xb68 | **0x000A**（= 外部 10 MHz 参考！不是"未知命令"）|
| `setAntenna` | 0xa10 | 0xa48 | 待定 |
| `setMonVolume` | 0x7f8 | 0x830 | 待定（应为 0x0013）|
| `setPreamp` | 0x318 / 0x370 | 0x350 / 0x3a8 | 待定 |
| `setHfLpf` | 0x6f0 | 0x728 | 待定 |
| `setNetOptions` | 0x260 | 0x298 | 待定 |
| `writeRootCalibrations` | 0xb88 | 0xbc0 | 待定（写校准，危险）|
| `writeUserCalibrations` | 0xdb8 | 0xdf0 | 待定（写校准，危险）|

## 两条必须记住的更正

1. **`0x000A` 是外部 10 MHz 参考开关**。2026-12-10 的盲试里我们发过 `0x000A=1`，
   等于让电台去等一个不存在的参考源 —— 表现可能是静默/失锁。**必须发 `0x000A=0` 复位**。
2. **`0x001D` 是起流/停流**，与 `startIQ/stopIQ` 共用同一个 Cmd 成员；之前"盲试"里
   它带来的一切效果，都应按"重新起流"来解释，不是外部参考。

## 还没找到的

「让电台把网络 IQ 流当发射音源」的那条命令 —— 不在上表已赋义的集合里
（`setMicrophone` 只是二选一：`updateMic()` 里 `*(this+0x3d8) = (Source != 0)`）。
下一步应把 `setNetOptions`(0x260)、`startIQ`(0x2c0) 的**载荷结构**读出来，
以及从 `openSecure()` 的 51 帧起流序列里找 TX 音源相关的条目。
