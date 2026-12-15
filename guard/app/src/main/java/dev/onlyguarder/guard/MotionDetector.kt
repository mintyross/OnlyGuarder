package dev.onlyguarder.guard

import java.nio.ByteBuffer
import kotlin.math.max

/** A motion event with times in epoch milliseconds and a peak score from 0 to 1. */
data class MotionEventRecord(val startedAtMs: Long, val endedAtMs: Long, val score: Double)

/**
 * Compares each luma frame with the previous one and returns the share of sampled pixels that changed.
 * Only every SAMPLE_STEP-th pixel is read, which keeps the work small on a phone.
 */
class MotionScorer {
    private var previous = ByteArray(0)
    private var current = ByteArray(0)
    private var hasPrevious = false

    /**
     * Returns 0.0 for the first frame or after a size change, because there is nothing to compare with.
     * [luma] is the Y plane of a YUV frame, and [rowStride] is the byte distance between its rows.
     */
    fun score(luma: ByteBuffer, width: Int, height: Int, rowStride: Int, pixelDelta: Int): Double {
        val cols = (width + SAMPLE_STEP - 1) / SAMPLE_STEP
        val rows = (height + SAMPLE_STEP - 1) / SAMPLE_STEP
        val size = cols * rows
        if (current.size != size) {
            current = ByteArray(size)
            previous = ByteArray(size)
            hasPrevious = false
        }

        var index = 0
        for (row in 0 until rows) {
            val base = row * SAMPLE_STEP * rowStride
            for (col in 0 until cols) {
                current[index++] = luma.get(base + col * SAMPLE_STEP)
            }
        }

        if (!hasPrevious) {
            swap()
            return 0.0
        }

        var changed = 0
        for (i in 0 until size) {
            val diff = (current[i].toInt() and 0xFF) - (previous[i].toInt() and 0xFF)
            if (diff >= pixelDelta || -diff >= pixelDelta) changed++
        }
        swap()
        return changed.toDouble() / size
    }

    private fun swap() {
        val tmp = previous
        previous = current
        current = tmp
        hasPrevious = true
    }

    companion object {
        private const val SAMPLE_STEP = 4
    }
}

/**
 * Turns a stream of per-frame scores into motion events.
 * An event opens after a few consecutive frames above the threshold, so a single noisy frame is ignored.
 * It closes after a quiet cooldown, so a short pause in movement does not split one event into two.
 */
class MotionEventTracker(private val onEvent: (MotionEventRecord) -> Unit) {
    private var streakStartMs = 0L
    private var streakFrames = 0
    private var streakPeak = 0.0

    private var eventStartMs: Long? = null
    private var lastMotionMs = 0L
    private var peakScore = 0.0

    fun onFrame(nowMs: Long, score: Double, threshold: Double) {
        val moving = score >= threshold
        if (eventStartMs == null) {
            if (!moving) {
                streakFrames = 0
                streakPeak = 0.0
                return
            }
            if (streakFrames == 0) streakStartMs = nowMs
            streakFrames++
            streakPeak = max(streakPeak, score)
            if (streakFrames >= START_FRAMES) {
                eventStartMs = streakStartMs
                lastMotionMs = nowMs
                peakScore = streakPeak
            }
            return
        }

        if (moving) {
            lastMotionMs = nowMs
            peakScore = max(peakScore, score)
        } else if (nowMs - lastMotionMs >= COOLDOWN_MS) {
            finish()
        }
    }

    /** Ends an open event, for example when recording stops. */
    fun flush() {
        if (eventStartMs != null) finish()
    }

    private fun finish() {
        val start = eventStartMs ?: return
        // The server rejects events that end at or before their start, so keep a minimum length
        val end = max(lastMotionMs, start + MIN_EVENT_MS)
        onEvent(MotionEventRecord(start, end, peakScore.coerceIn(0.0, 1.0)))
        eventStartMs = null
        streakFrames = 0
        streakPeak = 0.0
        peakScore = 0.0
    }

    companion object {
        private const val START_FRAMES = 3
        private const val COOLDOWN_MS = 3_000L
        private const val MIN_EVENT_MS = 1_000L
    }
}
