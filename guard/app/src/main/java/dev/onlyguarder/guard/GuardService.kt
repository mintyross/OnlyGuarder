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
    // The recorder outlives pairing changes, so the camera is never reopened while the old session holds it
    @Volatile private var recorder: SegmentRecorder? = null
    @Volatile private var recording = false

    // The uploader is replaced when the pairing changes
    @Volatile private var queue: UploadQueue? = null
    @Volatile private var client: ServerClient? = null
    // The settings the current uploader was built from, to tell a changed pairing from a sensitivity change
    @Volatile private var activeConfig: GuardConfig? = null

    // Only touched on the worker thread
    private val pendingEvents = ArrayDeque<MotionEventRecord>()

    private val workerThread = HandlerThread("guard-worker").apply { start() }
    private val workerHandler by lazy { Handler(workerThread.looper) }

    private val tick = object : Runnable {
        override fun run() {
            applyPowerPolicy()
            val currentQueue = queue
            val currentClient = client
            if (currentQueue != null && currentClient != null) {
                currentQueue.drainAsync()
                flushMotionEvents(currentClient)
                try {
                    currentClient.sendHeartbeat(batteryPercent(), currentQueue.pendingCount())
                } catch (e: IOException) {
                    Log.w(TAG, "Heartbeat failed, server unreachable")
                }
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

        val config = GuardConfig.load(this)
        val running = recorder
        if (running != null) {
            running.updateSensitivity(config.motionSensitivity)
            if (config.isComplete && !sameConnection(config)) {
                useConnection(config)
            }
            return START_STICKY
        }

        if (!config.isComplete) {
            stopSelf()
            return START_NOT_STICKY
        }

        val segmentDir = File(filesDir, "segments")
        recorder = SegmentRecorder(this, segmentDir, config.motionSensitivity, { event -> queueMotionEvent(event) })
            .also { it.start() }
        recording = true
        useConnection(config)
        workerHandler.post(tick)
        return START_STICKY
    }

    override fun onDestroy() {
        stopRecording()
        workerThread.quitSafely()
        super.onDestroy()
    }

    private fun stopRecording() {
        workerHandler.removeCallbacks(tick)
        recorder?.stop()
        recorder = null
        recording = false
        queue = null
        client = null
        activeConfig = null
    }

    private fun useConnection(config: GuardConfig) {
        val serverClient = ServerClient(config)
        client = serverClient
        activeConfig = config
        queue = UploadQueue(File(filesDir, "segments"), serverClient)
    }

    private fun sameConnection(config: GuardConfig): Boolean {
        val previous = activeConfig ?: return false
        return previous.serverUrl == config.serverUrl &&
            previous.guardId == config.guardId &&
            previous.deviceToken == config.deviceToken
    }

    /** Pauses capture when the battery is low and not charging, and resumes once power returns. */
    private fun applyPowerPolicy() {
        val currentRecorder = recorder ?: return
        val shouldRecord = PowerPolicy.shouldRecord(batteryPercent(), isCharging())
        if (shouldRecord == recording) return
        recording = shouldRecord
        if (shouldRecord) {
            Log.i(TAG, "Recording resumed")
            currentRecorder.start()
        } else {
            Log.i(TAG, "Battery low, recording paused")
            currentRecorder.stop()
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    /** Called on the camera thread. The event is sent from the worker thread. */
    private fun queueMotionEvent(event: MotionEventRecord) {
        workerHandler.post {
            pendingEvents.addLast(event)
            // Drop the oldest events if the server stays unreachable for a long time
            while (pendingEvents.size > MAX_PENDING_EVENTS) pendingEvents.removeFirst()
            client?.let { flushMotionEvents(it) }
        }
    }

    private fun flushMotionEvents(serverClient: ServerClient) {
        while (pendingEvents.isNotEmpty()) {
            val event = pendingEvents.first()
            try {
                // A rejected event is dropped, so one bad event cannot block the rest
                if (!serverClient.sendMotionEvent(event)) Log.w(TAG, "Server rejected a motion event")
            } catch (e: IOException) {
                Log.w(TAG, "Motion event kept, server unreachable")
                return
            }
            pendingEvents.removeFirst()
        }
    }

    private fun batteryManager(): BatteryManager =
        getSystemService(Context.BATTERY_SERVICE) as BatteryManager

    private fun batteryPercent(): Int =
        batteryManager().getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)

    private fun isCharging(): Boolean = batteryManager().isCharging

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
        private const val MAX_PENDING_EVENTS = 500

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
