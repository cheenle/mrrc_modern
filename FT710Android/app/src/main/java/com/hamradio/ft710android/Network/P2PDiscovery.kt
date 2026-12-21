package com.hamradio.ft710android.Network

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

/** P2P 发现与端点选择（纯函数可 JVM 测；网络调用薄封装）。 */
object P2PDiscovery {
    const val COOLDOWN_MS = 60_000L
    const val FALLBACK_DELAY_MS = 4_000L
    private const val PROBE_TIMEOUT_MS = 3_000L

    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    fun parseDirectUrls(jsonText: String): List<String> {
        return try {
            val root = json.parseToJsonElement(jsonText).jsonObject
            val arr = root["urls"]?.jsonArray ?: return emptyList()
            val out = ArrayList<String>()
            for (el in arr) {
                val u = el.jsonPrimitive.contentOrNull.orEmpty().trimEnd('/')
                if (u.startsWith("https://") && u !in out) out.add(u)
            }
            out
        } catch (e: Exception) {
            emptyList()
        }
    }

    fun chooseBase(
        entryBase: String,
        directUrls: List<String>,
        nowMs: Long,
        cooldownUntilMs: Long,
    ): String {
        val entry = entryBase.trimEnd('/')
        if (nowMs >= cooldownUntilMs) {
            val direct = directUrls.firstOrNull {
                it.trimEnd('/') != entry && it.startsWith("https://")
            }
            if (direct != null) return direct.trimEnd('/')
        }
        return entry
    }

    fun p2pRequest(entryBase: String, token: String): Pair<String, String> {
        val base = entryBase.trimEnd('/')
        return Pair("$base/api/p2p", "Bearer $token")
    }

    /** GET /api/p2p（Bearer）；失败/404 返回空列表（老盒子 = 没有直连）。 */
    fun fetchDirectUrls(entryBase: String, token: String, client: OkHttpClient): List<String> {
        return try {
            val (url, auth) = p2pRequest(entryBase, token)
            val req = Request.Builder().url(url).header("Authorization", auth).get().build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return emptyList()
                parseDirectUrls(resp.body?.string().orEmpty())
            }
        } catch (e: Exception) {
            emptyList()
        }
    }

    /** 直连 /api/health 探活（3s 超时）；只对 https 直连做。 */
    fun probeDirect(directUrl: String, client: OkHttpClient): Boolean {
        return try {
            val probeClient = client.newBuilder()
                .callTimeout(PROBE_TIMEOUT_MS, TimeUnit.MILLISECONDS)
                .build()
            val req = Request.Builder().url("${directUrl.trimEnd('/')}/api/health").get().build()
            probeClient.newCall(req).execute().use { it.isSuccessful }
        } catch (e: Exception) {
            false
        }
    }
}
