package com.hamradio.ft710android.PTT

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * HardwarePttRouter 的车机多键映射扩展：方向盘 / 面板键 / 蓝牙咪按动作分发。
 * 手机版的单键 PTT 行为不变（本文件只测车机路径与两者的优先关系）。
 */
class HardwarePttCarKeysTest {
    private class CarHarness {
        val dispatched = mutableListOf<Pair<CarKeyAction, Boolean>>()
        var presses = 0
        var releases = 0
        var keyed = false

        val router =
            HardwarePttRouter(
                isKeyed = { keyed },
                press = {
                    presses++
                    keyed = true
                },
                release = {
                    releases++
                    keyed = false
                },
            ).apply {
                carBindings =
                    listOf(
                        CarKeyBinding(101, 1, CarKeyAction.PttHold),
                        CarKeyBinding(102, 2, CarKeyAction.PttToggle),
                        CarKeyBinding(103, 3, CarKeyAction.MemNext),
                        CarKeyBinding(104, 4, CarKeyAction.StepUp),
                    )
                carDispatch = { a, down -> dispatched += a to down }
            }
    }

    @Test
    fun `car ptt hold dispatches press and release`() {
        val h = CarHarness()
        assertTrue(h.router.onKeyDown(101, 1, 0))
        assertEquals(listOf(CarKeyAction.PttHold to true), h.dispatched)
        assertTrue(h.router.onKeyUp(101, 1))
        assertEquals(listOf(CarKeyAction.PttHold to true, CarKeyAction.PttHold to false), h.dispatched)
        assertEquals(0, h.presses) // 单键 PTT 回调不会被车机映射误触发
    }

    @Test
    fun `duplicate down from the second capture path dispatches once`() {
        val h = CarHarness()
        h.router.onKeyDown(101, 1, 0)
        h.router.onKeyDown(101, 1, 0) // Activity 与无障碍服务各收到一次
        assertEquals(1, h.dispatched.size)
        h.router.onKeyUp(101, 1)
        h.router.onKeyUp(101, 1)
        assertEquals(listOf(CarKeyAction.PttHold to true, CarKeyAction.PttHold to false), h.dispatched)
    }

    @Test
    fun `auto repeat is consumed but does not dispatch again`() {
        val h = CarHarness()
        h.router.onKeyDown(103, 3, 0)
        assertTrue(h.router.onKeyDown(103, 3, 1))
        assertTrue(h.router.onKeyDown(103, 3, 2))
        assertEquals(listOf(CarKeyAction.MemNext to true), h.dispatched)
        h.router.onKeyUp(103, 3)
        assertEquals(1, h.dispatched.size) // 非 PTT 动作松手不再分发
    }

    @Test
    fun `toggle dispatches only on key down`() {
        val h = CarHarness()
        h.router.onKeyDown(102, 2, 0)
        h.router.onKeyUp(102, 2)
        assertEquals(listOf(CarKeyAction.PttToggle to true), h.dispatched)
    }

    @Test
    fun `key up without key down does not release`() {
        val h = CarHarness()
        assertTrue(h.router.onKeyUp(101, 1))
        assertTrue(h.dispatched.isEmpty())
    }

    @Test
    fun `unmapped keys pass through`() {
        val h = CarHarness()
        assertFalse(h.router.onKeyDown(24, 0, 0)) // VOLUME_UP
        assertFalse(h.router.onKeyUp(24, 0))
        assertTrue(h.dispatched.isEmpty())
    }

    @Test
    fun `reset releases any held car ptt key`() {
        val h = CarHarness()
        h.router.onKeyDown(101, 1, 0)
        h.router.reset()
        assertEquals(listOf(CarKeyAction.PttHold to true, CarKeyAction.PttHold to false), h.dispatched)
        // 松手已补过，后续再 reset 不再重复释放
        h.router.reset()
        assertEquals(2, h.dispatched.size)
    }

    @Test
    fun `learning never dispatches and cancels after capture`() {
        val h = CarHarness()
        var captured: Int? = null
        h.router.startLearn { k, _ -> captured = k }
        assertTrue(h.router.onKeyDown(103, 3, 0))
        assertTrue(h.router.onKeyUp(103, 3))
        assertEquals(103, captured)
        assertFalse(h.router.learning)
        assertTrue("学习时绝不能触发动作", h.dispatched.isEmpty())
    }

    @Test
    fun `car learning ignores volume keys when requested`() {
        val h = CarHarness()
        var captured: Int? = null
        h.router.startLearn(ignoreVolume = true) { k, _ -> captured = k }
        assertFalse(h.router.onKeyDown(24, 0, 0)) // VOLUME_UP 照常放给系统
        assertNull(captured)
        assertTrue(h.router.learning)
        assertTrue(h.router.onKeyDown(105, 9, 0))
        assertEquals(105, captured)
    }

    @Test
    fun `single ptt config keeps priority without double dispatch`() {
        val h = CarHarness()
        h.router.config = HardwarePttConfig(enabled = true, keyCode = 101)
        h.router.onKeyDown(101, 1, 0)
        h.router.onKeyUp(101, 1)
        assertEquals(1, h.presses)
        assertEquals(1, h.releases)
        assertTrue(h.dispatched.isEmpty())
    }

    @Test
    fun `swallow mode consumes non navigation keys without dispatch and keeps learning`() {
        val h = CarHarness()
        h.router.swallowKeys = true
        assertTrue(h.router.onKeyDown(291, 9, 0))
        assertTrue(h.router.onKeyUp(291, 9))
        assertTrue(h.router.onKeyDown(101, 1, 0)) // mapped key is swallowed too (no stray action)
        assertTrue(h.router.onKeyUp(101, 1))
        assertTrue(h.dispatched.isEmpty())
        // 导航键放行，别把用户困在按键映射页
        assertFalse(h.router.onKeyDown(4, 0, 0)) // BACK
        assertFalse(h.router.onKeyDown(3, 0, 0)) // HOME
        assertFalse(h.router.onKeyDown(187, 0, 0)) // APP_SWITCH
        // 学习捕获优先于吞键：学习时仍能拿到键值
        var captured: Int? = null
        h.router.startLearn { k, _ -> captured = k }
        assertTrue(h.router.onKeyDown(291, 9, 0))
        assertEquals(291, captured)
        // 关闭捕获后恢复正常映射
        h.router.swallowKeys = false
        assertTrue(h.router.onKeyDown(101, 1, 0))
        assertEquals(listOf(CarKeyAction.PttHold to true), h.dispatched)
    }

    @Test
    fun `swallow mode releases nothing and key up is consumed`() {
        val h = CarHarness()
        h.router.swallowKeys = true
        assertTrue(h.router.onKeyUp(101, 1))
        assertTrue(h.router.onKeyUp(291, 9))
        assertTrue(h.dispatched.isEmpty())
    }
}
