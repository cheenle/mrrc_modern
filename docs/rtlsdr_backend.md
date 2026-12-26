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
