package com.hamradio.ft710android.PTT

import com.hamradio.ft710android.Data.MemoryChannel
import com.hamradio.ft710android.Network.BandDto
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

/**
 * 车机版可学习的物理按键动作（方向盘键 / 车机面板键 / 蓝牙咪或遥控）。
 *
 * 键值一律现场学习（Android 没有标准 PTT keycode，各家车机/蓝牙键的 keyCode 都不同），
 * 这里只定义「动作」——绑定表存 keyCode + 动作，见 [CarKeyMap]。
 */
enum class CarKeyAction(
    val key: String,
    val label: String,
) {
    PttHold("ptt_hold", "PTT 按住说话"),
    PttToggle("ptt_toggle", "PTT 点击切换"),
    MemPrev("mem_prev", "上一记忆频道"),
    MemNext("mem_next", "下一记忆频道"),
    StepUp("step_up", "步进 +"),
    StepDown("step_down", "步进 −"),
    BandNext("band_next", "下一波段"),
    ModeNext("mode_next", "下一模式"),
    ;

    val isPtt: Boolean get() = this == PttHold || this == PttToggle

    companion object {
        fun parse(key: String?): CarKeyAction? = entries.firstOrNull { it.key == key }
    }
}

/** 一条按键绑定：按 keyCode 匹配（scanCode 只用于展示/排查，同手机版 HardwarePtt）。 */
data class CarKeyBinding(
    val keyCode: Int,
    val scanCode: Int = 0,
    val action: CarKeyAction,
)

@Serializable
private data class CarKeyBindingDto(
    val keyCode: Int = 0,
    val scanCode: Int = 0,
    val action: String = "",
)

/** 绑定表的 JSON 存取（DataStore 单键字符串）。坏数据一律丢弃，不让一条坏绑定毁掉整张表。 */
object CarKeyMap {
    private val json = Json { ignoreUnknownKeys = true }
    private val serializer = ListSerializer(CarKeyBindingDto.serializer())

    fun toJson(list: List<CarKeyBinding>): String =
        json.encodeToString(serializer, list.map { CarKeyBindingDto(it.keyCode, it.scanCode, it.action.key) })

    fun parse(raw: String?): List<CarKeyBinding> {
        if (raw.isNullOrBlank()) return emptyList()
        val dtos = runCatching { json.decodeFromString(serializer, raw) }.getOrNull() ?: return emptyList()
        val byKey = LinkedHashMap<Int, CarKeyBinding>()
        for (d in dtos) {
            if (d.keyCode == 0) continue
            val action = CarKeyAction.parse(d.action) ?: continue
            byKey[d.keyCode] = CarKeyBinding(d.keyCode, d.scanCode, action)
        }
        return byKey.values.toList()
    }
}

/**
 * 车机常见系统快捷键（学习到这些键时提示用户：按下可能同时唤起车机自带语音助手/媒体/应用；
 * 例如实测某车机方向盘语音键 = 291 KEYCODE_VIDEO_APP_3，按下会弹出「帅哥你好」语音助手）。
 */
object CarKeyHotkeys {
    private val SYSTEM_HOTKEYS: Set<Int> = buildSet {
        add(84) // SEARCH
        add(219) // ASSIST
        add(231) // VOICE_ASSIST
        add(284) // ALL_APPS
        addAll(85..90) // MEDIA_PLAY_PAUSE / STOP / NEXT / PREVIOUS / REWIND / FAST_FORWARD
        add(126) // MEDIA_PLAY
        add(127) // MEDIA_PAUSE
        addAll(289..304) // VIDEO_APP_1..8 / FEATURED_APP_1..4 / DEMO_APP_1..4
    }

    fun isLikelySystemHotkey(keyCode: Int): Boolean = keyCode in SYSTEM_HOTKEYS
}

/** 按键动作里的无状态辅助逻辑（纯函数，JVM 可测）。 */
object CarKeyActions {
    /**
     * 上一/下一记忆频道：当前频率正好等于某格 → 从那里按方向找下一个非空槽（循环，跳过空槽）；
     * 当前频率不在任何记忆里 → 正向取第一个非空、反向取最后一个非空。
     * 只有一个非空槽时永远回到它自己；全空返回 null。
     */
    fun nextMemoryIndex(
        mem: List<MemoryChannel?>,
        currentFreq: Long,
        direction: Int,
    ): Int? {
        if (mem.isEmpty() || mem.none { it != null }) return null
        val step = if (direction < 0) -1 else 1
        val cur = mem.indexOfFirst { it != null && it.freq == currentFreq }
        if (cur < 0) {
            return if (step > 0) mem.indexOfFirst { it != null } else mem.indexOfLast { it != null }
        }
        var i = cur
        repeat(mem.size - 1) {
            i = (i + step + mem.size) % mem.size
            if (mem[i] != null) return i
        }
        return cur
    }

    /** 下一波段：当前波段在列表里 → 下一项循环；找不到 → 第一项；defaultFreq 缺失(0) → null。 */
    fun cycleBandFreq(
        bands: List<BandDto>,
        currentBand: String,
    ): Long? {
        if (bands.isEmpty()) return null
        val idx = bands.indexOfFirst { it.name == currentBand }
        val next = bands[(idx + 1).mod(bands.size)]
        return next.defaultFreq.takeIf { it > 0 }
    }

    /** 下一模式：按 fullState.modes 顺序循环；找不到当前模式 → 第一个。 */
    fun cycleMode(
        modes: List<String>,
        current: String,
    ): String? {
        if (modes.isEmpty()) return null
        val idx = modes.indexOf(current)
        return modes[(idx + 1).mod(modes.size)]
    }

    /**
     * 手机版旧「硬件 PTT」单键配置 → 多键映射的一次性迁移（v1.1.46）：
     * 旧设置启用且有键值时把它合并进 `carKeys`（同 keyCode 已存在则不重复加入），
     * 并把旧开关置 false 让单键路由停用。返回 null = 无需迁移。
     */
    fun migrateLegacySingleKey(
        legacy: HardwarePttConfig,
        keys: List<CarKeyBinding>,
    ): List<CarKeyBinding>? {
        if (!legacy.enabled || !legacy.hasKey) return null
        if (keys.any { it.keyCode == legacy.keyCode }) return keys
        val action = if (legacy.mode == HardwarePttMode.Tap) CarKeyAction.PttToggle else CarKeyAction.PttHold
        return keys + CarKeyBinding(legacy.keyCode, legacy.scanCode, action)
    }
}
