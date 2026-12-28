# IC-705 模式：WFM 与 DV / 第三方增强固件（BI1BIF）

**最后更新**: 2026-12-28（来源：IC-705 用户现场反馈，MRRC 1.29.42）

## 1. CI-V 模式字节（十六进制）

Icom CI-V `0x04`（读模式）/ `0x06`（设模式+滤波）里的 mode 字节是**十六进制**：

| 名称 | 字节 |
| --- | --- |
| LSB / USB / AM | `0x00` / `0x01` / `0x02` |
| CW / RTTY | `0x03` / `0x04` |
| FM / WFM | `0x05` / `0x06` |
| CW-R / RTTY-R | `0x07` / `0x08` |
| PSK / PSK-R（IC-7610/7760） | `0x12` / `0x13` |
| **DV** | **`0x17`** |

> 2026-12-28 之前本仓 IC-705 profile 把 DV 写成十进制 `17`（= `0x11`），IC-7610 的
> PSK 写成 `12/13`（= `0x0C/0x0D`）。电台拨到 DV 时回 `0x17`，旧表查不到 →
> 界面显示 `M17`（“DV 状态不同步”）。现已改为 `0x17` / `0x12` / `0x13`。

## 2. 网页模式循环：IC-705 增加 WFM / DV

`CivModelProfile.ui_modes` 按型号给网页模式循环表。IC-705：
`LSB / USB / CW-U / AM / FM / WFM / RTTY-L / DV`（IC-7300 / MK2 保持原表）。
所以 IC-705 现在可以在网页上选到 WFM 与 DV，服务端按 `0x06` / `0x17` 下发，
轮询（`0x04`）回读也按同一张表回显。

## 3. BI1BIF 增强固件的 DMR / YSF / P25：为什么 CI-V 只能看到 FM

IC-705 刷 BI1BIF 第三方固件后，MODE 菜单里连按 DV 可在 DV → DMR → YSF（C4FM）→
P25 之间循环（仅接收、明文）。但看固件源码（`samples/dmr-ui.c`、
`tools/verify_705_dmr_ui.py`）：

- 电台内部模式编号 `7` = FM、`9` = DV（`plain_fm()` / `verify_705_dmr_ui` 的断言）；
- 进入 DMR / YSF / P25 接收时，固件把电台上成 **FM**（`mode_select` 到 FM，必要时
  关掉 data 位），只是把面板模式标签的绘制替换成 `DMR` / `YSF` / `P25`
  （`dmr_mode_text(mode==7 && !data && active())`）；
- CI-V 报的就是 FM 字节 `0x05` —— **没有字段能区分三者**。

因此：

- MRRC 在电台处于 **DV** 时显示 `DV`（本轮修复后）；切到 DMR/YSF/P25 接收时
  CI-V 是 FM，MRRC 会显示 `FM`；
- 网页无法下发切换三个数字子模式（CI-V 没有这条命令），只能在电台面板上用
  MODE → DV 循环；要 MRRC 识别子模式，需要固件在 CI-V 里暴露它（例如用保留的
  mode 字节），这不在本仓范围内。

顺带：这在 Icom 官方 IC-705 上也一样 —— WFM 是接收模式，DV 是 D-STAR 数字语音；
第三方固件把 DMR/YSF/P25 接收挂在 FM 上属于它的实现选择。
