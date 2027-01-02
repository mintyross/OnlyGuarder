package dev.onlyguarder.guard

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.CaptureResult
import android.hardware.camera2.TotalCaptureResult
import android.media.Image
import android.media.ImageReader
import android.media.MediaRecorder
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import android.view.Surface
import java.io.File
import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Records camera and microphone as one-minute MP4 segments in the output directory.
 * A finished segment is renamed to "<startMs>_<endMs>.mp4". The in-progress file is "recording.tmp".
 * A segment also ends soon after a motion event, so the footage of the event can be sent without waiting for the minute.
 * Recording restarts at each boundary, so a fraction of a second is lost there.
 * Frames also go to an analysis reader, which reports motion events through [onMotion].
 * An optional preview surface shows the live view while the app is open. It never stops recording:
 * if the phone cannot drive the extra output, the preview is dropped and recording goes on.
 */
class SegmentRecorder(
    private val context: Context,
    private val outputDir: File,
    sensitivity: MotionSensitivity,
    private val onMotion: (MotionEventRecord) -> Unit,
    private val segmentMs: Long = SEGMENT_MS,
    resolution: VideoResolution = VideoResolution.DEFAULT,
    // Asked for each new segment, so the picture is turned to match how the phone stands at that moment
    private val deviceRotationDegrees: () -> Int = { 0 },
    private val eventPictures: EventPictureQueue,
    // Called on the recorder thread each time a finished segment is saved
    private val onSegment: () -> Unit = {},
) {
    private val thread = HandlerThread("segment-recorder").apply { start() }
    private val handler = Handler(thread.looper)
    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager

    // Everything below is only touched on the recorder thread
    private var cameraDevice: CameraDevice? = null
    // True from the request for the camera until Android's answer
    private var opening = false
    private var captureSession: CameraCaptureSession? = null
    // Counts session requests, so a late callback from an older request closes its session and does nothing
    private var sessionGeneration = 0
    private var recorder: MediaRecorder? = null
    private var recorderStarted = false
    private var segmentStartMs = 0L
    // The length is measured without the clock, which can be set while a segment runs
    private var segmentStartUptimeMs = 0L
    private var running = false
    private var previewSurface: Surface? = null
    private var previewUnsupported = false
    private var scoringPaused = false
    private var settleUntilMs = 0L
    private val scorer = MotionScorer()
    private val focusPause = FocusPause()

    private val cameraReports = object : CameraCaptureSession.CaptureCallback() {
        override fun onCaptureCompleted(session: CameraCaptureSession, request: CaptureRequest, result: TotalCaptureResult) {
            val focus = result.get(CaptureResult.CONTROL_AF_STATE)
            val looksForFocus = focus == CaptureResult.CONTROL_AF_STATE_PASSIVE_SCAN || focus == CaptureResult.CONTROL_AF_STATE_ACTIVE_SCAN ||
                result.get(CaptureResult.LENS_STATE) == CaptureResult.LENS_STATE_MOVING
            focusPause.onCamera(SystemClock.elapsedRealtime(), looksForFocus)
        }
    }
    private val tracker = MotionEventTracker { event ->
        onMotion(event)
        endSegmentSoon()
    }
    private var analysisReader: ImageReader? = null
    // Recorder outputs must be supported by this camera. Keep the choices in sync with the
    // camera's advertised MediaRecorder sizes instead of silently retrying 480p forever.
    @Volatile private var supportedResolutions: Set<VideoResolution> = VideoResolution.values().toSet()

    // Read on the recorder thread for every frame, so a change applies without restarting the segment
    @Volatile private var motionSensitivity = sensitivity

    // How the back camera is mounted on the phone, read when the camera opens
    @Volatile private var sensorOrientation = DEFAULT_SENSOR_ORIENTATION

    /** Set once the phone is connected to a server. Null means no pictures are sent. */
    @Volatile var snapshots: SnapshotSender? = null

    /** The share of changed blocks in the latest analysed frame, for the motion meter. */
    @Volatile var lastScore = 0.0
        private set

    // The phone's uptime when footage last stopped arriving, or 0 while a segment is being recorded
    @Volatile private var idleSinceMs = SystemClock.elapsedRealtime()

    /** True once this recorder has recorded something. */
    @Volatile var hasRecorded = false
        private set

    /** True while nothing is recorded because the phone has no room left. The picture and the motion go on. */
    @Volatile var isPhoneFull = false
        private set

    /** False when the recorder should record but gets nothing, for example because Android refuses the camera. */
    val isCapturing: Boolean
        get() = idleSinceMs.let { it == 0L || SystemClock.elapsedRealtime() - it < IDLE_GRACE_MS }

    private val rotate = Runnable { rotateSegment() }
    private val retrySegment = Runnable { if (running && recorder == null) beginSegment() }
    private val retryCamera = Runnable { openCamera() }

    // A new event that opened meanwhile stays in one piece. It asks for its own rotation when it ends.
    private val rotateAfterEvent = Runnable { if (tracker.activeEventStartMs == null) rotateSegment() }

    init {
        outputDir.mkdirs()
    }

    @SuppressLint("MissingPermission")
    fun start() {
        // Set at once, so a recorder that was paused for long does not count as blocked meanwhile
        if (idleSinceMs != 0L) idleSinceMs = SystemClock.elapsedRealtime()
        handler.post {
            if (running) return@post
            running = true
            idleSinceMs = SystemClock.elapsedRealtime()
            openCamera()
        }
    }

    @SuppressLint("MissingPermission")
    private fun openCamera() {
        if (!running || cameraDevice != null) return
        if (analysisReader == null) {
            analysisReader = ImageReader.newInstance(VIDEO_WIDTH, VIDEO_HEIGHT, ImageFormat.YUV_420_888, 2)
                .also { reader -> reader.setOnImageAvailableListener({ onAnalysisFrame(it) }, handler) }
        }
        if (opening) return
        try {
            val cameraId = pickBackCamera() ?: throw IllegalStateException("No camera found")
            readCharacteristics(cameraId)
            File(outputDir, TEMP_NAME).delete()
            opening = true
            cameraManager.openCamera(cameraId, object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    opening = false
                    if (!running) {
                        camera.close()
                        return
                    }
                    cameraDevice = camera
                    beginSegment()
                }

                override fun onDisconnected(camera: CameraDevice) {
                    Log.w(TAG, "Camera disconnected")
                    onCameraLost(camera)
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    Log.e(TAG, "Camera error $error")
                    onCameraLost(camera)
                }
            }, handler)
        } catch (e: Exception) {
            Log.e(TAG, "Could not open camera", e)
            opening = false
            retryOpenCamera()
        }
    }

    /** Another app took the camera, or it failed. What was recorded until now is kept, and the camera is asked for again. */
    private fun onCameraLost(camera: CameraDevice) {
        opening = false
        if (cameraDevice === camera) {
            stopCurrentSegment()
            cameraDevice = null
        }
        camera.close()
        if (running) retryOpenCamera()
    }

    private fun readCharacteristics(cameraId: String) {
        val characteristics = cameraManager.getCameraCharacteristics(cameraId)
        sensorOrientation = characteristics.get(CameraCharacteristics.SENSOR_ORIENTATION)
            ?: DEFAULT_SENSOR_ORIENTATION
        supportedResolutions = characteristics
            .get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            ?.getOutputSizes(MediaRecorder::class.java)
            ?.let { sizes ->
                VideoResolution.values().filter { choice ->
                    sizes.any { size ->
                        (size.width == choice.width && size.height == choice.height) ||
                            (size.width == choice.height && size.height == choice.width)
                    }
                }.toSet()
            }
            ?.ifEmpty { setOf(VideoResolution.SD) }
            ?: setOf(VideoResolution.SD)
        effectiveResolution = chooseSupportedResolution(effectiveResolution)
    }

    fun stop() {
        handler.post { stopNow() }
    }

    /** Stops like [stop], but returns once the last segment and any final motion event are handed over. */
    fun pauseAndWait() {
        val finished = CountDownLatch(1)
        handler.post {
            stopNow()
            finished.countDown()
        }
        finished.await(STOP_TIMEOUT_MS, TimeUnit.MILLISECONDS)
    }

    /** The final stop. Nothing else runs on the recorder thread after it. */
    fun stopAndWait() {
        pauseAndWait()
        thread.quitSafely()
    }

    private fun stopNow() {
        running = false
        stopCurrentSegment()
        closeCamera()
        tracker.flush()
        analysisReader?.close()
        analysisReader = null
    }

    /**
     * The size the recording uses now. It can be lower than the chosen size, when the phone refused it.
     */
    @Volatile var effectiveResolution = resolution
        private set

    /** Changes the recording size. A running segment is closed, and a new one starts at the new size. */
    fun setResolution(value: VideoResolution) {
        handler.post {
            val supported = chooseSupportedResolution(value)
            if (effectiveResolution == supported) return@post
            effectiveResolution = supported
            if (running && recorder != null) rotateSegment()
        }
    }

    private fun chooseSupportedResolution(requested: VideoResolution): VideoResolution {
        val supported = supportedResolutions
        return VideoResolution.values()
            .filter { it in supported && it.width <= requested.width && it.height <= requested.height }
            .maxByOrNull { it.width.toLong() * it.height }
            ?: supported.firstOrNull()
            ?: VideoResolution.SD
    }

    private fun lowerSupportedResolution(current: VideoResolution): VideoResolution? =
        VideoResolution.values()
            .filter { it in supportedResolutions && it.width * it.height < current.width * current.height }
            .maxByOrNull { it.width.toLong() * it.height }

    /** Applies a new sensitivity to the frames that arrive from now on. */
    fun updateSensitivity(sensitivity: MotionSensitivity) {
        motionSensitivity = sensitivity
    }

    /**
     * Stops motion scoring while the phone is being moved. An open motion event ends here,
     * so the footage of the movement is not reported as a still-scene event.
     */
    fun pauseScoring() {
        handler.post {
            scoringPaused = true
            tracker.flush()
        }
    }

    /** Resumes scoring after a short settling time, so the new view does not count as motion. */
    fun resumeScoring() {
        handler.post {
            scoringPaused = false
            settleUntilMs = System.currentTimeMillis() + SETTLE_MS
        }
    }

    /** Shows the live view on [surface], or stops showing it when null. Recording continues either way. */
    fun setPreview(surface: Surface?) {
        handler.post {
            if (previewSurface === surface && (captureSession != null || surface == null)) return@post
            previewSurface = surface
            previewUnsupported = false
            if (running && cameraDevice != null && analysisReader != null) {
                openSession()
            }
        }
    }

    private fun onAnalysisFrame(reader: ImageReader) {
        val image = reader.acquireLatestImage() ?: return
        try {
            val now = System.currentTimeMillis()
            // Pictures for the live preview keep coming even while motion scoring is paused
            val sender = snapshots
            if (sender != null && sender.wants(now)) {
                sender.offer(packFrame(image), image.width, image.height, pictureRotation(), now)
            }
            if (scoringPaused) return
            val plane = image.planes[0]
            val sensitivity = motionSensitivity
            val score = scorer.score(plane.buffer, image.width, image.height, plane.rowStride, sensitivity.pixelDelta)
            lastScore = score
            // The scorer still runs during the settling time, so its reference frame is up to date
            if (now >= settleUntilMs) {
                tracker.onFrame(now, score, sensitivity.changedFraction, mayBeginEvent = !focusPause.isOn(SystemClock.elapsedRealtime()))
                val startedAtMs = tracker.activeEventStartMs
                if (startedAtMs != null && score > 0.0 && eventPictures.shouldKeep(startedAtMs, score)) {
                    snapshots?.offerEventFrame(packFrame(image), image.width, image.height, pictureRotation(), startedAtMs)
                }
            }
        } catch (e: RuntimeException) {
            // A bad frame must not stop recording
            Log.w(TAG, "Motion analysis skipped a frame", e)
        } finally {
            image.close()
        }
    }

    /** The clockwise turn that makes the picture upright, the same for footage and still pictures. */
    private fun pictureRotation(): Int =
        PictureRotation.orientationHint(sensorOrientation, deviceRotationDegrees())

    /** Copies the three planes of a frame into NV21. The planes are read without moving their buffers. */
    private fun packFrame(image: Image): ByteArray {
        val planes = image.planes
        fun bytesOf(buffer: ByteBuffer): ByteArray = ByteArray(buffer.remaining()).also { buffer.duplicate().get(it) }
        return Nv21.pack(
            image.width,
            image.height,
            bytesOf(planes[0].buffer),
            planes[0].rowStride,
            bytesOf(planes[1].buffer),
            bytesOf(planes[2].buffer),
            planes[1].rowStride,
            planes[1].pixelStride,
        )
    }

    private fun beginSegment() {
        if (cameraDevice == null) return
        val tmp = File(outputDir, TEMP_NAME)
        tmp.delete()
        // A recording on a full phone fails without a word, and the phone itself needs some room to keep working
        isPhoneFull = outputDir.usableSpace < KEPT_FREE_BYTES
        if (isPhoneFull) {
            Log.w(TAG, "No room for recordings")
            if (captureSession == null) openSession()
            handler.removeCallbacks(retrySegment)
            handler.postDelayed(retrySegment, RETRY_MS)
            return
        }
        try {
            if (analysisReader == null) throw IllegalStateException("Analysis reader is not ready")
            val rec = MediaRecorder()
            recorder = rec
            recorderStarted = false
            rec.setAudioSource(MediaRecorder.AudioSource.MIC)
            rec.setVideoSource(MediaRecorder.VideoSource.SURFACE)
            rec.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            rec.setOutputFile(tmp.absolutePath)
            rec.setVideoEncoder(MediaRecorder.VideoEncoder.H264)
            rec.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            rec.setVideoSize(effectiveResolution.width, effectiveResolution.height)
            rec.setVideoFrameRate(VIDEO_FPS)
            rec.setVideoEncodingBitRate(effectiveResolution.bitrate)
            rec.setAudioEncodingBitRate(AUDIO_BITRATE)
            rec.setAudioSamplingRate(AUDIO_SAMPLE_RATE)
            rec.setOrientationHint(pictureRotation())
            rec.prepare()
            openSession()
        } catch (e: Exception) {
            Log.e(TAG, "Could not start segment", e)
            // Do not mark the requested size as supported based on a generic recorder failure.
            // A camera may advertise a size it cannot use with the current output combination.
            Log.w(TAG, "Could not prepare recording at ${effectiveResolution.label}")
            recorder?.release()
            recorder = null
            val lower = lowerSupportedResolution(effectiveResolution)
            if (lower != null) {
                Log.w(TAG, "Retrying recording at ${lower.label}")
                effectiveResolution = lower
                beginSegment()
            } else {
                retryLater()
            }
        }
    }

    /**
     * Opens a capture session with the recorder (if a segment is running), the preview (if shown)
     * and the analysis reader. Starts the recorder once the session is ready.
     */
    private fun openSession(allowPreview: Boolean = !previewUnsupported) {
        val camera = cameraDevice ?: return
        val reader = analysisReader ?: return
        closeSession()
        val generation = ++sessionGeneration
        val rec = recorder
        val preview = if (allowPreview) previewSurface?.takeIf { it.isValid } else null

        val outputs = ArrayList<Surface>()
        if (rec != null) outputs.add(rec.surface)
        if (preview != null) outputs.add(preview)
        outputs.add(reader.surface)

        try {
            camera.createCaptureSession(outputs, object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(session: CameraCaptureSession) {
                    if (generation != sessionGeneration || !running) {
                        session.close()
                        return
                    }
                    captureSession = session
                    try {
                        val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_RECORD).apply {
                            if (rec != null) addTarget(rec.surface)
                            if (preview != null) addTarget(preview)
                            addTarget(reader.surface)
                        }.build()
                        session.setRepeatingRequest(request, cameraReports, handler)
                        if (rec != null && !recorderStarted) {
                            rec.start()
                            recorderStarted = true
                            segmentStartMs = System.currentTimeMillis()
                            segmentStartUptimeMs = SystemClock.elapsedRealtime()
                            idleSinceMs = 0L
                            hasRecorded = true
                            handler.postDelayed(rotate, segmentMs)
                        }
                    } catch (e: Exception) {
                        Log.e(TAG, "Capture session failed after configuration", e)
                        if (preview != null) {
                            openSession(allowPreview = false)
                        } else {
                            retryLater()
                        }
                    }
                }

                override fun onConfigureFailed(session: CameraCaptureSession) {
                    if (generation != sessionGeneration) return
                    if (preview != null) {
                        // The phone cannot drive the preview with recording, so recording goes on without it
                        Log.w(TAG, "Preview not supported with recording, continuing without it")
                        previewUnsupported = true
                        openSession(allowPreview = false)
                    } else {
                        Log.e(TAG, "Capture session failed to configure")
                        val lower = lowerSupportedResolution(effectiveResolution)
                        if (lower != null) {
                            session.close()
                            stopCurrentSegment()
                            effectiveResolution = lower
                            beginSegment()
                        } else {
                            retryLater()
                        }
                    }
                }
            }, handler)
        } catch (e: Exception) {
            Log.w(TAG, "Could not create capture session", e)
            if (preview != null) {
                if (!preview.isValid) previewSurface = null
                openSession(allowPreview = false)
            } else {
                retryLater()
            }
        }
    }

    private fun closeSession() {
        captureSession?.let { session ->
            try {
                session.stopRepeating()
            } catch (e: Exception) {
                // Also thrown when the camera is already gone
                Log.w(TAG, "Session already stopped")
            }
            session.close()
        }
        captureSession = null
    }

    /** Closes the running segment once it has a useful length, so the event that just ended is sent now. */
    private fun endSegmentSoon() {
        if (!running || !recorderStarted) return
        handler.removeCallbacks(rotateAfterEvent)
        val recordedMs = SystemClock.elapsedRealtime() - segmentStartUptimeMs
        handler.postDelayed(rotateAfterEvent, (MIN_SEGMENT_MS - recordedMs).coerceIn(0L, MIN_SEGMENT_MS))
    }

    private fun rotateSegment() {
        if (!running) return
        stopCurrentSegment()
        beginSegment()
    }

    private fun stopCurrentSegment() {
        handler.removeCallbacks(rotate)
        handler.removeCallbacks(rotateAfterEvent)
        // Bumping the generation makes any pending session request ignore its result
        sessionGeneration++
        closeSession()

        val rec = recorder ?: return
        recorder = null
        val now = SystemClock.elapsedRealtime()
        if (recorderStarted) idleSinceMs = now
        recorderStarted = false
        val tmp = File(outputDir, TEMP_NAME)
        try {
            rec.stop()
        } catch (e: RuntimeException) {
            // MediaRecorder throws when it was not started, or when the segment is too short to hold data
            Log.w(TAG, "Dropped a segment without footage")
            rec.release()
            tmp.delete()
            return
        }
        rec.release()
        if (tmp.length() > 0) {
            val finished = File(outputDir, SegmentTimes(segmentStartMs, now - segmentStartUptimeMs).fileName)
            if (tmp.renameTo(finished)) onSegment() else Log.w(TAG, "Recording could not be saved")
        }
    }

    private fun retryLater() {
        // Keeps what was recorded until now, and frees the recorder for the next try
        stopCurrentSegment()
        handler.removeCallbacks(retrySegment)
        handler.postDelayed(retrySegment, RETRY_MS)
    }

    private fun retryOpenCamera() {
        handler.removeCallbacks(retryCamera)
        handler.postDelayed(retryCamera, RETRY_MS)
    }

    private fun closeCamera() {
        sessionGeneration++
        closeSession()
        cameraDevice?.close()
        cameraDevice = null
    }

    private fun pickBackCamera(): String? {
        val ids = cameraManager.cameraIdList
        return ids.firstOrNull { id ->
            cameraManager.getCameraCharacteristics(id)
                .get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
        } ?: ids.firstOrNull()
    }

    companion object {
        private const val TAG = "SegmentRecorder"
        private const val TEMP_NAME = "recording.tmp"
        private const val SEGMENT_MS = 60_000L
        // Keeps frequent short movements from cutting the footage into very small files
        private const val MIN_SEGMENT_MS = 5_000L
        private const val RETRY_MS = 5_000L
        // Longer than the gap between two segments and one new try
        private const val IDLE_GRACE_MS = 10_000L
        private const val STOP_TIMEOUT_MS = 3_000L
        // About ten recordings of a minute in the largest size
        private const val KEPT_FREE_BYTES = 300_000_000L
        private const val SETTLE_MS = 2_000L
        // Most phones mount the back camera this way, used only if the camera does not report its mounting
        private const val DEFAULT_SENSOR_ORIENTATION = 90

        // Low settings suit the test phone and keep the Dell's CPU load small
        private const val VIDEO_WIDTH = 640
        private const val VIDEO_HEIGHT = 480
        private const val VIDEO_FPS = 15
        private const val AUDIO_BITRATE = 64_000
        private const val AUDIO_SAMPLE_RATE = 16_000
    }
}
