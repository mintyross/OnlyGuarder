package dev.onlyguarder.guard

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.nio.file.Files

class UploadQueueTest {
    private fun folder(vararg names: String): File = Files.createTempDirectory("segments").toFile().also { dir ->
        for (name in names) File(dir, name).writeText("video $name")
    }

    private fun namesIn(dir: File) = dir.list()!!.sorted()

    /** The start that each upload named, in the order of the uploads */
    private fun FakeServer.starts() = requests.map { request ->
        request.body.toString(Charsets.UTF_8).substringAfter("name=\"started_at\"\r\n\r\n").substringBefore("\r\n")
    }

    @Test
    fun aRefusedRecordingIsKeptAndDoesNotBlockTheOthers() {
        val dir = folder("1000_2000.mp4", "3000_4000.mp4", "5000_6000.mp4", "7000_8000.mp4")
        FakeServer { request -> (if ("video 3000_" in request.body.toString(Charsets.UTF_8)) 422 else 200) to "{}" }.use { server ->
            val queue = UploadQueue(dir, ServerClient(server.config))
            queue.drain()
            assertEquals(listOf("7.000", "1.000", "3.000", "5.000"), server.starts())
            assertEquals(listOf("3000_4000.mp4"), namesIn(dir))
            // It is not sent again and again, because the answer would be the same
            queue.drain()
            assertEquals(4, server.requests.size)
        }
    }

    @Test
    fun aServerWithAProblemGetsTheRecordingsLater() {
        for (status in listOf(401, 404, 500, 503)) {
            val dir = folder("1000_2000.mp4", "3000_4000.mp4")
            FakeServer { status to "{}" }.use { server ->
                UploadQueue(dir, ServerClient(server.config)).drain()
                assertEquals(1, server.requests.size)
                assertEquals(listOf("1000_2000.mp4", "3000_4000.mp4"), namesIn(dir))
            }
        }
    }

    @Test
    fun aRecordingFromAChangedClockGetsAPossibleEnd() {
        assertEquals("5000_65000.mp4", SegmentTimes(5_000, 60_000).fileName)
        assertEquals("5000_5001.mp4", SegmentTimes(5_000, 0).fileName)
        assertEquals(SegmentTimes(5_000, 60_000), SegmentTimes.of("5000_65000.mp4"))
        // Written by an older version after the clock was set back
        assertEquals(SegmentTimes(9_000_000, 60_000), SegmentTimes.of("9000000_5000.mp4"))
        for (name in listOf("recording.tmp", "x_y.mp4", "5000.mp4", "1_2_3.mp4")) assertNull(SegmentTimes.of(name))
    }
}
