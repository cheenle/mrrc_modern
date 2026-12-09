# SunSDR 外差窗口（瀑布不再「中心硬切」）设计

- 日期：2026-12-09
- 状态：**已批准（用户选 B）**，随实现推进
- 关联：`docs/sunsdr2dx-2.0.2-code-findings.md`（厂商 `FrequencyControl::setVfo` 的 0.4×带宽判据）、
  `static/ft710_ui.js` 的 `_scopeAxis()`（已有 `scope_axis_from_pan` 机制，Flex 用过）

## 1. 问题

现在频谱是 **CENTER 模式**：VFO 永远钉在画布正中，调谐 = 整幅图平移，换波段 = 整张图跳。
后果：连续调谐时看不出自己在动；换波段时画面跳一下，无法判断是画面动了还是信号动了。

## 2. 目标

与 ExpertSDR3 同款**外差窗口**：

> **LO 不动，VFO 在窗口内移动；只有 VFO 越过窗口边缘（±40% 采样率）时，LO 才迁移一次。**

- 窗口内调谐：瀑布**连续滚动**，只有红色 VFO 标记线在动，横向刻度不动；
- 越界：LO 迁移一次，整个视图平移一窗（这是唯一会「跳」的时机）；
- 点击瀑布调谐仍然直接落到那个频点（轴不变，因此不需要反向补偿）。

## 3. 后端改动

1. **LO 与 VFO 分离**：`SunSDREngine` 记 `_lo_freq`（0x0005）与 `_freq`（VFO，0x000F）。
2. `set_frequency(freq)`：

   ```python
   if abs(freq - lo) <= 0.4 * sample_rate:      # 厂商判据
       send 0x000F = freq*10                     # 只动 VFO
   else:
       lo = freq; send 0x0005 = freq*10          # 迁 LO
       send 0x000F = freq*10
   self._if_offset = freq - lo                   # 有符号，喂解调器
   ```

3. 频谱**不再按 IF 平移**（保持 LO 居中）；解调器仍按 `if_offset` 混频。
4. `scope_start_freq = lo - sample_rate/2`（每帧随状态推送）。
5. 能力位 `scope_axis_from_pan = True`（复用 Flex 的机制）。

## 4. 前端改动

- 已具备：`_scopeAxis()` 在 `scope_axis_from_pan` 为真且 `scope_start_freq` 有效时，用后端给的左边缘画轴，
  `vfoRatio` 自然不等于 0.5 —— 红标线会偏在真实位置。
- 需要确认/微调：瀑布每帧只在**轴变化时**重算刻度（窗口内调谐不应重绘刻度），
  越界时一次性重算。

## 5. 验收

| 项 | 判据 |
| --- | --- |
| 窗口内调谐 | 连续调 20 kHz（96k 栅格），`scope_start_freq` 不变，只有 VFO 变；瀑布内容连续 |
| 越界迁移 | VFO 越过 ±40% 时，`lo_freq` 变一次，`scope_start_freq` 随之平移一窗 |
| 点击调谐 | 点在轴上任意位置，VFO 落到该频点，视图不跳 |
| 换波段 | 只跳一次（因为必然越界） |
| 单测 | 窗口判据、越界迁移、IF 符号、`scope_start_freq` 计算 |

## 6. 修正记录（2026-12-09 现场：标线与声音差约 5 kHz）

`AudioDemodulator` 的契约写在 `dsp.py:298`：**「VFO 在 IQ 里的位置是 −IF，解调器要把它
搬到 0，所以正向混频 if_offset」**。换到外差窗口后 VFO 不再等于 LO，符号就显出来了：

```python
_if_offset = freq - self._lo_freq      # ✗ 镜像：标线在 +2.5k，声音来自 −2.5k（相差 5 kHz）
_if_offset = self._lo_freq - freq      # ✓ 与解调器契约一致
```

用合成 IQ 验证（96 kHz，VFO 比 LO 高 3 kHz，载波放在 VFO 上）：

```
if_offset = -3000 → USB 音频峰  58 Hz（正确，落到基带）, rms 5383
if_offset = +3000 → USB 音频峰 3976 Hz（镜像，差 6 kHz）, rms 1850
```

`tests/test_sunsdr*.py` 287 项仍全绿（该符号在 IF=0 时不可见，所以旧测试没抓到）。
