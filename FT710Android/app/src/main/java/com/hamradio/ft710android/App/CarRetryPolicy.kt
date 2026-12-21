package com.hamradio.ft710android.App

/** 车机版连接状态（根界面 → 主屏/连接页显示用）。 */
enum class CarLinkKind { Idle, Connecting, Retrying, Connected, Failed }

data class CarLinkUi(
    val kind: CarLinkKind = CarLinkKind.Idle,
    val attempt: Int = 0,
    val waitMs: Long = 0L,
    val status: Int = 0,
    val detail: String = "",
)

/**
 * 车机版自动登录/重连的退避策略（纯 Kotlin，JVM 可测）。
 *
 * - 网络类失败（`AuthResult.Failure.status` 非 401/429，含 0 超时/不可达）：
 *   退避 1 → 2 → 4 → 8 → 15 → 30 秒（之后保持 30 秒），连接成功即 reset；
 * - 401（密码错误）/ 429（限流）不自动重试 —— 重试只会把账号/限流拖死，交给用户改密码。
 */
class CarRetryPolicy(
    private val delaysMs: List<Long> = DEFAULT_DELAYS_MS,
) {
    var attempts: Int = 0
        private set

    /** 下一次重试前等待多久（按尝试次数递增，封顶最后一段）。 */
    fun nextDelayMs(): Long {
        val d = delaysMs[attempts.coerceIn(0, delaysMs.lastIndex)]
        attempts++
        return d
    }

    fun reset() {
        attempts = 0
    }

    companion object {
        val DEFAULT_DELAYS_MS: List<Long> = listOf(1_000L, 2_000L, 4_000L, 8_000L, 15_000L, 30_000L)

        fun shouldAutoRetry(status: Int): Boolean = status != 401 && status != 429
    }
}
