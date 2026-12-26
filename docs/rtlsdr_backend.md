# RTL-SDR 电台后端（`rtlsdr`）操作手册

> 适用版本：AD-047（2026-12-26）。平台：任何能装 `librtlsdr0` 的 Linux 盒子
> （W103D / 树莓派）；macOS/Windows 桌面包没有 `librtlsdr`，该机型会显示未连接。
> **只收**：这块硬件没有发射通路，PTT/TUNE 永远被拒（`tx_gated` 恒真）。

## 1. 它是什么

插在盒子上的 RTL-SDR（RTL2832U）被当成一台**电台**来用：`MRRC_RADIO_MODEL=rtlsdr`，
主控制页（`/`）与手机端照常用 —— 瀑布、S 表、调谐、模式/带宽、RX 音频。
与 `/sdr`（AD-029 的独立接收页，走 SDRplay）是两条线：那边是「多听众共享调谐器」，
这边是「一个 VFO 的电台」。

## 2. 启用

```bash
# 盒子上
sudo apt install librtlsdr0            # 镜像已自带
sudo nano /opt/mrrc_modern/env/mrrc.env   # 加 MRRC_RADIO_MODEL=rtlsdr
sudo systemctl restart mrrc-modern
```

RTL-SDR 是独占总线的设备：**先停掉会抢它的程序**（例如 OpenWebRX+）：

```bash
sudo systemctl disable --now openwebrx
```

启动日志应出现 `Radio model: rtlsdr, USB SDR device: first device (no serial port)` 与
`RTLSDR opened: <name> (<tuner>), fs=2400000, gain=auto, center=14270000, direct_sampling=off`。

## 3. 有哪些控件

| 控件 | 说明 |
| --- | --- |
| 频率 | = 设备中心频率（VFO 恒居中）。范围 10 kHz–2 GHz，硬件再收窄 |
| 模式 | LSB / USB / CW-U / AM / FM（NFM）/ WFM |
| 带宽 | SSB 1.8/2.4/3.0/3.6 kHz、CW 200/500/1000；AM 6 kHz、FM 12.5 kHz、WFM 200 kHz 固定 |
| SPAN | 0.96 / 1.44 / 1.92 / 2.4 / 2.88 MHz —— 即采样率（5 档都满足 sdr_dsp 的整数抽取） |
| 静噪 | 0–100 → 通带功率阈值（与 S 表同一个测度） |
| RF 增益 | 滑块 → `rtlsdr_get_tuner_gains` 的最近档；env 未设增益时默认自动增益模式 |
| AF 增益 | 引擎 PCM 缩放（默认 100%） |
| S 表 | FFT 通带功率估计（未校准，`unverified_meters=("s_meter",)`） |

## 4. 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `MRRC_RTLSDR_SAMPLE_RATE` | `2400000` | 初始采样率（= 初始 SPAN），只能取 `960000/1440000/1920000/2400000/2880000` |
| `MRRC_RTLSDR_GAIN_DB` | 空 = 自动 | 设数字则手动模式 + 最近合法档 |
| `MRRC_RTLSDR_PPM` | `0` | 频率校正 |
| `MRRC_RTLSDR_DIRECT_SAMPLING` | `auto` | `auto` / `off` / `i` / `q`；`auto` 在 tuner 锁不上时自动切 Q 支路 |
| `MRRC_RTLSDR_DEVICE` | 空 = 第一个 | 序号或序列号 |

## 5. 已知限制（务必先读）

- **FC0013 dongle（盒子 `w103d.vlsc.net` 上那块）的 tuner 只能 ≥13.5 MHz**；
  以下需要 direct sampling，而这块板子的 ADC 输入没引出 ⇒ **160m–15m 只有噪底**。
  换 R820T2/V3 dongle 或加 HF 上变频器才能收低频段。
- 这块 FC0013 的**增益寄存器不响应**（`g 19.7` 与 `-30` 收到逐位相同的电平）——
  RF 增益滑块对这块没有可听变化。
- S 表是估计值（未校准）。
- WFM 单声道；无 RDS；同一时刻只支持一个 RTL-SDR 设备。

## 6. 体检

```bash
/opt/mrrc_modern/venv/bin/python /opt/mrrc_modern/_diag_rtlsdr.py
```

输出 Markdown 报告（设备、调谐器、增益表、采样率读回、各频点调谐与 30 ms RMS/峰值）。
只读，无发射通路。

## 7. 故障对照

| 现象 | 原因 | 处置 |
| --- | --- | --- |
| 启动日志 `no RTL-SDR device found` | 没插 / 掉线 | 插回；`reconnect_loop` 会自动重连（1 s 轮询） |
| `rtlsdr_open(0) failed (…) — device busy or no permission` | 另一个进程占着设备（OpenWebRX+ / rtl_tcp），或 udev 规则没生效 | `systemctl stop openwebrx`；`ls -l /dev/bus/usb/*/*` 该有 `crw-rw-rw-`；规则在 `/etc/udev/rules.d/66-rtlsdr.rules` |
| `librtlsdr not found` | 没装 `librtlsdr0` | `sudo apt install librtlsdr0` |
| 瀑布不动 / 没有音频 | 设备被拔出（读失败 → disconnected） | 看 `journalctl -u mrrc-modern` 的 `RTLSDR read failed`；插回后 watchdog 重连 |
| 13.5 MHz 以下只有噪底 | 硬件限制（见 §5） | 换 dongle |
| 调频到某个频率被拒/弹错 | tuner PLL 锁不上且 direct sampling 也失败 | 保持在 tuner 可覆盖的频率；`_diag_rtlsdr.py` 看各点结果 |

## 8. 回滚到 FT-710

```bash
sudo nano /opt/mrrc_modern/env/mrrc.env   # MRRC_RADIO_MODEL=ft710
sudo systemctl restart mrrc-modern
sudo systemctl enable --now openwebrx     # 如果还要 OpenWebRX+
```

## 9. 硬件验收记录

**2026-12-26，MRRC-BG1SB（w103d.vlsc.net），RTL2832U + FC0013（`Generic RTL2832U`，serial 77771111153705700），MRRC 1.29.38 + AD-047 代码（任务 11 后同步）**

部署：`rsync` 代码到 `/opt/mrrc_modern`；`apt install librtlsdr0`（已装）；写 `/etc/udev/rules.d/66-rtlsdr.rules`
与 `/etc/modprobe.d/mrrc-rtlsdr.conf` 并 `udevadm control --reload && udevadm trigger`（节点变
`crw-rw-rw-`）；`systemctl disable --now openwebrx`；`MRRC_RADIO_MODEL=rtlsdr`；`systemctl restart mrrc-modern`。

- **连接**：日志 `Radio model: rtlsdr, USB SDR device: first device (no serial port)`、
  `RTLSDR opened: Generic RTL2832U (FC0013), fs=2400000, gain=auto, center=14270000, direct_sampling=off`、
  `RTLSDR connected: Generic RTL2832U`、`Audio handler: RTLSRDAudioHandler（后端自带）`；
  `/api/health` → `radio_connected:true, audio_available:true, scope_connected:true`
- **注册/连接设置**：`/api/setup` → `radio_model: rtlsdr`，`connections.rtlsdr = {"transport": "usb", "host_required": false}`
- **WS 实测**（`/tmp/ws_verify.py`，cookie 鉴权）：
  - `/WSradio` fullState：`radioModel: rtlsdr`、`capabilities.model_name: rtlsdr`、`tx_gated: true`、
    `verified: false`、`scope_type: rtlsdr`、`modes: ["LSB","USB","CW-U","AM","FM","WFM"]`、`bands: 16`
  - PTT：`{"type":"set","field":"ptt","value":true}` 被拒（error message = tx 门禁文案）
  - 调谐：`freq=106040000`、`mode=WFM` 后状态跟随为 `106040000` / `WFM`
  - `/WSspectrum`：连续 12 帧 **1701 B**（legacy full 形状；未发 `spectrumCaps` 时按档位默认）
  - `/WSaudioRX`：20 帧 / 2580 B，帧标签 `0x01`（Opus）；日志 `RX audio broadcast active: Opus, 1 clients, peak=88.0%`
- **`_diag_rtlsdr.py` 报告**：

```
- 设备：Generic RTL2832U
- 调谐器：FC0013
- 增益表 (0.1 dB)：[-99, -73, -65, -63, -60, -58, -54, 58, 61, 63, 65, 67, 68, 70, 71, 179, 181, 182, 184, 186, 188, 191, 197]
- 采样率：2400000 (ok=True)

| 频率 Hz | 调谐 | direct sampling | RMS dBFS | peak |
| --- | --- | --- | --- | --- |
| 14270000 | ✓ | off | -4.2 | 32768 |
| 7074000 | ✓ | on | -0.5 | 32697 |
| 106040000 | ✓ | off | -5.2 | 32768 |
| 145500000 | ✓ | off | -4.1 | 32768 |
```

- **交叉验证**：盒子上自带的 `rtl_sdr -f 106040000 -s 2400000 -n 96000` 读出的 IQ
  `min 0 / max 255 / std 89.8`（约 0.7 FS）—— 与我们 engine 读到的电平一致：这块
  FC0013 增益不响应，输入信号热到接近满幅，不是软件读错。
- **已知硬件行为复现**：7074000（<13.5 MHz）自动切 direct sampling（`Enabled direct sampling mode, input 2`），
  读数近乎恒定 DC（RMS −0.5 dBFS、峰值 32697）→ 无 RF 通路，符合 §5 的硬件限制。
- **两处真机才暴露的缺陷已修**（`aa6ebf76`）：`_diag_rtlsdr` 未先 `_bind` ctypes 原型
  （`rtlsdr_get_device_name` 返回 `c_int` → `AttributeError`）；`read_sync` 长度必须 512 B 倍数
  （72 000 样本 = 288 000 B 不是 → 全行 `-120 dBFS`）。

### 9.1 更正：uint8 I/Q 读取 + 异步读（2026-12-26，1.29.41 · FP126）

首轮验收后现场反馈"浏览器没有声音"。**根因**：librtlsdr 的 `read_sync`/`read_async` 输出的是
**无符号 8 bit I/Q 对**（每个复样本 2 字节），当时 `engine.py` / `_diag_rtlsdr.py` 按 int16
（4 字节/样本）解码 → 每个 20 ms 读块实际消费 40 ms 信号却只当 48k 复样本、把 8bit 流硬当
int16（削顶噪声）→ RX 音频只有 ~0.45× 实时（日志 `RX loop shape: 9 ms of audio per tick`），
浏览器抖动缓冲一直饿死 → 无声；上面的 `_diag_rtlsdr.py` RMS/峰值表也因此无效。

**修复**（`backends/rtlsdr/{engine,rtl}.py`、`_diag_rtlsdr.py`）：

- 按 uint8 I/Q 对读取（2 B/复样本，读长度向上对齐 512 B），转 int16：`(u8 - 128) * 256`；
- 改用 `rtlsdr_read_async`（libusb C 线程传输，回调把 64 KB 块入队）+ DSP 工作线程消费。
  只把 `read_sync` 放进 Python 线程仍会被 GIL 偷走 ~25%（两次读之间 ~10 ms 空档，实测只剩
  15 ms/tick）；`rtlsdr_read_async` 才跑满实时。
- 修复后实测（W103D，RTL2832U + FC0013）：日志
  `RX loop shape: 50.0 ticks/s, 20 ms of audio per tick (real-time)`；engine 单独测量
  **996 ms 音频 / 秒**（73 块 × 13.7 ms）。
- `_diag_rtlsdr.py` 重跑（真实读数）：

| 频率 Hz | 调谐 | direct sampling | RMS dBFS | peak |
| --- | --- | --- | --- | --- |
| 14270000 | ✓ | off | -20.5 | 21974 |
| 7074000 | ✓ | on | -48.1 | 129 |
| 106040000 | ✓ | off | -22.9 | 10923 |
| 145500000 | ✓ | off | -14.7 | 25058 |

- **更正首轮结论**：<13.5 MHz 时 FC0013 报 `no valid PLL combination found` 后切 direct
  sampling，修复后读数是低电平（-48.1 dBFS），不是"近乎恒定 DC / 满幅"；"输入信号热到接近
  满幅 / 增益不响应"的判据来自错误的 int16 解读，需另行复测后才能下结论。

### 9.2 更正：瀑布/频谱「没有图」——F​FT 没归一化 + 自适应噪声底（2026-12-26，源码修复，待发版）

1.29.41 之后现场反馈「频谱和瀑布图没有」。**实测**：`/WSspectrum` 的 850 个 bin **全是 255**
（`min=max=mean=255`），`data.s_meter = 255` 也被钳在顶。

**根因**：`engine._update_spectrum()` 直接把 int16 原值（±32768）拿去做 FFT，`power` 比
dBFS 高约 90 dB（`10·log10(32768²)`），每个 bin 都越过 `DB_CEIL=-10` 被钳成 255 →
瀑布一色、FFT 线贴顶边（= 「没有」）。S 表的通带功率同源，所以恒 255。

**修复**（`backends/rtlsdr/engine.py`）：

- FFT 前先 `/32768.0` 归一化到 ±1（`power` 即 FS²，dB 即 dBFS）；
- 850 bin 改为按等宽分组求**平均功率**再转 dB（原来对 dB 求平均，会把只有一两个 bin
  的窄信号在 9.6-bin 的组里拉暗）；
- 显示窗改成**自适应噪声底**：每帧取 850 bin dBFS 的第 20 百分位作噪声底（变低立即跟随、
  变高 0.05/帧慢跟随），`噪声底+1 dB` → 0，向上 30 dB → 255。实测安静频段
  p10..p99 只差 ~7 dB、绝对电平又随增益/天线/波段漂移，固定的 −100…−10 dB 窗会把 30 dB
  动态压成 1/3，瀑布依然亮成一色。修复后盒子实测（14.074 MHz USB）：字节
  `min 0 / mean 15 / max 85..185`（暗噪声底 + 可见峰），`s_meter = 186`；界面默认
  floor=5 / ceil=220 的滑块刻度正好对得上。
- 回归：`tests/test_rtlsdr_engine.py::SpectrumScaleTests`（10% FS 纯音 → 暗底+亮峰、S 表不靠顶；
  噪声+信号 → 中位 < 40、峰值 > 200、均值 < 30）；假设备 `tests/rtlsdr_fakes.py` 补了一块
  小噪声底（没有噪声时 p20 会贴到 FFT 泄漏底，纯音旁瓣被整片拉亮）。
