package com.hamradio.ft710android.Spectrum

/**
 * 瀑布环形缓冲的下标数学（纯函数，JVM 可测）。
 *
 * 背景：`SpectrumProcessor` 每帧 `addLast(newRow)` + 超限时 `removeFirst()`，
 * 所以**整个列表每帧位移一格**。旧画法因此每帧重建整幅位图
 * （850×120 = 102,000 次查表 + 408KB 分配 + 整幅 setPixels，全在主线程 draw 阶段），
 * 中端机（荣耀）直接卡到音频线程被饿死。
 *
 * 改成环形：位图固定 410×capacity（列最大值聚合后的行），新行只写自己那一格。
 * 画法对齐 esp32-watch：**最新一行在最上**，显示第 r 行（r=0 最新）取环槽
 * `head-1-r`（[visibleSlots]）；每行固定 2dp（不再是整幅缩放）。
 */
object WaterfallRing {
    /**
     * 相对上一次的列表，**尾部**新增了几行。
     *
     * `IntArray` 没有覆写 equals，所以 `contains` 就是引用相等 —— 正好用来认"这行上次画过没有"。
     * 正常每帧返回 1；丢帧/批量到达时 >1；首次或换 LUT（主题/Floor/Ceil 变了）后返回全部。
     */
    fun newRowCount(
        prev: List<IntArray>?,
        rows: List<IntArray>,
    ): Int {
        if (prev == null || prev.isEmpty()) return rows.size
        var i = rows.size - 1
        // 从尾部往前找第一行"上次也有的"，它后面全是新行
        while (i >= 0 && !prev.contains(rows[i])) i--
        return rows.size - 1 - i
    }

    /**
     * 最新在上：显示第 0..n-1 行（0 = 最新）对应的环槽位，n = min([filled], [maxRows])。
     * [head] 是"下一个要写入的格子"，所以最新一行在 `head - 1`。
     */
    fun visibleSlots(
        head: Int,
        filled: Int,
        capacity: Int,
        maxRows: Int,
    ): List<Int> {
        require(capacity > 0) { "capacity must be > 0" }
        val n = minOf(filled, maxRows).coerceAtLeast(0)
        return List(n) { r ->
            val raw = head - 1 - r
            ((raw % capacity) + capacity) % capacity
        }
    }
}
