package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer

class MotionScorerTest {
    private val width = 64
    private val height = 48

    private fun frame(value: Int): ByteBuffer =
        ByteBuffer.wrap(ByteArray(width * height) { value.toByte() })

    private fun frame(fill: (Int) -> Int): ByteBuffer =
        ByteBuffer.wrap(ByteArray(width * height) { fill(it).toByte() })

    @Test
    fun firstFrameScoresZero() {
        val scorer = MotionScorer()
        assertEquals(0.0, scorer.score(frame(100), width, height, width, 25), 0.0)
    }

    @Test
    fun identicalFramesScoreZero() {
        val scorer = MotionScorer()
        scorer.score(frame(100), width, height, width, 25)
        assertEquals(0.0, scorer.score(frame(100), width, height, width, 25), 0.0)
    }

    @Test
    fun wholeFrameChangeScoresOne() {
        val scorer = MotionScorer()
        scorer.score(frame(20), width, height, width, 25)
        assertEquals(1.0, scorer.score(frame(200), width, height, width, 25), 0.0)
    }

    @Test
    fun changeBelowPixelDeltaIsIgnored() {
        val scorer = MotionScorer()
        scorer.score(frame(100), width, height, width, 25)
        assertEquals(0.0, scorer.score(frame(105), width, height, width, 25), 0.0)
    }

    @Test
    fun halfTheFrameChangedScoresHalf() {
        val scorer = MotionScorer()
        scorer.score(frame(50), width, height, width, 25)
        val half = frame { index -> if (index < width * height / 2) 200 else 50 }
        assertEquals(0.5, scorer.score(half, width, height, width, 25), 0.01)
    }

    @Test
    fun changeAtTheMediumPixelDeltaCounts() {
        val scorer = MotionScorer()
        val delta = MotionSensitivity.MEDIUM.pixelDelta
        scorer.score(frame(100), width, height, width, delta)
        assertEquals(1.0, scorer.score(frame(100 + delta), width, height, width, delta), 0.0)
    }

    @Test
    fun singleBrightPixelIsIgnored() {
        val scorer = MotionScorer()
        scorer.score(frame(100), width, height, width, 20)
        // One pixel jumps by 155, which moves its block average by only about 9
        val spike = frame { index -> if (index == 0) 255 else 100 }
        assertEquals(0.0, scorer.score(spike, width, height, width, 20), 0.0)
    }

    @Test
    fun wholeBlockChangeCountsAsOneBlock() {
        val scorer = MotionScorer()
        scorer.score(frame(100), width, height, width, 20)
        // The top-left 4x4 block changes, and the frame has 8 x 6 = 48 blocks
        val block = frame { index ->
            val x = index % width
            val y = index / width
            if (x < 4 && y < 4) 200 else 100
        }
        assertEquals(1.0 / 48, scorer.score(block, width, height, width, 20), 0.0001)
    }

    @Test
    fun pixelNoiseThatAveragesOutIsIgnored() {
        val scorer = MotionScorer()
        // Each 4x4 block holds eight dark and eight bright pixels in both frames, so the averages match
        val checker = { index: Int -> if ((index % width + index / width) % 2 == 0) 88 else 112 }
        val inverse = { index: Int -> if ((index % width + index / width) % 2 == 0) 112 else 88 }
        scorer.score(frame(checker), width, height, width, 20)
        assertEquals(0.0, scorer.score(frame(inverse), width, height, width, 20), 0.0)
    }

    @Test
    fun sensitivityPositionsGetMoreSensitiveInOrder() {
        val levels = listOf(
            MotionSensitivity.LOW,
            MotionSensitivity.MEDIUM,
            MotionSensitivity.HIGH,
            MotionSensitivity.MAXIMUM,
        )
        for ((less, more) in levels.zipWithNext()) {
            assertTrue(less.changedFraction > more.changedFraction)
            assertTrue(less.pixelDelta >= more.pixelDelta)
        }
    }
}

class MotionEventTrackerTest {
    private val threshold = MotionSensitivity.MEDIUM.changedFraction

    @Test
    fun shortBlipIsIgnored() {
        val events = mutableListOf<MotionEventRecord>()
        val tracker = MotionEventTracker { events.add(it) }
        tracker.onFrame(0, 0.5, threshold)
        tracker.onFrame(100, 0.5, threshold)
        tracker.onFrame(200, 0.0, threshold)
        tracker.flush()
        assertTrue(events.isEmpty())
    }

    @Test
    fun sustainedMotionBecomesOneEventWithPeakScore() {
        val events = mutableListOf<MotionEventRecord>()
        val tracker = MotionEventTracker { events.add(it) }
        // Motion from 0 to 1000 ms with a peak of 0.6 at 500 ms
        for (t in 0L..1000L step 100L) {
            tracker.onFrame(t, if (t == 500L) 0.6 else 0.2, threshold)
        }
        // Quiet frames until the cooldown ends
        for (t in 1100L..4500L step 100L) {
            tracker.onFrame(t, 0.0, threshold)
        }
        assertEquals(1, events.size)
        assertEquals(0L, events[0].startedAtMs)
        assertEquals(1000L, events[0].endedAtMs)
        assertEquals(0.6, events[0].score, 0.0001)
    }

    @Test
    fun shortPauseDoesNotSplitAnEvent() {
        val events = mutableListOf<MotionEventRecord>()
        val tracker = MotionEventTracker { events.add(it) }
        for (t in 0L..600L step 100L) tracker.onFrame(t, 0.2, threshold)
        // A pause of two seconds, shorter than the cooldown
        for (t in 700L..2600L step 100L) tracker.onFrame(t, 0.0, threshold)
        for (t in 2700L..3400L step 100L) tracker.onFrame(t, 0.2, threshold)
        tracker.flush()
        assertEquals(1, events.size)
    }

    @Test
    fun flushedEventKeepsEndAfterStart() {
        val events = mutableListOf<MotionEventRecord>()
        val tracker = MotionEventTracker { events.add(it) }
        for (t in 0L..200L step 100L) tracker.onFrame(t, 0.2, threshold)
        tracker.flush()
        assertEquals(1, events.size)
        assertTrue(events[0].endedAtMs > events[0].startedAtMs)
    }
}
