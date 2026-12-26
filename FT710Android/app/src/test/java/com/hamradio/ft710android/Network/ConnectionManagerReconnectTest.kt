package com.hamradio.ft710android.Network

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class ConnectionManagerReconnectTest {

    /**
     * 固定 IP / 弱网下四路独立 TCP 经常只有一条新建超时（现场：/WSradio 通、/WSaudioTX 没连上）。 
     * 旧实现不重试已失败的通道 → 按 PTT 只能键控出静默载波（0 功率）。
     * 这里用 MockWebServer 让 /WSaudioTX 首次升级返回 503，断言自动重试后四路齐全。
     */
    @Test fun `failed audio tx channel is retried until connected`() {
        val server = MockWebServer()
        val audioTxAttempts = AtomicInteger(0)
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path.orEmpty()
                if (path.startsWith("/WSaudioTX") && audioTxAttempts.incrementAndGet() == 1) {
                    return MockResponse().setResponseCode(503)
                }
                return MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
                    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                        webSocket.close(code, reason)
                    }
                })
            }
        }
        server.start()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val connectedLatch = CountDownLatch(1)
        val cm = ConnectionManager(
            client = OkHttpClient(),
            scope = scope,
            onRadioEvent = {}, onAudioRx = {}, onSpectrum = {}, onAudioTxText = {},
            onAtrEvent = {}, onConnectionChange = { if (it) connectedLatch.countDown() },
            sendOverride = {},
        )
        try {
            cm.start(server.url("/").toString().trimEnd('/'), "tok")
            assertTrue("自动重试应在 5 秒内补齐 /WSaudioTX", connectedLatch.await(5, TimeUnit.SECONDS))
            assertTrue(cm.isAudioTxConnected)
            assertTrue("应至少请求过两次 /WSaudioTX", audioTxAttempts.get() >= 2)
            assertEquals(2, cm.openedPaths.count { it == "/WSaudioTX" })
        } finally {
            cm.stopAll()
            scope.cancel()
            Thread.sleep(300)
            server.shutdown()
        }
    }
}
