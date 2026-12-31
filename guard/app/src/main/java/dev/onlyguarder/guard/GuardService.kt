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
    val pausedInViewer: Boolean,
    // Recording should run, but the camera gives nothing
    val cameraBlocked: Boolean,
    // Nothing is recorded, because the waiting footage fills the phone
    val phoneFull: Boolean,
    val batteryPercent: Int,
    val charging: Boolean,
    val moving: Boolean,
    val motionScore: Double,
    val queued: Int,
    val serverReachable: Boolean?,
    val lastServerContactAtMs: Long?,
    val liveAudio: Boolean,
    val resolution: VideoResolution,
)

/** Runs recording, uploads, heartbeats and movement reports in the background as a foreground service. */
class GuardService : Service() {
    // The recorder outlives pairing changes, so the camera is never reopened while the old session holds it
    @Volatile private var recorder: SegmentRecorder? = null
    @Volatile private var recording = false
    @Volatile private var pausedByOwner = false
    @Volatile private var pausedInViewer = false
    // Only touched on the worker thread
    private var blockedChecks = 0
    @Volatile private var shownText = ""
    @Volatile private var moving = false
    @Volatile private var serverReachable: Boolean? = null
    @Volatile private var lastServerContactAtMs: Long? = null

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

    // Every finished one-minute recording waits here until the server accepts it
    private val segmentsDir by lazy { File(filesDir, "segments") }
    // Peak frames of motion events wait here as JPEG files until the server accepts them
    private val eventPictures by lazy { EventPictureQueue(File(filesDir, "event_pictures")) }

    private val workerThread = HandlerThread("guard-worker").apply { start() }
    private val workerHandler by lazy { Handler(workerThread.looper) }

    private val liveAudio = LiveAudio()
    private var sensors: SensorManager? = null

    // Accelerometer readings arrive on the worker thread, so the tracker needs no lock
    private val movementTracker = MovementTracker(
        onStart = { startedAtMs -> onMovementStart(startedAtMs) },
        onEnd = { startedAtMs, endedAtMs -> onMovementEnd(startedAtMs, endedAtMs) },
    )

    // How far the phone is turned now, from gravity. The recorder reads it when each new segment starts
    @Volatile private var latestDeviceRotation = 0

    private val sensorListener = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            val x = event.values[0].toDouble()
            val y = event.values[1].toDouble()
            val z = event.values[2].toDouble()
            latestDeviceRotation = PictureRotation.deviceRotation(x, y, latestDeviceRotation)
            movementTracker.onSample(System.currentTimeMillis(), sqrt(x * x + y * y + z * z))
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
    }

    // The listener is kept in a field, because preferences hold listeners only weakly
    private val preferencesListener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
        when (key) {
            "motion_sensitivity" -> recorder?.updateSensitivity(GuardConfig.load(this).motionSensitivity)
        }
    }

    private val tick = object : Runnable {
        override fun run() {
            RecordingRestart.postponeAlarm(this@GuardService)
            applyRecordingState()
            checkCamera()
            var nextTickMs = TICK_MS
            val currentQueue = queue
            val currentClient = client
            if (currentQueue != null && currentClient != null) {
                currentQueue.drainAsync()
                flushMotionEvents(currentClient)
                flushEventPictures(currentClient)
                flushMovements(currentClient)
                try {
                    val wanted = currentClient.sendHeartbeat(
                        batteryPercent(), currentQueue.pendingCount(), recording && !isCameraBlocked(), moving,
                    )
                    serverReachable = true
                    lastServerContactAtMs = System.currentTimeMillis()
                    applyServerSensitivity(wanted.sensitivity)
                    snapshotSender?.setPreviewFps(wanted.previewFps)
                    // Without an answer about the size, the last request stays known
                    val size = wanted.resolution
                    if (size != null && GuardConfig.takeViewerResolution(this@GuardService, size.value)) {
                        size.value?.let { recorder?.setResolution(it) }
                    }
                    // The viewer hears soon that the pause began or ended
                    if (applyViewerPause(wanted.recording)) nextTickMs = CONFIRM_MS
                } catch (e: DeviceRemovedException) {
                    // After a new pairing, the old token is refused until the new one is used
                    if (sameConnection(GuardConfig.load(this@GuardService))) {
                        // The loop ends here, because the service stops itself after the pairing is cleared
                        onRemovedFromServer()
                        return
                    }
                } catch (e: IOException) {
                    serverReachable = false
                    Log.w(TAG, "Heartbeat failed, server unreachable")
                } catch (e: JSONException) {
                    Log.w(TAG, "Heartbeat reply could not be read")
                }
            }
            workerHandler.postDelayed(this, nextTickMs)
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
        // Remembered, so recording also comes back after a reboot
        GuardConfig.setServiceEnabled(this, true)
        pausedInViewer = GuardConfig.isPausedInViewer(this)
        shownText = notificationText()
        try {
            startForeground(NOTIFICATION_ID, buildNotification(shownText))
        } catch (e: RuntimeException) {
            // From Android 14 on, a service that the system restarts in the background is refused here
            Log.w(TAG, "Android does not allow the camera now", e)
            if (intent == null) RecordingRestart.begin(this) else RecordingRestart.askForTap(this)
            stopSelf()
            return START_NOT_STICKY
        }

        if (intent != null) isStartedByApp = true
        val config = GuardConfig.load(this)
        val running = recorder
        if (running != null) {
            workerHandler.post { changeConnection() }
            return START_STICKY
        }

        if (!config.isComplete) {
            stopSelf()
            return START_NOT_STICKY
        }

        if (GuardConfig.hasForeignRecordings(this, config)) workerHandler.post { dropUnsent() }
        recorder = SegmentRecorder(
            context = this,
            outputDir = segmentsDir,
            sensitivity = config.motionSensitivity,
            onMotion = { event -> queueMotionEvent(event) },
            resolution = GuardConfig.loadResolution(this),
            deviceRotationDegrees = { latestDeviceRotation },
            eventPictures = eventPictures,
            // Sent at once, because the periodic check would add up to half a minute
            onSegment = { queue?.drainAsync() },
        )
        useConnection(config)
        // The first check starts the recorder, unless recording is paused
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
        isStartedByApp = false
        workerHandler.removeCallbacks(tick)
        // Waits for the recorder, so its final motion event reaches the worker before the events are saved
        recorder?.snapshots = null
        snapshotSender?.close()
        snapshotSender = null
        recorder?.stopAndWait()
        recorder = null
        recording = false
        queue = null
        client = null
        activeConfig = null
    }

    /**
     * The server refused this phone's token, so the owner removed it. Recording stops, the pairing is cleared and
     * the service stops. The open screen then shows the pairing screen. The unsent footage and events stay on the
     * phone: they are sent after the same camera is paired again, and dropped when the phone becomes another one.
     * Runs on the worker thread.
     */
    private fun onRemovedFromServer() {
        Log.w(TAG, "The server removed this phone, pairing is cleared")
        stopRecording()
        pendingMovements.clear()
        GuardConfig.clearPairing(this)
        stopSelf()
    }

    /**
     * Uses a pairing that was made while the service runs. When the phone became another camera, the footage until now
     * belongs to the old one: the running segment ends, everything unsent is deleted, and only then the new connection is
     * used. Runs on the worker thread.
     */
    private fun changeConnection() {
        val config = GuardConfig.load(this)
        val current = recorder ?: return
        if (!config.isComplete || sameConnection(config)) return
        if (!GuardConfig.hasForeignRecordings(this, config)) {
            useConnection(config)
            return
        }
        workerHandler.removeCallbacks(tick)
        current.snapshots = null
        snapshotSender?.close()
        current.pauseAndWait()
        recording = false
        // The recorder hands over its last motion event through this thread, so it comes before the deletion
        workerHandler.post {
            if (recorder == null) return@post
            if (GuardConfig.hasForeignRecordings(this, config)) dropUnsent()
            useConnection(config)
            // Records again, unless recording is paused
            workerHandler.removeCallbacks(tick)
            workerHandler.post(tick)
        }
    }

    /** Deletes what waits for a camera that this phone no longer is. Runs on the worker thread. */
    private fun dropUnsent() {
        pendingMovements.clear()
        pendingEvents.clear()
        PendingEvents.save(filesDir, pendingEvents)
        eventPictures.clear()
        segmentsDir.listFiles { file -> SegmentTimes.of(file.name) != null }?.forEach { it.delete() }
        GuardConfig.foreignRecordingsDeleted(this)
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
        lastServerContactAtMs = null
        serverReachable = null
        val serverClient = ServerClient(config)
        client = serverClient
        activeConfig = config
        queue = UploadQueue(segmentsDir, serverClient)
        snapshotSender?.close()
        val sender = SnapshotSender(serverClient, eventPictures)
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
     * Records unless it is paused on the phone or in the viewer, or the battery is low and the phone is not charging.
     * Runs on the worker thread, and on the main thread only through the binder's methods that post here.
     */
    private fun applyRecordingState() {
        val currentRecorder = recorder ?: return
        val shouldRecord = !pausedByOwner && !pausedInViewer && PowerPolicy.shouldRecord(batteryPercent(), isCharging())
        if (shouldRecord != recording) {
            recording = shouldRecord
            if (shouldRecord) {
                Log.i(TAG, "Recording resumed")
                currentRecorder.start()
            } else {
                Log.i(TAG, "Recording paused")
                currentRecorder.stop()
            }
        }
        updateNotification()
    }

    /** Pauses or resumes recording as the viewer asks. Returns true when this changed something. */
    private fun applyViewerPause(wantsRecording: Boolean?): Boolean {
        if (wantsRecording == null || wantsRecording != pausedInViewer) return false
        pausedInViewer = !wantsRecording
        GuardConfig.setPausedInViewer(this, pausedInViewer)
        applyRecordingState()
        return true
    }

    private fun isCameraBlocked(): Boolean = recording && recorder?.isCapturing == false

    private fun isPhoneFull(): Boolean = recording && recorder?.isPhoneFull == true

    /** Asks for help when the camera gives nothing for a while. */
    private fun checkCamera() {
        val current = recorder ?: return
        blockedChecks = if (isCameraBlocked()) blockedChecks + 1 else 0
        if (blockedChecks == 0) RecordingRestart.done(this)
        if (blockedChecks != BLOCKED_CHECKS) return
        if (isPhoneFull()) {
            RecordingRestart.tell(this, "The phone is full. Recording goes on when there is room again.")
            return
        }
        Log.w(TAG, "The camera gives no recording")
        // A service that never recorded was started in the background. Otherwise another app probably uses the
        // camera, and this app must not jump in front of it
        if (RecordingRestart.needsOpenApp && !current.hasRecorded) RecordingRestart.begin(this)
        else RecordingRestart.askForTap(this)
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
                pausedInViewer = pausedInViewer,
                cameraBlocked = isCameraBlocked(),
                phoneFull = isPhoneFull(),
                batteryPercent = batteryPercent(),
                charging = isCharging(),
                moving = moving,
                motionScore = currentRecorder?.lastScore ?: 0.0,
                queued = queue?.pendingCount() ?: 0,
                serverReachable = serverReachable,
                lastServerContactAtMs = lastServerContactAtMs,
                liveAudio = liveAudio.isRunning,
                resolution = currentRecorder?.effectiveResolution ?: GuardConfig.loadResolution(this@GuardService),
            )
        }
    }

    /** Called on the camera thread. The event is saved and sent from the worker thread. */
    private fun queueMotionEvent(event: MotionEventRecord) {
        workerHandler.post {
            pendingEvents.addLast(event)
            // Drop the oldest events if the server stays unreachable for a long time
            while (pendingEvents.size > MAX_PENDING_EVENTS) pendingEvents.removeFirst()
            PendingEvents.save(filesDir, pendingEvents)
            client?.let {
                flushMotionEvents(it)
                flushEventPictures(it)
            }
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

    private fun flushEventPictures(serverClient: ServerClient) {
        for (startedAtMs in eventPictures.pendingStarts()) {
            val file = eventPictures.fileFor(startedAtMs)
            try {
                val accepted = serverClient.sendEventPicture(startedAtMs, file.readBytes())
                if (!accepted) Log.w(TAG, "Server rejected an event picture")
                eventPictures.remove(startedAtMs)
            } catch (e: IOException) {
                Log.w(TAG, "Event picture kept, server unreachable")
                return
            }
        }
    }

    private fun batteryManager(): BatteryManager =
        getSystemService(Context.BATTERY_SERVICE) as BatteryManager

    private fun batteryPercent(): Int =
        batteryManager().getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)

    private fun isCharging(): Boolean = batteryManager().isCharging

    private fun notificationText(): String = when {
        pausedByOwner -> "OnlyGuarder is paused by you"
        pausedInViewer -> "OnlyGuarder is paused in the viewer"
        isPhoneFull() -> "OnlyGuarder is not recording, the phone is full"
        isCameraBlocked() -> "OnlyGuarder cannot use the camera"
        !PowerPolicy.shouldRecord(batteryPercent(), isCharging()) -> "OnlyGuarder is paused, battery low"
        else -> "OnlyGuarder is recording"
    }

    private fun updateNotification() {
        val text = notificationText()
        if (text == shownText) return
        shownText = text
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIFICATION_ID, buildNotification(text))
    }

    private fun buildNotification(text: String): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle(text)
            .setSmallIcon(R.drawable.ic_shield)
            .setOngoing(true)
            .build()

    companion object {
        private const val TAG = "GuardService"
        private const val CHANNEL_ID = "guard"
        private const val NOTIFICATION_ID = 1
        private const val TICK_MS = 30_000L
        private const val CONFIRM_MS = 2_000L
        // The camera is asked for help after about half a minute
        private const val BLOCKED_CHECKS = 2
        private const val MAX_PENDING_EVENTS = 500
        private const val MAX_PENDING_MOVEMENTS = 200
        private const val SAVE_TIMEOUT_MS = 3_000L
        // The server needs an end after the start. The real end follows when the movement is over.
        private const val MOVEMENT_START_REPORT_MS = 1_000L

        /** True while the service runs and was not only brought back by Android, which gives it no camera. */
        @Volatile var isStartedByApp = false
            private set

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
