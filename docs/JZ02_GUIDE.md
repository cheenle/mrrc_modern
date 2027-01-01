# JZ02_V10 4G WiFi 棒 — MRRC Modern 设备指南

> 对外网页版：<https://www.vlsc.net/mrrc_modern/jz02.html>（内容与本文一致）
>
> 刷机镜像：<https://www.vlsc.net/mrrc_modern/downloads/jz02v10-mrrc-full.img.zst>
> （435,446,313 B ≈ 415 MB，sha256 `0210ee6b6ea400c0cae6f073d3b5f7ef6dea39310db6d21e8af5d65afe8bfa32`）
> 刷机工具包：<https://www.vlsc.net/mrrc_modern/downloads/jz02v10-mrrc-flash-tools.tar.zst>

一台 $20 级别的 4G WiFi 棒（高通 MSM8916），刷上 mainline Debian 13，跑 MRRC Modern
的 **SunSDR2 DX 纯网络后端**。本文从设备选择一路讲到性能、刷机、使用——
**4G 调制解调器部分尚未完成**（§6）。

---

## 1. 设备选择

### 1.1 这台是什么

| 项 | 值 |
| --- | --- |
| 设备树 model | `jz02-v10 4G Modem Stick`（`thwc,jz02v10`） |
| SoC | 高通 **MSM8916**（4× Cortex-A53，aarch64） |
| 内存 | 512 MB（可用 378 MiB —— 85 MiB 留给 modem `mpss`） |
| 存储 | 3.6 GiB eMMC（`/dev/mmcblk0`，3,909,091,328 B） |
| 无线 | 4G LTE（MSM8916 内置 modem，**未通**）+ 2.4 GHz WiFi（WCNSS，已通） |
| 接口 | USB（OTG / 串口 ACM）、SIM 卡槽 |

### 1.2 为什么选 MSM8916 的棒子

**这些「4G 随身 WiFi / 网卡棒」里最便宜的一票硬件，恰好是主线 Linux 支持最成熟的一票。**

- **OpenStick 社区**（msm8916-mainline）已把 mainline Linux 跑通：`lk2nd/lk1st` 引导、
  mainline 内核（这台跑 `6.18.70-msm8916-ninethree`）、Debian 镜像（Ninethree093
  `MSM8916-Linux-Actions`）。
- 同方案的棒子很多（UFI001C、UZ801、MF601 …），**dtb / boot.img 是按机型生成的**——
  先确认板子型号（`/proc/device-tree/model`），再找对应 dtb。这台是 `msm8916-thwc-jz02v10.dtb`。
- 注意选 **512 MB RAM** 的版本（另有两种内存配置的变体）；379 MiB 可用对纯网络 SDR 后端够用，
  但跑不了重东西（没有 FT8 原生库、没有桌面）。

### 1.3 这台的用途

一个「把 SunSDR2 DX 挂到网上」的小盒子：网线/USB 都不接电台，只走 **WiFi 到家里的
路由器**，电台（SunSDR2 DX）在同一个 LAN 上，通过 UDP 50001/50002 全网络收 IQ、解调、
出音频和频谱。任何浏览器/手机打开盒子上的 MRRC Modern 网页即可听、看、调谐。

---

## 2. 系统与分区

```
PBL → sbl1 → aboot (自建 lk1st) → boot (Debian boot.img) → rootfs (ext4)
```

GPT 是 OpenStick 的 14 分区布局：

| 分区 | 起始扇区(512B) | 大小 | 字节偏移 |
| --- | ---: | ---: | --- |
| cdt | 131072 | 4 | 0x4000000 |
| sbl1 | 262144 | 1024 | 0x8000000 |
| rpm | 263168 | 1024 | 0x8080000 |
| tz | 264192 | 2048 | 0x8100000 |
| hyp | 266240 | 1024 | 0x8200000 |
| sec | 267264 | 32 | 0x8280000 |
| modemst1 | 267296 | 4096 | 0x8284000 |
| modemst2 | 271392 | 4096 | 0x8484000 |
| fsc | 275488 | 2 | 0x8684000 |
| fsg | 393216 | 4096 | 0xc000000 |
| aboot | 524288 | 2048 | 0x10000000 |
| boot | 526336 | 131072 | 0x10100000 |
| devinfo | 657408 | 2048 | 0x14100000 |
| rootfs | 659456 | 6975455 | 0x14200000 |

- **aboot**：自建 `lk1st`（msm8916-mainline/lk2nd main 编译、qtestsign 签名，1 MB）
- **boot**：Ninethree093 的 Debian `boot.img`（Android boot 格式；内核 + `msm8916-thwc-jz02v10.dtb` + initramfs + cmdline）
- **rootfs**：ext4 3.3 GiB，UUID `af0f3af3-5105-4f22-bdf0-29de1b83ff76`
- **基带分区**：`modemst1/2`、`fsc`、`fsg` 已从原厂 EDL 备份恢复；53 个 modem 固件文件在 `/lib/firmware`

---

## 3. 性能

### 3.1 问题：一台 A53 跑 SDR 服务端

SunSDR2 DX 是**纯网络** SDR 后端：电台每秒往盒子推 96k–768k 采样率的 24-bit IQ 流
（96k 时 480 包/秒 ≈ 576 KB/s），**FFT 频谱、通道滤波、解调、去抽取全部在服务端算**。
Cortex-A53 单核跑 96k 解调就 ~65 %，384k/768k 直接打满单核 100 %，事件循环被拖住，
连 WebSocket 都开始迟到。

### 3.2 参考：孔雀石（Malachite）这类 DDC 架构

DDC 类 SDR（孔雀石、FlexRadio、SunSDR 的 PC 软件）都有一条共同路线：**前端先把宽带
IQ 抽取到固定的低速率（~48 kHz），再在低速域解调**——解调成本与显示带宽脱钩。
我们照这个思路加了软件**多速率抽取前端**：

- 非 WFM 模式且采样率是 48 kHz 整数倍（96k/192k/384k/768k）时，先 `firwin`（通带 10 kHz /
  阻带 24 kHz）+ `upfirdn` 流式抽取到 48 kHz 再解调；
- WFM（±100 kHz）保持原采样率（它需要大带宽）；
- 抽取后 work_rate == audio_rate，跳过了原来的 soxr 重采样。

### 3.3 做了哪些优化（2027-01-01）

| 项 | 效果 |
| --- | --- |
| `protocol.unpack_iq_24bit`：u16 字重组 + 移位符号扩展 | 476 → 235 µs / 包 |
| `dsp.iq_to_spectrum`：Hann 窗/频谱网格缓存、`scipy.fft`、`uint8.tolist()` | 4.1 → 1.5 ms / 帧 |
| `scope_handler.get_spectrum_binary`：numpy clip → uint8 → tobytes | 1.9 → 1.0 ms |
| `dsp._FirFilter`：complex64 taps、复用缓冲 | 2.5 → 1.7 ms / 块 |
| FM/AM 音频 FIR 走 `np.convolve`（替代慢的 `scipy.lfilter` 路径） | 3.7 → 1.4 ms |
| S 表 `np.vdot`、`isfinite().all()` 代替双 `nan_to_num` | 225 → 32 µs |
| `engine`：IQ 按 demod 块批量解码（`_batch_bytes`） | 减少每包开销 |
| `_sec_mode()` 记忆化（原来每包一次 `os.getenv`） | 384k 时省 6 % 核 |
| `host_perf.read_procs`：进程名取 `/proc/<pid>/stat` 的 comm，只有 python* 才读 cmdline | 性能页 ~12 % → <1 % |
| **DSP 子进程 worker**（`MRRC_SUNSDR_DSP_WORKER=1`） | 主进程只留 UDP 收包 / WS / HTTP / 轮询；worker 吃解包 + 频谱 + 解调，走 stdin/stdout 二进制帧（W_IQ → S_AUDIO / S_SPEC_REQ → S_SPECTRUM）。`S_READY` 预热门（worker 起 ~5 s 导入 numpy/scipy，就绪前 IQ 直接丢，不排队旧音频）；积压 ≥64 块丢新 IQ |

### 3.4 实测（单核百分比；这台 jz02v10 上量）

| SPAN | 拆分前（单进程单核） | 现在 主进程 | 现在 worker |
| --- | ---: | ---: | ---: |
| 48k | ~72 % | 61–62 % | 18–19 % |
| 96k | ~67 % | 58 % | 34 % |
| 192k | ~82 % | 67 % | 38 % |
| 384k | **~105 %（打满）** | 80 % | 63 % |
| 768k | **~100 %（打满）** | 87 % | 86 % |

384k/768k 不再有任何一个核被占满，事件循环有喘气。**实操建议**：默认 96k；看宽带
（WFM）才切 384k；768k 两核都 ~85 %，能跑但紧了。

### 3.5 路上修掉的两个现场 bug（记一笔）

- **音频 0.9768× 越听越迟**：IQ 批量是「≥ 下限」的存量（19200 B = 3200 样本）而解调块
  是 3125 样本，每批只取一块 → 每批泄漏 75 个样本，音频以 0.977× 实时速率产出，客户端
  jitter buffer 每分钟落后 ~1.4 s（4 分钟 → 5.5 s）。修法是**每批消费所有完整块**
  （engine `_handle_iq` 与 worker `_RxCore.feed_raw` 都改），回归 `BlockDrainTests`。
- **S 表 221↔0 快速闪动**：合成频谱 fallback 的 `update_from_radio_state()` 把
  `scope.s_meter` 的 -1 哨兵永久改成具体值；SunSDR 的 scope 帧本不带 S 表字节，
  `_on_scope_frame` 又把陈旧值盖回 radio state，跟 CAT 轮询交替。修法是 fallback 帧
  生成完立即还原 `scope.s_meter`。

---

## 4. 刷机

### 4.1 文件

| 文件 | 说明 |
| --- | --- |
| `jz02v10-mrrc-full.img.zst` | **整盘镜像**：解压 3,909,091,328 B（全盘 raw），zstd 压缩 **415 MB**（435,446,313 B）；sha256 `0210ee6b…fe8bfa32`。内含：Debian 13 + MRRC Modern + SunSDR 优化；**重编内核**（`CONFIG_SND_USB_AUDIO=y` + `CONFIG_USB_SERIAL_CP210X=y`，FT-710 USB 可用）、Ninethree 补丁的 wcn36xx 模块、FT4222 udev 规则、mrrc 在 dialout/audio/plugdev 组、`RuntimeWatchdogSec=30s`、`/usr/local/lib/libsdr_dsp.so`、librtlsdr0；env 默认 FT-710（`MRRC_RADIO_MODEL=ft710`、`/dev/ttyUSB0`、38400）、`/etc/usb-mode=host`；rootfs 已精简（去掉 docker/containerd、LLVM/Mesa、gcc/g++/binutils、git、pip 缓存、开发头文件与 venv 的 pip/tests）—— 使用量 ~900 MB（原 1.9 GB），空闲块已清零 |
| `jz02v10-mrrc-flash-tools.tar.zst` | 刷机工具：`flash.sh`、打过补丁的 `edl/`（PBL Sahara 要特判）、`sahara_host.py`、README |

### 4.2 步骤（EDL / 9008）

1. **进 9008**：断电，按住复位键（或短接）同时插 USB，主机 `lsusb` 出现 `05c6:9008`。
   （如果出现的是 `05c6:9091`（Qualcomm diag 模式）：`cd ~/jz02/edl && sudo -n ~/jz02/venv/bin/python qc_diag.py sahara` 一键切到 `05c6:9008`）
2. **刷**：

   ```bash
   tar -xf jz02v10-mrrc-flash-tools.tar.zst
   cd jz02v10-flash-tools
   bash flash.sh /path/to/jz02v10-mrrc-full.img.zst
   ```

   它做：`zstd -d` 解压（要 ~4 GB 临时空间）→ `sudo python edl/edl.py wf <raw>`
   （从 sector 0 整盘写 → 含主/备 GPT + 全部分区）→ `edl.py reset`。
   中途失败不要紧：设备还在 9008，重跑即可。
   **实测**（2027-01-01 第二根新棒子）：`edl.py rf` 备份 4 分 26 秒（3.9 GB，~18 MB/s）；
   `flash.sh` 全程 **12 分 47 秒**（解压 + 整盘写 3.9 GB + 复位）。
3. 拔插重启：首启 1–2 分钟（systemd 生成 machine-id、NetworkManager 连 WiFi），
   然后 `https://<IP>:8888` 可访问。

**手动等价命令**（有 `~/jz02/venv` 的主机）：

```bash
zstd -d jz02v10-mrrc-full.img.zst
sudo -n ~/jz02/venv/bin/python edl/edl.py wf jz02v10-mrrc-full.img
sudo -n ~/jz02/venv/bin/python edl/edl.py reset
```

**刷前备份目标机**（第一次刷某根棒子时强烈建议）：

```bash
sudo -n ~/jz02/venv/bin/python edl/edl.py rf backup_before.img   # 整盘 3.9 GB
```

**用 edl 只读/只写单个分区**：`edl.py r <分区> <file>` / `edl.py w <分区> <file>`；
从整盘镜像里切分区在宿主机上 `dd if=full.img bs=512 skip=<起始扇区> count=<大小> of=…`。

### 4.3 注意事项

- 整盘覆盖一切（GPT、bootloader、基带分区、rootfs）。
- **克隆到另一根同款棒子**时 `modemst1/modemst2/fsc/fsg` 是这台设备的基带数据（含 IMEI）；
  目标机若有自己的原厂备份，刷完单独 `w` 回那 4 个分区。
- 镜像里 `/etc/machine-id` 已清空（首启自动生成新 ID）；SSH host key 保留。
- 镜像里 WiFi profile 是 `CMCC-cnham`（WPA2，密码 `********`，已脱敏）——换了环境要重配。
- 4G 未通（见 §6），不必期待插 SIM 就能上网。

---

## 5. 使用

### 5.1 镜像里带的默认配置

- **root 密码** `********`（串口/ttyMSM0/SSH；已脱敏，见镜像内 `/etc/shadow`）；`/root/.ssh/authorized_keys` 有 ham 的公钥
- **Web**：`https://<设备IP>:8888`（自签证书），密码 `********`（已脱敏，见 env 的 `MRRC_WEB_PASSWORD`）
- **服务**：`mrrc-modern.service`（User=mrrc，`EnvironmentFile=/opt/mrrc_modern/env/mrrc.env`）
  日志 `/opt/mrrc_modern/logs/server-stdout.log`
- **`/opt/mrrc_modern/env/mrrc.env`**：

  ```
  MRRC_WEB_HOST=0.0.0.0
  MRRC_WEB_PORT=8888
  MRRC_WEB_PASSWORD=********
  MRRC_RADIO_MODEL=ft710
  MRRC_SERIAL_PORT=/dev/ttyUSB0
  MRRC_BAUD_RATE=38400
  MRRC_AUDIO_RX_DEVICE=
  MRRC_AUDIO_TX_DEVICE=
  MRRC_SUNSDR_HOST=192.168.1.53     # SunSDR2 DX 的（切回 sunsdr2dx 时用）
  MRRC_SUNSDR_SEC=1
  MRRC_SUNSDR_IF_OFFSET=0
  MRRC_SUNSDR_SAMPLE_RATE=96000
  MRRC_SUNSDR_DSP_WORKER=1
  MRRC_ALLOW_UNVERIFIED_TX=1
  ```

  | 变量 | 含义 |
  | --- | --- |
  | `MRRC_RADIO_MODEL=ft710` | **镜像默认**：FT-710（USB 串口 + 声卡）；改 `sunsdr2dx` 回 SunSDR2 DX（配 `MRRC_SUNSDR_HOST`） |
  | `MRRC_SERIAL_PORT=/dev/ttyUSB0` | FT-710 的 CAT 口（CP2105 的 `ttyUSB0`；`ttyUSB1` 静默） |
  | `MRRC_BAUD_RATE=38400` | FT-710 出厂 CAT 速率 |
  | `MRRC_SUNSDR_HOST` | 电台 IP（**换电台改这里**） |
  | `MRRC_SUNSDR_SEC=1` | MCU 97 / ExpertSDR3 2.0 的 SEC 产品密钥通道（必须） |
  | `MRRC_SUNSDR_IF_OFFSET=0` | 已对齐 `SEC_PREFERRED_IF_HZ`（24100），频谱 VFO 居中 |
  | `MRRC_SUNSDR_SAMPLE_RATE=96000` | 初始 span 采样率；网页里还能改 |
  | `MRRC_SUNSDR_DSP_WORKER=1` | DSP 子进程（§3.3） |
  | `MRRC_ALLOW_UNVERIFIED_TX=1` | sunsdr2dx 是未验机型，默认只收不发——这里显式打开发射 |

- WiFi：NetworkManager profile `CMCC-cnham`，开机自动连；`wifi-ap` / `wifi-relay` 已禁用
- USB gadget：`usb-gadget-setup` 里 RNDIS 网卡已注释（只留 ACM 串口 `/dev/ttyACM*`）；`/etc/usb-mode=host`
  —— 插 FT-710 用的 host 模式（此时 ACM 串口不在；`usb-mode device` 切回）
- **FT-710 USB 已就绪**：内核内置 `CONFIG_SND_USB_AUDIO=y` + `CONFIG_USB_SERIAL_CP210X=y`
  （`/dev/ttyUSB0` + C-Media 声卡），`/etc/udev/rules.d/60-ft4222.rules` 给 FT4222，
  `mrrc` 在 `dialout,audio,plugdev` 组；`RuntimeWatchdogSec=30s`（硬冻结 30 s 自复位）

> 文档/网页里所有凭据已脱敏为 `********`。镜像里的实际值：Web 密码 = `/opt/mrrc_modern/env/mrrc.env` 的
> `MRRC_WEB_PASSWORD`；root 密码 = `/etc/shadow`；WiFi PSK = `/etc/NetworkManager/system-connections/CMCC-cnham.nmconnection`。

### 5.2 开机后怎么确认活着

```bash
systemctl status mrrc-modern
tail -f /opt/mrrc_modern/logs/server-stdout.log
# FT-710 的期望日志（镜像默认）：
#   Connected to FT-710 (ID=0800) on /dev/ttyUSB0
#   IF poll: vfo_a=7050000 Hz
#   scope_pipe: first frame received — spectrum active (span=7, s_meter=124, wf1_max=148)
#   Using radio USB audio input: [0] USB Audio Device: - (hw:0,0)
#   RX audio broadcast active: Opus, 1 clients, peak=…
# SunSDR2 DX 的期望日志：
#   SunSDR engine: DSP worker started (pid …)
#   SunSDR DSP worker ready (import ~5.5 s)
#   以及周期性一行：RX loop shape: 50.0 ticks/s, 20 ms of audio per tick (real-time) …
```

`RX loop shape` 是这条链路最有用的一行：`20 ms of audio per tick (real-time)` = 实时；
`QUANTIZED burst` / `backlog` 说明音频路径被什么堵住了。

### 5.3 改电台地址 / 换 WiFi / 重启服务

```bash
nano /opt/mrrc_modern/env/mrrc.env     # 改 MRRC_SUNSDR_HOST 或 MRRC_WEB_PASSWORD 等
systemctl restart mrrc-modern
```

WiFi 用 `nmcli device wifi list` + `nmcli device wifi connect <SSID> password <pwd>`；
或直接改 `/etc/NetworkManager/system-connections/`（`nmcli connection up <name>`）。

### 5.4 网页里

- 地址 `https://<IP>:8888`，登录密码 `********`（自签证书，浏览器要手动信任）
- ☰ 菜单 → 连接设置 → 电台型号应是 **SunSDR2 DX**；串口/音频设备都留空（纯网络后端）
- SPAN 下拉：48k / 96k / 192k / 384k / 768k —— 按 §3.4 的 CPU 预算选
- 已知无害的日志：`RX gain +8 dB is clipping the signal`（音频电平里 RX 增益设太高，
  网页里调回去就好）；`remote not found`（没插蓝牙遥控器）

### 5.4 接 FT-710（USB，镜像默认配置）

1. `usb-mode host`（已写进镜像）；插 FT-710（经 hub）→ `lsusb` 应看到
   `10c4:ea70` CP2105、`0403:601c` FT4222、`0d8c:0013` C-Media
2. `/dev/ttyUSB0` = CAT（`ID;`→`ID0800;`；ttyUSB1 静默）；`/proc/asound/cards` = C-Media
3. env 已是 `MRRC_RADIO_MODEL=ft710` / `MRRC_SERIAL_PORT=/dev/ttyUSB0` / `MRRC_BAUD_RATE=38400`
   → `systemctl restart mrrc-modern`
4. 成功判据就是 §5.2 那几行（Connected to FT-710 … / IF poll … / scope_pipe first frame … / RX audio broadcast …）
5. 回 SunSDR2 DX：env 改 `MRRC_RADIO_MODEL=sunsdr2dx` + `MRRC_SUNSDR_HOST=<IP>` → restart；
   `usb-mode device` 可拿回 USB ACM 控制台
6. 排障：`/dev/ttyUSB*` 没有/`no soundcards` → 内核没带 CP210X/SND_USB_AUDIO（要 §3 重编）；
   FT4222 打不开 → 60-ft4222.rules + udev trigger；Permission → mrrc 组

---

## 6. 4G — ⏳ 待完成

**现状（2027-01-01）：4G 没通，`mmcli -L` 显示 `No modems were found`。**

已完成的准备：

- 原厂 EDL 备份里的基带分区已写回：`modemst1` / `modemst2` / `fsc` / `fsg`
- modem 固件 53 个文件放进了 `/lib/firmware`（`mba.mbn`、`modem.mdt`、`modem.b00..`、`wcnss.*` 等）
- 内核 `CONFIG_QCOM_Q6V5_MSS=m`、`CONFIG_QRTR=y`、`CONFIG_QRTR_SMD=y`；`qcom_q6v5_mss`、
  `qcom_q6v5` 已加载，`/sys/class/remoteproc/` 里 **remoteproc1（4080000.remoteproc，MSS）可见**
- 装了 `modemmanager`、`rmtfs`、`libqmi-utils`（`qmicli`）、`qrtr-tools`

缺的东西：

1. **MSS remoteproc 没被拉起**：`remoteproc1` 是 available 状态，但 dmesg 没有
   `Booting fw image mba.mbn` / `modem.mdt` 那一串
2. **rmtfs 是 inactive**：它的 drop-in 条件是 `ConditionPathExists=/dev/disk/by-partlabel/modem`
   —— OpenStick 的新分区表里**没有叫 `modem` 的分区**（原厂分区表有一个 64 MB 的 `modem`）；
   `fsg`/`modemst1`/`modemst2` 在，但 rmtfs 要的是 remoteproc 提供的文件服务
3. **`pd-mapper` / `tqftpserv` 没装**（mainline 的 modem 链路一般要 `rmtfs` + `pd-mapper`）
4. 上述通了之后才轮到：SIM 识别 → 数据连接（rmnet/wwan）→ 最后才是「插卡上网」

下一步（要做的时候）：

- 弄清 mainline MSM8916 上让 `qcom_q6v5_mss` 真正 boot 的条件（firmware 命名/路径、
  `qcom,mss` 资源、mpss 内存预留已在：内核 cmdline 里保留了 85 MB）
- 给 `rmtfs` 换条件/绑定分区（或把 `modem` 分区名用 GPT 名字对上）
- 装 `pd-mapper`，用 `qmicli -p --dms-get-ids` 验证 modem 出来
- 修通后再把 `mmcli` / ModemManager 的 SIM / 数据串起来

在此之前：**别把这张 SIM 卡/4G 当可用功能**，这台的定位是 WiFi 上的 SunSDR2 DX 小盒子。

---

## 附：文件与命令速查

| 什么 | 在哪里 |
| --- | --- |
| 整盘镜像 | `https://www.vlsc.net/mrrc_modern/downloads/jz02v10-mrrc-full.img.zst` |
| 刷机工具包 | `https://www.vlsc.net/mrrc_modern/downloads/jz02v10-mrrc-flash-tools.tar.zst` |
| ham 上的刷机套件 | `~/jz02/image/jz02v10-mrrc-flash/` |
| 原厂整盘备份 | `ham:~/jz02/backup/stock_full.bin`（+ `parts/`） |
| 本机源码 | 本仓库（`backends/sunsdr/`、`host_perf.py`、`scope_handler.py`、`server.py`） |
| 设备 | `root@192.168.1.69`（密码 `********`）；Web `https://192.168.1.69:8888` |
