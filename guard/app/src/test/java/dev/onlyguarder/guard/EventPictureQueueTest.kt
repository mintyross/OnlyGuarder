package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class EventPictureQueueTest {
    private fun tempDir(): File = Files.createTempDirectory("event-pictures").toFile()

    @Test
    fun keepsOnlyFramesThatBeatThePeakScore() {
        val queue = EventPictureQueue(tempDir())
        assertTrue(queue.shouldKeep(1000L, 0.3))
        queue.keep(1000L, byteArrayOf(1))
        assertFalse(queue.shouldKeep(1000L, 0.3))
        assertFalse(queue.shouldKeep(1000L, 0.2))
        assertTrue(queue.shouldKeep(1000L, 0.8))
        queue.keep(1000L, byteArrayOf(2, 3))
        assertEquals(listOf(1000L), queue.pendingStarts())
        assertEquals("2,3", queue.fileFor(1000L).readBytes().joinToString(","))
    }

    @Test
    fun queuesEachEventSeparatelyInStartOrder() {
        val queue = EventPictureQueue(tempDir())
        for (start in listOf(3000L, 1000L, 2000L)) {
            assertTrue(queue.shouldKeep(start, 0.5))
            queue.keep(start, byteArrayOf(start.toByte()))
        }
        assertEquals(listOf(1000L, 2000L, 3000L), queue.pendingStarts())
        assertEquals(2000L.toByte(), queue.fileFor(2000L).readBytes().single())
    }

    @Test
    fun removesAQueuedPictureAfterTheServerAcceptsIt() {
        val queue = EventPictureQueue(tempDir())
        assertTrue(queue.shouldKeep(1000L, 0.5))
        queue.keep(1000L, byteArrayOf(7))
        queue.remove(1000L)
        assertTrue(queue.pendingStarts().isEmpty())
        assertFalse(queue.fileFor(1000L).exists())
        assertTrue(queue.shouldKeep(1000L, 0.4))
    }

    @Test
    fun loadsQueuedPicturesAfterARestart() {
        val dir = tempDir()
        val first = EventPictureQueue(dir)
        first.shouldKeep(1000L, 0.5)
        first.keep(1000L, byteArrayOf(9))
        first.shouldKeep(2000L, 0.6)
        first.keep(2000L, byteArrayOf(8))

        val restarted = EventPictureQueue(dir)
        assertEquals(listOf(1000L, 2000L), restarted.pendingStarts())
        assertEquals("9", restarted.fileFor(1000L).readBytes().joinToString(","))
        restarted.remove(1000L)
        assertEquals(listOf(2000L), restarted.pendingStarts())
    }

    @Test
    fun dropsTheOldestPicturesPastTheLimit() {
        val queue = EventPictureQueue(tempDir(), maxPending = 2)
        for (start in listOf(1000L, 2000L, 3000L)) {
            queue.shouldKeep(start, 0.5)
            queue.keep(start, byteArrayOf(1))
        }
        assertEquals(listOf(2000L, 3000L), queue.pendingStarts())
        assertFalse(queue.fileFor(1000L).exists())
    }

    @Test
    fun clearDeletesEveryQueuedPicture() {
        val queue = EventPictureQueue(tempDir())
        for (start in listOf(1000L, 2000L)) {
            queue.shouldKeep(start, 0.5)
            queue.keep(start, byteArrayOf(1))
        }
        queue.clear()
        assertTrue(queue.pendingStarts().isEmpty())
        assertFalse(queue.fileFor(1000L).exists())
        assertFalse(queue.fileFor(2000L).exists())
    }

    @Test
    fun trackerReportsTheOpenEventStartAndPeakScore() {
        val events = mutableListOf<MotionEventRecord>()
        val tracker = MotionEventTracker(onEvent = { events.add(it) })
        assertNull(tracker.activeEventStartMs)
        tracker.onFrame(1000L, 0.1, 0.2)
        assertNull(tracker.activeEventStartMs)
        tracker.onFrame(1010L, 0.6, 0.2)
        tracker.onFrame(1020L, 0.8, 0.2)
        assertNull(tracker.activeEventStartMs)
        tracker.onFrame(1030L, 0.4, 0.2)
        assertEquals(1010L, tracker.activeEventStartMs)
        assertEquals(0.8, tracker.activePeakScore, 0.0)
        tracker.onFrame(1040L, 0.2, 0.2)
        assertEquals(0.8, tracker.activePeakScore, 0.0)
        tracker.flush()
        assertNull(tracker.activeEventStartMs)
        assertEquals(1, events.size)
        assertEquals(0.8, events[0].score, 0.0)
    }
}
