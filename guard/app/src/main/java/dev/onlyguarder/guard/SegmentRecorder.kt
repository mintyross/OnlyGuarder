package dev.onlyguarder.guard

import android.annotation.SuppressLint
import android.content.Context
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.graphics.ImageFormat
import android.media.ImageReader
import android.media.MediaRecorder
import android.os.Handler
import android.os.HandlerThread
import android.util.Log
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Records camera and microphone as one-minute MP4 segments in the output directory.
 * A finished segment is renamed to "<startMs>_<endMs>.mp4". The in-progress file is "recording.tmp".
 * Recording restarts at each boundary, so a fraction of a second is lost there.
 * Frames also go to an analysis reader, which reports motion events through [onMotion].
 */
class SegmentRecorder(
    private val context: Context,
    private val outputDir: File,
    sensitivity: MotionSensitivity,
    private val onMotion: (MotionEventRecord) -> Unit,
    private val segmentMs: Long = SEGMENT_MS,
) {
    private val thread = HandlerThread("segment-recorder").apply { start() }
    private val handler = Handler(thread.looper)
    private val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager

    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var recorder: MediaRecorder? = null
    private var segmentStartMs = 0L
    private var running = false

    // Read on the recorder thread for every frame, so a change applies without restarting the segment
    @Volatile private var motionSensitivity = sensitivity
    private val scorer = MotionScorer()
    private val tracker = MotionEventTracker(onMotion)
    private var analysisReader: ImageReader? = null

    private val rotate = Runnable { rotateSegment() }

    init {
        outputDir.mkdirs()
    }

    @SuppressLint("MissingPermission")
    fun start() {
        handler.post {
            if (running) return@post
            val cameraId = pickBackCamera()
            if (cameraId == null) {
                Log.e(TAG, "No camera found")
                return@post
            }
            if (analysisReader == null) {
                analysisReader = ImageReader.newInstance(VIDEO_WIDTH, VIDEO_HEIGHT, ImageFormat.YUV_420_888, 2)
                    .also { reader -> reader.setOnImageAvailableListener({ onAnalysisFrame(it) }, handler) }
            }
            running = true
            File(outputDir, TEMP_NAME).delete()
            cameraManager.openCamera(cameraId, object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    cameraDevice = camera
                    beginSegment()
                }

                override fun onDisconnected(camera: CameraDevice) {
                    Log.w(TAG, "Camera disconnected")
                    closeCamera()
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    Log.e(TAG, "Camera error $error")
                    closeCamera()
                }
            }, handler)
        }
    }

    fun stop() {
        handler.post { stopNow() }
    }

    /** Stops like [stop], but returns once the last segment and any final motion event are handed over. */
    fun stopAndWait() {
        val finished = CountDownLatch(1)
        handler.post {
            stopNow()
            finished.countDown()
        }
        finished.await(STOP_TIMEOUT_MS, TimeUnit.MILLISECONDS)
        // Nothing else runs on this thread after a final stop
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

    /** Applies a new sensitivity to the frames that arrive from now on. */
    fun updateSensitivity(sensitivity: MotionSensitivity) {
        motionSensitivity = sensitivity
    }

    private fun onAnalysisFrame(reader: ImageReader) {
        val image = reader.acquireLatestImage() ?: return
        try {
            val plane = image.planes[0]
            val sensitivity = motionSensitivity
            val score = scorer.score(plane.buffer, image.width, image.height, plane.rowStride, sensitivity.pixelDelta)
            tracker.onFrame(System.currentTimeMillis(), score, sensitivity.changedFraction)
        } catch (e: RuntimeException) {
            // A bad frame must not stop recording
            Log.w(TAG, "Motion analysis skipped a frame", e)
        } finally {
            image.close()
        }
    }

    private fun beginSegment() {
        val camera = cameraDevice ?: return
        val tmp = File(outputDir, TEMP_NAME)
        tmp.delete()
        try {
            val reader = analysisReader ?: throw IllegalStateException("Analysis reader is not ready")
            val rec = MediaRecorder()
            rec.setAudioSource(MediaRecorder.AudioSource.MIC)
            rec.setVideoSource(MediaRecorder.VideoSource.SURFACE)
            rec.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            rec.setOutputFile(tmp.absolutePath)
            rec.setVideoEncoder(MediaRecorder.VideoEncoder.H264)
            rec.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            rec.setVideoSize(VIDEO_WIDTH, VIDEO_HEIGHT)
            rec.setVideoFrameRate(VIDEO_FPS)
            rec.setVideoEncodingBitRate(VIDEO_BITRATE)
            rec.setAudioEncodingBitRate(AUDIO_BITRATE)
            rec.setAudioSamplingRate(AUDIO_SAMPLE_RATE)
            rec.prepare()
            recorder = rec
            val surface = rec.surface

            camera.createCaptureSession(listOf(surface, reader.surface), object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(session: CameraCaptureSession) {
                    captureSession = session
                    val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_RECORD)
                        .apply {
                            addTarget(surface)
                            addTarget(reader.surface)
                        }
                        .build()
                    session.setRepeatingRequest(request, null, handler)
                    rec.start()
                    segmentStartMs = System.currentTimeMillis()
                    handler.postDelayed(rotate, segmentMs)
                }

                override fun onConfigureFailed(session: CameraCaptureSession) {
                    Log.e(TAG, "Capture session failed to configure")
                    retryLater()
                }
            }, handler)
        } catch (e: Exception) {
            Log.e(TAG, "Could not start segment", e)
            recorder?.release()
            recorder = null
            retryLater()
        }
    }

    private fun rotateSegment() {
        if (!running) return
        stopCurrentSegment()
        beginSegment()
    }

    private fun stopCurrentSegment() {
        handler.removeCallbacks(rotate)
        captureSession?.let { session ->
            try {
                session.stopRepeating()
            } catch (e: IllegalStateException) {
                Log.w(TAG, "Session already stopped")
            }
            session.close()
        }
        captureSession = null

        val rec = recorder ?: return
        recorder = null
        val endMs = System.currentTimeMillis()
        val tmp = File(outputDir, TEMP_NAME)
        try {
            rec.stop()
        } catch (e: RuntimeException) {
            // MediaRecorder throws when the segment is too short to hold data
            Log.w(TAG, "Dropped a segment that was too short")
            rec.release()
            tmp.delete()
            return
        }
        rec.release()
        if (tmp.length() > 0) {
            tmp.renameTo(File(outputDir, "${segmentStartMs}_${endMs}.mp4"))
        }
    }

    private fun retryLater() {
        handler.postDelayed({ if (running) beginSegment() }, RETRY_MS)
    }

    private fun closeCamera() {
        cameraDevice?.close()
        cameraDevice = null
        running = false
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
        private const val RETRY_MS = 5_000L
        private const val STOP_TIMEOUT_MS = 3_000L

        // Low settings suit the test phone and keep the Dell's CPU load small
        private const val VIDEO_WIDTH = 640
        private const val VIDEO_HEIGHT = 480
        private const val VIDEO_FPS = 15
        private const val VIDEO_BITRATE = 800_000
        private const val AUDIO_BITRATE = 64_000
        private const val AUDIO_SAMPLE_RATE = 16_000
    }
}
