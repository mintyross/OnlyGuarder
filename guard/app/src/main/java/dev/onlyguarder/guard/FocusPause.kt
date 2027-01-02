package dev.onlyguarder.guard

import kotlin.math.min

/**
 * Says when the camera is looking for its focus. The whole picture then changes for a moment, which looks like motion.
 *
 * Somebody who walks in can make the camera focus too. So a pause ends soon after the camera has found its focus, never
 * lasts longer than [LONGEST_MS], and is followed by a time in which everything counts. Whoever still moves then is noticed.
 * Recording never pauses. All times are the uptime of the phone.
 */
class FocusPause {
    private var isLooking = false
    private var endsAtMs = 0L
    private var nextFromMs = 0L

    /** Hears for every frame whether the camera looks for its focus. */
    fun onCamera(nowMs: Long, looksForFocus: Boolean) {
        if (looksForFocus && !isLooking && nowMs >= nextFromMs) {
            endsAtMs = nowMs + LONGEST_MS
            nextFromMs = endsAtMs + COUNTS_MS
        } else if (!looksForFocus && isLooking && isOn(nowMs)) {
            endsAtMs = min(endsAtMs, nowMs + SETTLE_MS)
            nextFromMs = endsAtMs + COUNTS_MS
        }
        isLooking = looksForFocus
    }

    fun isOn(nowMs: Long): Boolean = nowMs < endsAtMs

    companion object {
        const val LONGEST_MS = 2_000L
        /** The last frames of the search can arrive after the camera has said that it is done */
        const val SETTLE_MS = 300L
        const val COUNTS_MS = 3_000L
    }
}
