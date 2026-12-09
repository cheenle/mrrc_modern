# ExpertSDR3 2.0.2 控制面清单（符号级证据）

- 采集日期：2026-12-09
- 目标：`/Applications/ExpertSDR3.app`（2.0.2，Mach-O arm64，228 MB 整包）
- 方法：`nm -arch arm64 -gU Frameworks/libesdr_control_interfaces.dylib` → `c++filt` → 去重方法名
  （**静态符号证据，不是反编译结果**；未执行目标）
- 结论边界：这里只有**名字**。名字证明「2.0.2 有这个概念」，**不证明**它在 MCU 97 的帧里长什么样 ——
  命令号映射仍需反编译或运行时抓帧（见 §4）

## 1. 为什么是 `libesdr_control_interfaces.dylib`

`ExpertSDR3` / `SdrApplication` 主二进制**已剥离**（4950 个符号里没有任何 `SunSDR*`/`stopIQ`/`setAntenna`），
而这个 1.2 MB 的框架保留了 1958 个导出符号，是 UI ↔ 硬件实现之间的抽象接口层：

```
0000000000030f98 T __ZN23ControlObserverAbstract12setVoxEnableEmb
0000000000070444 T __ZN25TrxControlSubjectAbstract9setVoxPttEmb
```

去重后 **1146 个方法名**，构成 2.0.2 的「功能词汇表」。

## 2. 与 MRRC L1 清单的对照（差异已修正进规格）

| 我们规格里的名字 | 2.0.2 里的真名 | 说明 |
| --- | --- | --- |
| 天线选择 `0x1e` | **`setRxAnt` / `setRxAntEnable` / `setRxAntInput` / `setTxLockRxAnt` / `setTxAntVisible`** | 叫 Rx Ant，不是 Antenna；另有「TX 跟随 RX 天线」与可见性开关 |
| MON 监听 | `setEcoder2MonEnable` / `setEcoder2MonInTxEnable` / `setEqualizerUsageForMonitoring` | 监听有「发射中是否可听」独立开关 |
| VOX | `setVoxEnable` / `setVoxPtt` / `setVoxParams`（Vox 共 12 个） | |
| 麦克风 | `setMicrophoneSource` / `setMicrophoneGain` / `setEcoder2CurrentMicrophone` | |
| 低通 / 外部参考 | `setEcoder2LpfEnable` / `setEcoder2LpfFrequency` / `setExternalReference` | LPF**频率可调**，不只是一个开关 |
| 天调 | `setAtuAvaliable`(原文拼写) / `setAtuEnable` / `setAtuMode` / `setAtuStatus` / `setAtuSaveParam` / `setAtuStayOnTx` / `setUseExternalAtu` / `setAtuPin`（共 14） | DX 无内置天调，但**软件层支持外接** —— `has_atu=False` 的表述要改成「无内置 ATU」 |
| CW | `setCwParam` / `setCwPtt` / `setCwCoreState` / `setDisabledCwCoreEvent` / `setBurstToneEnable` / `setBurstToneParam` / `setBpskParams` | 还有 BPSK 与 burst tone |
| 校准 | `setReadRootCalibrationsStatus` / `setReadUserCalibrationsStatus` / `setWriteRootCalibrationsStatus` / `setWriteUserCalibrationsStatus` | 分 root/user 两套 |
| PA | `setPaEnable` / `setPower` / `setPowerTune` | |
| 频谱参数 | `setBandScopeEnable` / `setBandScopeParam` / `setBandScopeAvailable` | |

## 3. 分组统计（1146 个方法名中）

| 组 | 数量 | 代表 |
| --- | --- | --- |
| TX / 发射 | 51 | `setPtt` `setPaEnable` `setPower` `setPowerTune` `setTxAntVisible` `setDigitalTxOwner` |
| 天调 | 14 | `setAtuEnable` `setAtuMode` `setUseExternalAtu` |
| VOX | 12 | `setVoxEnable` `setVoxPtt` |
| MON / 音频链 | 34 | `setEcoder2MonEnable` `setEcoder2CompressorEnable` `setEqualizerParam` `setEcoder2NoiseGateThreshold` |
| 滤波 / AGC | 38 | `setFilterWidth` `setFilters` `setAgcMode` `setConfigRxFilterTaps` `setApfParam` |
| 噪声 / 静噪 | 45 | `setNoiseBlanker*` `setSquelch*` |
| 均衡 / 压缩 | 39 | `setEqualizerParam` `setEcoder2CompressorParam` |
| IQ 与播放 | 42 | `setIqFormat` `setIqPlayer*` |
| 波段 | 25 | `setBandParameters` |
| 天线 / 前级 / ATT | 9 | `setRxAnt*` `setPreamp` `setAutoPreamp` |

## 4. 未知（本清单不解决）

1. 每个 setter → **UDP 命令号**的映射（1.x 表在 MCU 97 下是否仍成立，§4.1 的 0x18/0x20 冲突如何裁决）。
2. `0x54 PaInfo` / `0x5a AtuInfo` / 468 B 校准块的字段语义。
3. 79 帧密文（feature 授权）的明文语义。
4. 这些名字里哪些是 **UI 侧状态**（不上帧）、哪些真的下发 —— 只能靠反编译的交叉引用或运行时抓帧区分。

## 5. 三种取证路径（按证据强度）

| 路径 | 需要 | 能回答 |
| --- | --- | --- |
| A 静态反编译（Ghidra 12.x + JDK21，本机已装 JDK21） | 下载解压 Ghidra、`GHIDRA_INSTALL_DIR` | 全部 §4 的 1、2、3 |
| B 静态反编译（Hopper，付费/试用） | `rea setup --install-hopper` | 同上，交互更快 |
| C 运行时（lldb 断点 + tcpdump 抓帧；可用 EESDR3 自己的 TCI/HTTP 驱动 UI 动作） | 无新增安装 | §4 的 1、2；不能回答 3 |

**命名只到名字为止**：本文件里的每条都必须经过 A/B/C 之一，才能写进 `docs/sunsdr2dx-protocol.md` 的命令表。
