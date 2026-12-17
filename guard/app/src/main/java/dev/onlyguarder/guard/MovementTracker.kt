package dev.onlyguarder.guard

import kotlin.math.abs
import kotlin.math.max

/**
 * Decides from accelerometer readings when the phone itself is being moved.
 * Gravity gives a magnitude of about 9.81 m/s² while the phone is still. A sustained difference from
 * that value means the phone is being carried, bumped or turned, which can ruin the view.
 * A short tap is ignored, and the movement only ends after a quiet period.
 */
class MovementTracker(
    private val onStart: (startedAtMs: Long) -> Unit,
    private val onEnd: (startedAtMs: Long, endedAtMs: Long) -> Unit,
) {
    private var candidateStartMs = 0L
    private var candidateActive = false
    private var movementStartMs: Long? = null
    private var lastMovingMs = 0L

    /** Feeds one accelerometer magnitude in m/s² with its time in epoch milliseconds. */
    fun onSample(nowMs: Long, magnitude: Double) {
        val moving = abs(magnitude - GRAVITY) >= DEVIATION_THRESHOLD

        val started = movementStartMs
        if (started == null) {
            if (!moving) {
                candidateActive = false
                return
            }
            if (!candidateActive) {
                candidateActive = true
                candidateStartMs = nowMs
            }
            if (nowMs - candidateStartMs >= START_MS) {
                movementStartMs = candidateStartMs
                lastMovingMs = nowMs
                candidateActive = false
                onStart(candidateStartMs)
            }
            return
        }

        if (moving) {
            lastMovingMs = nowMs
        } else if (nowMs - lastMovingMs >= STILL_MS) {
            finish()
        }
    }

    /** Ends an open movement, for example when the service stops. */
    fun flush() {
        if (movementStartMs != null) finish()
    }

    private fun finish() {
        val start = movementStartMs ?: return
        // The server rejects movements that end at or before their start
        val end = max(lastMovingMs, start + MIN_MOVEMENT_MS)
        movementStartMs = null
        candidateActive = false
        onEnd(start, end)
    }

    companion object {
        const val GRAVITY = 9.81
        const val DEVIATION_THRESHOLD = 0.8
        // Sustained for this long before a movement counts, so a tap on the table does not trigger it
        const val START_MS = 400L
        // Still for this long before the movement is over
        const val STILL_MS = 3_000L
        const val MIN_MOVEMENT_MS = 1_000L
    }
}
