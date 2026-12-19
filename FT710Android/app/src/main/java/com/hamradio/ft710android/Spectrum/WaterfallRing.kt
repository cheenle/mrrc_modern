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
 * 画法对齐 esp32-watch：**最新一行在最上**；`head` 指最新一行，较旧的行在
 * `head+1, head+2, ...`（回绕）。这样可见的 N 行总是位图里两段连续行，
 * 绘制只需两次 `drawImage`（旧实现逐行 30~40 次 drawImage）。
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
     * 最新在上：从 `head` 起连续取 n = min([filled], [maxRows]) 行（较旧的行在
     * `head+1, head+2, ...`，回绕）。返回 `(第一段行数, 回绕后的第二段行数)`，
     * 两段都对应位图里的升序连续行 —— 绘制时每段一次 drawImage。
     */
    fun visibleSegments(
        head: Int,
        filled: Int,
        capacity: Int,
        maxRows: Int,
    ): Pair<Int, Int> {
        require(capacity > 0) { "capacity must be > 0" }
        val h = ((head % capacity) + capacity) % capacity
        val n = minOf(filled, maxRows).coerceAtLeast(0)
        if (n <= 0) return 0 to 0
        val first = minOf(n, capacity - h)
        return first to (n - first)
    }
}
