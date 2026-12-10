# 路线 B：解出 EESDR3 的加密控制帧（TX 缺失状态定位）

## 为什么走这条

回放实验已把范围压到最小：**把 EESDR3 自己发射时的 474 帧原始 I/Q 原样回放**，
电台仍然只出载波/噪音 —— 说明帧格式、速率、调制器都不是问题，
缺的是 EESDR3 **连接时**通过 `0x0002` 加密帧下发的某段会话状态。

## 现成的零件（都在仓库里）

| 零件 | 位置 | 作用 |
| --- | --- | --- |
| SEC 全套实现 | `backends/sunsdr/sec.py` | `make_identity` / `derive(shared, identity, label, confirm_input)` / `SecChannel` / `seal` / `unseal` / `split_sec_frame` |
| 握手状态机 | `sec.py::SecHandshake` | `begin` / `on_device_begin` / `challenge` / `on_device_confirm` |
| 密钥推导方法 | `docs/sunsdr2dx-protocol.md` §10.6/§10.7/§11.4 | 密钥是二进制常量；`arg=0` 30 字节 = 身份素材；`arg=1` 的 `[4:20]` = label / confirm，`[20:36]` = tag |
| 厂商握手抓包 | `/tmp/vendor_tx.pcap`（2026-12-09 22:31，EESDR3 真实会话） | 会话建立 + 发射全过程 |

## 步骤

1. **从抓包里切出会话建立片段**（客户端→电台的明文帧）：
   `32ff 0a00 …` / `32ff 0b00 …` 等 arg=0/arg=1 的握手帧，按时间序排好。
2. **按 §11.4 复现 KDF 输入**：
   - 设备 `arg=0` 的 30 字节 → `identity`
   - App `arg=1` 的 `[4:20]` → `label`
   - 设备 `arg=1` 的 `[4:20]` → `confirm_input`，`[20:36]` → `tag`
   - `derive(...)` → `Keys(rx, tx)`
3. **解 `0x0002` 帧**：`split_sec_frame()` 取出 nonce/密文 → `SecChannel.unseal()`
   → 内部的明文就是 18 字节内层帧（magic / cmd / len / arg / seq / crc / payload）。
4. **导出命令清单**：连接阶段（会话建立后 5 秒内）与按键瞬间（±1 秒）各一份，
   与我们当前下发的命令做差集 —— 差出来的就是 TX 缺的那几条。
5. 把结论回填 `docs/sunsdr2dx-protocol.md`，并据此改 `engine.set_ptt` / 起流补发。

## 判据

- 能解出**可读的内层帧**（cmd 与 payload 合理，CRC 自洽）；
- 差集里的命令发下去后，**回放厂商 I/Q** 就能在电台听到人声（这一步已验证是干净的判据）。

## 备注

- 直接把回放实验保留成回归工具：`MRRC_SUNSDR_TX_REPLAY=<厂商载荷 bin>`，
  它把「电台状态是否齐备」与「我们的调制器是否正确」彻底分开 —— 两个方向各自都只测一件事。
