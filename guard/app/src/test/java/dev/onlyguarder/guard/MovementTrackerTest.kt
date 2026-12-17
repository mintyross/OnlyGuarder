package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MovementTrackerTest {
    private val starts = mutableListOf<Long>()
    private val ends = mutableListOf<Pair<Long, Long>>()
    private val tracker = MovementTracker(
        onStart = { starts.add(it) },
        onEnd = { start, end -> ends.add(start to end) },
    )

    private val still = MovementTracker.GRAVITY
    private val shaken = MovementTracker.GRAVITY + 3.0

    /** Feeds one reading every 100 ms, from [fromMs] to [toMs] inclusive. */
    private fun feed(fromMs: Long, toMs: Long, magnitude: Double) {
        var t = fromMs
        while (t <= toMs) {
            tracker.onSample(t, magnitude)
            t += 100
        }
    }

    @Test
    fun stillPhoneReportsNothing() {
        feed(0, 10_000, still)
        assertTrue(starts.isEmpty())
        assertTrue(ends.isEmpty())
    }

    @Test
    fun shortTapIsIgnored() {
        feed(0, 1_000, still)
        feed(1_100, 1_200, shaken)
        feed(1_300, 5_000, still)
        assertTrue(starts.isEmpty())
    }

    @Test
    fun sustainedMovementStartsOnceAndEndsAfterStillPeriod() {
        feed(0, 1_000, still)
        feed(1_100, 3_000, shaken)
        assertEquals(listOf(1_100L), starts)

        feed(3_100, 3_500, still)
        // Still for less than STILL_MS, so the movement is not over yet
        assertTrue(ends.isEmpty())

        feed(3_600, 7_000, still)
        assertEquals(1, ends.size)
        assertEquals(1_100L, ends[0].first)
        assertEquals(3_000L, ends[0].second)
    }

    @Test
    fun shortPauseDoesNotSplitTheMovement() {
        feed(0, 500, still)
        feed(600, 2_000, shaken)
        feed(2_100, 3_000, still)
        feed(3_100, 3_200, shaken)
        feed(3_300, 4_000, still)
        feed(4_100, 8_000, still)
        assertEquals(1, starts.size)
        assertEquals(1, ends.size)
    }

    @Test
    fun endIsAfterStartEvenForVeryShortMovement() {
        feed(0, 500, still)
        feed(600, 1_100, shaken)
        tracker.flush()
        assertEquals(1, ends.size)
        assertTrue(ends[0].second > ends[0].first)
        assertTrue(ends[0].second - ends[0].first >= MovementTracker.MIN_MOVEMENT_MS)
    }

    @Test
    fun flushEndsAnOpenMovement() {
        feed(0, 500, still)
        feed(600, 3_000, shaken)
        tracker.flush()
        assertEquals(1, ends.size)
        tracker.flush()
        assertEquals(1, ends.size)
    }
}
