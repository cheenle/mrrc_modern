package com.hamradio.ft710android.Spectrum

import org.junit.Assert.assertEquals
import org.junit.Test

class WaterfallRingTest {
    private fun row(v: Int) = IntArray(4) { v }

    @Test fun `first frame counts every row as new`() {
        val rows = listOf(row(1), row(2), row(3))
        assertEquals(3, WaterfallRing.newRowCount(null, rows))
        // prev 为空 = 一帧都还没画过 → 全部算新行（换 LUT 后重建也是这条路径）
        assertEquals(3, WaterfallRing.newRowCount(emptyList(), rows))
    }

    @Test fun `unchanged list has no new rows`() {
        val rows = listOf(row(1), row(2), row(3))
        assertEquals(0, WaterfallRing.newRowCount(rows, rows))
        // 内容相同但是不同对象 → 也算新行（引用相等语义）
        assertEquals(3, WaterfallRing.newRowCount(rows, listOf(row(1), row(2), row(3))))
    }

    @Test fun `deque shift by one counts exactly one new row`() {
        // SpectrumProcessor: addLast(new) + removeFirst() → 列表整体左移一格
        val a = row(1)
        val b = row(2)
        val c = row(3)
        val d = row(4)
        val prev = listOf(a, b, c)
        val now = listOf(b, c, d)
        assertEquals(1, WaterfallRing.newRowCount(prev, now))
    }

    @Test fun `batched frames count every appended row`() {
        val a = row(1)
        val b = row(2)
        val c = row(3)
        val d = row(4)
        val e = row(5)
        assertEquals(2, WaterfallRing.newRowCount(listOf(a, b, c), listOf(c, d, e)))
        assertEquals(3, WaterfallRing.newRowCount(listOf(a, b), listOf(a, b, c, d, e)))
    }

    @Test fun `visible slots start at newest row, on top`() {
        // head 是下一个写入格：写了 0,1,2 三格后 head=3，最新在 2
        assertEquals(listOf(2, 1, 0), WaterfallRing.visibleSlots(head = 3, filled = 3, capacity = 120, maxRows = 10))
        // 没写满/没有数据
        assertEquals(emptyList<Int>(), WaterfallRing.visibleSlots(head = 0, filled = 0, capacity = 120, maxRows = 10))
        // 超过可见行数只取最新几行
        assertEquals(listOf(2, 1), WaterfallRing.visibleSlots(head = 3, filled = 3, capacity = 120, maxRows = 2))
    }

    @Test fun `visible slots wrap around the ring correctly`() {
        // 写满后 head=0（最后写入的是 119），最新在上应是 119,118,…
        assertEquals(listOf(119, 118, 117), WaterfallRing.visibleSlots(head = 0, filled = 120, capacity = 120, maxRows = 3))
        // head=57 → 最新 56，向前回绕
        assertEquals(listOf(56, 55, 54), WaterfallRing.visibleSlots(head = 57, filled = 120, capacity = 120, maxRows = 3))
        // head=1，填了 120 行（容量 120）→ 最新 0，再往前是 119,118
        assertEquals(listOf(0, 119, 118), WaterfallRing.visibleSlots(head = 1, filled = 120, capacity = 120, maxRows = 3))
    }
}
