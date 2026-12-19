# ExpertSDR3 2.0.2 / SunSDR2 DX SEC 运行时调谐适配设计

- 日期：2026-12-18
- 状态：已实现并完成离线验证；新 SEC 调谐的真机复核待做
- 目标程序：`/Applications/ExpertSDR3.app` 2.0.2
- 目标电台：SunSDR2 DX，MCU 97 系列协议
- 关联：UC-003、SC2、NFR-051、NFR-052、AD-002、AD-019、AD-033；SDD 第十章控制命令契约
- 现有记录：`docs/sunsdr2dx-protocol.md`、`docs/sunsdr2dx-command-table.md`、`docs/sunsdr2dx-2.0.2-code-findings.md`

## 1. 目标与范围

让 MRRC 的原生 SunSDR2 DX 后端按 ExpertSDR3 2.0.2 的真实调用链发送运行时调谐命令：SEC 会话中，
`0x0005`（RX 频率）与 `0x000F`（TX 频率）统一经过 `_send_runtime_cmd()` 构造内层帧并进行 SEC 封装。
删除当前 `set_frequency()` 的「启动满 10 秒才发明文」特殊分支。

成功判据：

1. SEC 通道建立后，调谐立即可发，不等待 10 秒。
2. 线上报文是 SEC 外层帧；解封后依次为 `0x0005`、`0x000F`，载荷均为目标频率 Hz × 10 的 u64 LE。
3. SEC 已配置但通道尚未建立时，调用返回 `False`，不发送旧固件或明文替代报文。
4. 非 SEC 的旧固件路径保持现有三条命令及字节布局不变。
5. 本次不改变 boot 模板、PTT 释放、驱动映射、TX IQ 格式或首次 `start_tx()` 会话语义。

本规格只覆盖原生 SEC 运行时调谐。ExpertSDR3 TCI 备用后端、VOX/CW、校准和其他全量功能对等不在本次交付内。

## 2. 目标身份与证据

### 2.1 REA 证据

| 项 | 证据 |
| --- | --- |
| 应用版本 | REA `inspect-plist`：`ev_38d389c9ffac2510890eee5a9f4d0568c0055f154452de21b03842d61aa71e63`；`CFBundleShortVersionString = 2.0.2` |
| 硬件插件 | `/Applications/ExpertSDR3.app/Contents/MacOS/device/libSunSDR2dx.dylib` |
| 插件身份 | SHA-256 `040024c75f6e19825ef3812c43a88405be14d069366e35c1bf636f39b9706a39`；arm64 Mach-O |
| Mach-O / 导出符号 | REA `inspect-macho`：`ev_5e9e5c631d5031daf976c719785f9e007557e70c7a2e6f1ebf43dac76430fd12` |

REA 导出的关键符号地址：

| 函数 | 地址 |
| --- | --- |
| `HardwareSunSDR2dx::setRxFrequency(uint32_t, double)` | `0x5e840` |
| `HardwareSunSDR2dx::setTxFrequency(uint32_t, double)` | `0x5ea74` |
| `HardwareSunSDR2dx::setTrx(uint32_t, bool)` | `0x5fe20` |
| `SunSDR2dx::toStartData(...)` | `0x71708` |
| `ee::sdr::Link::execute(ObserverAbstract&)` | `0xa5b74` |
| `ee::sdr::TxStream::sendFrame(...)` | `0xa6e4c` |

### 2.2 静态反汇编观察

以下是对上述精确二进制做静态反汇编得到的观察，不代表运行时覆盖：

1. `setRxFrequency()` 检查接收机号不超过 2，将频率乘以 10，随后经 `Cmd<u64>::exchange()` 发送；
   `setTxFrequency()` 只接受发射机 0，也进入同一个 exchange 路径。
2. `Cmd<u64>::exchange()` 通过观察者虚函数进入 `Link::execute()`，不是直接把内层帧写给 UDP。
3. `Link::execute()` 在 `Channel::active()` 为真时读取命令号：命令号不大于 `0x3F` 且不等于
   `Channel::code()`（SEC 外层命令 `0x0002`）时，跳转到 `Channel::wrap()`，然后进入正常发送路径。
4. 因此厂商 2.0.2 的运行时 RX/TX 调谐应经过 SEC 封装。旧记录中「`writeRetry` 直接发明文」只看到了
   内层帧构造，漏掉了后续 `exchange → Link::execute → Channel::wrap`。
5. `toStartData()` 的字节组合与当前 `start_data_t` 表一致：RX 端口、独立 TX 端口、重复 RX 端口、
   通道数、采样率索引、双工位与固定标志。本规格不修改该结构。
6. `TxStream::sendFrame()` 含有 800/1200 字节长度选择逻辑；当前生产实现所依据的厂商 `cell`
   24-bit TX 抓包与既有真机验收仍是本次 TX 不变的理由。静态观察不用于发明新的 TX 格式分支。

### 2.3 当前实现缺口

`backends/sunsdr/engine.py::set_frequency()` 当前同时存在三种行为：

- SEC 启动超过 10 秒：直接发送明文 `inner_frame(0x0005)` 与 `inner_frame(0x000F)`；
- SEC 启动未满 10 秒：落入旧固件 `build_rx_frequency()` / `_tx_freq_frame()` 路径；
- 非 SEC：发送旧固件 RX、TX、DRIVE 三条命令。

前两种行为把早期现场缓解措施固化成了时间门，并与本次确认的厂商封装调用链不一致。运行时其它 SEC
命令已经统一走 `_send_runtime_cmd()`，调谐不应继续例外。

## 3. 方案选择与取舍

### 选定方案 A：修正原生 SEC 调谐

复用 `_send_runtime_cmd()`，不增加协议入口、依赖或运行模式。改动集中在 `engine.py`、现有 SunSDR 测试和
协议/SDD 文档，能把当前相互矛盾的明文/SEC 记录收敛到一个实现。

### 未选方案 B：增加 ExpertSDR3 TCI 后端

需要厂商客户端持续运行，并新增音频、生命周期与断线释放适配。它可以作为独立备用路线，但不解决当前原生
后端的错误分支，也引入 NFR-052 所要避免的运行时中间层依赖。

### 未选方案 C：一次完成全量功能对等

包含 VOX、CW、校准、第三方 CAT/TCI 服务等，多个项目仍需独立抓帧和真机验收。它与本次已证实的调谐缺口
没有不可分割的依赖，分开交付更容易回归和回滚。

## 4. 行为设计

### 4.1 SEC 路径

`set_frequency(freq_hz)` 继续在 `_boot_lock` 内串行化，避免与 boot/恢复交叉。

1. 将输入转为 float，并构造 `int(round(freq * 10.0)) & 0xFFFFFFFFFFFFFFFF` 的 `<Q` 载荷。
2. 当 `MRRC_SUNSDR_SEC` 开启时，检查 `_sec_state()["channel"]`。
3. 通道存在：分别调用 `_send_runtime_cmd(0x0005, body)` 与 `_send_runtime_cmd(0x000F, body)`。
   两条都尝试发送；返回值为两条发送结果的合取。
4. 通道不存在：记录明确告警并返回 `False`。不调用旧固件帧构造器，不发送明文替代报文。
5. 只有两条发送调用都成功时，才更新 `_freq`、`_lo_freq`、`_dds_freq`、`_if_offset`、
   `demodulator.if_offset_hz` 并发出既有 `frequency` / `lo_frequency` 事件。
6. 任一发送失败时保留原本地状态，并记录失败命令。这里的 `True` 只表示两条报文已交给传输层，
   不宣称电台已经执行；执行确认仍由后续 IQ/遥测或真机读回提供。

不再读取 `_last_boot_ts`，不再设置 10 秒时间窗，不再在 SEC QSY 中额外发送 DRIVE。

### 4.2 非 SEC 路径

保留现有顺序和字节：

1. `build_rx_frequency(freq)`；
2. `_tx_freq_frame(freq)`；
3. `_drive_frame(self._drive_pct)`；
4. 按现有规则更新 `_freq` 并返回结果。

旧固件的行为变化不属于本次修复。

### 4.3 并发与错误边界

- `_boot_lock` 继续覆盖整条调谐事务，但不新增网络等待或 ACK 阻塞。
- `_send_runtime_cmd()` 继续负责内层 CRC、SEC 计数器与外层封装；`set_frequency()` 不自行调用
  `Channel.wrap()`，避免两套计数器路径。
- 本改动不接触 PTT。所有 PTT0 释放仍不等待 `_boot_lock`，保留既有有界重试。
- SEC 状态缺失是连接/生命周期错误，不通过旧协议回落掩盖。

## 5. 测试设计

先让新增或改写的回归测试在当前实现上按预期失败，再修改实现。

### 5.1 SEC 字节与顺序

将现有「明文 QSY」测试改为「SEC QSY」：

- 建立测试 SEC 通道；调用 `set_frequency(7_200_000)`；
- 捕获两个外层 `0x0002` 报文并用测试密钥解封；
- 内层命令顺序必须为 `0x0005`、`0x000F`；
- 两者载荷均为 `struct.pack("<Q", 72_000_000)`；
- 本地频率、LO、IF 与事件状态按既有契约更新。

### 5.2 无时间门

在 boot 刚完成、`_last_boot_ts` 为当前时间时执行同一调谐。仍应得到上述两条 SEC 报文，证明没有 10 秒等待，
也没有旧格式报文混入。

### 5.3 通道缺失失败闭合

SEC 开启而通道为 `None` 时：

- 返回 `False`；
- 捕获到零个报文；
- 本地频率与 IF 保持原值。

### 5.4 旧固件回归

现有 `test_set_frequency_sends_rx_tx_drive_in_order` 与相关非 SEC 字节测试必须原样通过，证明旧路径未被合并改动。

### 5.5 验证命令

```bash
.venv/bin/python -m pytest -q \
  tests/test_sunsdr2dx_sec.py tests/test_sunsdr2dx_engine.py \
  tests/test_sunsdr2dx_dsp.py tests/test_sunsdr2dx_backend.py
.venv/bin/python -m unittest tests.test_sdd_docs_consistency tests.test_release_artifacts
.venv/bin/python -m unittest discover -s tests
python3 .agents/skills/sdd-guardian/harness/sdd_context.py check <changed-files>
```

若完整套件仍有本次改动之外的历史失败，单独列出，不把它们算作本次通过。

## 6. 真机验收边界

离线验收完成后，先在只接收条件下验证：SEC 握手、18 帧 boot、IQ/音频、启动后立即调谐、跨波段调谐和继电器/
频谱变化。保存实际报文解封结果与电台响应，区分「报文已发送」和「电台已执行」。

任何 RF 发射验收都需要另一次明确确认，并确认电台接假负载。该验收不包含在本次代码修改的默认可执行范围内。

## 7. 文档同步

实现时同步：

- `docs/sunsdr2dx-2.0.2-code-findings.md`：修正「writeRetry 直接发明文」及旧 810 B/int16 段落的误导性表述；
- `docs/sunsdr2dx-protocol.md`：统一 §11.5 的 SEC 调谐说明，删除 10 秒规则；
- `docs/sunsdr2dx-command-table.md`：补充 exchange/Link::execute 调用链和本次 REA 证据；
- `docs/SUNSDR2DX_USER_GUIDE.md`、`README.md`、`AGENTS.md`：只更新用户可观察行为与模块约定；
- SDD `08-architecture-decisions.md`、`09-architecture-overview.md`、`14-version-history.md`、`SDD/README.md`：
  修订 AD-033 的运行时命令约定与版本记录；
- `tests/README.md`：同步测试计数；
- 按仓库规则重新生成受影响的 `website/sdd` 页面。

## 8. 明确假设

1. 本次适配针对第 2 节哈希标识的 ExpertSDR3 2.0.2 插件和现有 MCU 97 真机记录。
2. 早期明文调谐曾被现场观察到有效，只证明设备在那一会话接受过明文，不改变本次「复刻厂商当前调用链」的目标。
3. 当前已验收的 `cell` 24-bit TX 路径继续作为生产基线；没有新真机证据时不增加另一套 TX 格式。
4. 本次不承诺 ExpertSDR3 全部功能对等，不新增 TCI 运行时依赖。
