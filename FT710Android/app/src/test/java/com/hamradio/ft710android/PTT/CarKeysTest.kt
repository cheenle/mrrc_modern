package com.hamradio.ft710android.PTT

import com.hamradio.ft710android.Data.MemoryChannel
import com.hamradio.ft710android.Network.BandDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 车机版物理按键映射的纯逻辑（JSON 编解码 + 循环辅助函数）。 */
class CarKeysTest {
    @Test
    fun `json round trip keeps every binding`() {
        val list =
            listOf(
                CarKeyBinding(101, 55, CarKeyAction.PttHold),
                CarKeyBinding(102, 56, CarKeyAction.MemNext),
                CarKeyBinding(103, 57, CarKeyAction.BandNext),
            )
        val json = CarKeyMap.toJson(list)
        assertEquals(list, CarKeyMap.parse(json))
    }

    @Test
    fun `parse drops unknown actions bad keycodes and keeps last duplicate`() {
        val raw =
            """
            [
              {"keyCode":101,"scanCode":1,"action":"ptt_hold"},
              {"keyCode":102,"scanCode":2,"action":"no_such_action"},
              {"keyCode":0,"scanCode":3,"action":"step_up"},
              {"keyCode":103,"scanCode":4,"action":"mem_next"},
              {"keyCode":103,"scanCode":5,"action":"mem_prev"}
            ]
            """.trimIndent()
        assertEquals(
            listOf(
                CarKeyBinding(101, 1, CarKeyAction.PttHold),
                CarKeyBinding(103, 5, CarKeyAction.MemPrev),
            ),
            CarKeyMap.parse(raw),
        )
        assertEquals(emptyList<CarKeyBinding>(), CarKeyMap.parse(null))
        assertEquals(emptyList<CarKeyBinding>(), CarKeyMap.parse("not json"))
        assertEquals(emptyList<CarKeyBinding>(), CarKeyMap.parse(""))
    }

    @Test
    fun `next memory index wraps through occupied slots only`() {
        val mem =
            listOf(
                MemoryChannel(7_050_000, "LSB"),
                null,
                MemoryChannel(14_270_000, "USB"),
                MemoryChannel(21_074_000, "USB"),
                null,
                MemoryChannel(438_500_000, "FM"),
            )
        // 当前频率正好在某个记忆里 → 下一格
        assertEquals(2, CarKeyActions.nextMemoryIndex(mem, 7_050_000, +1))
        assertEquals(0, CarKeyActions.nextMemoryIndex(mem, 438_500_000, +1)) // 末尾回绕并跳空槽
        assertEquals(5, CarKeyActions.nextMemoryIndex(mem, 7_050_000, -1)) // 反向回绕并跳空槽
        assertEquals(3, CarKeyActions.nextMemoryIndex(mem, 438_500_000, -1))
        // 当前频率不在记忆里 → 正向取第一个非空、反向取最后一个非空
        assertEquals(0, CarKeyActions.nextMemoryIndex(mem, 3_500_000, +1))
        assertEquals(5, CarKeyActions.nextMemoryIndex(mem, 3_500_000, -1))
        // 只有一格非空 → 始终停在自己
        val one = listOf(null, MemoryChannel(7_050_000, "LSB"), null, null, null, null)
        assertEquals(1, CarKeyActions.nextMemoryIndex(one, 7_050_000, +1))
        assertEquals(1, CarKeyActions.nextMemoryIndex(one, 7_050_000, -1))
        // 全空
        assertNull(CarKeyActions.nextMemoryIndex(listOf(null, null), 7_050_000, +1))
        assertNull(CarKeyActions.nextMemoryIndex(emptyList(), 7_050_000, +1))
    }

    @Test
    fun `cycle band picks the next band and falls back to first`() {
        val bands =
            listOf(
                BandDto(name = "40m", start = 7_000_000, end = 7_300_000, defaultFreq = 7_100_000),
                BandDto(name = "20m", start = 14_000_000, end = 14_350_000, defaultFreq = 14_200_000),
            )
        assertEquals(14_200_000L, CarKeyActions.cycleBandFreq(bands, "40m"))
        assertEquals(7_100_000L, CarKeyActions.cycleBandFreq(bands, "20m"))
        assertEquals(7_100_000L, CarKeyActions.cycleBandFreq(bands, "no-band")) // 未知波段 → 第一项
        assertNull(CarKeyActions.cycleBandFreq(emptyList(), "40m"))
        // default_freq 缺失（Yaesu 三元组经 BandCycle.withDefaults 后应有值，0 表示不可用）
        val zero = listOf(BandDto(name = "40m", defaultFreq = 0))
        assertNull(CarKeyActions.cycleBandFreq(zero, "40m"))
    }

    @Test
    fun `cycle mode rotates through the server mode list`() {
        val modes = listOf("LSB", "USB", "CW-U", "FM")
        assertEquals("USB", CarKeyActions.cycleMode(modes, "LSB"))
        assertEquals("LSB", CarKeyActions.cycleMode(modes, "FM"))
        assertEquals("LSB", CarKeyActions.cycleMode(modes, "UNKNOWN"))
        assertNull(CarKeyActions.cycleMode(emptyList(), "USB"))
    }

    @Test
    fun `system hotkeys are flagged for warnings`() {
        assertTrue(CarKeyHotkeys.isLikelySystemHotkey(291)) // VIDEO_APP_3 —— 实测车机方向盘语音键
        assertTrue(CarKeyHotkeys.isLikelySystemHotkey(231)) // VOICE_ASSIST
        assertTrue(CarKeyHotkeys.isLikelySystemHotkey(87)) // MEDIA_NEXT
        assertFalse(CarKeyHotkeys.isLikelySystemHotkey(131)) // 普通可学习键
        assertFalse(CarKeyHotkeys.isLikelySystemHotkey(66)) // ENTER
    }

    @Test
    fun `legacy single hardware ptt key migrates into multi-key map once`() {
        val hold = HardwarePttConfig(enabled = true, keyCode = 131, scanCode = 87, mode = HardwarePttMode.Hold)
        assertEquals(
            listOf(CarKeyBinding(131, 87, CarKeyAction.PttHold)),
            CarKeyActions.migrateLegacySingleKey(hold, emptyList()),
        )
        val tap = hold.copy(mode = HardwarePttMode.Tap)
        assertEquals(
            CarKeyAction.PttToggle,
            CarKeyActions.migrateLegacySingleKey(tap, emptyList())!!.single().action,
        )
        // 同一个 keyCode 已在映射表里：不重复加，保持原动作
        val existing = listOf(CarKeyBinding(131, 0, CarKeyAction.MemNext))
        assertEquals(existing, CarKeyActions.migrateLegacySingleKey(hold, existing))
        assertNull(CarKeyActions.migrateLegacySingleKey(hold.copy(enabled = false), emptyList()))
        assertNull(CarKeyActions.migrateLegacySingleKey(HardwarePttConfig(), emptyList()))
    }
}
