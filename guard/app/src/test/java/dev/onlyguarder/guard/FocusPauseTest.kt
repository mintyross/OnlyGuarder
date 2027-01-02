package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FocusPauseTest {
    private val threshold = MotionSensitivity.MEDIUM.changedFraction
    private val events = mutableListOf<MotionEventRecord>()
    private val tracker = MotionEventTracker { events.add(it) }
    private val pause = FocusPause()

    /** Plays 15 frames per second from [fromMs], as the recorder does it. */
    private fun play(fromMs: Long, toMs: Long, looksForFocus: (Long) -> Boolean, score: (Long) -> Double) {
        for (t in fromMs until toMs step 66L) {
            pause.onCamera(t, looksForFocus(t))
            tracker.onFrame(t, score(t), threshold, mayBeginEvent = !pause.isOn(t))
        }
    }

    @Test
    fun aRefocusEveryTwoMinutesIsNoMotion() {
        val looks = { t: Long -> t % 120_000L in 10_000L..11_000L }
        play(0, 600_000, looks) { if (looks(it)) 0.4 else 0.0 }
        tracker.flush()
        assertEquals(0, events.size)
    }

    @Test
    fun withoutThePauseItWouldBeMotion() {
        for (t in 10_000L..11_000L step 66L) tracker.onFrame(t, 0.4, threshold)
        tracker.flush()
        assertEquals(1, events.size)
    }

    @Test
    fun theFirstFramesOfTheRefocusMayComeBeforeTheCameraSaysSo() {
        play(0, 5_000, { it in 1_132L..2_000L }) { if (it in 1_000L..2_100L) 0.4 else 0.0 }
        tracker.flush()
        assertEquals(0, events.size)
    }

    @Test
    fun whoeverStillMovesAfterTheRefocusIsNoticed() {
        play(0, 8_000, { it in 1_000L..1_800L }) { if (it in 1_000L..4_000L) 0.2 else 0.0 }
        assertEquals(1, events.size)
        assertTrue("began at ${events[0].startedAtMs}", events[0].startedAtMs in 2_000L..2_300L)
    }

    @Test
    fun motionThatBeganBeforeGoesOn() {
        play(0, 8_000, { it in 1_500L..3_000L }) { if (it in 1_000L..3_000L) 0.2 else 0.0 }
        assertEquals(1, events.size)
        assertTrue(events[0].startedAtMs in 1_000L..1_100L)
        assertTrue(events[0].endedAtMs >= 2_900L)
    }

    @Test
    fun aCameraThatNeverFindsItsFocusDoesNotHideMotion() {
        play(0, 6_000, { true }) { 0.2 }
        tracker.flush()
        assertEquals(1, events.size)
        assertTrue(events[0].startedAtMs in FocusPause.LONGEST_MS..FocusPause.LONGEST_MS + 100)
    }

    @Test
    fun pausesDoNotFollowEachOther() {
        pause.onCamera(0, true)
        pause.onCamera(500, false)
        assertTrue(pause.isOn(700))
        assertFalse(pause.isOn(500 + FocusPause.SETTLE_MS))
        pause.onCamera(1_000, true)
        assertFalse(pause.isOn(1_000))
        pause.onCamera(1_200, false)
        pause.onCamera(5_000, true)
        assertTrue(pause.isOn(5_000))
    }
}
