package dev.onlyguarder.guard

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Binder
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.util.Log
import android.view.Surface
import androidx.core.app.NotificationCompat
import org.json.JSONException
import java.io.File
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.math.sqrt

/** A movement start or end to report. Sending the same start again updates its end on the server. */
data class MovementUpdate(val startedAtMs: Long, val endedAtMs: Long)

/** What the live screen shows. */
data class GuardStatus(
    val recording: Boolean,
    val pausedByOwner: Boolean,
    val batteryPercent: Int,
    val moving: Boolean,
    val motionScore: Double,
    val queued: Int,
    val serverReachable: Boolean?,
    val liveAudio: Boolean,
    val resolution: VideoResolution,
)

/** Runs recording, uploads, heartbeats and movement reports in the background as a foreground service. */
class GuardService : Service() {
    // The recorder outlives pairing changes, so the camera is never reopened while the old session holds it
    @Volatile private var recorder: SegmentRecorder? = null
    @Volatile private var recording = false
    @Volatile private var pausedByOwner = false
    @Volatile private var moving = false
    @Volatile private var serverReachable: Boolean? = null

    // The uploader is replaced when the pairing changes
    @Volatile private var queue: UploadQueue? = null
    @Volatile private var client: ServerClient? = null
    private var snapshotSender: SnapshotSender? = null
    // The settings the current uploader was built from, to tell a changed pairing from a sensitivity change
    @Volatile private var activeConfig: GuardConfig? = null

    // Only touched on the worker thread. Loaded in onCreate, so events from before a restart are still sent
    private val pendingEvents = ArrayDeque<MotionEventRecord>()
    // Movement reports wait here until the server accepts them. They are kept in memory only
    private val pendingMovements = ArrayDeque<MovementUpdate>()

    // Recordings are kept here only until the motion clips that need them are cut. Clips go to filesDir/segments
    private val bufferDir by lazy { File(filesDir, "buffer") }
    private val clipsDir by lazy { File(filesDir, "segments") }
    private val buffered = mutableListOf<BufferedSegment>()
    private val clipJobs = mutableListOf<ClipJob>()

    private val workerThread = HandlerThread("guard-worker").apply { start() }
    private val workerHandler by lazy { Handler(workerThread.looper) }

    private val liveAudio = LiveAudio()
    private var sensors: SensorManager? = null

    // Accelerometer readings arrive on the worker thread, so the tracker needs no lock
    private val movementTracker = MovementTracker(
        onStart = { startedAtMs -> onMovementStart(startedAtMs) },
        onEnd = { startedAtMs, endedAtMs -> onMovementEnd(startedAtMs, endedAtMs) },
    )

    private val sensorListener = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            val x = event.values[0].toDouble()
            val y = event.values[1].toDouble()
            val z = event.values[2].toDouble()
            movementTracker.onSample(System.currentTimeMillis(), sqrt(x * x + y * y + z * z))
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
    }

    // The listener is kept in a field, because preferences hold listeners only weakly
    private val preferencesListener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
        if (key == "motion_sensitivity") {
            recorder?.updateSensitivity(GuardConfig.load(this).motionSensitivity)
        }
    }

    private val tick = object : Runnable {
        override fun run() {
            applyRecordingState()
            val currentQueue = queue
            val currentClient = client
            if (currentQueue != null && currentClient != null) {
                currentQueue.drainAsync()
                flushMotionEvents(currentClient)
                flushMovements(currentClient)
                try {
                    val wanted = currentClient.sendHeartbeat(
                        batteryPercent(), currentQueue.pendingCount(), recording, moving,
                    )
                    serverReachable = true
                    applyServerSensitivity(wanted)
                } catch (e: IOException) {
                    serverReachable = false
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
        // Recordings from before a restart have no motion clip waiting for them, so they are removed
        bufferDir.listFiles()?.forEach { it.delete() }
        GuardConfig.preferences(this).registerOnSharedPreferenceChangeListener(preferencesListener)

        val sensorManager = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        sensors = sensorManager
        val accelerometer = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
        if (accelerometer != null) {
            sensorManager.registerListener(sensorListener, accelerometer, SensorManager.SENSOR_DELAY_UI, workerHandler)
        } else {
            Log.w(TAG, "No accelerometer, movement of the phone is not reported")
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Starting the service is the owner's choice, so it is not started again after a reboot
        GuardConfig.setServiceEnabled(this, true)
        startForeground(NOTIFICATION_ID, buildNotification(notificationText()))

        val config = GuardConfig.load(this)
        val running = recorder
        if (running != null) {
            if (config.isComplete && !sameConnection(config)) {
                useConnection(config)
            }
            return START_STICKY
        }

        if (!config.isComplete) {
            stopSelf()
            return START_NOT_STICKY
        }

        recorder = SegmentRecorder(
            context = this,
            outputDir = bufferDir,
            sensitivity = config.motionSensitivity,
            onMotion = { event -> queueMotionEvent(event) },
            onMotionStart = { startedAtMs -> workerHandler.post { clipJobs.add(ClipJob(startedAtMs)) } },
            onSegmentFinished = { segment -> workerHandler.post { onBufferedSegment(segment) } },
            resolution = GuardConfig.loadResolution(this),
        ).also { it.start() }
        recording = true
        useConnection(config)
        workerHandler.post(tick)
        return START_STICKY
    }

    override fun onDestroy() {
        GuardConfig.preferences(this).unregisterOnSharedPreferenceChangeListener(preferencesListener)
        sensors?.unregisterListener(sensorListener)
        liveAudio.stop()
        stopRecording()
        savePendingEvents()
        workerThread.quitSafely()
        super.onDestroy()
    }

    private fun stopRecording() {
        workerHandler.removeCallbacks(tick)
        // Waits for the recorder, so its final motion event reaches the worker before the events are saved
        recorder?.snapshots = null
        snapshotSender?.close()
        snapshotSender = null
        recorder?.stopAndWait()
        // No more recordings are coming, so clips that wait for one are cut from what exists
        workerHandler.post {
            processClips(stopping = true)
            pruneBuffer()
        }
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
        snapshotSender?.close()
        val sender = SnapshotSender(serverClient)
        snapshotSender = sender
        recorder?.snapshots = sender
    }

    private fun sameConnection(config: GuardConfig): Boolean {
        val previous = activeConfig ?: return false
        return previous.serverUrl == config.serverUrl &&
            previous.guardId == config.guardId &&
            previous.deviceToken == config.deviceToken
    }

    /**
     * Records unless the owner paused it or the battery is low and the phone is not charging.
     * Runs on the worker thread, and on the main thread only through the binder's methods that post here.
     */
    private fun applyRecordingState() {
        val currentRecorder = recorder ?: return
        val shouldRecord = !pausedByOwner && PowerPolicy.shouldRecord(batteryPercent(), isCharging())
        if (shouldRecord == recording) return
        recording = shouldRecord
        if (shouldRecord) {
            Log.i(TAG, "Recording resumed")
            currentRecorder.start()
        } else {
            Log.i(TAG, "Recording paused")
            currentRecorder.stop()
            // The last recording of this pause is handed over shortly after the stop, so clips are cut after that
            workerHandler.postDelayed({
                processClips(stopping = true)
                pruneBuffer()
            }, PAUSE_SETTLE_MS)
        }
        updateNotification()
    }

    /** Applies a sensitivity the server sent, and keeps it for the next start. */
    private fun applyServerSensitivity(wanted: MotionSensitivity?) {
        if (wanted == null) return
        val config = GuardConfig.load(this)
        if (config.motionSensitivity == wanted) return
        GuardConfig.save(this, config.copy(motionSensitivity = wanted))
        Log.i(TAG, "Motion sensitivity set to $wanted by the server")
    }

    // Movement of the phone pauses motion scoring, but never discards footage. It is reported to the server.
    private fun onMovementStart(startedAtMs: Long) {
        moving = true
        recorder?.pauseScoring()
        Log.i(TAG, "Phone is moving, motion scoring paused")
        queueMovement(MovementUpdate(startedAtMs, startedAtMs + MOVEMENT_START_REPORT_MS))
    }

    private fun onMovementEnd(startedAtMs: Long, endedAtMs: Long) {
        moving = false
        recorder?.resumeScoring()
        Log.i(TAG, "Phone is still again, motion scoring resumed")
        queueMovement(MovementUpdate(startedAtMs, endedAtMs))
    }

    private fun queueMovement(update: MovementUpdate) {
        pendingMovements.addLast(update)
        while (pendingMovements.size > MAX_PENDING_MOVEMENTS) pendingMovements.removeFirst()
        client?.let { flushMovements(it) }
    }

    private fun flushMovements(serverClient: ServerClient) {
        while (pendingMovements.isNotEmpty()) {
            val update = pendingMovements.first()
            try {
                if (!serverClient.sendMovement(update.startedAtMs, update.endedAtMs)) {
                    Log.w(TAG, "Server rejected a movement report")
                }
            } catch (e: IOException) {
                Log.w(TAG, "Movement report kept, server unreachable")
                return
            }
            pendingMovements.removeFirst()
        }
    }

    /** Keeps a finished recording until the clips that need it are cut, then cuts the clips that are ready. */
    private fun onBufferedSegment(segment: BufferedSegment) {
        buffered.add(segment)
        processClips(stopping = false)
        pruneBuffer()
    }

    /** Cuts each motion clip that has all the recording it needs. Runs on the worker thread. */
    private fun processClips(stopping: Boolean) {
        val latest = buffered.maxOfOrNull { it.endMs }
        for (job in clipJobs.toList()) {
            if (ClipPlanner.needsSplit(job, latest)) {
                val cutTo = latest ?: continue
                cutClip(ClipPlanner.clipStart(job), cutTo)
                job.startMs = cutTo
            }
            if (ClipPlanner.isReady(job, latest, stopping)) {
                val end = job.endMs ?: continue
                cutClip(ClipPlanner.clipStart(job), end)
                clipJobs.remove(job)
            }
        }
    }

    private fun cutClip(fromMs: Long, toMs: Long) {
        val sources = buffered.filter { ClipPlanner.overlaps(it, fromMs, toMs) }
        if (sources.isEmpty()) {
            Log.w(TAG, "No recording for a motion clip, it is skipped")
            return
        }
        clipsDir.mkdirs()
        val temp = File(clipsDir, "clip.tmp")
        val range = ClipCutter.cut(sources, fromMs, toMs, temp)
        if (range == null || range.second <= range.first) {
            temp.delete()
            Log.w(TAG, "Motion clip could not be cut")
            return
        }
        // The name carries the real times, so the upload queue sends the clip with them
        val finished = File(clipsDir, "${range.first}_${range.second}.mp4")
        if (!temp.renameTo(finished)) {
            temp.delete()
            Log.w(TAG, "Motion clip could not be saved")
            return
        }
        Log.i(TAG, "Motion clip saved")
    }

    /** Deletes recordings that no motion clip needs. The newest one always stays. */
    private fun pruneBuffer() {
        for (segment in ClipPlanner.segmentsToDelete(buffered, clipJobs)) {
            File(segment.path).delete()
            buffered.remove(segment)
        }
    }

    override fun onBind(intent: Intent?): IBinder = GuardBinder()

    /** Used by the live screen while the app is open. Calls that change state post to the worker thread. */
    inner class GuardBinder : Binder() {
        fun setPreview(surface: Surface?) {
            recorder?.setPreview(surface)
        }

        fun setPausedByOwner(paused: Boolean) {
            workerHandler.post {
                pausedByOwner = paused
                applyRecordingState()
            }
        }

        /** Saves the recording size for this phone and applies it. The change takes effect at once. */
        fun setResolution(value: VideoResolution) {
            GuardConfig.saveResolution(this@GuardService, value)
            recorder?.setResolution(value)
        }

        fun setLiveAudio(on: Boolean): Boolean {
            if (!on) {
                liveAudio.stop()
                return true
            }
            return liveAudio.start()
        }

        /** Stops the service for good. It stays stopped after a reboot until the owner starts it again. */
        fun stopGuard() {
            GuardConfig.setServiceEnabled(this@GuardService, false)
            stopSelf()
        }

        fun status(): GuardStatus {
            val currentRecorder = recorder
            return GuardStatus(
                recording = recording,
                pausedByOwner = pausedByOwner,
                batteryPercent = batteryPercent(),
                moving = moving,
                motionScore = currentRecorder?.lastScore ?: 0.0,
                queued = queue?.pendingCount() ?: 0,
                serverReachable = serverReachable,
                liveAudio = liveAudio.isRunning,
                resolution = currentRecorder?.effectiveResolution ?: GuardConfig.loadResolution(this@GuardService),
            )
        }
    }

    /** Called on the camera thread. The event is saved and sent from the worker thread. */
    private fun queueMotionEvent(event: MotionEventRecord) {
        workerHandler.post {
            // The motion has stopped, so its clip can end one second after this
            clipJobs.lastOrNull { it.endMs == null }?.endMs = event.endedAtMs
            processClips(stopping = false)
            pruneBuffer()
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

    private fun notificationText(): String = when {
        pausedByOwner -> "OnlyGuarder is paused by you"
        recorder == null || recording -> "OnlyGuarder is recording"
        else -> "OnlyGuarder is paused, battery low"
    }

    private fun updateNotification() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIFICATION_ID, buildNotification(notificationText()))
    }

    private fun buildNotification(text: String): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle(text)
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setOngoing(true)
            .build()

    companion object {
        private const val TAG = "GuardService"
        private const val CHANNEL_ID = "guard"
        private const val NOTIFICATION_ID = 1
        private const val TICK_MS = 30_000L
        private const val MAX_PENDING_EVENTS = 500
        private const val MAX_PENDING_MOVEMENTS = 200
        private const val SAVE_TIMEOUT_MS = 3_000L
        // The server needs an end after the start. The real end follows when the movement is over.
        private const val MOVEMENT_START_REPORT_MS = 1_000L
        // Time for the last recording of a pause to arrive after the recorder stops
        private const val PAUSE_SETTLE_MS = 2_000L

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
