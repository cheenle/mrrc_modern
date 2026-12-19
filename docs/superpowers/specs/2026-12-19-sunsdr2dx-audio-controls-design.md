# SunSDR2 DX 噪声处理、监听、静噪与发射增强设计

- 日期：2026-12-19
- 状态：**待书面审核**
- 验收主机：`ham.vlsc.net`（x86_64 Ubuntu，`/opt/mrrc_modern`，`mrrc-modern.service`）
- 目标电台：SunSDR2 DX，MCU 97 / ExpertSDR3 2.0.2 协议路径
- 关联：UC-002、UC-005、SC3、SC4、SC8；NFR-001、NFR-008、NFR-012、NFR-060；
  AD-003、AD-007、AD-009、AD-015、AD-019、AD-032、AD-033、AD-038；
  SDD 第 9.2/9.3/9.4/9.6/9.7 节与第 15 章；R3/R5/R6

## 1. 目标与成功标准

让 MRRC 的 SunSDR2 DX 后端提供真实可用的 NR2、NB、ANF、MON、静噪、手动 NF 和 RX EQ，
并为 VOX、TX COMP 建立符合现有发射安全模型的实施边界。所有控件必须具备真实执行路径、明确的能力位、
可信状态与失败反馈。

成功标准：

1. `ham.vlsc.net` 能加载与当前源码匹配的 x86_64 WDSP；NR2/ANF 开关和 NR 强度在真实 RX 音频上生效。
2. NB 继续使用 MRRC 软件脉冲抑制；任何构建都不调用已知会崩溃的 WDSP SNB。
3. MON 开关和音量到达电台，状态在重连、反复 TX/RX 和新客户端全量同步后一致。
4. 静噪在弱信号、强信号和门限附近无持续抖动、明显咔哒或无限静音；关闭门限时保持连续原始音频。
5. 手动 NF/EQ 只有在 ctypes 签名、处理链和真机效果全部验证后才开放能力位。
6. VOX/COMP 不得绕过 AD-019、PTT 所有权、活性/时长限制和任何释放路径。
7. 各 IQ SPAN 下记录 CPU、事件循环延迟、RX tick/丢帧；满足 NFR-001 的 RX 延迟与连续性要求。

## 2. 已确认基线与缺口

### 2.1 可直接复用的实现

- `dsp.py` 已在 Python 解调/AGC 后调用 `_wdsp_audio.process()`，NR2/ANF 使用 48 kHz 音频域。
- `engine.py::_prepare_wdsp_audio()` 通过 `asyncio.to_thread()` 初始化 WDSP，并有单航班锁。
- NB 是复数基带上的软件脉冲抑制，NR/NB 强度已有控制器与 WS 路径。
- `engine.py` 已有 MON `0x0012`（u8 开关）与 `0x0013`（u8 音量）运行时命令。
- `wdsp.py` 已列出 NF、EQ、FM/AM 静噪相关符号，但包装存在 ≠ 可安全启用。

### 2.2 必须修复的缺陷

1. `ham.vlsc.net` 的 `backends/sunsdr/vendor/` 没有 `libwdsp.so`，NR2/ANF 因缺库不可用。
2. `backend.py` 后定义的 `set_monitor()`/`set_monitor_gain()` 固定返回 `False`，覆盖前面的真实委托；
   `get_monitor()` 读取从未写入的 `_monitor_on`。
3. `server.py` 的 `monitor` 不广播结果，`vox` 与压缩机电平在底层拒绝时仍更新显示状态。
   本次涉及的命令统一为：成功才更新，失败返回明确错误并保留权威状态。
4. NF 的 `RXANBPAddNotch` 实际 C 签名含 `active` 参数，当前 ctypes 绑定漏掉它；
   EQ 的 `SetRXAEQProfile` 实际接收频率数组和增益数组，当前绑定与调用只传一个数组。
   这两项必须先按 `vendor/wdsp-src/*.c` 修正并做参数级回归，再连接 UI。
5. 旧全量对等规格中的 MON `0x18/0x19` 属于早期明文记录；本规格以当前 MCU 97 运行时实现和
   已验证的 `0x0012/0x0013` 为准。

## 3. 范围与交付切片

### M1：运行库与基础控制

- 从仓库已有 `backends/sunsdr/vendor/wdsp-src/` 在目标架构构建 WDSP，记录编译器、FFTW 版本、
  源码摘要和产物 SHA-256；加载时验证核心符号与一次真实 NR2 处理。
- Linux 库按 `vendor/aarch64/libwdsp.so`、`vendor/x86_64/libwdsp.so` 分目录随源码包发布；加载顺序为
  `MRRC_WDSP_LIB`、当前架构目录、旧 `vendor/libwdsp.so`。旧路径仅作兼容回退，架构或加载不匹配时继续
  尝试下一项并记录原因。启动日志打印实际库路径；加载失败时 NR2/ANF 能力为 False，NB 与其他 Python DSP
  继续工作。
- 删除 MON 重复方法，引擎保存最后成功下发的开关和音量；进程启动且尚未下发命令时状态为未知。
  操作员未设置过 MON 时，首次键控沿用现有厂商基线 `on/0x43` 并在成功后记录；一旦操作员设置过，
  `set_ptt()` 使用该配置，不在每次键控时重置为固定值。
- 增加 MON 开关、0…255 音量的状态同步与 Web 控件；无独立设备回读时，UI/文档明确其为
  “最后一次成功命令状态”，ACK 失败不更新。

### M2：接收处理

- 在 48 kHz 单声道音频域实现统一软件静噪，覆盖 SSB/CW/DIGI/AM/NFM/FM/WFM。
  WDSP 的 FM/AM 静噪包装保留给后续专项实验，本切片不增加第二套门限语义。
- 静噪检测使用解调、AGC、NR2/ANF 后的 48 kHz 音频，门限为 0 时逐字节直通。
  服务端在录音/FT8 原始 tap 之后调用 SunSDR 音频适配器的可选 `process_listener_audio()` 钩子，
  再把结果送往本地扬声器、盒子 RX 增益和客户端编码。其他后端没有该钩子时保持既有字节路径；
  静噪不得改变录音素材或 FT8 解码输入。
- 手动 NF 使用修正后的 WDSP NBP 单陷波；提供开关、中心频率与固定 50 Hz 初始带宽。
  手动设置的 NF 频率必须位于当前音频通带内，越界输入拒绝；模式/滤波变化导致既有 NF 越界时，
  自动关闭 NF 并广播 `manual_notch=False`，保留频率供操作员修改后重新开启。
- RX EQ 提供 `OFF` 与 `Voice` 两种状态。`Voice` 的初始五点曲线为频率
  `[0, 300, 1000, 2700, 24000]` Hz、增益 `[-12, 0, 3, 0, -12]` dB；实现以脉冲响应和真机听感验证
  这组常量，若需修改则同步测试与规格。频率/增益数组等长且逐点验证，本切片不提供任意曲线编辑器。
- NF/EQ 与 NR2/ANF 共用同一 WDSP audio 通道；任一功能启用时都创建并运行该通道，全部关闭后
  回到现有 Python 音频路径。初始化继续在线程中执行，DSP 异常只关闭该 WDSP 通道并回落。

### M3：自动发射与 TX 处理

VOX 与 COMP 分别实施、分别验收，不与 M1/M2 混成一个不可回滚改动。

- VOX 采用**服务端裁决的自动 PTT 会话**：语音触发和 hang-time 释放都调用现有 PTT 命令路径，
  由服务器建立/释放 keyer 与 uplink ownership。电台原生 VOX 不作为绕过服务器状态的旁路。
- 开启 VOX 前必须已有可绑定的操作员控制会话和 TX 上行；同时绑定发起设置的控制 socket 与当时的
  uplink owner socket，不能只绑定长期 session token。任一 socket 断开都撤销这次 VOX 武装并对已触发的
  发射执行 Force-RX；之后需要操作员重新开启。
- 非 owner 音频不能触发；listener/SDR 角色、CQ、FT8、TUNE、其他客户端持键、TX 门禁未开放时拒绝开启或触发。
- 手动 PTT 释放、owner/控制 socket 断开、活性超时、最大发射时长、服务停止与重启都进入现有 Force-RX；
  VOX hang 计时只负责正常收尾，不能替代独立释放层。
- VOX 开启失败不更新状态；开启本身不键控，只有达到门限的有效上行音频才进入正常 key-up。
- COMP 先完成 TX 48 kHz 域的阈值、比率、attack/release、补偿增益与削顶测试，再进入真机功率/监听验收。
  它只处理浏览器麦克风，CQ/FT8 遵循 AD-032 的既有边界；没有完成这些证据时能力保持 False。

M3 的详细状态迁移、默认门限和界面在各自实施计划中展开；任何一项未通过安全测试都不得随 M1/M2 一起开放。

## 4. 架构与数据流

```text
WS 控件 → server 字段校验/角色检查 → SunSDR2DXController
                                      ├─ engine：SEC 运行时命令、最后成功命令状态
                                      └─ demodulator：48 kHz DSP 配置与处理状态

IQ → 解调 → AGC → [WDSP NR2/ANF + NF/EQ] → 48 kHz Int16 → 录音/FT8 原始 tap
                                                       └→ 软件静噪/短时平滑 → 本地扬声器
                                                          → 盒子 RX 增益 → 客户端编码

浏览器麦克风 → 既有 TX 增益 → [M3 COMP] → 既有 SunSDR TX 调制/队列
                         └─ VOX 只裁决 PTT，不另造音频通道
```

职责边界：

- `wdsp.py`：与 C 头文件/实现一致的 ctypes 签名，无产品状态。
- `dsp.py`：流式 DSP、静噪状态机、WDSP 生命周期；不接触 WebSocket。
- `audio.py`：把 `process_listener_audio()` 委托给当前解调器，只处理听众分支。
- `engine.py`：设备命令和运行时状态；PTT0 保持既有有界释放语义。
- `backend.py`：能力、轮询、初始同步和控制器委托；同名方法只能有一个定义。
- `server.py`/`radio_state.py`：角色、范围、所有权、听众处理钩子、权威状态与错误反馈；
  状态写入使用 AD-003 的 dirty-field 广播，轮询态字段按 AD-009 在 setter 前先 `skip_next_poll()`。
- 前端：按能力显示控件；沿用既有 WS 字段，新增字段保持旧客户端可忽略。

## 5. 静噪与 WDSP 生命周期细则

### 5.1 静噪状态机

- UI 0…100 中，0 = 关闭静噪；1…100 映射到标定后的 dBFS 开/关门限，开门限高于关门限形成迟滞。
- 以实际块时长推进 attack/hang/release 计时，不以“调用次数”计时；输入信号跨门限时只改变目标增益。
- 关闭期间输出 48 kHz 静音帧，保持所有客户端节拍、录音时间轴和 FT8 输入长度；不以断流表示静噪。
- 开关与门限变化采用短交叉淡化，状态重置不得留下永久静音。默认 attack 100 ms、release 250 ms、
  边缘淡化 5 ms；这些初值由离线信号测试和真机听感复核后固化到常量表。
- `initial_state_sync` 返回门限及当前开/关状态；没有足够音频块时开/关状态未知，不虚构 `squelch_open`。

### 5.2 WDSP 可用性与失败

- 库存在但符号不符、通道创建失败或首轮处理失败时，对应能力为 False，并给出包含库路径的单一明确告警。
- 初始化单航班覆盖 NR2/ANF/NF/EQ 的共享通道；重复点击不能并发创建多个通道。
- 运行中处理异常计数并回落 Python；自动重试使用退避，避免每个 20 ms 块重复抛错。
- SPAN 切换只重建与 IQ 速率绑定的通道；48 kHz audio 通道保留配置，重连后按最后成功配置恢复。
- 所有 `close()` 与重建遵循现有线程/事件循环边界，不在 RX 回调里做阻塞初始化。

## 6. 错误处理与兼容性

- 所有新增 setter 对非法类型、非有限数、越界值返回 False/抛出既有参数错误，由 WS 层转为明确错误；
  不把非法值夹成一个貌似成功的设置。
- 库缺失只影响依赖它的 NR2/ANF/NF/EQ；NB、MON、软件静噪独立可用。
- 旧固件路径不发送 MCU 97 SEC 命令；MON 等能力按当前协议模式判定。
- `fullState` 新字段采用增量键，既有 Android/iOS 解析器无需同步升级；Web 控件由能力表隐藏不支持项。
- AF/TX mic 继续使用 `audio_levels.py` 和浏览器既有控制，本规格不新增第二套 AF/mic 增益。

## 7. 测试与真机验收

先写失败回归，再修改实现。

### 7.1 离线测试

- **WDSP 构建/加载**：架构、核心符号、NR2 脉冲/稳态处理、缺失库与错误库降级。
- **ctypes 契约**：用 C 签名表或测试替身钉住 NF 的 `active` 参数、EQ 的频率+增益双数组及长度。
- **MON**：AST/反射防止重复定义；捕获 SEC 内层命令字节；失败不更新；PTT 往返保留用户设置。
- **静噪**：0 门限恒等、迟滞、按真实时间 attack/release、连续静音帧、无 NaN、块边界无削顶/咔哒；
  静噪闭合时录音/FT8 tap 仍收到逐字节相同的原始 PCM，其他后端无钩子时保持原字节对象。
- **WDSP 生命周期**：NR/AN/NF/EQ 任意组合启用都实际调用 `process()`；并发初始化只有一个通道；
  异常回落与退避可测。
- **服务端**：成功才广播，失败保留权威状态；listen/SDR 角色不能写；新字段快照/增量形状一致。
- **VOX/COMP**：owner/非 owner、断线、half-open 活性超时、最大 TX、CQ/FT8/TUNE 互斥、关闭与重启均 Force-RX。
- 运行 SunSDR 相关套件、完整 `python -m unittest discover -s tests`、前端契约、SDD/发布一致性检查。

### 7.2 `ham.vlsc.net` 真机验收

1. 先验证纯 RX：库加载、NR2/ANF/NB、SQL、NF/EQ、SPAN 切换、重连和长时间播放。
2. 用已知噪声/单音/语音样本记录处理前后电平与频谱，确认听感与 DSP 测量一致。
3. MON 在本地监听设备上验证开关与音量，反复 TX/RX 后检查状态与日志。
4. VOX/COMP 的 RF 验收单独执行，使用假负载/受控监听，记录触发、正常释放、断线释放与最大功率；
   未获现场发射确认前只进行离线或无 RF 验证。
5. 保存服务版本、库 SHA-256、电台协议模式、SPAN、CPU/事件循环/RX 指标与听测结论。

## 8. 文档与发布边界

实现时同步 `docs/sunsdr2dx-protocol.md`、`docs/SUNSDR2DX_USER_GUIDE.md`、`README.md`、`AGENTS.md`、
`tests/README.md`；更新 SDD 05/08/09/10/12/13/14 中受影响的 NFR、AD-033、音频/控制契约、运行与风险记录，
并按仓库生成器更新网站 SDD 页面。

M1/M2 可独立热修发布；M3 各项只有在对应安全回归和真机验收完成后单独发布。现有未提交的
SPAN/WFM 性能优化保持独立，不混入本规格的提交或发布。

## 9. 明确假设

1. 当前主验收环境是 `ham.vlsc.net` 上的 MCU 97 SEC 会话；旧 W103D 结果仅作历史对照。
2. WDSP 源码以仓库已 vendored 的版本为构建基线，FFTW 使用目标机可安装的 ABI 兼容运行库。
3. MON 没有独立设备查询时，产品展示最后成功命令状态，并明确这一证据等级。
4. 统一软件静噪是本切片的跨模式基线；WDSP FM/AM 原生静噪只有完成独立标定后才可替换它。
5. 整机型 `VERIFIED=False` 与 AD-019 门禁继续有效，单功能验收不等于整机型解除门禁。
