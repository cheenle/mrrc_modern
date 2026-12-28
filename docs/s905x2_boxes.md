# Amlogic S905X2 盒子（MECOOL KM9 Pro / X96-Max-2G）安装备忘

**最后更新**: 2026-12-28（来源：用户反馈 — IC-705 + MECOOL KM9 Pro S905X2，Armbian 27.02 trixie / 内核 6.18.68-ophub / MRRC 1.29.42）

W103D 的官方镜像是**专烤给 S905L3A（W103D）**的；同一颗 S905X2 的零售盒子
（MECOOL KM9 Pro、X96-Max-2G 等）可以用同一份用户态服务跑 MRRC，但**板级启动**
和板载 Wi-Fi 是平台自己的事。这份文档收集现场踩过的坑，写给要拿这类盒子自己
装 Armbian 的人。

> 只有 W103D 有本仓库现成镜像（`packaging/box/` 的 307 号板级配置）。
> 其它 S905X2 盒子属于「自己搭 Armbian + 跑同一份服务层」，不在官方支持范围。
> 装机前先看 [`host-selection.md`](host-selection.md)、[`hardware-matrix.md`](hardware-matrix.md)。

---

## 1. 启动（S905X2 KM9 Pro / X96-Max-2G）

这几条是**免 initrd 的 mainline u-boot 启动链**特有的：

1. **不能加载 `uInitrd`（initramfs）。**
   官方 Armbian 镜像自带的 `uInitrd` 在这类盒子上会报
   `blkid: not found` → `Gave up waiting for root file system device`。
   必须用**免 initrd** 启动脚本，直接把内核和 DTB 交给 u-boot：

   ```
   booti ${kernel_addr_r} - ${fdt_addr_r}
   ```

   （中间的 `-` 是「没有 initramfs」。）

2. **`boot.scr` 要有 8 字节大端长度前缀。**
   u-boot 的脚本映像格式是 `U-Boot legacy image`：头部 8 字节（magic `0x27051956` +
   长度等字段，大端）。自己拼 `boot.scr` 时少了这 8 字节，u-boot **不报任何错**、
   静默回退到旧系统 —— 很容易误判成「镜像坏了」。
   建议校验方法：看文件大小 / `magic`（前 4 字节应为 `27 05 19 56`）+ sha256；
   生成时用 `mkimage -A arm64 -T script -C none -d boot.cmd boot.scr`（或社区脚本），
   不要手写裸命令文本。

3. **eMMC 启动分区里的 `extlinux/extlinux.conf` 会抢在 `boot.scr` 前面接管启动。**
   有它就会绕过你的 `boot.scr`。必须把它改名（例如 `extlinux.conf.bak`），
   不能留原文件。

4. **DTB 固定用 `meson-g12a-x96-max-rmii.dtb`（机型 ID 302）**（X96-Max-2G 与
   MECOOL KM9 Pro 同一份板级配置）。**严禁改 DTB 里的 SDIO / Wi-Fi 相关节点** ——
   这台盒子的 Wi-Fi 和蓝牙共用 SDIO，改节点参数会直接导致启动卡死。

5. **U 盘要插黑色 USB 2.0 口。** mainline u-boot 认不出蓝色 USB 3.0 口上的 U 盘，
   无法从 U 盘引导。（W103D 本身没有蓝色接口。）

6. **`armbian-install` 写完 eMMC 不要直接重启。** 先替换 eMMC 启动分区里的
   `boot.scr`、`uEnv.txt`（`root=/dev/mmcblk2p2`，**不要**依赖 UUID），
   再断电拔 U 盘，否则 eMMC 启动失败。

## 2. 板载 Wi-Fi（MT7663S）：这个平台目前不可用

现象：蓝牙能用（小米 HOGP 遥控器正常），**Wi-Fi 起不来**，`dmesg` 持续打印：

```
Failed to get patch semaphore
```

根因：MT7663S 是 SDIO 二合一（Wi-Fi + 蓝牙共用 SDIO / 固件 patch 信号量）。
`mt7663s.ko` 依赖 `btmtksdio.ko`，**蓝牙先加载**；当前 6.18.68-ophub 内核缺少
上游 2026-10 的重试补丁 —— 蓝牙还没下完固件时 `mt76` 拿不到信号量就直接放弃
初始化 Wi-Fi。

现场边界：

- 调 `modprobe` 加载顺序解决不了（依赖关系就在那里）；
- 禁用蓝牙就丢了蓝牙遥控器；
- 改 DTB 会变砖。

**建议**：这个平台优先用**有线网络**；需要无线就插 USB 外置 Wi-Fi 网卡。
等内核合入 mt76 的重试补丁后再用板载 Wi-Fi。

## 3. 小米蓝牙 HOGP 遥控器（本平台最容易卡的一步）

通用遥控器配对/按键说明见 [`W103D_REMOTE_GUIDE.md`](W103D_REMOTE_GUIDE.md)；
下面这几条是所有 Amlogic 盒子都适用的**前置条件**：

1. **配对组合键**：小米蓝牙语音遥控器是**主页 + 菜单**长按 **3–5 秒**（指示灯快闪）——
   不是移动那支的「OK + 返回」。

2. **`uhid` / `hidp` 必须在 `bluetoothd` 之前加载。**
   否则 bluez 日志会出现 `input-hog profile accept failed`：遥控器显示已连接，
   但**完全没有按键事件**。
   写法（本仓库镜像的 `packaging/common/mrrc-service-layer.sh` 已自动写入）：

   ```
   # /etc/modules-load.d/mrrc-hid.conf
   uhid
   hidp
   ```

   `systemd-modules-load.service` 在 sysinit 阶段读它，早于 `bluetooth.service`。

3. **服务账号 `mrrc` 必须在 `input` 组里。** `/dev/input/eventN` 是 `root:input 0660`；
   缺组时 `mrrc-localctl` 打开就是 `Permission denied`，配对成功也收不到按键。
   查 `id mrrc` 有没有 `input`（没有就 `usermod -aG input mrrc` 后重启服务 / 重开登录）。

4. **故障现象：蓝牙显示 Connected，但没有按键事件。** 按这个顺序排查：

   1. `lsmod | grep -E 'uhid|hidp'` 是否已加载（没加载 → 第 2 条）；
   2. 删旧 bond 重新配对 `trust`（`bluetoothctl remove <地址>`，遥控器重新进配对模式）；
   3. `systemctl restart bluetooth`；
   4. 确认 `mrrc` 用户在 `input` 组（第 3 条）。

## 4. 和官方 W103D 镜像的关系

- 本仓库的 `packaging/common/mrrc-service-layer.sh` 是两条镜像线（W103D 盒子 /
  树莓派）共用的服务层；上面第 3 条的 `mrrc-hid.conf` 与 `input` 组自 2026-12-28 起
  由镜像自动配好。
- 自己搭 Armbian 的机器请手工做同样的两件事，并参考 [`w103d_pack.md`](w103d_pack.md)
  与服务层的安装内容。
