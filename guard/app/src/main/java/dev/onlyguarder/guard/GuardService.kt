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
import org.json.JSONException
import java.io.File
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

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

    // Only touched on the worker thread. Loaded in onCreate, so events from before a restart are still sent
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
                    val wanted = currentClient.sendHeartbeat(batteryPercent(), currentQueue.pendingCount(), recording)
                    applyServerSensitivity(wanted)
                } catch (e: IOException) {
                    Log.w(TAG, "Heartbeat failed, server unreachable")
                } catch (e: JSONException) {
                    Log.w(TAG, "Heartbeat reply could not be read")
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
        pendingEvents.addAll(PendingEvents.load(filesDir))
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // A new service has not paused yet, so it starts by showing the recording state
        startForeground(NOTIFICATION_ID, buildNotification(recorder == null || recording))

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
        savePendingEvents()
        workerThread.quitSafely()
        super.onDestroy()
    }

    private fun stopRecording() {
        workerHandler.removeCallbacks(tick)
        // Waits for the recorder, so its final motion event reaches the worker before the events are saved
        recorder?.stopAndWait()
        recorder = null
        recording = false
        queue = null
        client = null
        activeConfig = null
    }

    /** Writes the unsent events to disk and waits for the write, so stopping the service cannot lose them. */
    private fun savePendingEvents() {
        val saved = CountDownLatch(1)
        workerHandler.post {
            PendingEvents.save(filesDir, pendingEvents)
            saved.countDown()
        }
        saved.await(SAVE_TIMEOUT_MS, TimeUnit.MILLISECONDS)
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
        updateNotification()
    }

    /** Applies the sensitivity set in the admin panel and keeps it for the next start. */
    private fun applyServerSensitivity(wanted: MotionSensitivity?) {
        if (wanted == null) return
        val config = GuardConfig.load(this)
        if (config.motionSensitivity == wanted) return
        GuardConfig.save(this, config.copy(motionSensitivity = wanted))
        recorder?.updateSensitivity(wanted)
        Log.i(TAG, "Motion sensitivity set to $wanted by the server")
    }

    override fun onBind(intent: Intent?): IBinder? = null

    /** Called on the camera thread. The event is saved and sent from the worker thread. */
    private fun queueMotionEvent(event: MotionEventRecord) {
        workerHandler.post {
            pendingEvents.addLast(event)
            // Drop the oldest events if the server stays unreachable for a long time
            while (pendingEvents.size > MAX_PENDING_EVENTS) pendingEvents.removeFirst()
            PendingEvents.save(filesDir, pendingEvents)
            client?.let { flushMotionEvents(it) }
        }
    }

    private fun flushMotionEvents(serverClient: ServerClient) {
        var sentAny = false
        try {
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
                sentAny = true
            }
        } finally {
            // Saved after each batch, so a sent event is not sent again after a restart
            if (sentAny) PendingEvents.save(filesDir, pendingEvents)
        }
    }

    private fun batteryManager(): BatteryManager =
        getSystemService(Context.BATTERY_SERVICE) as BatteryManager

    private fun batteryPercent(): Int =
        batteryManager().getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)

    private fun isCharging(): Boolean = batteryManager().isCharging

    private fun updateNotification() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIFICATION_ID, buildNotification(recording))
    }

    private fun buildNotification(recordingNow: Boolean): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle(if (recordingNow) "OnlyGuarder is recording" else "OnlyGuarder is paused, battery low")
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setOngoing(true)
            .build()

    companion object {
        private const val TAG = "GuardService"
        private const val CHANNEL_ID = "guard"
        private const val NOTIFICATION_ID = 1
        private const val TICK_MS = 30_000L
        private const val MAX_PENDING_EVENTS = 500
        private const val SAVE_TIMEOUT_MS = 3_000L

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
