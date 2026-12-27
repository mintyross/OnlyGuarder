package dev.onlyguarder.guard

import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.util.Log
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Sends still pictures of the camera at the server-requested cadence for the live preview.
 * JPEG encoding and the upload run on their own thread, so the camera callback never waits for the network.
 * A picture is dropped while the previous one is still being sent.
 */
class SnapshotSender(private val client: ServerClient, private val eventPictures: EventPictureQueue) {
    private val worker: ExecutorService = Executors.newSingleThreadExecutor()
    private val pictureWorker: ExecutorService = Executors.newSingleThreadExecutor()
    private var lastOfferedMs = 0L
    @Volatile private var intervalMs = intervalFor(DEFAULT_FPS)
    @Volatile private var rateFromSnapshots = false
    @Volatile private var busy = false
    @Volatile private var pictureBusy = false

    /** Called on the camera thread, so it only checks the timing before a frame is copied. */
    fun wants(nowMs: Long): Boolean = !busy && nowMs - lastOfferedMs >= intervalMs

    /** Sets the rate from a heartbeat. Snapshot replies carry a fresher rate, so they win once a server sends it. */
    fun setPreviewFps(fps: Float) {
        if (!rateFromSnapshots) intervalMs = intervalFor(fps)
    }

    /**
     * Called on the camera thread with NV21 bytes of one frame and the clockwise turn that makes it upright.
     * Returns true when the picture was queued.
     */
    fun offer(nv21: ByteArray, width: Int, height: Int, rotationDegrees: Int, nowMs: Long): Boolean {
        if (!wants(nowMs)) return false
        lastOfferedMs = nowMs
        busy = true
        worker.execute {
            try {
                client.sendSnapshot(encode(nv21, width, height, rotationDegrees))?.let { fps ->
                    rateFromSnapshots = true
                    intervalMs = intervalFor(fps)
                }
            } catch (e: IOException) {
                // The preview simply waits for the next picture, which is sent once the server is back
                Log.w(TAG, "Snapshot not sent, server unreachable")
            } catch (e: RuntimeException) {
                Log.w(TAG, "Snapshot skipped", e)
            } finally {
                busy = false
            }
        }
        return true
    }

    /**
     * Called on the camera thread when a frame beats the peak of an open event. JPEG encoding and the
     * disk write run on the worker thread, after any earlier peak frame for the same event.
     */
    fun offerEventFrame(nv21: ByteArray, width: Int, height: Int, rotationDegrees: Int, startedAtMs: Long): Boolean {
        if (pictureBusy) return false
        pictureBusy = true
        pictureWorker.execute {
            try {
                eventPictures.keep(startedAtMs, encode(nv21, width, height, rotationDegrees))
            } catch (e: RuntimeException) {
                Log.w(TAG, "Event picture skipped", e)
            } finally {
                pictureBusy = false
            }
        }
        return true
    }

    fun close() {
        worker.shutdownNow()
        pictureWorker.shutdownNow()
    }

    private fun encode(nv21: ByteArray, width: Int, height: Int, rotationDegrees: Int): ByteArray {
        val sideways = rotationDegrees == 90 || rotationDegrees == 270
        val outWidth = if (sideways) height else width
        val outHeight = if (sideways) width else height
        val out = ByteArrayOutputStream()
        YuvImage(Nv21.rotate(nv21, width, height, rotationDegrees), ImageFormat.NV21, outWidth, outHeight, null)
            .compressToJpeg(Rect(0, 0, outWidth, outHeight), QUALITY, out)
        return out.toByteArray()
    }

    companion object {
        const val DEFAULT_FPS = 0.5f
        const val MIN_FPS = 0.5f
        const val MAX_FPS = 15.0f
        const val QUALITY = 60
        private const val TAG = "SnapshotSender"
        // Camera frames do not arrive exactly on time, so a frame that is slightly early still counts
        private const val EARLY_FRAME_MS = 10L

        fun intervalFor(fps: Float): Long = (1000f / fps.coerceIn(MIN_FPS, MAX_FPS)).toLong() - EARLY_FRAME_MS
    }
}
