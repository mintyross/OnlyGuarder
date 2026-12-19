package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ClipPlannerTest {
    private val first = BufferedSegment("a.mp4", 0, 60_000)
    private val second = BufferedSegment("b.mp4", 60_000, 120_000)
    private val third = BufferedSegment("c.mp4", 120_000, 180_000)

    @Test
    fun openJobIsNotReady() {
        val job = ClipJob(10_000)
        assertFalse(ClipPlanner.isReady(job, 500_000, stopping = false))
    }

    @Test
    fun closedJobWaitsForOneSecondAfterItsEnd() {
        val job = ClipJob(10_000).apply { endMs = 20_000 }
        assertFalse(ClipPlanner.isReady(job, 20_500, stopping = false))
        assertTrue(ClipPlanner.isReady(job, 21_000, stopping = false))
    }

    @Test
    fun closedJobIsReadyWhenRecordingStops() {
        val job = ClipJob(10_000).apply { endMs = 20_000 }
        assertTrue(ClipPlanner.isReady(job, null, stopping = true))
    }

    @Test
    fun clipStartsOneSecondBeforeMotion() {
        assertEquals(9_000L, ClipPlanner.clipStart(ClipJob(10_000)))
    }

    @Test
    fun longOpenMotionIsSplit() {
        val job = ClipJob(0)
        assertFalse(ClipPlanner.needsSplit(job, 300_000))
        assertTrue(ClipPlanner.needsSplit(job, 300_001))
    }

    @Test
    fun recordingWithoutMotionIsDeletedExceptTheNewest() {
        val deleted = ClipPlanner.segmentsToDelete(listOf(first, second, third), listOf(ClipJob(70_000).apply { endMs = 75_000 }))
        assertEquals(listOf(first), deleted)
    }

    @Test
    fun recordingNeededByAnOpenMotionIsKept() {
        val deleted = ClipPlanner.segmentsToDelete(listOf(first, second, third), listOf(ClipJob(50_000)))
        assertTrue(deleted.isEmpty())
    }

    @Test
    fun newestRecordingIsKeptWithoutAnyMotion() {
        assertEquals(listOf(first, second), ClipPlanner.segmentsToDelete(listOf(first, second, third), emptyList()))
    }
}
