package com.hamradio.ft710android.Network

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString

/** 单路 WebSocket 封装：文本/二进制回调和状态回调；重连策略由 ConnectionManager 负责。 */
class WebSocketConnection(
    private val client: OkHttpClient,
    val url: String,
    private val onText: (String) -> Unit,
    private val onBinary: (ByteArray) -> Unit,
    private val onStateChange: (State) -> Unit,
    private val onClosedCode: (Int) -> Unit = {},
    private val headers: Map<String, String> = emptyMap(),
) {
    enum class State { Idle, Connecting, Connected, Failed }

    @Volatile private var socket: WebSocket? = null
    @Volatile private var closedByUs = false

    fun connect() {
        closedByUs = false
        onStateChange(State.Connecting)
        val builder = Request.Builder().url(url)
        headers.forEach { (k, v) -> builder.header(k, v) }
        val request = builder.build()
        socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (closedByUs) {
                    webSocket.close(1000, "")
                    return
                }
                onStateChange(State.Connected)
            }
            override fun onMessage(webSocket: WebSocket, text: String) { onText(text) }
            override fun onMessage(webSocket: WebSocket, bytes: okio.ByteString) { onBinary(bytes.toByteArray()) }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (closedByUs) return
                onStateChange(State.Failed)
            }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(code, reason)   // 完成关闭握手，确保 onClosed 到达
            }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (closedByUs) return
                onClosedCode(code)
                onStateChange(State.Failed)
            }
        })
    }

    fun sendText(text: String): Boolean = socket?.send(text) ?: false
    fun sendBinary(data: ByteArray): Boolean = socket?.send(data.toByteString()) ?: false
    fun close(code: Int = 1000, reason: String = "") {
        closedByUs = true
        socket?.close(code, reason)
        socket = null
    }
}
