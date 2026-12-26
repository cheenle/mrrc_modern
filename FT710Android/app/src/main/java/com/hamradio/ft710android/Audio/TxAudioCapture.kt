package com.hamradio.ft710android.Audio

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import com.hamradio.ft710android.ViewModel.MainViewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * TX 采集：AudioRecord → 20ms 帧 → Mic Vol → （设备只给 44.1k 时 882→960 重采样）→ Opus → 回调。
 *
 * 采集源按 Web 语义优先"未处理"输入（浏览器明确关掉 echoCancellation/noiseSuppression/autoGainControl）：
 * `UNPROCESSED → MIC`（各试 48k / 44.1k）。
 * **不把 `VOICE_COMMUNICATION` 放进候选**：它强制 AGC/降噪，会把话音压到"极微弱"。
 *
 * 探测必须看到**非零样本**（2026-12-21 客户反馈修正）：部分车机 / 定制机 `UNPROCESSED`
 * 能初始化、read 也返回数据，但全是 0（数字死路）。旧实现只要 `n > 0` 就接受它，于是
 * 电台键控、TX 状态正常却永远没有话音 = 无功率（SSB 无功率 / FM 静默载波）。现在全零
 * 会立刻跳过该音源（同音源不再试另一个采样率，省 700ms）换下一个，最后实在全静音才回落
 * 到静音音源静默采集。
 *
 * 另外修掉两个会让硬件 PTT 间歇失效的坑：
 *  - 旧循环用类级 `scope.isActive`：`stop()` 取消 job 后，读循环仍然活着占着 AudioRecord
 *    （每次按键泄一条死循环）+ 释放后 read 返回错误空转 → 改用当前协程的 isActive。
 *  - `job` 在探测失败后永不清空：现在用 LAZY 启动 + finally 身份判断清空，失败可再次起采。
 */
class TxAudioCapture(
    private val context: Context,
    private val sendFrame: (ByteArray) -> Unit,
) : MainViewModel.TxCaptureLike {
    private val encoder = OpusBridge.encoderCreate(OpusBridge.SAMPLE_RATE, OpusBridge.CHANNELS, OpusBridge.BITRATE)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var job: Job? = null

    @Volatile private var record: AudioRecord? = null
    var onError: ((String) -> Unit)? = null

    @Volatile var micVol: Int = 150
        private set

    @Volatile var samplesRead = 0L
        private set

    @Volatile var framesSent = 0L
        private set

    @Volatile var activeRate = 0
        private set

    @Volatile var activeSource = 0
        private set

    @Volatile var lastPeak = 0
        private set

    /** 本机麦克风软件增益（0..400，100 = 原始）。手机麦普遍比 PC 耳麦低十几 dB，默认给 1.5×。 */
    override fun setMicVol(v: Int) {
        micVol = v.coerceIn(0, MAX_MIC_VOL)
    }

    override fun peak(): Int = lastPeak

    private fun hasMic(): Boolean = context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    override fun canRecord(): Boolean = hasMic()

    override fun stats(): String =
        "TX[${if (job != null) "rec" else "off"} ${if (hasMic()) "mic:ok" else "mic:NO"} " +
            "$activeRate src:$activeSource vol:$micVol pk:$lastPeak R:$samplesRead X:$framesSent]"

    override fun start() {
        if (!hasMic()) {
            onError?.invoke("缺少麦克风权限：发射没有话音（系统设置 → 应用 → MRRC Modern → 权限 → 麦克风）")
            return
        }
        if (job != null) return
        lastPeak = 0
        // LAZY：先赋值 job 再 start()，否则极快失败的协程会在赋值前把 job 清成 null 又被覆盖回已完成 Job
        val j =
            scope.launch(start = CoroutineStart.LAZY) {
                var failed = false
                try {
                    val ok =
                        runCatching { probeAndRunCandidates() }
                            .getOrElse { t ->
                                if (t is CancellationException) throw t
                                false
                            }
                    failed = !ok && currentCoroutineContext().isActive
                } finally {
                    if (job === currentCoroutineContext()[Job]) job = null
                }
                if (failed) {
                    record = null
                    onError?.invoke("麦克风采集失败：UNPROCESSED/MIC × 48k/44.1k 都读不到数据")
                }
            }
        job = j
        j.start()
    }

    private data class Candidate(
        val source: Int,
        val rate: Int,
    )

    private fun sources(): IntArray =
        if (android.os.Build.VERSION.SDK_INT >= 24) {
            intArrayOf(MediaRecorder.AudioSource.UNPROCESSED, MediaRecorder.AudioSource.MIC)
        } else {
            intArrayOf(MediaRecorder.AudioSource.MIC)
        }

    private data class ProbeOutcome(
        val sawData: Boolean,
        val nonZero: Boolean,
        val n: Int,
    )

    /**
     * 按音源逐个探测（UNPROCESSED → MIC）；同一音源只在失败/无数据时再试 44.1k。
     * 有非零样本立即开始送帧；有样本但全零则记为静音兜底并换下一个音源。
     */
    private suspend fun probeAndRunCandidates(): Boolean {
        var silentFallback: Candidate? = null
        for (source in sources()) {
            var sourceSilent = false
            for (rate in intArrayOf(48000, 44100)) {
                val cand = Candidate(source, rate)
                val rec = open(cand) ?: continue
                record = rec
                activeRate = rate
                activeSource = source
                val buf = ShortArray(TxFraming.frameSamples(rate))
                rec.startRecording()
                val outcome = probe(rec, buf)
                if (outcome.nonZero) {
                    readLoop(rec, rate, buf, outcome.n)
                    return true
                }
                if (outcome.sawData) {
                    silentFallback = cand
                    sourceSilent = true
                }
                runCatching { rec.stop() }
                runCatching { rec.release() }
                if (record === rec) record = null
                if (sourceSilent) break // 这个音源在这个采样率上只出全零：不再试同音源的另一个采样率
            }
        }
        val fb = silentFallback ?: return false
        val rec = open(fb) ?: return false
        record = rec
        activeRate = fb.rate
        activeSource = fb.source
        rec.startRecording()
        readLoop(rec, fb.rate, ShortArray(TxFraming.frameSamples(fb.rate)), 0)
        return true
    }

    /** 探测窗口内等待**非零**样本；全零（数字死路）不算成功。 */
    private suspend fun probe(
        rec: AudioRecord,
        buf: ShortArray,
    ): ProbeOutcome {
        val deadline = System.currentTimeMillis() + PROBE_MS
        var sawData = false
        while (currentCoroutineContext().isActive && System.currentTimeMillis() < deadline) {
            // 非阻塞读：如果 AudioRecord 打开了却永远不吐数据（车机/被占用），阻塞 read 会
            // 卡死协程、绕过 700ms 截止时间 → 按键后一帧都不发、也没错误提示（0 功率）。
            val n = runCatching {
                rec.read(buf, 0, buf.size, AudioRecord.READ_NON_BLOCKING)
            }.getOrDefault(-1)
            if (n > 0) {
                sawData = true
                for (i in 0 until n) {
                    if (buf[i].toInt() != 0) return ProbeOutcome(sawData = true, nonZero = true, n = n)
                }
            } else {
                delay(5)
            }
        }
        return ProbeOutcome(sawData = sawData, nonZero = false, n = 0)
    }

    /** 累积到整帧后：Mic Vol → （44.1k 时 882→960）→ Opus → 发帧。 */
    private suspend fun readLoop(
        rec: AudioRecord,
        rate: Int,
        firstBuf: ShortArray,
        firstN: Int,
    ) {
        val frame = TxFraming.frameSamples(rate)
        val out = ByteArray(4096)
        val acc = ShortArray(frame)
        var have = 0
        var pending: ShortArray? = firstBuf
        var pendingN = firstN
        while (currentCoroutineContext().isActive) {
            val buf: ShortArray
            val n: Int
            if (pending != null) {
                buf = pending
                n = pendingN
                pending = null
            } else {
                buf = ShortArray(frame)
                n = runCatching { rec.read(buf, 0, buf.size) }.getOrDefault(-1)
            }
            if (n <= 0) {
                delay(5)
                continue
            }
            samplesRead += n
            var off = 0
            while (off < n) {
                val take = minOf(frame - have, n - off)
                System.arraycopy(buf, off, acc, have, take)
                have += take
                off += take
                if (have == frame) {
                    var pk = 0
                    for (v in acc) {
                        val a = if (v < 0) -v.toInt() else v.toInt()
                        if (a > pk) pk = a
                    }
                    lastPeak = pk
                    val pcm = TxFraming.applyMicVol(acc, micVol)
                    val pcm48 = if (rate == 44100) Resampler.resample882To960(pcm) else pcm
                    val written = OpusBridge.encoderEncode(encoder, pcm48, out)
                    if (written > 0) {
                        framesSent++
                        sendFrame(byteArrayOf(0x01) + out.copyOf(written))
                    }
                    have = 0
                }
            }
        }
    }

    /** 单个候选源/采样率：getMinBufferSize 或 state 不合法就算失败。 */
    private fun open(cand: Candidate): AudioRecord? {
        // lint MissingPermission：即使 start() 已查过，AudioRecord(...) 所在方法也要自证
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return null
        }
        val minBuf =
            AudioRecord.getMinBufferSize(cand.rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (minBuf <= 0) return null
        val r =
            AudioRecord(
                cand.source,
                cand.rate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minBuf, TxFraming.frameSamples(cand.rate) * 2 * 4),
            )
        if (r.state == AudioRecord.STATE_INITIALIZED) return r
        runCatching { r.release() }
        return null
    }

    override fun stop() {
        job?.cancel()
        job = null
        val r = record
        record = null
        runCatching { r?.stop() }
        runCatching { r?.release() }
        lastPeak = 0
    }

    fun release() {
        stop()
        OpusBridge.destroyEncoder(encoder)
        scope.cancel()
    }

    companion object {
        /** 探测窗口：起播后多久没数据/只有全零就换下一个候选源。 */
        const val PROBE_MS = 700L

        /** Mic Vol 上限（web 是 200=2×；手机麦更弱，放到 4×）。 */
        const val MAX_MIC_VOL = 400
    }
}
