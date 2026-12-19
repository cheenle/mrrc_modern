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

    @Test fun `visible segments start at the newest row, on top`() {
        // head = 最新一行所在槽位；较旧的行在 head+1...
        assertEquals(3 to 0, WaterfallRing.visibleSegments(head = 0, filled = 3, capacity = 120, maxRows = 10))
        // 没写满/没有数据
        assertEquals(0 to 0, WaterfallRing.visibleSegments(head = 0, filled = 0, capacity = 120, maxRows = 10))
        // 超过可见行数只取最新几行
        assertEquals(2 to 0, WaterfallRing.visibleSegments(head = 0, filled = 3, capacity = 120, maxRows = 2))
    }

    @Test fun `visible segments wrap around the ring correctly`() {
        // 写了 3 行后 head=0，较旧的在 1,2；再新写一行 head 递减到 119
        assertEquals(3 to 0, WaterfallRing.visibleSegments(head = 0, filled = 4, capacity = 120, maxRows = 3))
        assertEquals(1 to 2, WaterfallRing.visibleSegments(head = 119, filled = 4, capacity = 120, maxRows = 3))
        // 写满后 head=57：槽位 57..59 只有 3 行，但要看 5 行 → 3 + 2
        assertEquals(3 to 2, WaterfallRing.visibleSegments(head = 57, filled = 120, capacity = 60, maxRows = 5))
        // head=59, capacity=60：第一段 1，回绕段 4
        assertEquals(1 to 4, WaterfallRing.visibleSegments(head = 59, filled = 60, capacity = 60, maxRows = 5))
    }
}
