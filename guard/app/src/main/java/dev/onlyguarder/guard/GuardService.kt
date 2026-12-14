package dev.onlyguarder.guard

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import java.io.File
import java.io.IOException

/** Runs recording, uploads and heartbeats in the background as a foreground service. */
class GuardService : Service() {
    private var recorder: SegmentRecorder? = null
    private var queue: UploadQueue? = null
    private var client: ServerClient? = null

    private val workerThread = HandlerThread("guard-worker").apply { start() }
    private val workerHandler by lazy { Handler(workerThread.looper) }

    private val tick = object : Runnable {
        override fun run() {
            val currentQueue = queue ?: return
            val currentClient = client ?: return
            currentQueue.drainAsync()
            try {
                currentClient.sendHeartbeat(batteryPercent(), currentQueue.pendingCount())
            } catch (e: IOException) {
                Log.w(TAG, "Heartbeat failed, server unreachable")
            }
            workerHandler.postDelayed(this, TICK_MS)
        }
    }

    override fun onCreate() {
        super.onCreate()
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Recording", NotificationManager.IMPORTANCE_LOW)
            )
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTIFICATION_ID, buildNotification())
        if (recorder != null) return START_STICKY

        val config = GuardConfig.load(this)
        if (!config.isComplete) {
            stopSelf()
            return START_NOT_STICKY
        }

        val segmentDir = File(filesDir, "segments")
        val serverClient = ServerClient(config)
        client = serverClient
        queue = UploadQueue(segmentDir, serverClient)
        recorder = SegmentRecorder(this, segmentDir).also { it.start() }
        workerHandler.post(tick)
        return START_STICKY
    }

    override fun onDestroy() {
        workerHandler.removeCallbacks(tick)
        recorder?.stop()
        recorder = null
        workerThread.quitSafely()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun batteryPercent(): Int {
        val manager = getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        return manager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
    }

    private fun buildNotification(): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("OnlyGuarder is recording")
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setOngoing(true)
            .build()

    companion object {
        private const val TAG = "GuardService"
        private const val CHANNEL_ID = "guard"
        private const val NOTIFICATION_ID = 1
        private const val TICK_MS = 30_000L

        /** Starts the service, using the call that matches the Android version. */
        fun start(context: Context) {
            val intent = Intent(context, GuardService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }
    }
}
