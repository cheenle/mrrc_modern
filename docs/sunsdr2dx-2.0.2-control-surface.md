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

## 6. 会话帧结构（2026-12-09，EESDR3 2.0.2 真机抓包 12:45）

环境变了，记下来备用：**电台已从 192.168.16.200 移到 192.168.1.52**，本机 en0 = 192.168.1.51。

| 帧 | 方向 | 长度 | 内容 |
| --- | --- | --- | --- |
| 轮询 | 客户端 → 电台 | 18 B | `32ff 1a00 0000 0100 0000 0000 0000 <crc32>` → **cmd 0x001A（Info）**，每 2 s 一条，**明文** |
| 信息/发现应答 | 电台 → 客户端 | 24 B | `32ff 011a 6e4e 0000 4225 c0a8 0134 c0a8 0134 51c3` → 含序列号尾 `4e6e`（MAC `00:ee:00:4e:6e`）+ 本机 IP 两次（`c0a8 0134` = 192.168.1.52）+ 2 B |
| **加密包装** | 双向 | 57 / 64 B | `32ff 0200 2700 0200 0000 0000 0000 | <39 B 密文>` → **cmd 0x0002**，心跳/配置/事件全部走它 |
| 上行音频 | 客户端 :50013 → 电台 :50001 | 1210 B | cmd `0x0040`，payload 1200，**50 包/秒** |
| 遥测 | 电台 → 客户端 :60692 | 84 B | 50 包/秒，含状态字（未解字段语义） |
| 心跳 | 客户端 → 电台 | 57 B | 1 包/秒（在 0x0002 包装内） |

**关键结论**：MCU 97 下**所有功能性控制都在 `cmd 0x0002` 的 AEAD 密文里**。所以：

- 抓包能证明「某个动作确实发了帧」，但**读不出命令号**；
- 想拿到「功能 → 命令号」，只能静态分析（Ghidra/Hopper），或者走我们自己 `sec.py` 的会话密钥解密（需要完整重放握手，属于 L4-2）。

这条直接否掉了规格 §5 里的「路径 C」作为命令号来源，它降级为「行为验证」工具。
