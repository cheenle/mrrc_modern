package com.hamradio.ft710android.App

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.hamradio.ft710android.R

/**
 * 后台 RX 前台服务（L1）：连接建立且「后台接收」开启时常驻，进程不被回收、Doze 不掐网。
 * 只保接收：TX 的释放仍在 MainActivity.onStop → forceRelease()，本服务不碰 PTT。
 * 通知动作「断开」= 与顶栏 ⏻ 相同（VM.disconnect）。
 *
 * 2026-12-21：Android 10+ 的后台硬件 PTT 要能录音，服务必须同时声明 `microphone`
 * 前台服务类型（Android 14+ 强制；否则后台 AudioRecord 无数据 → 电台键控了却没调制、无功率）。
 * 只有 RECORD_AUDIO 已授权时才带 microphone 类型；未授权/被拒时退回 mediaPlayback，
 * 授权结果回来由 `MainViewModel.onMicPermissionChanged()` 再 start 一次升级类型。
 */
class RxForegroundService : Service() {
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_DISCONNECT) {
            ServiceLocator.vmFactory().disconnect()
            stopSelf()
            return START_NOT_STICKY
        }
        startForegroundCompat()
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun startForegroundCompat() {
        val notif = buildNotification()
        if (Build.VERSION.SDK_INT < 29) {
            startForeground(NOTIF_ID, notif)
            return
        }
        val base = ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
        val micGranted =
            ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
                PackageManager.PERMISSION_GRANTED
        val types =
            if (micGranted) {
                base or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            } else {
                base
            }
        try {
            startForeground(NOTIF_ID, notif, types)
        } catch (se: SecurityException) {
            // Android 14 可能因为应用已不在前台/权限刚被撤而拒绝 microphone 类型：退回纯媒体类型
            Log.w(TAG, "microphone FGS type refused, falling back to mediaPlayback", se)
            runCatching { startForeground(NOTIF_ID, notif, base) }
        }
    }

    private fun buildNotification(): Notification {
        val mgr = getSystemService(NotificationManager::class.java)
        if (mgr.getNotificationChannel(CHANNEL_ID) == null) {
            mgr.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "后台接收", NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val off = PendingIntent.getService(
            this, 1,
            Intent(this, RxForegroundService::class.java).setAction(ACTION_DISCONNECT),
            PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle("MRRC Modern")
            .setContentText("正在接收（后台 RX）")
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(0, "断开", off)
            .build()
    }

    companion object {
        private const val TAG = "RxForegroundService"
        const val CHANNEL_ID = "rx"
        const val NOTIF_ID = 1001
        const val ACTION_DISCONNECT = "com.hamradio.ft710android.DISCONNECT"

        fun start(ctx: Context) {
            ctx.startForegroundService(Intent(ctx, RxForegroundService::class.java))
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, RxForegroundService::class.java))
        }
    }
}
