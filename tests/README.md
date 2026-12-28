# MRRC Modern Test Suite

## Overview

2026-12-26 RTL-SDR 电台后端（AD-047）新增 `tests/test_rtlsdr_*.py` 十个模块（86 项）与 `tests/test_diag_rtlsdr.py`；`test_sdr_packaging.py` 的 off 开关断言改为「跳过厂商栈、`libsdr_dsp.so` 仍在门之前构建」，已知机型/控制器契约/盒子画像测试同步登记 `rtlsdr`。

2026-12-21 P2P 直连客户端：新增 `test_p2p_ws_auth.py`（5 项）、`test_p2p_web_contract.py`（5 项）；Android `P2PDiscoveryTest`（4 项）、`ConnectionManagerTest` +1；iOS `P2PSelector` 以 swiftc 独立校验（仓内无可用 Xcode test target）。

2026-12-21 P2P 直连盒子侧新增 `test_p2p_nat.py`（12 项）、`test_p2p_agent.py`（9 项）、`test_p2p_server.py`（4 项）；不新增既有模块改动。

Automated test suite covering the core backend modules for MRRC Web Control
(FT-710, the Icom CI-V family, the Yaesu SDR profile family, Xiegu, the
SunSDR2 DX native network backend and the FlexRadio SmartSDR backend). All tests run
**without hardware** — no radio, no serial port, no USB audio device needed.
5096 tests across 237 test modules（2026-12-28 IC-705 反馈修复 +6：`test_local_ctl` +4（UV 波段步进/数字输入、小米键位表、◀▶ 换波段）、`test_icom_controls` +2（IC-705 WFM/DV 与 IC-7300 不变）；此前 5090/237 —— 2026-12-26 RTL-SDR 瀑布/频谱修复 +2：`test_rtlsdr_engine` 归一化 + 自适应噪声底 2（`SpectrumScaleTests`）；此前 5088/237 —— 2026-12-26 RTL-SDR uint8 I/Q 修复 +2：`test_rtlsdr_engine` 读块格式 1、`test_diag_rtlsdr` uint8 解码 1；此前 5086/237 —— 2026-12-26 RTL-SDR 电台后端 +10 模块（loader 实测 88 项）：`test_rtlsdr_rtl` 13、`test_rtlsdr_engine` 18、`test_rtlsdr_audio` 8、`test_rtlsdr_scope` 8、`test_rtlsdr_config` 4、`test_rtlsdr_backend` 16、`test_rtlsdr_registration` 4、`test_rtlsdr_transport` 8、`test_rtlsdr_packaging` 4、`test_diag_rtlsdr` 5；此前口径 4999/227 —— 2026-12-25 主题统一配色 +1：`UiThemeSwitchTests`；此前 4998/227 —— 2026-12-25 mic_gain 重放守卫 +1：`CookieSettingsPersistenceTests` —— 2026-12-25 主题切换 +2：`test_server_ws_protocol.UiThemeSwitchTests` —— 2026-12-25 Instrument Blue UI +7 / +1 模块：新模块 `test_power_max_capability` 8 项（含此前口径差额）；此前口径 4988/226 —— 2026-12-24 Watch 去 tls_cert +1：`test_watch_flash`；此前 4987/226 —— 2026-12-24 /WSterminal 精简 fullState +2：`test_ws_terminal`；此前 4985/226 —— 2026-12-22 P2P 丢包容错 +1：`test_p2p_agent`；此前 4984/226 —— 2026-12-21 IC-7610「接上就发射」根因修复 +12 / +1 模块：新模块 `test_serial_lines` 5、`test_civ_controller` +1、`test_cat_controller` +1、`test_yaesu_cat_core` +1、`test_kenwood_cat_core` +2、`test_first_run_probe` +1、`test_linux_first_run` +1；此前口径 4936/220 —— 2026-12-19 IC-705 现场反馈回归 +25：`test_civ_controller` +8、新模块 `test_icom_controls` 9、`test_server_ws_protocol` +5、`test_ft8_engine_switch` +3；`tests/ft8/test_mode.py` 另有 +4 计入 pytest 套件；此前口径 4902/219 —— 2026-12-18 ATR-1000 固件 v2.26.alpha7 PING_REPLY 兼容 +3：`test_atr_frames` +1、`test_atr1000_client` +2；此前 ATR-1000 负载护栏/健康检测/自动重启 +20：`test_atr_frames` +2、`test_atr1000_client` +18；此前 4878/219：2026-12-17 傍晚 ATR-1000 复位后继电器自愈 +5：`RelayResetRecoveryTests`；同日早先 ATR-1000 真机复核 +11：`test_atr_frames` +1、`test_atr1000_client` +10 —— SYNC 占位 METER 过滤、保活单源、去掉 55 分钟主动刷新；此前 4862/219：2026-12-16 Kenwood 家族 +63 / +4 模块：`test_kenwood_profiles` 16、`test_kenwood_cat_core` 27、`test_kenwood_wiring` 12、`test_kenwood_diag` 8；此前 4797/215：2026-12-14 实测 4783，2026-12-16 +13（G90 模式档/USB-D 读回）/ +9：G90 离线模拟电台整链路 `SimulatedRadioTests` 与 Hamlib/手册 校对后的三条加固断言，`test_xiegu_g90.py` 内同一模块、模块数不变；该日 +48：音频设备丢失恢复 +9（`test_audio.py` 的 `AudioDeviceGoneRecoveryTests`/`RxDownRecoveryLoopTests` 与 `test_server_ws_protocol.py` 的 `TXSessionRecordingTests` 增例）与 SWR SCAN / CW 解码 +39（`test_cw_decoder.py` 10、`test_swr_scan.py` 19、`test_swr_scan_server.py` 9、`test_cw_decode_server.py` 10）。此前口径：4618/209 from the last full `unittest discover` run on
2026-12-12 plus the 2026-12-13 ATR-1000 protocol lane, measured per module — `test_atr_frames`
+39, `test_atr1000_diag` +19, `test_atr1000_client` +3; macOS, including the scope-pipe frame-channel guard, the support
bundle's crash-vs-logged-exception triage, CQ PTT-watchdog release arbitration
and the Xiegu G90 wire-form guard; re-measure with the snippet below after any lane
lands — the 2026-12-12 run was on a host missing scipy, so the eight DSP/SunSDR
modules failed to import and contributed no cases; the figure above is the
previous total plus the G90 module). **That total is the `unittest` suite only** — the FT8 work-mode suite is pytest-only,
so `unittest discover` collects none of it (see [FT8 Suite](#ft8-suite-pytest) below). The
per-module sections below itemise 70 modules by number (1–70, plus one retired-section
note) with dated addenda on top — among them the 2026-11-01 addendum covering
the support-board web-decision slice and the 2026-11-17 PCM16 addendum. The remaining
support-chain, Cloud Hub and upgrade-channel modules are not yet written up
module-by-module, so `python -m unittest discover -s tests` is the authority for the
`unittest` total. Measurement command (loader count, no execution):

```bash
.venv/bin/python - <<'PYEOF'
from pathlib import Path
import unittest
suite = unittest.defaultTestLoader.discover("tests")
def count(s):
    return sum(count(x) for x in s) if isinstance(s, unittest.TestSuite) else 1
print("modules", len(list(Path("tests").glob("test_*.py"))))
print("tests", count(suite))
PYEOF
```

### 1a. test_venv_integrity_and_pacing.py — wheel integrity + low-baud pacing

Two defects a customer box (BG7MWR's W103D + FT-991A) produced on 2026-11-01:

- A truncated wheel install — `numpy/random/mtrand*.so` and
  `scipy/linalg/_flapack*.so` short of their RECORD hashes — made
  `import scipy.signal` raise, so `ft8.runtime` never composed and the whole FT8
  mode was silently absent on 50 of 50 startups while `import numpy` and `pip`
  both said success. `dev_tools/verify_venv.py` is the check (and the repair),
  `install.sh` now fails a build on a damaged venv, and `/api/ft8/*` answers
  `503 ft8_unavailable` instead of raising `RuntimeError: FT8 API state not
  bound yet` per request.
- At 4800 baud (the FT-991A and FT-891 factory rate) the poll tiers tuned for
  38400 saturated the port: the 100 ms tier measured **2.49 loops/s**
  (1500 loops in 603 s). `PollScheduler._pace_factor()` now stretches every
  interval by `38400 / baud` (capped at 6×); 38400 and faster links are
  byte-for-byte unchanged, so the FT-710 and CI-V streaming paths do not move.

```bash
python -m unittest discover -s tests -v
```

### 1b. test_flex_uvloop_compat.py — the FlexRadio backend on uvloop

The box that first ran a FlexRadio on real hardware (2026-11-16, v1.28.67)
crash-looped 36 times before anyone could press a key:

```
backends/flex/session.py:258 in _register_udp
  await loop.sock_sendto(self._udp, b"\x00", (self.host, self.port))
uvloop/loop.pyx:2658 in sock_sendto -> NotImplementedError
```

`uvloop` **advertises** `sock_sendto` / `sock_recvfrom` (`hasattr` is True) and
raises only when they are awaited, and the product runs under uvicorn's
`loop="auto"` (uvloop ships in `uvicorn[standard]` on Linux and macOS) while the
flex suite ran on `IsolatedAsyncioTestCase`'s default selector loop. Three call
sites existed: UDP port registration, the TX pacer, and discovery (which needed
the sender's address, the one thing `sock_recv` throws away). The fix is a
connected UDP socket + `sock_sendall`, and a datagram endpoint for discovery.

Two guards: the runtime tests run the registration/discovery flows on a loop
that lacks those methods (real uvloop when installed, an instance patched to
raise otherwise, so Windows CI is covered), and an AST scan fails the build on a
new production `sock_sendto` / `sock_recvfrom` call site.

### 1c. test_sunsdr2dx_sec.py — MCU 97 SEC（44 tests, pytest）

真机向量覆盖产品密钥、KDF、AEAD 和四步握手；默认厂商 boot 与显式旧模板回退、`start_data_t` 独立 `tx_port` 与配置采样率索引，以及 `0x001E` 保活插入时计数器严格递增；运行时覆盖启动后立即 SEC 封装调谐、无通道失败闭合、部分发送失败保留状态、SEC 封装的 SSB 语音按键序列（先 `0x0032=0` 清 CW 键控、`0x0031` byte[0]=0、两条驱动均保留操作员 RF Power）、解封 `0x0010` ACK 确认、`0x001E(01)` PingPong 应答、410 B `0x0041` 请求触发同 `seq` 的 **1210 B = 800 B 高 16 位 int16 I/Q + 400 B 零附加区** 应答、按原始线上 1200 B 载荷分片的诊断回放、常驻 pacer 下首次 TX 会话重置、20 ms 帧等效背压与真实引擎 + CQPlayer + 240 Hz 拉流零欠载回归，以及 `0x0018`（28 B `sdr_sens_t`）电压/电流/温度/功率/SWR 解析、5 Hz 事件节流和四路电表映射。该文件使用 pytest 函数式用例，不计入上方 `unittest discover` 总数。2026-12-18 新增 SEC PTT 100 ms 独立定时重试、无保活 tick 也能重试、实时功率优先与低功率峰值回退四项先红后绿回归；与其余 SunSDR 模块合计 **246 passed + 3 subtests**。真机 CQ 为 103 ms PTT 确认、108 ms 首包、1468 包零丢帧/欠载；100 W 档实时约 50–74 W，5 W 档峰值 1.01–3.03 W。高功率采集曾出现 SWR 7.1 与峰值 160.59 W，功率校准和主观音质仍未验收。2026-12-11 默认配置真机实测静音 PTT 0 W、CQ 峰值 84 W、均值 79.8 W、SWR 约 1.58，松键归零并可再次发射。2026-12-19 格式纠偏回归先红后绿；正式生产路径在 20% 驱动下 CQ 前向最高 1.01 W、峰值 7.07 W，307/307 源帧、0 丢帧、0 欠载，监听端已确认 CQ 语音正常。

### 1d. test_serial_lines.py — DTR/RTS at serial open（5 tests）

2026-12-21 现场反馈「IC-7610 接上就发射」。连接→同步→初始化整个 CI-V 序列没有任何发射帧，根因在串口线本身：pyserial 的 `SerialBase` 以 `_dtr_state=_rts_state=True` 起步，`open()` 就把 DTR/RTS 拉高（posix 与 win32 同样推这两个标志），而 Icom 菜单 [Connectors → CI-V] 把 *USB SEND* 设为 RTS（或 *USB Keying (CW)/(RTTY)* 设为 DTR/RTS）时，仅凭这条电平就切发射（wfview 2021-05-06 同因修过，`commhandler.cpp::openPort()` 在 open 后把两者置 false）。

`serial_lines.release_modem_lines(ser, rts=True)` 是纯标准库、零应用 import；每一处 `serial.Serial` open 后立刻调用（`CivController.connect`、`CatController.connect`、`YaesuCatController._open_port`、`KenwoodCatController._open_port` 的 `rtscts` 情况除外、macOS/Linux 首启探测、`_diag_ic7300_scope.py`）。本模块钉住：pyserial 当前版本的默认两线为高（前提钉子）、两线拉低、`rts=False` 保留 RTS、无该属性的替身不抛异常、`dtr` 赋值异常不阻止清 RTS。各 open 路径的回归在 `test_civ_controller.ConnectTests.test_connect_releases_dtr_and_rts`、`test_cat_controller.ModemLineTests`、`test_yaesu_cat_core.ModemLineTests`、`test_kenwood_cat_core.ModemLineTests`（TS-590 两线清、TS-450 只清 DTR）、`test_first_run_probe.ProbeReleasesModemLinesTests`、`test_linux_first_run.ProbeReleasesModemLinesTests`。

## Test Results Summary

| Metric | Value |
| -------- | ------- |
| Total tests | 4679 (full `unittest discover`, 2026-12-13, macOS — same figure as the Overview; the 2026-12-13 ATR-1000 protocol lane adds 61) |
| Passed | full-suite result recorded by the 2026-11-17 terminal-audio count-sync run; platform-only skips as listed below |
| Skipped | 8 on macOS in the 2026-11-17 run (optional Hamlib fake-radio peer, `packaging/payload`-absent cert-doctor case, `dist/`-absent box-image rule and other environment-gated cases); 19 on Windows (platform-only paths) |
| Failed | 2 pre-existing `test_make_assistant_kb.FreshnessTests` cases (committed KB lags the newest box line — 1.28.91 at merge time, 1.28.92 after the FP79 release commit; reproduced on pre-merge main `df311603`, unrelated to the audio/terminal work) — otherwise 0 |
| Execution time | ~197 s (harness tests spawn CLI subprocesses) |

The 11 non-green cases on 2026-10-25 are **not product regressions**, and they are not
"pre-existing failures" either — they are the suite's own resource hygiene:

- **9 × `OSError: out of pty devices`** — 7 in `test_yaesu_fake_radio`
  (`asyncSetUp` → `pty.openpty()`) and 2 in `test_help_session`. The host's
  `kern.tty.ptmx_max` is 511 and the early tests consume the pool without releasing it, so
  later PTY users fail. Related to the SSH banner error in the same run.
- **2 × `test_quiet_logging`** — the import-time file handler is not attached when the class
  runs after the rest of the suite (handler/`LOG_DIR` cross-talk), so it is order-dependent.

Until these are fixed the suite cannot be treated as a green gate on a clean machine; the
audit trail is `docs/2026-10-25-acc-audit.md` (ACC run `e2fa8add…` + `749b8723…`).

The one failure this table carried through 2026-10-05 —
`test_cloud_endpoints.CertificateReloadClockTests.test_a_certificate_written_after_start_asks_for_a_reload`
— was **test isolation, not a product defect**, and is fixed. `_configured_ssl_cert()` reads the
user env file first and only then falls back to `os.environ`, so a test that patched the
environment alone was judging the developer's real
`~/Library/Application Support/MRRC-Modern/mrrc_modern.env`; on a machine with an enrolled
certificate both tests in that class read *that* file and never the certificate they wrote. The
second one failed, and the first passed with the `time.monotonic()` bug reintroduced — the exact
defect it exists to catch. Both now pin `MRRC_CONFIG_FILE` at a temp env file naming their own
certificate, and reintroducing that bug turns the class red.

The failure this table carries, when present, is
`test_release_artifacts.RepositoryStateTests::test_offline_release_check_is_clean`
— the repository release checker rather than the product. It reads the W103D site
card on `website/index.html` and checks the image that card names, so it goes red
whenever that card has not yet been republished (it carried bytes 1,268,146,785,
SHA-256 prefix 5f0ae387 when this line was first recorded). Republishing the card
is a release step outside this plan, not a test fix, so whether this one line is
red measures the release state rather than whether the suite itself is sound.

Three lines flapped red while this checkout was mid-change, and are **green** in
the run this table records — they measure artifacts the concurrent work owned,
not this suite: `test_packaging_parity.IntentionalDivergenceTests::test_the_web_bind_is_the_only_bind_divergence`
(scans `packaging/rpi` / `packaging/box` for `MRRC_WEB_HOST`), and
`test_sdd_docs_consistency.VersionConsistencyTests::{test_landing_pages_show_the_current_version,
test_main_pages_show_the_current_sdd_version}` (compare the generated / landing
pages against the current SDD version). Each goes red only while those scripts or
pages are being edited in the same working tree and no artifact has been
republished. None is a defect in the code under test here.

## SCU-LAN10 network transport (8 modules, 147 tests)

`MRRC_SCU_LAN=1` 把 FTDX101MP/D、FTDX10、FT-710 的 CAT/频谱/音频搬到客户已买的
SCU-LAN10 上（AD-035，设计记录 `docs/superpowers/specs/2026-11-15-scu-lan-backend-design.md`）。
这一组的共同特征是：**没有真机也能把字节级错误挡住**，挡不住的部分单列在下面的「只能真机」。

| 模块 | 钉住什么 |
| --- | --- |
| `test_scu_lan_protocol.py` | 线缆层：gTable 与**公开的 256 项**逐字节比对（自己跟自己对是循环论证）、5 条硬编码初始化包解出四个零字节（上游 §Phase 1 写 `04 04 04 04`，与它自己的公式矛盾）、头篡改逐字节被拒、auth 体 68 字节、4096 字节体进得去出得来 |
| `test_scu_lan_client.py` | 七阶段会话对着一个脚本化的"单元"：**post-auth CTRL 序号从 07 继续**（从 01 重开等于重放单位见过的 id）、**CAT 两遍同 `cmd_seq` 但线缆序号各自递增**、ack 与数据按消息类型分流（把 `0x86` 当成 4 字节频谱体是这条路上最容易犯的错）、断心跳后重建、跨线程写回事件循环 |
| `test_scu_lan_transport.py` | serial 外观的**异常语义**：会话断开必须被 `YaesuCatController._is_device_fatal` 判为**瞬时**（否则 UI 会把 LAN 抖动报成"USB 被拔了"），只有对象本身不可用才是致命；`in_waiting`/`read`/`reset_input_buffer` 与串口一致 |
| `test_scu_lan_scope_audio.py` | 频谱：边界 marker→可用 bin→850 bin、SUB 槽保持零而不是复制主路、**频率轴来在 CAT（`SS`/`FA`）而不是帧内元数据**、答案解析不出来时保持原轴；音频：立体声下混是均值、16k→48k **稳态精确 ×3**（soxr 用 `QQ` 不用 `HQ`，HQ 会憋块）、20 ms 重分块、迟到听众不喂陈音频 |
| `test_scu_lan_backend.py` | 开关接线：默认（关）与旧路径逐字段相同、三缺一**点名缺哪个键**并回落串口、`connect` 起会话/`disconnect` 停/`reconnect_loop` 等会话而不重开串口、隧道上**跳过 CAT 速率探测**、`scope_type=scu_lan` 且 span 表下发、**网络模式拒绝 key-up** |
| `test_scu_lan_diag.py` | `_diag_scu_lan.py` 端到端：会话→CAT 表→频谱段→音频段→报告落盘；`--tx` 没有 `--allow-tx` 时**一个 TX 命令都不发** |
| `test_scu_lan_settings_api.py` | 设置页卡片与两个接口：口令**永不回显**（只报 `password_set`）、留空口令表示不改动、开启缺字段时**点名缺哪个**、端口越界拒绝而不是夹取、`restart_required` 由**实际接线**（不是开关）算出、盒子正在用这条链路时「测试连接」返回 409 而不是把会话顶掉 |
| `test_scu_lan_catcore.py` | **真的 `YaesuCatController` 跑在隧道上**：query 走完 线程→循环→UDP 的整条路、单位主动推的 `RM1;…;` 不会被当成频率、会话消失表现为超时且**不锁 `_connected`**（否则 UI 会报「USB 被拔了」）、会话恢复不需要重开任何东西 |

只能真机回答的（脚本会把答案打出来）：FTDX101 上的频谱边界规则（上游只有 FTDX10 数据）、
`SS` 的应答形状与 span 表、`TX;` 读回、TX 音频内层头。

## FT8 Suite (pytest)

The FT8 work mode (`ft8/{core,engine,dsp,platform,web}`) is covered by a **separate,
pytest-only** suite of 57 modules under `tests/ft8/`. It is written in the pytest
style (bare `assert`, fixtures, `pytest.mark.asyncio`), so
`python -m unittest discover -s tests` collects **none** of it and it is not part of
the unittest total above. Run it with:

```bash
.venv/bin/python -m pytest tests/ft8 -q
```

Measured 2026-10-14 (macOS): **782 passed, 2 skipped, 1 xfailed** (785 collected) — the DSP
subset (`tests/ft8/dsp/`) needs the freshly built `libwsjt_core` (see `ft8/dsp/build.sh`)
and includes the fast-path / cascade regression the design
(`docs/superpowers/specs/2026-10-13-ft8-fast-path-cascade-design.md`) pinned.

The worker's reply carries **three clocks** — the parent's wall time, the worker's own
`elapsed_seconds`, and the worker process's `cpu_seconds` (`time.process_time()`, all
threads). The third is the one that makes *fake parallelism* visible: on the W103D, going
from 1 to 3 decode threads costs **1.6× the total CPU** while saving only **1.46× the
wall** (`docs/ft8-w103d-decode-perf-analysis.md` §8.2), because `sync8var` recomputes the
whole symbol-spectrum per thread. It is measured **inside the Worker** — the parent's
process CPU would fold in the audio and spectrum threads, and `RUSAGE_CHILDREN` does not
update for a child that is still alive. The opt-in I9 benchmark
(`tests/ft8/dsp/test_i9_benchmark.py`, `MRRC_FT8_I9_BENCHMARK=1`) prints the full
threads × CPU matrix and is the harness 第 0 梯队 of that analysis asked for. That matrix
cannot be run **on a production box** — `packaging/common/stage-tree.sh` excludes `tests/`,
`tools/` and `dev_tools/`, so there is neither a test tree nor pytest there — which is what
`tools/ft8/i9_thread_matrix.py` and `tests/ft8/test_i9_field_twin.py` are for: the twin
reproduces the benchmark from numpy plus the installed `ft8.core.*`, and the test holds it to
production's working directory (the vendored decoder resolves `ALLCALL7.TXT` against the
*process cwd*, `ft8/dsp/vendor/prog_args.f90:4`). Field results:
`docs/ft8-w103d-phase-a-baseline.md`.

## Test Modules

### 1. test_radio_state.py — RadioState (46 tests)

SDD coverage: §7.2, AD-003, §9.7

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `RadioStateFieldMutationTests` | 8 | Field updates, dirty tracking, unknown field handling, batch mutation |
| `RadioStateDerivedPropertiesTests` | 13 | active_freq, mode_name, band_name, is_transmitting, s_meter_dbm, s_unit, preamp_label, attenuator_label |
| `RadioStateSerializationTests` | 6 | to_dict (core + derived), to_dirty_dict, value accuracy |
| `RadioStateFromSyncResultTests` | 6 | CAT response parsing, empty data, malformed data, booleans, preamp/att, tuner |
| `FT710SyncParsingTests` | 8 | FT-710 initial-sync response parsing (incl. NL0/RL0 levels) |
| `RadioStateConfigureTests` | 6 | Backend table injection, including IC ALC raw-120 full scale and unchanged FT raw/255 scale |

### 2. test_cat_controller.py — CAT Protocol (41 tests)

SDD coverage: AD-002, §9.6, §10.4

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CatCommandFormattingTests` | 15 | FA, FB, MD0, TX, SM0, SH00, AG, PC, PA0, RA0, NB0, NR0, BC, PR, PS, ST, VS, SS, AC, BS — all command formats |
| `CatResponseParsingTests` | 7 | Frequency parse, S-meter parse, mode parse, PTT parse, IF response parse, filter width parse, error detection |
| `CatControllerMockedTests` | 12 | Command terminator (;), query vs set, ASCII encoding, SH two-digit width format, write-only set, PTT verify sequence, available-port diagnostics on connect failure, NR/NB level width (`NL0nnn`/`RL0nnn`), clamping, two-width read-back |

### 3. test_config.py — Configuration Tables (49 tests)

SDD coverage: §7.2, §10.4, NFRs

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ModeTableTests` | 5 | Mode name↔num mapping, bidirectional lookup, display names, UI_MODES |
| `BandTableTests` | 8 | Band list structure, get_band_for_frequency (20m/40m/80m/10m/edge cases) |
| `FilterTableTests` | 6 | Filter widths by mode (SSB, CW, FM), get_filter_hz |
| `SMeterCalibrationTests` | 4 | raw_to_dbm monotonic, raw_to_s_unit labels (S0–S9, +10–+60) |
| `ConfigConstantsTests` | 5 | PREAMP_LABELS, ATTENUATOR_LABELS, SCOPE_SPANS, MEM_CHANNEL_COUNT, AUTH_CONFIG |

### 4. test_audio.py — Audio Handler + Opus Codec (139 tests; 115 at the 2026-11-16 itemisation, +24 from the AD-038 group fan-out / lifecycle / PCM16 device-rate work — see the 2026-11-17 addendum)

SDD coverage: AD-004, NFR-060–NFR-065

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CodecTagTests` | 4 | AUDIO_TAG_PCM (0x00), AUDIO_TAG_OPUS (0x01), tag distinctness, 1-byte fit |
| `OpusConstantsTests` | 7 | RX_RATE=48000, FRAME_SAMPLES=960, DEFAULT_BITRATE=64000, MIN=8000, MAX=128000, Windows packaged opus.dll search paths |
| `TxFrontendContractTests` | 12 | TX worklet/worker contract: 48kHz, frame sizes, packet format, mutable intentional-close cleanup flag |
| `TXBufferTests` | 9 | TX jitter buffer pre-buffer/cap behavior and oldest-frame drop diagnostics |
| `TXReleaseOrderTests` | 3 | PTT release ordering: audio drain before TX0 |
| `RXBackpressureTests` | 3 | RX broadcast backpressure handling |
| `AudioFrameFormatTests` | 6 | Tagged PCM/Opus frame format, Int16 range, 768kbps PCM bandwidth, multi-frame tags |
| `AudioDeviceDetectionTests` | 2 | FT-710 name pattern matching, non-FT-710 rejection |
| `USBCodecDeviceSelectionTests` | 10 | Generic USB-audio tier ("USB Audio CODEC"/"USB Audio Device"): wins over mono/full-duplex heuristics (RX+TX), per-host-API duplicates, explicit name lock, "USB Audio" common-prefix lock |
| `RestartRxTests` | 5 | Full-duplex RX recovery: `restart_rx()` stop→start order on Windows/macOS, platform-independent guard, RX-not-running guard, failed-reopen path |
| `TxDeviceDomainTests` | 4 | Fixed 44.1kHz TX device domain: exact 960→882/1764-byte conversion, stale 48k rate cannot bypass SRC, prebuffer/cap budgets use 44100 |
| `StartTxWindowsTests` | 2 | `start_tx` end-to-end: Windows keeps the selected device at 44.1kHz/882 frames; macOS stays 44.1kHz |
| `PortAudioReinitTests` | 4 | RX/TX PortAudio reinit recovery, bounded give-up, and Windows re-enumeration preserving 44.1kHz/882-frame TX |
| `ParameterizedRateTests` | 5 | Per-backend device-rate wiring (44.1kHz FT-710 vs 48kHz IC-7300 native passthrough) |
| `CustomNameHintsTests` | 7 | Backend-provided audio device name hints (FT-710/YAESU, USB Audio CODEC/Device) |
| `CapabilitiesAudioWiringTests` | 3 | RadioCapabilities audio fields flow into AudioHandler construction |

### 5. test_server_ws_protocol.py — WebSocket Protocol (104 tests)

SDD coverage: §9.2, §9.6, §10.4, §15

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `WSMessageFormatTests` | 11 | fullState, stateUpdate, set, get, ping/pong, error, memChannels, memSave, value, legacy colon format |
| `WSAuthTests` | 4 | Token format (64 hex chars), valid/invalid token check, WS close code 4001 |
| `PTTSafetyLogicTests` | 10 | TX1/TX0 commands, dead-man switch (3 conditions), watchdog retry count, sendBeacon format, tx audio stop signal, m: settings format |
| `StateBroadcastLogicTests` | 11 | Meter logging, atomic band commands, frontend band fallback, partial-field rendering, cache-busted assets, and the SQL slider's three contracts (0-100 + cookie, a `dataset.dragging` guard that is actually set, and the read-back path `settingsFields → needSliders → renderSliders`) |
| `TXUplinkOwnershipTests` | 14 | Owner-disconnect promotion, PTT-client token claim resolved to the **last-connected** socket of that session (deterministic across 20 set orders), same-session streaming takeover, same-token replacement takeover, cross-token isolation (connecting *and* streaming), no-op edges (owner itself, tokenless stray, no owner), connect-order table pruned on disconnect, per-socket token tracking, endpoint wiring |
| `CookieSettingsPersistenceTests` | 14 | Cookie persistence plus dirty-state, stale-poll, band/filter, and lazy-scope source contracts |
| `BackendAwareSetCommandTests` | 9 | Backend-conditional set handlers (tune path, VFO-B rejection, capability gating, NR/NB level poll+read-back) |
| `BackendModeMapSurfaceTests` | 3 | Mode-name mapping surface shared with backends |

### 6. test_poll_scheduler.py — Poll Scheduler (19 tests)

SDD coverage: AD-009, §9.6

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `PollTierStructureTests` | 6 | Tier intervals (100ms/500ms/2s/5s), tier commands, throughput limit |
| `PollSkipLogicTests` | 4 | Skip field accumulation, expiry, multi-field skip, duration types |
| `PollingOrderTests` | 3 | User command priority over poll, polling pause after user command, resume after skip expiry |
| `TXMeterPollingPreemptionTests` | 1 | TX-meter cycle yields between RM queries for priority commands |
| `WatchdogReconnectTests` | 2 | `on_reconnected` hook fires after watchdog reconnect (scope re-init), hook failure is non-fatal |
| `IFPollRecoveryTests` | 1 | `serial_connected` recovers to True on the next successful poll after a failure streak; first-poll freq logging must not raise (None-guard regression) |

### 7. test_scope_frame.py — Scope Frame Parsing (7 tests)

SDD coverage: AD-005, AD-006, §9.5

| Class | Tests | Covers |
|-------|-------|--------|
| `ScopeFrameTests` | 3 | Parse validation (sync + metadata), sync rejection, pipe payload round-trip |
| `FrameQualityTests` | 4 | All-zero spectrum, all-ones spectrum, normal spectrum metrics (nonzero_pct, dynamic_range) |

### 8. test_radio_state_scope.py — Scope Fields in State (1 test)

SDD coverage: §7.2 (ScopeFrame entity)

### 9. test_scope_handler_fallback.py — S-Meter Fallback (4 tests)

SDD coverage: AD-006, §9.5.2

### 10. test_scope_runtime_config.py — SPI Clock Config (3 tests)

SDD coverage: AD-005, §12.2

### 11. test_server_scope_init.py — Scope CAT Init (2 tests)

SDD coverage: AD-005, §9.5.1

Requires `fastapi` (installed in the project venv).

### 12. test_memory_recall.py — Memory Channel Recall (3 tests)

SDD coverage: §10.4 (memory recall applies stored frequency + mode)

| Class | Tests | Covers |
|-------|-------|--------|
| `MemoryRecallTests` | 2 | Recall applies frequency and mode via CAT |
| `MemoryButtonSourceTests` | 1 | Frontend memory button contract |

### 13. test_quiet_logging.py — Logging Noise Control (9 tests)

| Class | Tests | Covers |
|-------|-------|--------|
| `QuietLoggingSourceTests` | 3 | High-frequency polls stay at DEBUG, no per-frame INFO spam |
| `TXOnlyMeterResetTests` | 1 | TX-only meters zeroed on TX→RX transition |

### 14. test_scope_pipe_restart.py — Scope Pipe Restart (4 tests)

SDD coverage: AD-005 (pipe subprocess lifecycle)

| Class | Tests | Covers |
|-------|-------|--------|
| `ScopePipeRestartTests` | 2 | Exited pipe can restart while the previous reader task finishes |
| `ScopePipeHeartbeatTests` | 2 | len=0 stdout heartbeat accepted silently by the server reader; scope_pipe emits the heartbeat (dead-parent EPIPE detection) |

### 15. test_windows_launcher.py — Windows Launcher (32 tests)

SDD coverage: §12.2 (Windows packaging)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `WindowsLauncherTests` | 8 | Local browser URL selection for wildcard binds; FTDI dir absolutized; mem_channels seeding incl. PyInstaller 6 `_internal` fallback; frozen launcher never falls back to re-spawning itself |
| `WindowsLauncherSslTests` | 7 | Launcher SSL material resolution: explicit cert/key env vars first, self-signed bootstrap fallback, `MRRC_SSL=off` HTTP escape |
| `SingleInstanceTests` | 4 | One launcher per session: a named mutex (`Local\MRRC-Modern-Launcher`) closes the window in which two starts both probe the port before either server answers (measured 2026-10-04: two launchers, two servers and six frpc processes on one box); a guard that cannot run never blocks a start |

### 16. test_windows_packaging_files.py — Windows Packaging Files (10 tests)

SDD coverage: §12.2 (Windows packaging)

### 17. test_windows_packaging_paths.py — Windows Packaging Paths (8 tests)

SDD coverage: §12.2 (Windows packaging)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `WindowsPackagingPathTests` | 4 | Frozen-runtime resource path resolution |
| `ScopePipeCommandTests` | 2 | `backends.ft710.scope_pipe` command construction under frozen runtime |
| `ResourceDirTests` | 2 | `_resource_dir()` prefers `_MEIPASS` when frozen (PyInstaller 6 `_internal` layout), falls back to SCRIPT_DIR |

### 18. test_sdd_harness.py — SDD-Guardian Context Harness (39 tests; 31 at the original itemisation, +8 from later harness guards — loader-measured 2026-11-17)

SDD coverage: NFR-051 (explicit gaps documented), §14 (doc-sync discipline)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ConstraintRegistryTests` | 5 | constraints.json well-formed: required fields, unique ids, valid severities, regexes compile, SDD traceability, core-module coverage |
| `HarnessCliTests` | 10 | prime digest, context routing, check blocks DN/SH0NN (exit 2), clean passes, hook blocks/allows/fail-open, core files stay clean |
| `KnowledgeIndexTests` | 4 | index.json: chapter files exist, every topic ref resolves to live SDD text, topics reachable + routed, core-area coverage |
| `KnowledgeCliTests` | 8 | Live extraction of AD/NFR/UC/issue/section, brief includes decisions + requirements + risks, Chinese keyword routing |
| `TraceCommandTests` | 4 | Spec/plan ↔ SDD citation audit: missing-ref reporting, cited refs acknowledged, missing files, §X.Y-only citation grammar |

### 19. test_atr1000_tuner.py — TunerStorage LC-Learning (36 tests)

SDD coverage: §9.8, §11.1 (TunerStorage)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `LearnGateTests` | 6 | Learn gate SWR 1.0–1.8 acceptance/rejection |
| `NeedsVerifyTests` | 2 | Verify-needed detection for learned entries |
| `OverwritePolicyTests` | 4 | When a new learn overwrites an existing entry |
| `FindBestTests` | 7 | 1kHz keys, ±5kHz nearest-match lookup |
| `TuneParamsTests` | 3 | LC parameter derivation/validation |
| `PersistenceTests` | 5 | JSON save/load round-trip, atomic writes |
| `DeleteClearStatsTests` | 7 | Entry delete, clear, statistics |
| `SingletonTests` | 2 | Shared store instance behavior |

### 20. test_atr1000_client.py — ATR1000 WS Client (113 tests)

SDD coverage: §9.8, §11.1 (ATR1000Client), §15 (auto tune never keys the radio)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `FrameEncodeTests` | 5 | Binary frame encoding [0xFF,CMD,LEN,DATA] |
| `FrameParseTests` | 13 | Binary frame parsing |
| `LearningBufferTests` | 13 | 4-sample stability-window learning |
| `MeterLearningFlowTests` | 8 | Learning flow from meter pushes, measured-power gate (≥3W, panel/external PTT) |
| `RelayThrottleTests` | 5 | 5s relay-write throttle |
| `TuningHeuristicTests` | 5 | Tuning-clear heuristics |
| `StateCallbackTests` | 3 | `on_change` callback |
| `SwrRetuneGuardTests` | 11 | High-SWR auto-retune guard: debounce, cooldown, 3-try give-up, QSY/relay resets, low-power and tuning suppression, per-frequency counts, contained callback |
| `AutoTuneCompletionTests` | 8 | Queued tune frame flush, post-tune write-back (improved ≥0.02 and ≤1.8), no rollback, 45s timeout, disconnect abort |
| `HealthAndRebootTests` | 15 | Link health from PING RTT/drops/misses; degraded persists 120 s; reboot on 2 PING misses; safety gates (no TX/tuning, 5 min cooldown, 3/hour, 60 s grace); boot-count confirmation; post-reboot relay restore |
| `SendPacingTests` | 2 | Outbound token bucket: burst does not wait, empty bucket paces |
| `RelayResetRecoveryTests` | 5 | Device reset reports `RELAY 0/0/0` after reconnect → re-apply the learned params for the current frequency (deferred across TX) |
| `PlaceholderMeterTests` | 3 | SYNC-burst placeholder METER (`fwd_adc=0x7FF`) is ignored: no state, no emit, never learns |
| `KeepaliveTests` | 3 | App-level PING is single-sourced; first miss retries at once; second drops the socket |
| `GuardSourceTests` | 7 | No CAT/PTT reference in the module, guard only queues a frame, disconnect wiring pinned; library ping disabled, no 55-min refresh, 2 s reconnect, 30 s PING |

### 21. test_atr1000_server.py — Server Linkage + Tune Assist (20 tests)

SDD coverage: §9.8, §15 (tune-assist carrier safety)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `TuneAssistSkippedTests` | 1 | Tune skipped when SWR≤1.6 |
| `TuneAssistSuccessTests` | 1 | SWR improved ≥0.02 → keep + learn |
| `TuneAssistRollbackTests` | 1 | No improvement → rollback relays |
| `TuneAssistNoMeterTests` | 1 | Meter-wait timeout path |
| `LinkageHookTests` | 3 | Freq-dirty → notify_freq, TX → notify_tx hooks |
| `AutoTuneEventTests` | 3 | Auto-tune phases → `atrTuneResult` with `auto=true`; lifespan wiring |
| `TuneAssistBusyTests` | 2 | Manual assist refuses while the tuner is already tuning |
| `SourceGuardTests` | 8 | Disabled/default guard: hooks short-circuit, no client task, frozen-store env override, auto-phase switch + module cache bust |

### 22. test_scope_pipe_tx.py — Scope Pipe TX Pause (13 tests)

SDD coverage: AD-005 (V2.7 amendment — stdin control channel + Windows tree kill), §9.5.1

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ApplyControlLineTests` | 6 | `TX:1`/`TX:0` parsing: activate, one-shot resync arm, idempotence, unknown-line ignore, whitespace/case tolerance |
| `NotifyScopePipeTxTests` | 5 | Server → pipe stdin notify: TX/RX transitions, no-write on unchanged state, force resend, dead-pipe guard |
| `TerminateProcessTreeTests` | 2 | Windows `taskkill /PID /T /F` vs POSIX SIGTERM selection |

### 23. test_ssl_bootstrap.py — Self-Signed TLS Bootstrap (15 tests)

SDD coverage: V2.10 (HTTPS-by-default launcher bootstrap)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `SelfSignedCertTests` | 4 | First-run generation, PEM validity, SAN coverage (localhost/hostname/IPs), self-issued 10-year server cert, idempotent reuse |
| `CryptoMissingTests` | 1 | Graceful None when cryptography is unavailable |
| `LanIpTests` | 1 | LAN IP detection excludes loopback, IPv4-parseable |

### 24. test_power_switch.py — Radio Power Command Guards (31 tests)

SDD coverage: V2.11 (header power switch), V2.12 (boot-window guard + PS1 verify, 2026-07-27 CAT-MCU wedge incident), V2.86（菜单两项：重启电台 = 有界可取消的持续唤醒 / 关机 = 保持关闭；守卫 3 + 救援 6 + 协议接线 3 + 前端守卫 6，另在 `test_listen_only.py` 里把 `power` 的四个取值钉进禁止项）

| Class | Tests | Covers |
|-------|-------|--------|
| `PowerOnRadioTests` | 6 | PS1 verify-first-attempt, retry-until-answer, give-up after N attempts, boot window armed |
| `PowerSetCommandGuardTests` | 5 | PS0 rejected in boot window, PS0 refused while TX, PS0 double-send, PS1 failure error message, PS1 success state update |

### 25. test_config_ic7300.py — IC-7300 Config Tables (22 tests)

SDD coverage: AD-016, §7.2

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ConnectionTests` | 1 | CI-V defaults (115200 8N1, address 0x94) |
| `ModeTableTests` | 3 | CI-V mode codes, inverse map consistency, UI mode names reused |
| `BandTests` | 4 | Band shape (FT-710 minus `bsr`), radio coverage, expected bands, get_band_for_frequency |
| `FilterTableTests` | 2 | FIL1-3 filter model, defaults cover all UI modes |
| `MeterCalTests` | 7 | Monotonic tables, S-meter/power/SWR reference points, interpolation, meter sub-codes |
| `ScopeTableTests` | 3 | Span codes, span Hz consistency, fixed-mode edges |
| `PreampAttTests` | 2 | Preamp labels, attenuator steps |

### 26. test_civ_codec.py — CI-V Codec (57 tests)

SDD coverage: AD-016, §9.6

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `FramingTests` | 4 | CI-V frame build/parse (0xFE 0xFE … 0xFD) |
| `ParserTests` | 11 | Stream parser: partial frames, garbage resync, multi-frame |
| `EchoTests` | 3 | Echo frame detection/drop |
| `FreqBcdTests` | 5 | Frequency BCD encode/decode round-trip |
| `LevelBcdTests` | 5 | Level BCD encode/decode |
| `ScopeSegmentTests` | 6 | 0x27 scope parsing, including Center center/span and SCROLL-C edge metadata |
| `ScopeAssemblerTests` | 7 | Waveform assembly from segments |
| `ScaleUpsampleTests` | 6 | 475 bins → scale 160→255 → upsample 850 |

### 27. test_civ_controller.py — CI-V Controller (47 tests)

SDD coverage: AD-016, §9.6

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ConnectTests` | 3 | Connect enables model-specific CI-V Transceive independent of configurable address |
| `FrequencyTests` | 3 | get_frequency with echo + broadcast interleaved, set frame format, VFO-B rejection |
| `ModeTests` | 2 | Mode+FIL decode, set_mode resends current FIL |
| `AckTests` | 2 | NG raises CivNak, OK resolves set |
| `TimeoutTests` | 2 | Retry once then raise, send_command returns None on timeout |
| `ScopeDemuxTests` | 1 | 0x27 segment demuxed between request and response |
| `PendingFifoTests` | 1 | Same-key pending futures resolve in order |
| `FatalErrorTests` | 2 | Fatal write/read error flips connected False |
| `PriorityTests` | 2 | PTT uses priority path, send_command yields when polls cancelled |
| `PowerCommandTests` | 4 | Official baud-dependent power-on FE preambles and standard power-off frame |

### 28. test_civ_scope.py — CI-V Scope Producer (16 tests)

SDD coverage: AD-016, §9.5

| Class | Tests | Covers |
|-------|-------|--------|
| `CivScopeProducerTests` | 11 | Full waveform → ScopeHandler, amplitude scaling, center/fixed metadata, on_frame once per waveform, sequence gap drops waveform, stop drains + disconnects, notify_tx no-op, callback replacement, stall watchdog warns once, idempotent start |
| `BackendFactoryScopeProducerTests` | 1 | create_scope_producer returns the CI-V producer |

### 29. test_backend_factory.py — Backend Factory + Capabilities (30 tests)

SDD coverage: AD-016

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CreateBackendTests` | 8 | ft710/ic7300 keys, ic7300mk2 alias, key normalization, unknown model ValueError, MRRC_RADIO_MODEL env default |
| `CapabilitiesTests` | 3 | Capability keys/values, to_dict JSON-serializable, dataclass round-trip |
| `BackendUiTableTests` | 4 | FT-710 bands/ui_modes/filter tables match config, scope producer created |
| `IC7300CapabilitiesTests` | 4 | IC-7300 capability values, scope producer, UI tables, CAT surface |
| `FullStateCapabilitiesTests` | 3 | fullState includes radioModel/radioDisplayName/capabilities, tables come from backend, fallback without backend |

### 30. test_ic7300_runtime_reliability.py — IC-7300 Runtime Reliability (18 tests)

SDD coverage: §9.2.4, §9.4, §9.5.1, §12.2

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `BackendBaudDefaultsTests` | 3 | FT-710 38400 default, IC-7300/MK2 115200 defaults, explicit baud override |
| `IC7300DiagnosticProtocolTests` | 2 | Checksum-free CI-V diagnostic query and standard frequency-reply decoding |
| `ScopeQueueFreshnessTests` | 2 | Bounded 44-segment queue, oldest-drop/latest-retention behavior |
| `SpectrumBroadcastPolicyTests` | 3 | 30 Hz target and new-real-frame-only broadcast cursor |
| `AudioDeviceDiagnosticsTests` | 2 | Host API/default/actual rate/channel summary and missing-metadata fallback |
| `ScopeActivationTests` | 2 | Display-on/mode/span/data-out order in backend and diagnostic |
| `IC7300ModelAndPowerTests` | 3 | MK2 Transceive item and documented frequency-based power liveness |
| `IC7300CapabilityTests` | 1 | FAST/MID/SLOW-only CI-V scope speeds |

### 31. test_ft710_power.py — FT-710 Power-Off Semantics (4 tests)

SDD coverage: §10.4, §15

| Class | Tests | Covers |
|-------|-------|--------|
| `PowerOffTests` | 4 | Explicit PS0 acknowledgment, silent-off success, still-on failure, and boot-window guard (monotonic time mocked so the window test is host-uptime-independent) |

### 32. test_server_security.py — Auth & Static Hardening (14 tests)

SDD coverage: §13.4 I8 (path traversal), I9 (constant-time password compare)

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ResolveStaticPathTests` | 7 | `_resolve_static_path` containment: empty→index, legit assets stay inside STATIC_DIR, `../` traversal rejected, absolute request paths rejected, dot-segment escapes rejected, `....//` lookalikes are harmless literals, missing-but-contained paths still resolve for the SPA fallback |
| `PasswordCompareTests` | 4 | `_password_matches`: correct/wrong/empty, None + non-ASCII never raise, `hmac.compare_digest` used (no `!=`) |
| `DefaultPasswordWarningTests` | 3 | Startup warning fires only when the well-known default is active; wired into lifespan |

### 33. test_max_tx_watchdog.py — Opt-in Max-TX Safety Watchdog (3 tests)

SDD coverage: §13.4 I12 / ch15 outermost release layer

| Class | Tests | Covers |
|-------|-------|--------|
| `MaxTxWatchdogTests` | 2 | Forces RX via exactly one fire-and-forget unkey after MRRC_PTT_MAX_TX_SECONDS of continuous TX; TX meters zeroed in the same update — no verify loop |
| `MaxTxWatchdogDisabledTests` | 1 | Default (0 = off) never unkeys |

### 34. test_recorder_api.py — Recorder Wiring & Writer Lifetime (35 tests)

SDD coverage: AD-017, §12.4

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `RecordingWriterTests` | 3 | Writer encodes blocks, stops on the sentinel, survives a failing block |
| `RecorderExecutorTests` | 2 | Never touches the shared default pool; uses the dedicated recorder pool |
| `RecordingQueueTests` | 3 | Source/rate tagging, no queueing without a session, bounded queue + per-session drop count |
| `RecorderTapTests` | 5 | RX/TX taps, skip while transmitting, shutdown finishes the session |
| `RecorderWriterLivenessTests` | 3 | A second REC in the same process is really recorded; a dead writer is restarted with a WARNING; a full queue queues the stop instead of running it on the event loop |
| `RecorderLifecycleContractTests` | 2 | Writer task started/cancelled with the other loops |
| `RecordingsRestTests` | 8 | List / Range stream / delete routes and name containment |
| `RecordingFailureHandlingTests` | 9 | Missing encoder, unwritable dir, failing handler answers instead of dropping the WS |

### 35. test_yaesu_profiles.py — Yaesu Model Profiles (27 tests)

Profile invariants (spec 2026-09-12 §5): provenance recorded for every table,
unverified/tx-gated flags, mode registers unique with a CAT character for
each, filter slots ordered, S-meter curves monotonic and clamped, and the
model-specific facts that differ between the four radios (including the
FTX-1's non-hex `H`/`I` C4FM codes).

### 36. test_yaesu_cat_core.py — Yaesu ASCII-CAT Transport and Commands (103 tests)

Transport framing/prefix filtering/priority preemption/error classification
against a scripted serial double, plus the profile-driven command layer:
frequency/VFO, int-register modes with the FTX-1 leave-memory step,
slot-based filter width, PTT/TUNE, meters, gains and the power-format
detection with clamping.

`FTX1CommandFormTests` (18) pins the set-command forms the FTX-1 manual states
unambiguously (MG/PL/AO without the channel digit, RL two digits, RA as ON/OFF,
PC with the detected class, PA with the band, NB/NR folded into NL/RL), each with a
negative control that the other four profiles keep the family form.

`FTX1MemoryAndReadbackTests` (10) covers the three FTX-1-only behaviours the
2026-10-28 field report needed, each with a negative control proving the other
four profiles **do not** pick it up: the memory-mode probe (`VM0;` read, mode in
`resp[3:5]`, `VM000;` before MD *and* FA/FB, at most once a second), the
set-then-read-back judgement in `get_frequency` (warn only when the radio's
fresh answer equals the value read *before* the set), and the `?;` capture on
write-only sets.

### 37. test_yaesu_backend.py — Profile-Driven Backend, Gate and Identity (27 tests)

Capabilities/tables/poll items derived from the profile, the transmit gate
(refusal, release never blocked, one warning per process, opt-in switch), the
read-only `ID;` check (log, warn-only mismatch, no warning without an
expectation) and the ABC delegation completeness guard.

### 38. test_yaesu_fake_radio.py — pty Fake Radio and Optional Hamlib Peer (11 tests)

End-to-end CAT round trips against a real pty device path with a fake radio
on the other end (no mocks in the transport), plus an opt-in
cross-implementation check against Hamlib's `simftdx101` simulator. The
simulator test skips unless it is built and `socat` is installed:

```bash
cd ~/hamlib/Hamlib-4.7.2/simulators && make   # builds simftdx101 et al.
brew install socat                            # macOS; apt install socat on Linux
```

### 39. test_diag_yaesu.py — Field Diagnostic Helpers (7 tests)

Identity evaluation (match/mismatch/no expectation/silent), the two-switch
TX-check rule and the paste-ready report formatting.

### 40. test_yaesu_wiring.py — Registry, Baud and Factory Wiring (10 tests)

The four registry keys, factory construction, the FT-710 path staying
verified and untouched, and the model-aware baud table.

### 41. test_first_run.py — First-Launch Auto-Config (27 tests)

`needs_first_run`, password generation, serial-port detection (macOS and
Windows paths), radio probing, the baud<->model linkage applied on save, and
`update_env_file`. `EnvFileEncodingTests` covers the 2026-09-12 field bug: a
config saved by an ANSI/GBK editor must not kill the launcher.

### 42. test_linux_first_run.py — Raspberry Pi First-Boot Auto-Config (19 tests)

The Linux serial filter (no onboard UARTs), the first-run flow, and
`read_env_text` - the `/boot/firmware/mrrc.env` preseed travels on the SD card
and may be GBK/UTF-16 rather than UTF-8.

### 43. test_rpi_packaging.py — rpi64 Image Packaging (7 tests)

Stage layout, both systemd units (user, EnvironmentFile, oneshot guard), the
build/verify scripts, and `adopt_preseed()` converting a non-UTF-8 preseed.

### 44. test_macos_launcher.py — macOS Menu-Bar Launcher (24 tests)

HTTPS-by-default command construction, cert/key resolution (explicit pair,
bootstrap, `MRRC_SSL=off`, legacy `FT710_*` names), and the tolerant env
reader plus fatal-report path.

### 45. test_recorder.py — Recording Timeline and Index (31 tests)

`RecordingSession` (monotonic placement, 50 ms continuity tolerance, silence
gaps, per-source cursors), the 96-tap streaming 48k->16k decimator, file
naming/parsing, and the `recordings.json` index helpers.

### 46. test_civ_profiles.py — Icom Model Profiles (22 tests)

The profile registry (addresses, scope geometry, `verified` flags), profile
invariants, and IC-7300/MK2 fidelity: the data-driven profiles must reproduce
the previously hard-coded constants byte for byte.

### 47. test_diag_civ.py — Icom CI-V Field Diagnostic (10 tests)

Argument parsing, identity evaluation, scope statistics and report formatting
for `_diag_civ.py`.

### 48. test_unverified_tx_gate.py — Unverified-Model TX Gate (11 tests)

Registry-derived capabilities for the hardware-unverified Icom profiles, and
the transmit refusal that only `MRRC_ALLOW_UNVERIFIED_TX=1` lifts - a release
is always allowed.

### 49. test_model_mismatch.py — Identity Check (7 tests)

The read-only `19 00` / `ID;` identity comparison and the dirty-tracked
`model_mismatch` flag: a warning with the observed bytes, never an invented
verdict and never a blocked session.

### 50. test_server_first_run.py — Login Banner and Setup Status (4 tests)

The loopback-only auto-password banner and the `/api/setup` first-run status
payload.

### 51. test_server_setup.py — Connection Settings and Restart (12 tests)

Config-file path resolution, the dual-stack pre-bound socket, device listing,
the restart chain, and the baud<->model linkage written on every save.

### 52. test_release_artifacts.py — Release Completeness (30 tests)

The artifact registry rules (app/SDD version sources, ISS, both language cards,
guides, README, Quick Facts, **and the update manifest `latest.json`** — the one
file the installed app polls, which had no rule until 2026-11-13), diagram-copy
consistency, and the publish audit - offline rules plus the `--online`/`--deep` modes.

### 53. test_sdd_docs_consistency.py — SDD and Website Consistency (6 tests)

Generated SDD pages carry the current version, the hand-written landing pages
agree with the version history, and every architecture decision appears in the
AD index.

### 54. test_cq_player.py — One-Touch CQ Player (15 tests)

SDD coverage: AD-020, §9.2, §15

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CQAssetTests` | 9 | WAV parsing (mono/stereo, 8 kHz→48 kHz, bad rates), the 30 s length guard, corrupt/empty files, `status()` idle snapshot |
| `CQPlaybackTests` | 6 | Key→feed→drain→unkey lifecycle, refusal while already calling, refusal without an asset, immediate abort (no graceful drain), external unkey (watchdog/TUNE) → `aborted`/`unkeyed`, backpressure (nothing fed while the device queue is deep) |

### 55. test_cq_server.py — CQ Wiring and Frontend Contract (32 tests)

SDD coverage: AD-020, §9.2, §15, I6

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CqCommandTests` | 8 | TX gate first (message, no CAT write), start/abort routing, second start while calling, PTT/TUNE mutual exclusion, unavailable-asset error surface |
| `CqKeyingTests` | 3 | `_cq_key` claims ownership + starts TX audio, releases on device failure; `_cq_unkey` drains gracefully and zeroes meters |
| `CqUplinkExclusivityTests` | 4 | Mic frames dropped and counted while calling, passthrough otherwise, initiator-disconnect abort, bystander disconnect does not abort |
| `CqReleaseArbitrationTests` | 2 | Foreign / previous-keyer `ptt:false` (browser PTT watchdog) during a CQ call is refused with `ptt_keyed_by_other`, never unkeys the call |
| `CqStateTests` | 5 | `CQ_ASSET_PATH` default, `fullState.cq`, `_bind_cq_player()` wiring, broadcast no-op without clients, readiness logging in both states |
| `CqFrontendContractTests` | 6 | Button in the PTT footer before TUNE, `sendCommand('cq'`, `cqState` + `fullState` ingestion, four rendered states, gated-model disabling, CSS |
| `CqEndToEndTests` | 4 | Real player + real key/unkey callbacks + real bundled asset: full call (graceful stop, meters zeroed, `complete`), abort path without draining, bundled-asset usability |

### 56. test_listen_only.py — Listen-Only Role (31 tests)

SDD coverage: §9.2 (listen role), §5.3, I9

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ListenPasswordTests` | 3 | Empty `MRRC_LISTEN_PASSWORD` never matches, match/mismatch, constant-time source ratchet |
| `ListenLoginTests` | 7 | admin/listen role issuance, wrong password, unconfigured listen password rejects, identical passwords resolve to admin, logout clears both token sets |
| `ListenWsGateTests` | 7 | freq/mode/vfo_b allowed, memRecall allowed, 11 forbidden commands refused without touching CAT, legacy colon format gated, read-only messages pass, admin session unaffected |
| `ListenEndpointGateTests` | 8 | `/WSaudioTX` + `/WSatr1000` close 4003, RX/spectrum stay open, middleware 403 on API writes, reads + logout pass, `/listen` page served, `onlineUsers` broadcast + dead-client pruning, listen spectrum throttle gate |
| `ListenProxyContractTests` | 6 | Prefix-aware listen.js/listen.html (relative URLs, no root-absolute bypass), iOS ScriptProcessor audio fallback present, relative login page, deploy_listen_proxy.sh nginx block markers incl. load-bearing `^~` |

### 57. test_session_metrics.py — Remote-Session Metering (33 tests)

SDD coverage: AD-023, §12.4, hub AD-H12 / I-H1

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CountingTests` | 6 | sockets per role/kind, one session owning several sockets, session removal on last socket, double-close and never-opened-close tolerance |
| `PeakTests` | 5 | lifetime peaks survive disconnects, windowed peak forgets an old spike but keeps a recent one, never below current, operator peaks tracked separately |
| `ByteTests` | 5 | per-kind byte accumulation, non-positive ignored, report rate reproduces the measured 408 kbps spectrum cost, real elapsed time, report carries concurrency |
| `PrivacyTests` | 2 | no session identifier in snapshot/report, stable snapshot keys |
| `ValidationTests` | 2 | unknown role/kind rejected |
| `SourceGuardTests` | 7 | all five WS endpoints meter open+close, control endpoint meters both cleanup paths, both fan-out byte paths metered, REST endpoint present, report loop created/cancelled, env knobs in config, singleton built from the config window |
| `SpectrumProfileCountersTests` | 6 | per-tier frame+byte accumulation, an idle server invents no tier buckets, snapshot hands back copies, a zero-length frame still counts, an unknown tier name gets its own bucket (this module keeps zero app dependencies), an empty name is ignored |

### 58. test_ws_token_transport.py — Session-Token Transport (18 tests)

SDD coverage: AD-024, §10.2, hub AD-H07 / NFR-H020

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `BearerParsingTests` | 3 | scheme case-insensitivity + trimming, non-Bearer rejected, missing header |
| `ResolutionOrderTests` | 5 | header > cookie > query for requests and WS handshakes, empty result |
| `QueryDeprecationTests` | 2 | query token warns exactly once and names the cookie + migration header, header/cookie do not warn |
| `VerificationTests` | 3 | `_verify_auth` accepts all three transports, rejects unknown/empty, listen role recognised from a header |
| `SourceGuardTests` | 5 | only the resolver touches the query param, HTTP paths share it, no frontend token URLs, login guards kept, cache-bust covers changed assets |

### 59. test_tx_liveness.py — TX-Phase Liveness Gate (30 tests)

SDD coverage: §15.6, AD-007 (V2.63 amendment), hub AD-H06 / NFR-H006

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `ReleaseTests` | 5 | stale keying session unkeys, exactly one unkey write (no verify loop), TX meters zeroed, control clients told why, key owner cleared |
| `NoReleaseTests` | 7 | undeclared client never gated, single missing beat, stale listener cannot drop another's carrier, capable-but-unsent, no key owner, not transmitting, disabled by default |
| `DecisionTests` | 3 | comfortably within the threshold, past it, disabled threshold |
| `KeyUpRaceTests` | 3 | a key-up is not a stale session (2026-10-04: 7 releases 20–70 ms after a press), a session that goes silent after keying is still released, keying does not declare capability |
| `UplinkLivenessTests` | 5 | an uplink audio frame from the **keying** socket refreshes the clock (2026-11-19: 7 releases at key-up + 5 s while audio was flowing), a streaming session keeps the carrier across a watchdog tick, a second streaming socket cannot protect a dead keyer, streaming never declares capability, a session that stops streaming is still released |
| `SourceGuardTests` | 7 | `txhb` handled, disconnect forgets the session, task created only when enabled + cancelled, env default off, uplink audio refreshes the keyer only, frontend sends/stops (2 start / 4 stop call sites), cache-bust |

### 60. test_launcher_net.py — Launcher URL/Scheme Probe (13 tests)

SDD coverage: V2.66 ①

`launcher_net.py` is the module both launchers import. A launcher used to derive
the scheme from **its own** ability to produce a certificate while the server
derived TLS from **its own** ability to load one — two decisions, one socket. When
they disagreed the browser was opened on a port nobody was listening on and the
operator saw a black window in front of a healthy app.

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `AnswersTests` | 5 | any HTTP status counts as "listening" (200 / 401 / 404), a refused connection does not, TLS is implied by the URL scheme, and a child process that already exited stops the wait early |
| `FirstAnsweringTests` | 3 | the first answering URL wins, order is honoured, none answering yields `None` |
| `ServedUrlTests` | 3 | the preferred scheme is kept when it answers, the alternate is chosen when it does not, and neither answering falls back to the preferred (so the browser is still opened, with a warning) |
| `OtherSchemeTests` | 2 | `https`→`http` and `http`→`https`, host/port/path preserved |

### 61. test_server_startup_guards.py — Start-Up Guards: One Listener, Writable Paths, One Handler (25 tests)

SDD coverage: V2.66 ②③④⑤

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `BindExclusionTests` | 3 | Windows asks for `SO_EXCLUSIVEADDRUSE` — **not** `SO_REUSEADDR`, which there lets a second process bind a port already *listening*; POSIX keeps `SO_REUSEADDR` so a restart can rebind through TIME_WAIT; `IPV6_V6ONLY=0` still lets the launcher's `127.0.0.1` reach the `::` listener |
| `ExplicitHostBindTests` | 8 | every host is bound through the guard, not only the wildcard: explicit IPv4 binds that address, an explicit IPv6 stays `V6ONLY=1`, the wildcard keeps dual stack, contention is retried then reported, a permission error is **not** retried as contention, and an AST guard that `main()` holds no `uvicorn.run()` call (a substring guard reports a healthy tree as broken, because the module's own docstrings quote `uvicorn.run(host=…)` when explaining the defect) |
| `PortContentionTests` | 4 | `EADDRINUSE` recognised on Windows (10048) and POSIX, retried with a fresh socket per attempt then raised naming the port and the other instance, non-contention errors propagate, the hint names cause and cure |
| `WritableRuntimeDirTests` | 7 | a read-only install dir falls back to the per-user dir; a source checkout keeps its files next to the code; `recordings.json` and the config/password file follow the writable dir; and — the measured macOS defect — a **frozen** build never keeps writable state next to its own code even when it is writable, without consulting `os.access` at all (one file inside `Contents/MacOS/recordings/` breaks the code signature) |
| `DuplicateLogLineTests` | 3 | the rotating handler is attached once per file (a second `_setup_file_logging()` must not write every line twice), a relocated `LOG_DIR` still gets its own handler, `_already_logging_to()` matches by resolved path and ignores stream handlers |

### 62. test_undefined_app_module_names.py — App Modules Used but Never Imported (9 tests)

SDD coverage: V2.64 ①, V2.65 ②④, V2.66 ⑥

The same defect class shipped twice: `server.py` drove Cloud Hub onboarding
through `cloud_hub` (v1.24.1) and the certificate through `ssl_bootstrap`
(v1.24.5) without importing either — and in both cases the module **was** in the
bundle, so every structural check passed while the packaged app raised `NameError`
at runtime, swallowed by a broad `except`.

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `GuardSelfTests` | 7 | the checker is proven against real history: the v1.24.5 `server.py` (commit 9f03868) reports `ssl_bootstrap`, HEAD reports nothing, the v1.24.1 shape reports `cloud_hub`; and `from X import Y`, `import X as Y`, parameters, locals and class attributes all count as bound (no false positives) |
| `AppCodeGuardTests` | 2 | every root module and everything under `windows/`, `macos/`, `backends/` is clean |

Deliberately stdlib AST rather than `pyflakes`/`ruff`: `requirements-build.txt`
carries PyInstaller alone, and adding a linter mid-release would force the build VM
to reinstall its venv.

### 63. test_skill_docs_consistency.py — Skill Document Consistency (7 tests)

Guards `.agents/skills/**/SKILL.md`, which the release harness lists as
"review by hand" — so nothing else checks it.

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `FrontmatterTests` | 1 | `name:` equals the directory name (or the loader cannot resolve it) and `description:` is long enough to actually trigger |
| `NumberingTests` | 2 | no item hidden behind a single leading space (markdown restarts an indented list at 1), and every numbered list runs from 1 without gaps |
| `ReferenceTests` | 2 | `(see gotcha N)` / `陷阱 N` self-references and `<skill> gotcha N` cross-references from `docs/`, `SDD/` and `CHANGELOG.md` all resolve |
| `StructureTests` | 2 | code fences balanced; the three release-pipeline skills still exist |

Both failure modes are real: a mid-list insertion shifted `macos-installer gotcha
10` — quoted by two plan documents — onto the wrong entry, and four
`windows-installer` items written with one leading space were unreachable by
number while three of them were referenced from the Common Mistakes table.

### 64. test_ft8_packaging.py — FT8 Packaging Across the Four Platforms (18 tests)

The FT8 work mode is Python plus one native library, and the library is the only
part of this product that has to be built per target — which makes the packaging
the place where the feature silently disappears: a green tree and an installer
that answers "library missing" at the first mode switch. Each class pins one
platform's wiring, and the macOS helper's closure logic gets real unit tests.

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `LinuxImageToolchainTests` | 6 | both image lines install the DSP toolchain, build it during the build, refuse to ship without the `.so`, and rebuild on update without letting a missing compiler abort an SSB update |
| `MacPackagingTests` | 2 | `build.sh` builds the dylib, bundles its dependency closure and stops when the build produced nothing |
| `MacBundleHelperTests` | 5 | `otool -L` parsing, what counts as a system library, the transitive closure walk, missing-dependency and outside-the-bundle errors |
| `WindowsPackagingTests` | 2 | the MinGW build step and the walked (not hard-coded) runtime DLL closure |
| `PyInstallerSpecTests` | 2 | the native library is staged at the app root and `ft8`/`scipy`/`soxr` are named as hidden imports |

### 65. test_static_cache_headers.py — 静态资源缓存契约 (16 tests)

SDD coverage: §3.3 of `docs/superpowers/specs/2026-10-17-static-asset-delivery-design.md`
（hub 侧的对偶在 `../mrrc_hub/deploy/nginx/`）

实例此前只发 `ETag`/`Last-Modified`、不实现条件 GET —— 实测带 `If-None-Match` 仍返回
200 与完整 534 KB，于是每次重新加载都等于重新穿一遍隧道。这些断言钉住三件事：
文档类 `no-cache`、其余静态件 `public, max-age=3600`（刻意不写 `immutable`：`?v=` 是
手工 bump 的）、条件请求回 304、有扩展名的缺失路径回 404（`/favicon.png` 曾经拿到
40 KB 的 `index.html` 被浏览器当图标收下）。

| Class | Tests | Covers |
| ------- | ------- | -------- |
| `CacheControlTests` | 4 | 文档/入口脚本 `no-cache`；静态件 1 小时；判定按扩展名（不依赖文件存在）；不出现 `immutable` |
| `ConditionalRequestTests` | 6 | `If-None-Match` 命中 → 304 且无 body；陈旧 ETag → 200；`W/` 弱校验也命中；`If-Modified-Since` ≥ mtime → 304；坏日期忽略；`If-None-Match` 优先于 `If-Modified-Since` |
| `MissingAssetTests` | 3 | 有扩展名的缺失路径 → 404；无扩展名仍回落 `index.html` 且带 `no-cache`；路径穿越先于回落规则被拒 |
| `AuthOrderTests` | 1 | 不带令牌取静态件仍是跳登录页（缓存头没有改变鉴权顺序） |
| `PageRouteTests` | 2 | `/listen` 与 `/settings` 不经 `serve_static`，各自也要发 `no-cache`；`/setup` 必须保持 `no-store`（它会显示自动生成的口令横幅） |

### 66. test_nano_analysis.py — S11 分析层（14 tests）

SDD coverage: AD-030, spec `2026-10-18-nano-vna-design.md` §4.5

NanoVNA 只给出复数 S11，页面上每个数都是派生的：SWR、阻抗、谐振、导出。
纯函数，无设备、无 I/O。钉住的是**量程与判据**而不是实现：`|Γ|→1` 封顶 99.9
（开路不是无穷大，是"超出量程"）、Γ=0.5 → SWR 3.0、Z0=50 换算；谐振必须是一片
**连续平台**的中心（两侧各一个点不算），而**孤立一个 1.00 标为 `suspect` 而不是
谐振** —— 这条判据来自 `antenna-sweep` 现场付过学费的掉读规则；CSV/s1p 两种导出
的头部与数值格式；点数不同的两条曲线对比按较细栅格插值。

### 67. test_nano_vna.py — scan_bin 协议与设备对象（28 tests）

SDD coverage: AD-030, spec §1.2 / §4.1–4.3 / §4.8

往返用的是**真机 1.2.14 抓到的字节**（`info` 正文、`scan_bin` 头 `87 00 91 01`
= mask 0x87 / 401 点），不是照文档编的。三类断言：**帧长自校验**（截断、多余字节、
两种提示符位置都要么整帧接受、要么整帧拒绝 —— 半截数据会画出一条看起来正常的假
曲线）；**端口发现**（`MRRC_NANO_PORT` 优先、`by-id` 的 ChibiOS 先于 `/dev/ttyACM*`、
**CAT 口永不入选**）；**设备对象**（`version` 验身份、帧坏重试一次后仍坏就抛、
还原失败只记日志不影响数据、设置白名单里 `tcxo` 永远进不去）。

### 68. test_server_nano_routes.py — `/Nano` 的路由与四道守卫（21 tests）

SDD coverage: AD-030, spec §4.6 / §4.7

守卫**顺序**是被断言的东西：开关/角色 → 发射中 → 繁忙 → 参数。顺序错了会让
"电台在发射"被 400 掩盖，而那正是最危险的输入路径。另有：`listen`/`sdr` 会话 403
（页面与接口各一次）、`save_cal` 必须输入 `SAVE`、存盘/列表/读取/CSV/s1p/删除的
往返、扫描文件 id 的路径穿越拒绝，以及**前缀安全**（`nano.js` 里没有以 `/` 开头的
接口字面量，页面不加载 `ft710_main.js`/`ft710_ui.js`）。

### 69. test_nano_flash.py — 固件升级的状态机（27 tests）

SDD coverage: AD-030, spec §4.10

升级是**唯一能把设备弄到"回不来"的操作**，所以这里钉的都是失败路径：变体挑选（六个
变体各对应一个资产，`.hex`/`.dfu` 不是 `dfu-util -D` 的候选）、SHA-256 不符时**删掉
半截文件**而不是留在磁盘上等下一次误用、上游没给 digest 就拒绝刷（没有依据不写设备）、
`0483:df11` 的 sysfs 等待（`lsusb` 要装 usbutils，sysfs 永远在）、`dfu-util` 的 argv 与
"没装"这个失败。状态机里最重要的三条：**刷后版本不对就是 failure，不是 success**；设备
没进 DFU 时**不去跑 dfu-util**；自检崩了不能让一次成功的升级变成失败（建议值只记录）。
`test_server_nano_routes` 另有 7 项守 U3 的四道门：默认上锁、确认字必须真的是 `FLASH`、
发射中拒、已有任务在跑拒。

## Test Coverage by SDD Requirement

| SDD Section | Test Module(s) | Status |
| ------------- | --------------- | -------- |
| AD-001 FastAPI/Uvicorn | test_server_scope_init | 2 tests |
| AD-002 Direct Serial CAT | test_cat_controller | 33 tests |
| AD-003 Dirty-Field Broadcasting | test_radio_state, test_server_ws_protocol | 46+ tests |
| AD-004 Dual-Codec Audio | test_audio | 139 tests |
| AD-038 PCM16 audio profile | test_audio_profile, test_audio_resample, test_pcm16_backends, test_backend_tx_session_contract | 76 tests |
| AD-005 scope_pipe Subprocess | test_scope_frame, test_scope_runtime_config, test_server_scope_init, test_scope_pipe_restart, test_scope_pipe_tx | 29 tests |
| AD-006 Dual-Mode Spectrum | test_scope_frame, test_scope_handler_fallback | 8 tests |
| AD-007 PTT Safety | test_server_ws_protocol (PTTSafetyLogicTests) | 10 tests |
| AD-008 PyAudio Detection | test_audio (AudioDeviceDetectionTests + USBCodecDeviceSelectionTests + CustomNameHintsTests) | 19 tests |
| AD-009 7-Task Polling | test_poll_scheduler | 19 tests |
| AD-010 Memory Channels | test_server_ws_protocol (mem messages), test_memory_recall | 6 tests |
| AD-023 Remote-Session Metering | test_session_metrics | 27 tests |
| AD-024 Session-token transport | test_ws_token_transport | 18 tests |
| AD-025 Spectrum bandwidth tiers | test_spectrum_profile, test_spectrum_profile_server, test_spectrum_profile_docs | 72 tests |
| §15.6 TX-phase liveness gate | test_tx_liveness | 30 tests |
| §7.2 RadioState Entity | test_radio_state | 46 tests |
| §7.2 Config Tables | test_config, test_config_ic7300 | 50 tests |
| §9.2 WS Protocol | test_server_ws_protocol (WSMessageFormatTests) | 11 tests |
| §9.6 Polling (incl. stale-read guard) | test_poll_scheduler, test_server_ws_protocol | 17+ tests |
| §9.8 ATR1000 Tuner Linkage | test_atr1000_tuner, test_atr1000_client, test_atr1000_server | 169 tests |
| §12.2 Power Scripts / Guards | test_power_switch, test_ft710_power | 15 tests |
| §15 PTT Safety | test_server_ws_protocol (PTTSafetyLogicTests) | 10 tests |
| NFR-020–023 Auth/Security | test_server_ws_protocol (WSAuthTests), test_ssl_bootstrap | 10 tests |
| NFR-051 Doc-sync / SDD-Guardian harness | test_sdd_harness | 39 tests |
| NFR-060–065 Audio Quality | test_audio | 98 tests |
| AD-016 Pluggable Backends (FT-710 + IC-7300) | test_backend_factory, test_config_ic7300, test_civ_codec, test_civ_controller, test_civ_scope, test_ic7300_runtime_reliability | 143 tests |
| V2.10 HTTPS Bootstrap | test_ssl_bootstrap, test_windows_launcher (SSL) | 13 tests |
| AD-017 Server-Side QSO Recording | test_recorder, test_recorder_api | 66 tests |
| AD-020 One-Touch CQ Key | test_cq_player, test_cq_server | 47 tests |
| AD-018 Yaesu SDR Family (FTDX10 / FTDX101D / FTDX101MP / FTX-1F) | test_yaesu_profiles, test_yaesu_cat_core, test_yaesu_backend, test_yaesu_wiring, test_yaesu_fake_radio, test_diag_yaesu | 134 tests |
| Preview Icom models + TX gate | test_civ_profiles, test_unverified_tx_gate, test_model_mismatch | 40 tests |
| Listen-only role (/listen, §9.2) | test_listen_only | 31 tests |
| Release engineering (registry, completeness, downloads prune) | test_release_artifacts, test_sdd_docs_consistency, test_release_prune | 49 tests |
| V2.66 Launcher opens the scheme that answers | test_launcher_net, test_windows_launcher, test_macos_launcher | 13+ tests |
| V2.66 Start-up guards (exclusive bind, writable dirs, one log handler) | test_server_startup_guards | 25 tests |
| V2.64/V2.65 Missing-import guard (app module used, never bound) | test_undefined_app_module_names | 9 tests |
| NFR-051 Doc-sync — skill documents | test_skill_docs_consistency | 7 tests |

## Running Specific Tests

```bash
# All tests
python -m unittest discover -s tests -v

# Single module
python -m unittest tests.test_radio_state -v

# Single test class
python -m unittest tests.test_radio_state.RadioStateFieldMutationTests -v

# Single test method
python -m unittest tests.test_config.ModeTableTests.test_bidirectional_mode_mapping -v
```

## Design Principles

1. **No hardware required**: All tests use mocked serial, no FT-710, no USB audio, no SPI.
2. **Fast execution**: ~1612 tests in ~32s — can run on every commit.
3. **Coverage by SDD**: Each test references the SDD requirement it validates.
4. **Isolation**: Each test is self-contained; no shared mutable state.
5. **Readable failures**: Assertion messages clearly state expected vs actual.

### 本轮新增（Cloud Hub 前置能力，2026-09-30）

| 测试 | 覆盖 |
| ------ | ------ |
| `test_path_prefix.py` | 路径前缀：文档资源相对化、`sw.js` 预缓存保持绝对、内联 API/WS 前缀化、**TX 编码 Worker 不逃逸前缀** |
| `test_ws_token_transport.py` | 令牌经 cookie / Bearer / WS 握手头到达；query 形式触发弃用告警 |
| `test_session_metrics.py` | `/api/session_metrics` 的聚合与并发计数 |
| `test_tx_liveness.py` | PTT 活性闸门：默认关闭、心跳超时释放、复用 key-owner 仲裁 |

### 本轮新增（v1.25.0 的四处守卫，2026-10-03）

| 测试 | 覆盖 |
| ------ | ------ |
| `test_first_run_probe.py` | 首次运行的串口探测不可能卡死：探测传 `write_timeout`、吞掉写入的口被跳过、AMT/PCI 口不进候选、真实描述算作电台口（含一个"按名字排序会跑到电台前面"的判别用例）、**口令在探测前落盘**、探测前先出声 |
| `test_listen_default.py` | Windows 随包模板与启动器兜底都必须绑所有接口，且两者一致（曾经只有它写 `127.0.0.1`） |
| `test_ui_api_base.py` | `basePath()` 对裸路由（`/login`、`/login/api/…`）解析为根 —— 否则 API 打到 SPA 回退拿到 HTML。**用 node 执行真函数**，不测转写 |
| `test_static_cache_busting.py` | `index.html` 的 `?v=` 与 `sw.js` 预缓存清单必须逐项一致（SW 只在自己字节变化时重装，键不动就永远发不出新文件） |
| `test_install_sh_url.py` | macOS 源码安装脚本交给用户的 URL 必须是 `https://` —— 它写 `MRRC_WEB_HOST=0.0.0.0` 且从不关 TLS，却一直打印 `http://localhost:8888`（v1.24.5 黑屏的缩影）；顺带守住"别哪天偷偷关掉 TLS 让这句承诺反过来变错" |
| `test_website_links.py` | 站点内链必须落到真锚点（曾 6 条指向指南里不存在的小节、1 条指向被生成器丢掉的 h1 锚点）；且**生成的 guide 页不得比源文档旧**（`build_guide.py` 是唯一写者，改文档不重建就是站点在描述旧行为）；顺带禁止任何页给出服务答不了的明文本地 URL；以及**不得用相对路径链接 `.md`** —— `docs/**` 不进 DocumentRoot，pandoc 原样搬过去的 `href="X.md"` 是 404（2026-10-28 新增，当场在公开的 SDD 概览页查出 15 条章节死链，生成器改为把同目录 `.md` 改指向 `.html`） |
| `test_power_acceptance.py` | **现场验收的判据必须能在没有电台的机器上测**：V1–V7（`tools/power/power_acceptance.py`）里唯一只有真机能测的是「`PS1;` 到底能不能唤醒」与「唤不醒时应用会不会承认」，而它决定「重开电台」这一项是否发布。测试把服务器真实广播的帧形状喂给纯判据（含反向用例：永不醒来的唤醒、取消后又上电、本该被拒的 listen 会话），并断言报告里同时有结论表与原始帧 |
| `test_tls_trust_store.py` | **出站 HTTPS 必须能在「没有构建机 OpenSSL 默认路径」的机器上验通**（2026-10-04 现场：macOS 包的信任库为空 ⇒ portal 接入 / 诊断包上传 / 更新检查全报 `CERTIFICATE_VERIFY_FAILED`）。测试真的复刻空信任库，断言 `net_tls` 仍能重建（包内 `vendor/ca` → 系统 bundle）、包本身是真 CA 文件、并发告警，以及 **AST 守卫：任何直接 `urlopen` 必须带 `context=`**（否则下一个调用点会原样复发）；2026-10-16 增补：**受污染的本机库不得影响我们的判定** —— 合成 PKI（同名同密钥的过期中间证书）配**真握手**，受污染库那一侧必须真的以 `expired` 失败（反向对照），`net_tls` 构造的上下文必须成功，并断言结果里的根数等于我们 bundle 的条数 |

### 本轮新增（W103D 盒子镜像的两处守卫，2026-10-06）

无需硬件，也不需要 Docker——它们只读仓库文件与一份纯函数。

| 测试 | 覆盖 |
| ------ | ------ |
| `test_box_profiles.py` | 11 份 radio profile 与 `known_models()` **双向相等**（多一个少一个都红）；每份的 `MRRC_RADIO_MODEL` 等于文件名；只含白名单键（波特率/串口/声卡都不该写第二遍）；**任何 profile 不得出现 `MRRC_ALLOW_UNVERIFIED_TX=1`**，且 8 个未验证机型必须显式写 `=0`（AD-019 / NFR-067——镜像的首次连接若能在未经测量的表上按下发射键，就是这条要防的事）；硬编码的那 8 个集合与后端 profile 注册表**交叉校验**（防止列表漂移）；**三处 rsync 排除清单逐字一致**（Pi 构建器 / box overlay / `mrrc_update.sh`，并点名漂移的那一处）；FTDI 库是 `e_machine=183` 的 AArch64 ELF 且 `libftd2xx.so` 是指向它的符号链接（取错 `build-*` 目录会得到一个名字对、其他检查全过、只在真机上失败的库）；MT7663S N9 固件钉版（SHA `223f73f1…` 的出厂 2021 版，linux-firmware 的 2020 版在真机上渐进式挂死）且 overlay 必须安装+校验+dpkg-divert 三件套齐全 |
| `test_mrrc_radio.py` | `plan()` 是纯函数（无磁盘写、无重启），因此可测的是它到底会写什么：显式 `--port` 被写入；**换机型且未给端口时清空 `MRRC_SERIAL_PORT`**（FT-710 是 ttyUSB0/1、IC-7300 是 ttyACM0，留旧值 = 无报错的死链路）；同机型未给端口不动端口；**TX 门禁由 profile 重新断言而非继承**（从不该从上一个开着门禁的机型漏到下一个）；未知机型 `ValueError`、缺 profile `FileNotFoundError`；写入保留不属于它的键（口令、证书、Cloud Hub 状态）；留下 `.env.bak`；`--dry-run` 一个字节也不写 |

### 本轮新增（首次真构建拓到的缺陷守卫，2026-10-07）

镜像此前**从未真跑过**，一次真构建拓出九个缺陷（详见 `docs/w103d_pack.md`）。每条都配了守卫——它们共同的形态是
“静态阅读完全看不出错”，所以断言的是**性质**而不是那一个实例。

| 测试 | 覆盖 |
| ------ | ------ |
| `test_install_sh_vars.py` | `set -euo pipefail` 下**每个被展开的变量都必须有值**。拓到两个真 bug：`INSTALL_DEV` 只在 `--dev` 分支被赋值（任何不带 `--dev` 的 `./install.sh` 都在 STEP 4b 硬挂）、`USER` 是登录 shell 变量而 chroot 里没有（STEP 9 写 systemd 单时硬挂）。扫描器先剔除安全形式（`${VAR:-…}` 与 `\$VAR`），再断言剩下的要么被赋值、要么是 bash 自带或环境必备；旗标默认值单独再查一遗（`--flag` 分支与全局默认区隔了几百行，单看哪边都不像错）。**两个 bug 都影响所有平台的**手动安装**，不只是盒子。 |
| `test_box_profiles.py::BoxBuildIntegrityTests` | 构建完整性六条：chroot 里用到的路径必须 bind 进 chroot（否则报一个“明明存在却 no such file”的错）；chroot 必须有可用的 resolver（rootfs 的 `resolv.conf` 是指向没跑 systemd-resolved 的悬空链接）；**建 venv 的前置包必须先于 `install.sh` 安装**（它第 2 步建 venv、第 3 步才装系统包，ensurepip 缺失就 FATAL，apt 根本没机会跑）；`libopus0` 必须被装上（缺了不会构建失败，只会让盒子**静默退回 PCM**）；镜像要带 `version.txt`（诊断包 manifest 与升级通道都要读）；产物名带 CHANGELOG 版本（`version.txt` 是构建产物，`cat` 仓库里的只会拿到 fallback）；镜像源只能改写 Debian 的两个条目、**不得碰 armbian 源**；`packaging/box/*.sh` 必须可执行（`box-overlay.sh` 曾以 0644 提交，报错是误导性的 `bad interpreter`） |

### 本轮新增（主机选型打分器，2026-10-06）

| 测试 | 覆盖 |
| ------ | ------ |
| `test_host_score.py` | `dev_tools/host_score.py`（零依赖主机打分器）的分档边界；**工作负载的保真度**（两行 850 宽的水落、4096 字节帧、30/10 的每秒速率、`bands` 必须是对象数组而不是拍平的列表——形状错了会静默测成另一个负载）；参考机标定值确实存在且分项和等于总值（未标定的副本会用十足信心报错数）；工作负载真的能跑且很快；`--json` 输出可解析。**不需要硬件，也不需要 numpy**（缺 numpy 是少一行而不是失败） |

### 本轮新增（频谱带宽档位 AD-025，2026-10-07）

无需硬件，也不需要把服务端跑起来——三个模块分别测纯函数、服务端接线与文档真伪。

| 测试 | 覆盖 |
| ------ | ------ |
| `test_spectrum_profile.py` | 17 项：档位表的两个正交因子（形状 × 分频）与每档 payload kbps（**助手必须含 divider**，否则 `mid` 看着像 1/2 而不是 1/4）；`frame_due(tick, 3)` 复现既有 listener 闸门的 `[3,6,9]`；短帧是全帧的**前缀切片**（同版本字节、同 wf1，因此 `scope_handler` 与 11 个 backend 一行未改）；非 1701 B 的怪帧只产出 `full` 变体，且 `variant_for` 退回全帧而**绝不返回 `None`**——静默丢帧正是本特性要避免的故障模式；caps 白名单只收 `high`/`mid`/`low`（服务端内部的 `listen` 档客户端点不到），并对垃圾输入永不抛异常（文本帧过去是被丢弃的保活，把它改坏就是改坏兼容性） |
| `test_spectrum_profile_server.py` | 40 项：**未声明能力的 socket 永远只拿 1701 B**（兼容闸门 D-3，按线上字节陈述而不是按意图）；listener 角色默认仍是 ÷3 全帧（`test_listen_only.py:391` 那条守卫未改一字即绿）；显式 caps 覆盖角色默认；12 个 tick 上 high/mid/low = 12/6/3 帧、帧长各为 1701/851/851；计量按**实发字节**；死 socket 报给调用方剔除而其余客户端照发；**回退路径同样受分频**（30 tick 上 `low` 拿 7 帧）；`_spectrum_fanout` 的计量**在发送 `try` 之外**——否则计数器里的 `AttributeError` 会被 `except Exception` 洗成"客户端走了"，把健康 socket 静默踢出 `spectrum_clients`（本次自查出来的隐患，已钉住）；handler 保留 `_scope_producer.start()/stop()`、`metrics.close` 与 catch-all `except`（`test_server_ws_protocol.py:334` 按标记切源码块做守卫）；`_CapsWS` **真调 `ws_spectrum`** 跑完整路径：观测到 `high→mid` 的档位切换、listener 默认 `listen` 档、listener 可降档、未知档位名被忽略、未认证 `4001` 先于任何档位状态、断开后按 socket 的状态清空；遥测行含 `payload≈` 与分档帧数，且保留 `uplink spectrum` 这个既有 grep 锚点；前端契约（`onopen` 发 caps、cookie 持久化、切换即时生效、三档选项且不含 `listen`、缓存版本 40/34/v47 全部重钉、listen 页本阶段不动） |
| `test_sdr_dsp.py` | 7 项：**原生信道化 + 解调**（`sdr_dsp.c`，无硬件）——AM 的目标音必须出现在正确频率上且输出非静音；**抗混叠**用 47 kHz 的强干扰（50 倍抽取后正好折回 1 kHz）；**USB 边带抑制**（+1 kHz 通过、−1 kHz 至少低 40 dB，钉住第二级必须是单边复数滤波而不是对称低通）；NFM 鉴频用连续流（每块重复同一段 2 ms 信号会在块长倒数处造出假谱线，这正是 750 Hz 被测成 500 Hz 的原因）；WFM 走第三条管线（先在中间速率鉴频、再抽音频，200 kHz 信道装不进 96 kHz 中间速率）；非法参数（模式越界 / 带宽 0 / 带宽 ≥ 输出率 / 通道越界）一律返回 −1 而不是崩。文件首次运行时用 `cc -shared` 把 C 源编到临时目录再 ctypes 加载，没有编译器就整体 skip |
| `test_sdr_packaging.py` | 6 项：服务层必须装齐六件（两个本项目 .so、厂商库、守护进程、udev、blacklist）；`MRRC_SDR=off` 时那一支里**一个都不出现**；厂商 API 走 `vendor/sdrplay/`（构建期不下载）；fetch 脚本钉了 SHA-256 与 `--check`；`mrrc_update.sh` 只重建两个 .so、**不碰**厂商栈（升级不能给一台没 SDR 的盒子偷偷装 root 守护进程） |
| `test_sdr_frontend.py` | 8 项：SDR 页面的契约——16 个控件 id 必须存在；复用既有音频栈（`opus_wasm.js` + `opus_codec.js` + `rx_worklet_processor.js`，`new OpusDecoder(48000, 1)`）；**不加载** `ft710_main.js`/`ft710_ui.js`（受保护文件）；说的是文档里那五个事件与两种二进制帧；**URL 里没有 `token=`**；所有资源相对路径（页面可能挂在 `/mrrc_modern/<call>/sdr`）；没有大段内联脚本；viewport + safe-area（移动优先） |
| `test_server_sdr.py` | 14 项：**SDR 入口的接线段**——没有 `MRRC_SDR_PASSWORD` 或 `MRRC_SDR=off` 时整条入口不存在（页面 404）、口令错不下发 cookie、登录只发 `mrrc_sdr` 且该 token **不进 `_auth_tokens`**（拿着它也开不了电台控制面）、没有 cookie 时页面给的是它自己的登录表单、电台 token 连 `/WSsdr` 被 4001 拒、sdr token 收到 `hello`、超并发是 4003 + 原因而不是静默挂断、二进制帧的布局（`0x01` 频谱 / `0x02` 音频带 rms 字节）。SDR 会话能取它自己页面的四个资源、匿名与电台 token **不能**（现场：中间件先于 serve_static 运行，只改后者时页面 200 而 sdr.js 302）；**令牌存储必须指向临时文件**（`_AUTH_TOKENS_FILE`），否则这个文件的登录会写进真实的 `data/auth-tokens.json`，让下一个跑持久化断言的用例红 —— 第一版就是这么红的 |
| `test_sdr_hub.py` | 18 项：**调谐仲裁与解调池的纯逻辑**（FakeClock/FakePipe，无 sleep、无硬件）——首个 tune 成功、别人在 30 s 内被拒且倒计时正确、持有者可连续改、持有者断开立刻释放；改中心频率后**绝对频率不变**（offset 重算）且越界被钳到窗边；同一 (offset,mode,bw) 复用同一路解调器且只向 pipe 下发一次 set_channel、最后一个订阅者走了才拆；带宽不同就算不同解调器；通道满抛 `SdrChannelFull`（**拒该请求而不是踢人**）；客户端上限抛 `SdrCapacityError`、断线让出席位；12→13 人时频谱自动从 1024 降到 512 bin；频谱广播到所有人、音频只到该通道的订阅者、静噪按 rms 过滤；状态帧带快照 |
| `test_sdr_pipe.py` | 9 项：**进程边界**——离线模式跑完整条链路（IQ 文件 → 状态/频谱/音频帧，`--channels` 为空时不出音频）；频谱恒为 1024 bin 且不是全零；分帧器四种帧的往返、**逐字节喂入**（网络/管道会任意切片）、未知标签重对齐（丢一个字节后**同一轮**继续解析，而不是等下一次 feed —— 第一版就是那样，坏字节后的好帧要等到下一个数据块才出来）；**A1 帧布局的回归**（真机抓到的：seq 曾被按 u8 打包，序号过 255 就 struct.error、整条 pipe 退出、接收机变不可用）——现在钉住 seq=65000 往返、level 钳位、以及服务端 WS 帧用的是同一套 `<BHBH` |
| `test_sdr_dsp_binding.py` | 5 项：ctypes 绑定——库定位（`MRRC_SDR_DSP_LIB` 优先，缺失时 `locate()` 返回 None 而不是抛异常，桌面版 `MRRC_SDR=off` 走这条路）；`process()` 返回每通道 PCM 与 RMS，块长稳定在 48 kHz/2 ms；非法带宽被拒；非整数抽取率的构造直接抛 ValueError |
| `test_spectrum_profile_docs.py` | 15 项：**把"文档说的是真的"变成断言**——NFR-003 不得再把回退态当常态（`~30fps ≈ 51KB/s`）、也不得保留从未为真的 `~851 bytes/frame fallback`；§9.2.4 必须写明 v1=851 B **从未上线**、caps 协商、以及全帧**不得改标 `0x02`** 的理由（iOS `guard version == 0x01`）；分频是比例而非绝对速率（`~10 Hz` 只在回退态成立，任何提及必须同行带 `fallback` 条件；`14-version-history.md` 作为不可变日志豁免）；AD-025 记下两轴的实测依据（`permessage-deflate` 3.9× / OkHttp 不提供该扩展）；AD-023 的 408 kbps 与 86% **就地加注而不删原文**（删掉等于掩盖当时的容量决策是从什么数字做出的）；`spectrum_profile` 进 PyInstaller `hiddenimports`（v1.24.0 漏 `cloud_hub` 的前车之鉴）；`AGENTS.md` 与 `PROJECT_MAP.md` 不再引用并不存在的 `tests/test_ws_protocol.py`；`setOpusBitrate` 的每处提及都必须在邻近行标明未实现（它只存在于注释与文档里）；`tests/README.md` 的总数与 `discover` 的实际输出一致 |

### 本轮新增（W103D 的 nmcli 适配层，2026-10-08）

- **`test_net_wifi.py`** — nmcli 适配层的 STA 半边。`-t` 输出的转义解析（SSID 里
  带 `:`，naive 的 split 会把后面每一列挪错位）、`scan_wifi` 的去重与按信号强度排序、
  连网时 PSK 在 argv 里恰好出现一次、`scrub()` 对错误文本里的口令做无条件剔除。

### `test_setup_retired.py`

Setup 热点方案的退役守卫。热点在 2026-10-11 的真机验证里失败（板子的
MT7663S 起得来 AP 但不发 beacon），引导改走 LAN 网页，本文件钉住旧词汇不再
回来：`server.py` 不得出现 `setup_ap` / `hotspot` / `wizard` / `SETUP_GATE_PATHS`
/ `/api/manage`，`net_wifi.py` 不得出现 `start_hotspot` / `ApState` / `has_uplink`
/ `ap_settings`，`box-overlay.sh` 与 `verify.sh` 不得出现 `mrrc-setup-ap`。名单随每个
退役 task 增长，`GONE` 列表里的文件必须确实不存在。

### 本轮新增（box_ops 只读半边，2026-10-11）

- **`test_box_ops_reports.py`** — `box_ops.py` 的只读半边（网络体检 / Wi-Fi 列表 /
  系统状态 / 盒子身份 / 安全字段 / helper 可达性），`/setup` 与 `/settings` 两个页面
  共用。三条容易看漏的性质各钉一条：**locale 无关的布尔解析**（nmcli 在 C locale 印
  `yes`/`no`、中文 locale 印 `是`/`否`，盒子的 locale 不归我们钉，parser 只认 `yes`
  就把用户自己的 autoconnect 开关显示成关）；**Starlette 的 IPv4-mapped 客户端地址**
  （`::ffff:192.168.16.50` 与 `192.168.16.50` 是同一个客户端，判成"不在我的子网"就会
  对恰好为它开的那扇窗关门）；以及 **spec R-6 的降级契约**（本模块被冻进 Windows /
  macOS 桌面版，那里没有 nmcli、没有 helper，每个函数必须返回空/中性值而非抛异常，
  否则就是请求处理器里的 500）。`local_subnets` 拿不到地址即空集（引导窗口因此关闭，
  而非报错），`client_in_local_subnet` 只认 v4 且拒绝空/非法/链路本地地址，
  `safety_report` 三个字段全 read-only 且每条自带后果说明，`helper_available` 只是
  一次路径检查（只允许错在"说没有"这一侧）。`box-overlay.sh` 与 `test_image_imports.py`
  同步加回 `box_ops` 的可导入性断言（根目录模块，无 nmcli 也必须能 import）。

### 本轮新增（box_ops 的 helper 客户端，2026-10-11）

- **`test_box_ops_helper_client.py`** — `box_ops.py` 的 helper 客户端（`/setup` 与
  `/settings` 唯一一条「请 root 做事」的通道：改名 / 设时区 / 重启 / 重载 avahi，
  外加引导页的口令规则）。两条契约各钉一组用例：**永不抛异常**——socket 缺失 /
  连接被拒 / 权限不足 / 回包不可解析（含 `[]`、`"x"`、`null` 这类合法 JSON 但不是
  对象的值）一律落成 `{"ok": false, "error": …}`，而不是请求处理器里的 500；
  **从不拼接命令行**——请求始终是 `{"verb", "args"}` 一个 JSON 对象，`args` 是
  argv 形状的列表。hostname 与时区在发出去之前先本地校验（被拒的值一个字节也不上
  socket，页面因此报自己的文案），口令下限 8 位且不 trim 首尾空格。hostname 正则用
  `\Z` 而非 `$`（后者会匹配末尾的 `\n` 之前）——与 root helper 同一份校验；本半边先
  strip，因此**换行在发出前就被清掉**，测试同时钉住「内部换行被拒」与「换行不会进入
  请求的 `args`」。

### 本轮新增（box_helper 的 root 半边，2026-10-11）

- **`test_box_helper.py`** — `linux/box_helper.py` 的 root 半边：四个动词（改名 / 设时区 /
  重启 / 重载 avahi）的固定动词表，逐条校验参数后只产出 argv 数组，`argv_for` 对表外的
  任何 verb 与任何越界参数一律返回 `None`。断言写在“性质”上而不是实例上：**没有任何
  一个动词能走到 shell**（argv 是 list、首元素是固定程序名、不含 `sh`/`-c`）；hostname
  只认 63 字符以内的字母数字与连字符（`MRRC-Modern` 这种大写默认名必须放行，`a/b`、
  `..`、`$(reboot)`、反引号、换行一律拒）；时区必须真落在 `/usr/share/zoneinfo` 下且判过
  realpath 逃逸（`../../etc/passwd` 与绝对路径都拒）。`handle` 对任何非 dict、或 `args`
  不是字符串列表的请求都回 `{"ok": false, "error": …}` 而不是抛异常；`peer_is_allowed`
  只认约定的 uid；`sync_hosts` 原地替换 `127.0.1.1` 行（systemd 240 起 `hostnamectl`
  不再管它）、没有就补一行、文件缺失只报告不致命。纯 stdlib，**import 时不建 socket**
  （bind 只在 `serve` 内执行）——本模块会被冻进非本机的平台。`handle` 的每个用例都跑在
  **假的 `subprocess.run`** 上，并直接断言 `reboot` 收到的 argv 就是表里那一条，因此测试
  本身永远不可能真去执行系统命令（否则在盒子上以 root 跑一遍套件就会重启机器）；`_answer`
  对「一直不发换行、也不关闭」的客户端在 **MAX_LINE 处截断**并失败关闭，不让 root 进程的
  缓冲区被无限撑大。

### 本轮新增（box_ops 的 Wi-Fi 切换状态机，2026-10-11）

- **`test_box_ops_wifi_switch.py`** — 整个功能里唯一能弄丢盒子的一步：单射频，加入新网络
  是**替换**而不是新增，操作者若正**通过**这块射频访问盒子，切换会在请求途中掐掉他自己的
  连接。文件钉住两笔在真机上付过学费的教训：**写下的 profile 必须显式声明
  `connection.autoconnect`**（退役热点的 profile 缺省为 yes、每次开机自起、把板子的 Wi-Fi
  一起带下线——回滚时对新 profile 显式 `connection.autoconnect no`，于是刚失败的网络不会
  在下次开机自己回来）；**nmcli 的返回只代表「已关联」**，远早于 DHCP 落地，把返回值当成功
  就是盒子拿到地址前就报成功——成功与否由**观测到的地址**决定（`ipv4_address` 轮询，第一拍
  为空就继续等，`budget` 耗尽仍无地址即回滚）。此外：口令只出现在 nmcli 的 argv 里，失败
  理由经 `scrub` 后才落进状态（`hunter2secret` 在结果对象里一处不剩）；回滚目标取自**动手
  之前**在线的 profile；状态字段封闭、`switch_state()` 的 dict 没有能落入口令的键。
  `sleep`/`now` 为注入，30 秒预算不花墙钟（`budget=5.0` 的用例断言时钟恰走到 5.0，证明预算
  被真正花掉而不是被忽略）；进行中的第二次切换被拒。`with target.lock` 只是一段「先占、就
  位」的短声明，**在阻塞的 `connect_wifi` 与轮询循环之前就已释放**——server 才能用
  `asyncio.to_thread` 跑它、同时让 `GET /api/box/wifi/status` 从事件循环里照答。
  两条失败路径（`connect_wifi` 返回非零、预算耗尽无地址）**共用同一段 teardown**：都对新
  profile 写 `connection.autoconnect no`、都尝试把旧 profile 拉回来，理由是一句话前缀参数，
  于是失败路径**不会假称超时**；而理由里只念**`connection up` 确实报成功**的那几个旧网络
  （对一个死网络上的操作者，这句文案不能宣称一次并未发生的恢复）。`poll<=0` 在**任何 nmcli
  调用之前**就被拒（否则注入时钟下 `poll=0` 死循环、`poll<0` 让 `time.sleep` 抛 `ValueError`
  逃出 worker 线程），`budget<=0` 不动。

### 本轮新增（菜单页脚的版本号，2026-10-16）

- **`test_menu_version.py`** — ☰ 菜单最下边那行版本号。它从第一版起就是个字面量
  （`MRRC Modern v1.0`），v1.14 到 v1.27 没有一个版本更新过它 —— 打开菜单的人一直看到
  "v1.0"。修法不是把字面量换成新字面量（那只是把同一个错误推迟到下一次发版），而是让号
  从 **support bundle manifest 与更新检查已经在用的那个检测器**来
  （`support_bundle.detect_version`：产物里的 version.txt → `.iss` → CHANGELOG），随
  `fullState` 一帧下发。文件按号经过的地方逐段钉：① 载荷里有它、且可 JSON 序列化（走的是
  页面**已经**收到的那条帧，没有新端点、没有新的鉴权面）；② 载荷的值确实来自检测器 ——
  给检测器打桩必须让载荷跟着变，字段若是字面量这条就红，也就是 v1.0 那个缺陷的形状；
  ③ 源码运行时报的就是 CHANGELOG 顶条（源码树没有 version.txt，轮到 `.iss` 回答）；
  ④ 标记里 `#menu-version` 仍在菜单页脚、且未连上服务端前**不声称**任何版本；⑤
  `ft710_main.js` 写 `msg.version`，老服务端不发这个字段时也不打印 undefined；⑥ 资产缓存
  随这次改动前移 —— `index.html` 是 cache-first，`sw.js` 自己没变的话，已装用户永远看不到
  新页脚（这正是 V2.72 记下的那个形状）。

### 本轮新增（本地遥控器控制面 AD-026，2026-10-17）

- **`test_local_ctl.py`** — `local_ctl.py` 的纯逻辑半边（读事件、键位表、数字输入状态机、
  调谐算术），W103D 上实测过的那支中国移动语音遥控器是基准。文件钉的是**只有这一层能钉住
  的三件事**：① **`input_event` 的线格式**（64 位 Linux 上 24 字节，且尾部残包必须忽略——
  读到的字节数是 24 的整数倍这件事来自内核，不是来自我们的假设）；② **键的身份是 HID 扫描码
  而不是键码** —— 实测那支遥控器上 `设置` / `M` / `#` 三个键都报 `KEY_UNKNOWN`(240)，只看键码
  会把它们混成一个键，因此 `key_ids()` 先给 `u:0x…` 再退回 `k:…`，`KeyMap` 也按这个顺序查；
  ③ **PTT 的边沿语义**（按下发一次 `true`、自动重复不发、松开发一次 `false`）与
  `release_ptt()` 的幂等性——遥控器没电、蓝牙掉线、进程收到 SIGTERM 时，这一条是电台能不能
  停止发射的分界线。调谐算术按**波段内卷绕**断言（7.300 MHz 再上一个 1 kHz 步进回到 7.000），
  跨波段跳跃保持相对位置（40 m 中段 → 30 m 中段）。

### 本轮新增（本地控制 socket，AD-028）

- **`test_local_control_socket.py`** — 服务端那一侧的**本机控制通道**。物理遥控器不走网页
  鉴权：守护进程与服务同一用户，靠一条 0600 的 Unix socket 通信，**权限即认证**。六条断言
  钉住这条通道的性质而不是实现细节：① 放行的字段真的进到**和浏览器同一条**
  `_execute_set_command`（不是第二条会漂移的命令通道）；② 字段白名单之外的一律拒（socket
  不是"什么都能干"的门，`power` 明确不在表内）；③ 连上先给一行 `state`（频率 + 模式名），
  守护进程据此从**电台当前的位置**开始步进，而不是自己的默认值；④ 坏 JSON 只回错、不断线；
  ⑤ 命令被服务端拒绝时回 `ok:false` 并带上原因；⑥ 白名单覆盖遥控器真正会用的六个字段。
  这些用例跑在**真的 `start_unix_server`** 上（临时目录里的 socket），只把
  `_execute_set_command` 打桩，因此连的是真实的握手/读行/回包路径。

### 本轮新增（本地扬声器，AD-028 续）

- **`test_local_speaker.py`** — RX 音频分一路给本机设备（蓝牙耳机）这一层。钉住三件会伤到
  RX 循环的事：**feed 永不阻塞**（设备慢就丢帧并计数，队列满的用例断言调用在 2 秒内返回）；
  **设备消失不是错误**（`aplay` 子进程被杀后必须重启，失败计数一次）；**A2DP 模式不做抽取**
  （48 kHz 立体声原样播，单声道样本复制到两个声道），而 8 kHz 设备走既有抽取器。
  另有三条服务端源码守卫：RX 循环把本地扬声器算作「有人在听」（否则没有浏览器时整条
  音频链就睡了）、循环里确实 feed 了、且由环境变量构建并随关机停止。

### 本轮新增（FT8 引擎开关，AD-028 续）

- **`test_ft8_engine_switch.py`** — ☰ 菜单「设置」里的 FT8 引擎开关。它必须与**在空中的模式**
  分开：`work_mode` 只表示"有没有 FT8 波形在发"，而引擎是从开机就在后台解码的，所以开关的
  状态读 `/api/ft8/station` 的 `engine_always_on`（服务端已有的持久化设置），点击走
  `PUT /api/ft8/station`（同一个设置路径，落盘同时启停 runtime，不再有第二条命令通道）；
  既有的单向「切到 FT8」菜单项保持原样（它要移动电台并跳转，回答的是另一个问题）。

### 本轮新增（遥控器配对页面，AD-028 续）

- **`test_net_bt.py`** — 盒子上唯一与 bluez 打交道的层，服务的是 `/settings` 的「遥控器」面板
  （客户手里没有 SSH）。两条性质：① 页面上的**判据是"按键能用"而不是 bluez 说配上了** ——
  现场那次是 `Paired: yes` 但链路没加密、bluez 建不出键盘设备、每个键都是死的，所以
  `state()` 的 `keys_work` 来自 `/proc/bus/input/devices` 里有没有该地址的键盘设备，配对标志
  只用于诊断；② 每一次 bluez 调用都走可注入的 runner，整套测试不需要控制器、不需要 root。
  另外守住面板本身：三个钩子存在、调的是这三个端点、页面仍然没有 `innerHTML`。

### 本轮新增（日志与磁盘的上限，2026-10-17）

- **`test_log_rotation.py`** — 镜像里唯一没有上限的文件是 `logs/server-stdout.log`：它是单元的
  `StandardOutput=append:$MRRC_HOME/logs/server-stdout.log`，而 systemd 不轮转 `append:` 目标。
  实测扳机：盒子上旧版 `local_speaker.py` 每 20 ms 一条 WARNING，五小时 17 MB。守卫的核心是
  **把轮转的文件名钉到单元的 append 目标上** —— 一侧改名不会报错，只是从此不再轮转，而
  `missingok` 连"匹配不到"都吞掉；另有 `copytruncate`（systemd 持有 fd）、大小触发 + 代数 +
  压缩、`mrrc-logrotate.timer` **被 enable**（不押注 cron 有没有被 mask）、`packages.txt` 里有
  `logrotate`，以及 journald 的 `SystemMaxUse` / `SystemKeepFree`。
- **`test_recorder_api.py` 的 `RecordingSpaceGuardTests`** — 录音是客户自己能打开的唯一无界写入方
  （≈29 MB/小时）。剩余空间低于 `MRRC_RECORDINGS_MIN_FREE_MB` 时**在会话创建之前**拒绝，并报出
  两个数字；测不出（`OSError`）不算拒绝；`0` 关闭。刻意没有"自动删旧录音"的测试，因为产品
  不做这件事。

### 本轮新增（远程协助的计数接线，2026-10-17）

- **`test_help_session.py` 的 `ConnectionCountingTests`** — 「已连接」那一个数字。2026-10-17 真机
  （盒子 `.217`）从 hub 登进去跑完命令，`/api/help/status` 仍报 `connections: 0`：计数住在
  `HelpSession.note_connection()`，而它原先**没有任何调用者**（SSH 门只发 `on_event`），单测直接调
  它所以看不见。两条测试都走 `build_session()` 拼出来的真实组合：真 paramiko shell 会话结束时
  `connections == 1`，而探针 `exec` 不算连接。
- **`test_help_session.py` 的 `AuthFailureWiringTests`** — 同一形状的第二条死接线：「连续试错 5 次自动关闭」
  从来没发生过（门的 `check()` 自己数，`HelpSession.note_auth_failure()` 没有调用者；真机连错 3 次，
  `failures` 仍是 0）。两条测试走接线本身：错一次 → `failures: 1`；第五次 → `closed / auth_failures`。
- **`test_cloud_hub.py` 的 `SetHelpProxyTests` 两项 + `ensure_admin_segment`** — 老实例的隧道配置
  没有 `webServer` 段（入网早于 2026-10-12）时，「开启协助」拿到的是
  `admin API unreachable on 127.0.0.1:0`；实测盒子 `.217` 每次必失败。现在配置缺失时报一句能行动的
  话，并且启动隧道前会把管理段补上（幂等，已有则一字不动）。

### 本轮新增（换电脑备份/恢复脚本，2026-10-22）

- **`test_windows_backup_script.py`** — `tools/windows/MRRC-Modern-Backup.ps1/.cmd` 的静态守卫：
  `.ps1` 必须带 UTF-8 BOM（PowerShell 5.1 会把无 BOM 的 UTF-8 当 ANSI，中文字符串会解析失败）、
  `.cmd` 必须纯 ASCII 且块内 `echo` 不带括号（cmd.exe 在第一个 `)` 结束块）、`website/downloads/`
  的发布副本与源逐字节一致、脚本里的固定备份清单与测试常量一致（加一项忘了改另一边 = 备份包
  悄悄少一项，而恢复端不会报错）、加密分支必须**先加密再删明文**。
  真正的行为（导出 → 恢复 → 逐字节比对、口令往返、篡改拒绝）由脚本自己的 `-SelfTest`
  在 Windows 上验，见 `docs/superpowers/plans/2026-10-22-windows-backup-restore.md` 的验收清单。
- **`ps_script_guards.py`** — 上面三条 PS/cmd 静态守卫的共享实现（`test_cert_doctor.py` 也用它；
  复制来的 bug 不会自己变旧）。不是 `test_*.py`，不计入模块数。

### 本轮新增（性能负载页 AD-031，2026-10-19）

- **`test_host_perf.py`** — 主机采样的纯逻辑半边，喂的是字面 `/proc` 文本，不需要盒子。
  钉住的性质而不是那一个实例：**速率来自差值而不是总量**（忙了一周的盒子不该读成 100%）；
  **分区不重复计入**（`mmcblk2p1` 的扇区已在 `mmcblk2` 里，重复相加就是"磁盘忙 140%"）；
  **`lo` 与隧道不算网络使用**（服务自己的频谱与音频走的就是 `lo`）；**缺失的温控区是缺失而不是
  0 °C**（0 °C 在这台盒子上读作"很凉快，继续跑"）；**进程名取自 `cmdline`** 并且 `-c` 的内联代码
  不会被当成名字；`comm` 含空格括号时从最后一个 `)` 之后切。判定部分各一条：循环卡住优先于 CPU、
  CPU 高且有 iowait 时点名 IO、四核上 load 3.0 不算瓶颈、第一个采样拒绝下判断。
- **`test_server_perf_routes.py`** — `/api/perf` 与 `/Perf` 的守卫与形状：listen 与 sdr 会话 403、
  未认证 401、返回三段（`host`/`service`/`verdict`）、**音频引擎死掉时这一页仍然能看**（它正是
  「为什么卡」的时候被打开的）。判定不许在路由里再造一套阈值——只认 `host_perf.verdict`。

### 本轮新增（盒子级音频电平 AD-032，2026-10-26）

- **`test_audio_levels.py`** — 纯逻辑半边，29 项。钉住的是两条能挡住"悄悄变味"的性质：
  **0 dB 是恒等**（`assertIs`：同一个 bytes 对象，既不复制也不重量化 —— 否则"默认值"与"没有这个功能"
  在测试里就分不出来了）；**坏值是拒绝而不是夹取**（越界/非数字/`True`/NaN/未知键全部 400 面，
  旧状态原样保留 —— 静默夹取会让滑块位置和实际声音对不上）。另有钳顶计数、奇数字节不抛、store 的
  往返/损坏/手改越界/原子写/权限、以及 `ClipMonitor` 的按方向计数与"每 30 s 只喊一次"。
- **`test_audio_levels_server.py`** — 接线 17 项，两半都靠真跑：**RX** 直接驱动 `_audio_rx_loop()`，
  断言 `encode_rx_audio` 拿到的是加过增益的块，而**录音 tap / FT8 tap / 本地扬声器拿到的就是原生块
  （同一个对象）**；**TX** 断言增益既进电台也进 TX 录音（录的是电台实际收到的信号），CQ 占用与 FT8
  发射时麦克风帧既不进电台也不进录音。REST 面：部分更新、越界 400 且不落盘、坏 JSON 是 400 不是 500、
  广播与 `fullState` 的键与 GET 同形，外加前端契约（两个滑块 id 与区间、`?v=` 已 bump、🎙 Vol 上限 25 dB）。

### 本轮新增（支持看板网页决策，2026-11-01）

- **`test_support_receiver.py`**（41 项）— 接收端的 durable 决策队列与鉴权面：Basic Auth 全覆盖、
  `X-MRRC-Decision: 1` 自定义头（跨站表单伪造不了的 CSRF 闸）、非法转换 409 且**绝不写镜像**
  （镜像只有 Mac 会 ship）、原子队列写、重启后队列仍在、运营页渲染契约（相对 `../api/...` 路径、
  textContent-only、15 s 刷新、裸 `/board` 补斜杠），以及一个用 `node` 执行的 DOM 行为 harness
  （备注草稿跨刷新/跨提交保留、成功只清自己卡的草稿、409 保留备注、按码点截断不劈开代理对）；
  输入守卫：转义的未配对代理项（`"\ud800"`）note 入队前 400，写盘路径兜 `UnicodeError`
  （清 tmp、500、绝不断连）。
- **`test_support_board.py`**（34 项）— Mac 侧权威状态机：`decision_allowed()` 转换门（排期/拒绝只对
  backlog，退回只对 scheduled/rejected）、`decide()` 备注保留、严格加载（坏文件 raise 而不是看成空板）、
  公开页渲染与 `redact_public` 过滤、实施护栏（保护路径/≤8 文件/干净 main 工作区）。
- **`test_support_autopilot.py`**（76 项）— 同步引擎与端到端验收：队列信封/UUID/字段校验、
  转换应用 → 批内一次发布 → **发布成功后才确认**的顺序、stale/invalid 项的确认语义、单项失败不阻塞
  批、ack 失败的无害重放，以及 durable `.unpublished` 标记——**标记先于权威落盘**（崩溃窗口关闭：
  状态已存而标记未写时崩掉，下轮会把这条改动对着过期镜像 stale 确认掉；标记写失败在任何状态变更前
  中止该项；save 失败留下标记是安全的幂等补发）、空队列强制补发、重放成功前连 stale 项也不确认，
  发布走 `load_state_strict`（坏权威文件 raise，不 ship 幻想空板）。
  **`DecisionEndToEndTests` 是真实回环验收**：真起 vendored 接收端
  （临时 SUPPORT_DIR，127.0.0.1 真实 HTTP）、真实 `sync_board_decisions()` 打过去，只 mock
  `_ship_page` 这一道投递缝——断言 pending → 本地 scheduled → 渲染页 scheduled 列 → 队列空、
  页面+镜像两次 ship 调用、空队列第二轮安静无事；no_proxy/`ProxyHandler({})` 双保险让整套回环在
  带代理环境的机器上确定性运行；合成卡片 id，服务器线程/套接字在清理时关闭并 join。

### 本轮新增（协谷 G7250 后端，2026-11-07）

- **`test_xiegu_g7250.py`**（21 项）— 第一个非 Icom／非八重洲机型家族（`backends/xiegu/`）：
  - **注册与画像**：`known_models()` 里有 `g7250`、`model_verification()` 报 `verified=False`；
    画像里的 `transceive_item` 是**空**的（协谷没发布 `1A 05` 设置项，猜一个可能改到别的参数，
    所以 `CivController` 收到空值就直接跳过这一步——这条守卫同时钉住了
    `civ_controller.connect()` 新增的 `if self._transceive_cmd:` 分支）；波段只到 6 m（没有 2 m/70 cm
    继承行）、模式表没有 RTTY、默认波特率 115200。
  - **能力位**：没配 `MRRC_G7250_LAN_IP` 时 `scope_type="none"`、`scope_spans` 为空、
    `create_scope_producer()` 返回 None（合成瀑布兜底）；配了之后 `scope_type="lan_iq"`、
    唯一一档 `{0: 24000}`，并把 `G7250LanIQProducer` 交出去。
  - **地址探测**（`AddressProbeTests`，用假的 controller 替身）：0xA4 无声 → 换 0x88 成功并把
    第一个断开；三个地址全无声时逐个试完、每个都断开、`resolved_civ_addr` 保持 None；
    `MRRC_G7250_CIV_ADDR` 钉死时**只试一个**。
  - **LAN IQ 协议**（`LanProtocolTests`）：14 字节调谐帧与公开抓包**逐字节相同**
    （`aa5555aa00010000000000d6c090` = 14.074 MHz）、越界钳到 100 kHz/54 MHz、IQ 解码与截断包不抛异常、
    合成 +5 kHz 载波的 FFT 峰值落在 ±24 kHz 网格的第 513 个 bin（镜像/偏频在只数 bin 的测试里看不见）、
    空缓冲返回全 0；生产者写进 `ScopeHandler` 的字段（`scope_span`/`scope_mode`/`scope_start_freq`）
    与 FT-710/CI-V 生产者一致，`s_meter` 保持 -1 哨兵（IQ 流不带 S 表，CAT 轮询继续负责它）；
    另有一条**真实 UDP 回环**：绑定 0 号端口、从"电台"发一个 768 字节包、断言收到调谐帧内容。
  - **发射闸门**：未实测机型默认 `tx_gated=True`，`MRRC_ALLOW_UNVERIFIED_TX` 未开时 PTT 被拒**且不写串口**。

### 本轮新增（SunSDR2 DX 原生后端，2026-11-08）

- **`test_sunsdr2dx_protocol.py` / `test_sunsdr2dx_dsp.py` / `test_sunsdr2dx_engine.py`**（181 项；2026-12-19 新增 WDSP 音频实际处理与慢初始化不阻塞事件循环两项先红后绿回归；SPAN 另有 lan_iq 下拉与拒绝不更新状态的跨模块回归）—
  `backends/sunsdr/` 下三层纯逻辑与单 async UDP 引擎：抓包级协议编解码（14 字节控制帧、
  启动序列、0x1F00/0x1F01 遥测、24-bit IQ）、DSP（边带选择性解调、S 表、TX 软限幅）、
  引擎（双 socket 绑定后才 boot、PTT 释放先于关socket且抗取消、有界队列、四档速率）。
- **`test_sunsdr2dx_backend.py`**（69 项；新增 FM/Air/2m 与 WFM→384 kHz 默认回归）— RadioBackend 接线与两个 LAN 适配器：
  - **注册**：`sunsdr2dx` 进 `known_models()`、`model_verification()` 报 `verified=False`、
    工厂 port/baud 位置参数兼容；`config._DEFAULT_BAUD_BY_MODEL` 与
    `packaging/common/profiles/sunsdr2dx.env` 随注册表同步（一个型号一件，多一件少一件都有测试红）。
  - **能力位**：48k 双向、无 USB 音频提示、`scope_type="lan_iq"` 四档真实跨度
    （半宽 19531/39062/78125/156250）、无 ATU/auto-notch/SWR/ALC、
    `unverified_meters` 如实列出 s_meter/power/vd。
  - **控制器**（`backend.cat`）实现全部抽象面；真实支持连接/频率/模式/PTT/DRIVE、
    ATT+PRE 合一四档（SET_PARAM_5）、滤波（按模式的通带表）、AGC（UI↔DSP 编号映射）、
    S 表（无 IQ 时诚实返回 None）与四档跨度（切档 = 受控 engine 重 boot）；
    不支持项一律显式 False/None 且不进轮询表；`initial_state_sync` 只报真实状态。
  - **发射闸门两向**：未验证且未允许时 PTT/TUNE 拒绝、每进程一次警告、release 永不拦截；
    TUNE 是 700 Hz 连续相位测试音经 engine TX 通道，键控失败/释放/30 s 上限都必到
    `set_ptt(False)`，绝不伪造 ATU。
  - **音频适配器**：与 `AudioHandler` 同面（start/stop/read/feed/stats、
    `_rx_running`/`_rx_dev_rate=48000`/`_rx_last_peak`/`opus_enabled`），
    Opus 用现有 `RxOpusEncoder`、失败回退 PCM；`start_tx`/`stop_tx`/`close` 是
    to_thread 入口，内部 `run_coroutine_threadsafe` 回 engine 所在 loop。
  - **scope 适配器**：共享同一 engine，`start`/`stop` 只控自身 emit task，
    写 `spectrum_rx1`(850)/`rx2` 全零/CENTER/`scope_start_freq=VFO−半宽`，
    `notify_tx` no-op；`create_audio_handler`/`create_scope_producer` 幂等同引擎。
  - **engine 事件出口**：telemetry→`power_meter`/`vd_meter`、ptt confirm→`tx_status`
    （TUNE 期间不降级 2）、connected/disconnected→`serial_connected`，全部经
    `set_broadcast_callback` 进既有 dirty-field 通道，不 import server。
  - **server 音频工厂**（`server._make_audio_handler`）：后端 hook 优先、None 回退
    PyAudio `AudioHandler`（caps 的 rate/hints 参数不变），ft710/ic7300/g7250 走原路径
    的回归守卫。
- **`test_sunsdr2dx_config.py` / `test_diag_sunsdr.py`**（14 项）— 网络/串口元数据、
  主机保存与回读、首启不做串口探测、启动不报警口、外部设置模块、诊断默认只读与
  TX 双开关/异常释放。
- 真机联调后另补：未连接时 RX 保持等待、直接 PTT release 停止 TUNE、TX 首包/欠载缓冲、
  轮询器 `_cancel_polls` 契约、旧 RX 积压丢弃、boot 保留 ATT/PRE、高采样率空重采样块不污染 AGC。
  `test_sunsdr2dx_backend.py` 现 68 项，engine 68 项，DSP 58 项；另加频谱 VFO 居中、TX 起始斜坡、PTT 确认重发、AM/FM/CW 键控拒绝与诊断字段名回归。

### 70. test_release_prune.py — 下载目录的规则化清理（13 tests）

`harness/prune_downloads.py` 的判决逻辑：清单里**任何** `url` 提到的文件名（含
`previous` 与 `boxLine.patch`——「旧」不等于「没人用」，`previous` 是旧版本升级时的
回退目标）、站点页面里写出的文件名、通用符号链接的**目标**、以及每个家族最新的 N 个
（默认安装包/DMG 各 2、源码 2、热修 4）一律保留；归类不了的文件（驱动、`.cmd`/`.ps1`
助手、`latest.json` 及其备份）列为 UNCLASSIFIED 且**永不自动删除**。清单一个 url
都没有、或某个家族会被清空时退出码 2、一个字节都不删。来历见 2026-11-13：门户根分区
**100% 满**、nginx 写不进 `access.log`，而 4.4 GB 的 `downloads/` 里只有三个文件被引用。

### 本轮新增（ESP32-C3 PCM16 单模音频档位 AD-038，2026-11-17）

设计权威 `docs/superpowers/specs/2026-11-17-voice-16k-design.md`；主语音总线保持 48 kHz，
PCM16 是按音频 socket 协商的边界档位（`0x02` = 16 kHz Int16 mono，641 B/20 ms）。四个新模块
（loader 计数，2026-11-17，全部已提交）：

| 模块 | 用例数 | 钉住什么 |
| --- | --- | --- |
| `test_audio_profile.py` | 49 | caps 白名单解析与成功/拒绝应答；RX/TX per-socket 生命周期（ghost profile、半连接、断连清理）；RX 分组共享转换与 ghost-profile 防护（PCM16-only 跳过 Opus、4004 只关 PCM16 组的行为断言在 `test_audio.py`）；TX 协商闸门（后端不可用/soxr 缺失拒绝）；`0x02` 显式 16000 而 legacy 四路保持默认；转换失败/坏率/handler 消失 → `_force_rx_for_audio_error`（不关 socket、清 key holder、CAT 抛错也释放）；释放路径永不读 profile 表（源码契约扫描） |
| `test_audio_resample.py` | 6 | soxr LQ 流式 SRC：分块==整段、12 kHz 带外音抑制（QQ 会混叠，LQ RMS < 100）、奇数字节尾样本不丢、任意切分逐帧守恒、reset 清尾字节、`Pcm16RxEncoder` 只发完整 641 B `0x02` 帧 |
| `test_pcm16_backends.py` | 15 | Icom-LAN/SCU-LAN 委托透传 `input_rate`；Flex 16→24k、SunSDR 16→48k 流式桥；桥在 start/stop/close 会话边界于 `_tx_lock` 内退役、stop 后不再重建、feed 与生命周期互斥；真 soxr 数值形状（样本守恒 + 音调不变 + 未 flush 尾巴恰等于 flush 输出） |
| `test_backend_tx_session_contract.py` | 6 | Flex/SunSDR 引擎的活性标志时序（`start_tx` 首个 await 前置位、`stop_tx` 先清再排水）——PCM16 桥生命周期所依赖的事实，引擎一改这里就红 |

既有模块同步扩充：`test_audio.py`（139 例：分组 fan-out、4004 隔离、`RxProfileLifecycleTests`、
`ParameterizedRateTests` 的 PCM16 直达设备率桥）、`test_recorder_api.py`（TX tap 按源率 16000）、
`test_cq_server.py`（fake audio 记录 `input_rate`，默认 48000 与 PCM16 16000 断言）、`test_audio_levels_server.py`（fake 兼容位置参数调用）、
`test_flex_audio.py` / `test_sunsdr2dx_backend.py` / `test_icom_net_audio.py` /
`test_scu_lan_scope_audio.py`（各后端输入率与桥生命周期）。

**读数口径**：`_tx_session_decode_fail` 现在计 Opus 解不出**或 PCM16 转换抛错**；
`tx_stats.written` 在 PyAudio/SunSDR 上是设备域 20 ms 帧、在 Flex 上是 Opus/VITA 包（10 ms），
两类后端不可直接互比。全部离线；真机与 ESP32 验收归 Task 10。

### 本轮新增（盒子代刷 Passport 固件 AD-043，2026-11-25）

| 测试 | 覆盖 |
| ------ | ------ |
| `test_passport_flash.py` | 32 项：**NVS 镜像与 ESP-IDF 官方生成器逐字节相等**（同一组输入 SHA-256 相同）——格式写错不会报错，设备只会静默退回编译期默认值，也就是刚写进去的 Wi-Fi 悄悄丢了；回读解析、篡改一字节必须报错、截断回读不算成功、长值跨多个 entry；目录的 https/sha/大小/版本四条校验与"新版本在前"的排序；**电台自己的串口永远不在候选里**；刷写计划（0x0 合并镜像 → 0x9000 NVS → 回读 → 硬复位、`--verify` 在位）；假 runner 驱动的四条失败路径（错芯片在第一次写之前就停、回读不符、回读过短、连不上要提示按住 BOOT）；**日志行里没有口令** |
| `test_make_passport_firmware.py` | 11 项：合并镜像的三个 magic 各在其偏移（0x0 bootloader / 0x8000 分区表 / 0x10000 app）、间隙与 0x9000 为擦除态、尾部按扇区对齐、重叠放置与缺分区表被拒、`flash_args` 当数据解析（不 `eval`）、`-dirty` 构建默认拒发、目录按版本倒序且同版本替换、内部字段不落地、**产出的目录能被盒子侧解析器直接接受** |

### 本轮新增（盒子代刷 Watch 固件 AD-044，2026-11-28）

| 测试 | 覆盖 |
| ------ | ------ |
| `test_watch_flash.py` | 6 项：Watch `mrrc` NVS 的字符串/I32 往返与 0x4000 分区尺寸、不含 `tls_cert` 键（1.0.0 已移除，2026-12-24 BG2HCO 6207 B fullchain 回归）、麦克风/音量/亮度/端口范围、Wi-Fi 与服务器口令双脱敏、S3/DOUT/16 MB 目录与 `nvsSize`、发布工具产出能被共享目录解析器接受。共享 `passport_flash` 的 30 项与发布工具 11 项同时回归，共 47 项。 |
