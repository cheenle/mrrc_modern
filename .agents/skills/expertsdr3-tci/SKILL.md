---
name: expertsdr3-tci
description: 启动 ExpertSDR3 并用它的 TCI 服务端驱动 SunSDR2 DX —— 当需要「让厂商软件自己连电台、我们只通过 TCI 收发频率/模式/PTT/音频/频谱」，或者要复现厂商会话（抓 SEC 握手）时使用。含 EESDR3 不会自动连接这个坑、TCI 的 hello 与命令全集、以及本仓的接入点（backends/sunsdr/tci.py）。
---

# ExpertSDR3 + TCI

## 为什么会有这个 skill

SunSDR2 DX 的**完整功能**（发射调制、PA 使能、MON、VOX、CW、天线开关）
由厂商客户端在**连接期**通过 `0x0002` 加密帧下发；我们自己的引擎虽然能起流、能听、
能点亮 TX 灯，但**没有那段会话状态就不出功率**（`docs/sunsdr2dx-sec-decrypt-plan.md`）。

两条出路：

1. **解厂商的加密帧**（重、但彻底）—— 需要**一次从 EESDR3 启动开始的抓包**；
2. **让 EESDR3 去连电台**，我们通过它的 **TCI 服务端**接入（轻、立即可用）。

本 skill 覆盖第 2 条，以及第 1 条所需要的那次抓包怎么做。

## 一、EESDR3 不会自动连接（踩过的坑）

```bash
open -a ExpertSDR3          # 启动
```

启动后它**停在设备列表/主界面，不会自己连**。实测：只 `open` 不管它，抓包里只有电台每 2 秒一次的
广播（`32ff 011a 6e4e …`，24 字节），**一个客户端包都没有** —— 也就是说没有握手、拿不到会话密钥、
TCI 也不会起来。

所以 **必须有一个人（或 AppleScript UI 脚本）在界面上点一次连接**：

```applescript
-- 连上之后 quit 也要给它时间
tell application "ExpertSDR3" to activate
-- 手动：点设备列表里的 "SunSDR2DX" → Connect
```

真要在无人值守下跑，得先用 UI 自动化把"记住上次设备并自动连接"打开
（Settings → Device → Auto connect），这一步只能在有屏幕时做一次。

## 二、抓一次完整的厂商会话（路线 B 用）

```bash
# 1) 停 MRRC，空出电台
cd ~/HAM/hub/mrrc_modern && ./stop.sh
# 2) 开抓包（不限长度）
sudo tcpdump -i en0 -n -s 0 -w /tmp/hs.pcap 'host 192.168.1.53'
# 3) 打开 EESDR3 并【手动连接】，等瀑布出来、听到声音（约 10 s）
open -a ExpertSDR3
# 4) 收工，恢复 MRRC
sudo pkill -f "tcpdump -i en0"; pkill -9 -f ExpertSDR3; ./start.sh
```

判据：抓包里能数出**客户端发出的握手段**（`32ff 0a00` / `32ff 0b00` 等 arg=0/arg=1 的帧）。
有握手才谈得上按 `docs/sunsdr2dx-protocol.md` §11.4 复现密钥。

## 三、TCI 服务端

ExpertSDR3 自带 TCI 服务端（Settings → TCI），默认 **`0.0.0.0:50001`**。
传输是 **WebSocket**（`ws://主机:50001`），协议为**纯文本 + 二进制混合**，格式：`命令:参数;`。

### 连上就会收到 hello（真实抓取见 `docs/tci-hello-expertsdr3-2.0.2.txt`）

```
protocol:ExpertSDR3,2.3;
device:SunSDR2DX;
receive_only:false;
trx_count:3;
channels_count:2;
vfo_limits:0,160000000;
modulations_list:AM,LSB,USB,CW,NFM,WSPR,FT8,...
iq_samplerate:48000;
audio_samplerate:48000;
dds:0,7009600;
if:0,0,40400;
vfo:0,0,7050000;
...
ready;                       ← 当前 2.0.2 的 hello 结束标志（旧抓包为 start;）
```

### 常用命令

| 命令 | 说明 |
| --- | --- |
| `vfo:0,0,7050000;` | TRX 0 / 通道 0 的中心频率（Hz） |
| `modulation:0,LSB;` | 模式（取值见 `modulations_list`） |
| `trx:0,true;` | TRX 0 发射（PTT）—— 释放用 `false`，**必须有释放路径** |
| `tune:0,true;` | 调谐载波 |
| `drive:0,50;` | 驱动/功率（0–100） |
| `mon_enable:0,true;` `mon_volume:0,-20;` | 监听 |
| `audio_start:0;` / `audio_stop:0;` | 开/关 RX 音频流 |
| `iq_start:0;` / `iq_stop:0;` | 开/关 IQ 流（频谱） |
| `tx_stream:0,true;` | 开 TX 音频上行 |
| `cw_macros_speed:30;` `cw_macro:…` | CW |

### 二进制帧（音频/IQ）

小端 64 位头 + 32 位长度 + `float32` 样本；头里打包了接收机号、通道、采样率与类型
（1=IQ、2=RX 音频、3=TX 音频）。类型 3 的方向是**我们发给它**，其余是它发给我们。

### 最小验证

```bash
.venv/bin/python - <<'PY'
import asyncio
from backends.sunsdr.tci import TciClient
async def main():
    async with TciClient("127.0.0.1", 50001, timeout=5) as client:
        print(client.device, client.samplerate, len(client.hello))
asyncio.run(main())
PY
```

## 四、本仓的接入点

- `backends/sunsdr/tci.py` —— TCI 客户端（hello 解析、命令拼装、二进制帧拆包）。
- 规划中的开关：`MRRC_SUNSDR_TCI=host:port` —— 设了就**不碰 UDP 协议**，
  频率/模式/PTT/音频全部走 TCI，EESDR3 负责电台侧的一切。
- 这条路径同样满足 AD-019：`trx:0,false` 是唯一释放路径，断线必须发。

## 五、无人值守为什么做不成（2026-12-10 实测记录）

想让"agent 自己把 EESDR3 连上"，四条路全试过：

| 尝试 | 结果 |
| --- | --- |
| `open -a ExpertSDR3` 等 22 s | 抓包里**只有电台的 24 字节广播**，客户端一个包都没有 → 停在界面等人点 |
| AppleScript / System Events 点 UI | `count of windows = 0` —— Qt 应用不暴露 AX 窗口，`window 1` 报 -1719 |
| 找"自动连接"配置项 | `~/Library/Preferences/Expert Electronics/ExpertSDR3/<序列号>.json` 里只有 `auto_preamp`/`agc_auto`/`spectrumAutoPos`，**没有 auto-connect** |
| 命令行参数 | 二进制里只有 `--check`/`--dd`/`--update` 之类，没有连接开关 |
| 盲发键盘（Tab/Down/Return） | 无反应（前台其实是 Chrome，而且 `screencapture` 报 `could not create image from display` = 没有屏幕录制权限） |

结论：**必须有一个能看见屏幕的人点一次连接**，或者在 系统设置 → 隐私与安全性 →
「辅助功能」+「屏幕录制」里给运行 agent 的终端授权（授权后上面第 2、5 条才有意义）。

这也是为什么 TCI 路线要求"先让 EESDR3 连上"—— TCI 服务端只在它连上电台后才有内容。

## 六、「无法识别固件」的真实原因（2026-12-10 现场，已复现两次）

症状：EESDR3 能启动、能看到设备，但连接时报**无法识别固件**；电台本身完全正常
（我们的只读探针能拿到 `serial=20078 @ 192.168.1.53`，SEC 握手也成功）。

原因：应用级设置文件被写坏成 **0 字节**。

```
~/Library/Preferences/Expert Electronics/ExpertSDR3/
    sdr_app_settings.json.json        0 B
    sdr_app_settings.json.json.back   0 B
    sdr_app_settings.json.json.md5    0 B     ← md5 至少应 16 B
```

EESDR3 读不出上一次的设备/固件状态，`; firmware=` 字段为空 → `firmwareRequired`
→ 弹「无法识别固件」。**电台没坏，是它自己的缓存坏了。**

处理（可回滚）：

```bash
cd "$HOME/Library/Preferences/Expert Electronics/ExpertSDR3"
mkdir -p /tmp/eesdr_cfg_bak && cp -p sdr_app_settings.json.json* /tmp/eesdr_cfg_bak/
rm -f sdr_app_settings.json.json sdr_app_settings.json.json.back sdr_app_settings.json.json.md5
# 设备档案 EED<序列号>.json（几 MB，含所有界面/记忆频道设置）不要动
open -a ExpertSDR3      # 用默认值重建，随即恢复正常
```

2026-12-06 那次「刷完固件识别不到」是同一类问题的另一面：**旧实例带着刷机前的缓存**，
必须把 EESDR3 及其 `Firmware` 助手进程全部退掉再重开。

## 七、TCI 服务端的实际监听（2026-12-10 实测）

| 进程 | 端口 | 说明 |
| --- | --- | --- |
| `SdrApplication` | **TCP *:50001** | TCI 服务端 |
| `ExpertSDR3` | TCP *:50040 | 图形界面 |

**50001 是 WebSocket 服务，不是裸 TCP**。裸 TCP 上等待或发送 `protocol:…`/`ready;` 都是 0 字节，
因为服务端在等 HTTP Upgrade。应连接 `ws://127.0.0.1:50001`；当前 2.0.2 的 hello 以
`ready;` 结束（旧抓包的 `start;` 也要兼容）。本仓 `TciClient` 已支持两种结束符，
并为每次 hello 读取设置超时。2026-12-18 真实验收读取到 64 个 hello 键、48 kHz 与三个 RX 状态。
