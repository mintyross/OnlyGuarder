package dev.onlyguarder.guard

import java.nio.ByteBuffer
import kotlin.math.max

/** A motion event with times in epoch milliseconds and a peak score from 0 to 1. */
data class MotionEventRecord(val startedAtMs: Long, val endedAtMs: Long, val score: Double)

/**
 * Compares each luma frame with the previous one and returns the share of blocks that changed.
 * A block is the average of a 4x4 pixel square, so the random noise on single pixels mostly averages out.
 * Blocks are taken every 8 pixels, which keeps the work to about a quarter of the pixels.
 */
class MotionScorer {
    private var previous = IntArray(0)
    private var current = IntArray(0)
    private var hasPrevious = false

    /**
     * Returns 0.0 for the first frame or after a size change, because there is nothing to compare with.
     * [luma] is the Y plane of a YUV frame, and [rowStride] is the byte distance between its rows.
     * [pixelDelta] is the change in average block brightness that counts as a changed block.
     */
    fun score(luma: ByteBuffer, width: Int, height: Int, rowStride: Int, pixelDelta: Int): Double {
        val cols = width / GRID_STEP
        val rows = height / GRID_STEP
        val size = cols * rows
        if (current.size != size) {
            current = IntArray(size)
            previous = IntArray(size)
            hasPrevious = false
        }

        var index = 0
        for (row in 0 until rows) {
            val top = row * GRID_STEP
            for (col in 0 until cols) {
                val left = col * GRID_STEP
                var sum = 0
                for (dy in 0 until BLOCK) {
                    val base = (top + dy) * rowStride + left
                    for (dx in 0 until BLOCK) {
                        sum += luma.get(base + dx).toInt() and 0xFF
                    }
                }
                current[index++] = sum / (BLOCK * BLOCK)
            }
        }

        if (!hasPrevious) {
            swap()
            return 0.0
        }

        var changed = 0
        for (i in 0 until size) {
            val diff = current[i] - previous[i]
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
        // Each block averages a BLOCK x BLOCK square, and the squares start every GRID_STEP pixels
        private const val BLOCK = 4
        private const val GRID_STEP = 8
    }
}

/**
 * Turns a stream of per-frame scores into motion events.
 * An event opens after a few consecutive frames above the threshold, so a single noisy frame is ignored.
 * It closes after a quiet cooldown, so a short pause in movement does not split one event into two.
 */
class MotionEventTracker(
    // Called when an event opens, with its start time, before the event is known to end.
    // It comes first so that a trailing lambda still means onEvent.
    private val onOpen: (Long) -> Unit = {},
    private val onEvent: (MotionEventRecord) -> Unit,
) {
    private var streakStartMs = 0L
    private var streakFrames = 0
    private var streakPeak = 0.0

    private var eventStartMs: Long? = null
    private var lastMotionMs = 0L
    private var peakScore = 0.0

    /** Start time of the event currently running, or null when no event is open. */
    val activeEventStartMs: Long? get() = eventStartMs

    /** Highest score of the event currently running. */
    val activePeakScore: Double get() = peakScore

    /** Without [mayBeginEvent], a frame can only prolong an open event. */
    fun onFrame(nowMs: Long, score: Double, threshold: Double, mayBeginEvent: Boolean = true) {
        val moving = score >= threshold
        if (eventStartMs == null) {
            if (!moving || !mayBeginEvent) {
                streakFrames = 0
                streakPeak = 0.0
                return
            }
            if (streakFrames == 0) streakStartMs = nowMs
            streakFrames++
            streakPeak = max(streakPeak, score)
            if (streakFrames >= START_FRAMES) {
                eventStartMs = streakStartMs
                onOpen(streakStartMs)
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
