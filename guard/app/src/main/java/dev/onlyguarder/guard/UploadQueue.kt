package dev.onlyguarder.guard

import java.io.File
import java.io.IOException
import java.util.concurrent.Executors

/** When a finished segment was recorded. Its file is named "<startMs>_<endMs>.mp4". */
data class SegmentTimes(val startMs: Long, val lengthMs: Long) {
    // The server refuses footage that ends before it starts
    val endMs: Long get() = startMs + lengthMs.coerceAtLeast(1)
    val fileName: String get() = "${startMs}_$endMs.mp4"

    companion object {
        private val NAME = Regex("(\\d{1,18})_(\\d{1,18})\\.mp4")
        private const val USUAL_LENGTH_MS = 60_000L

        /** Reads the name of a finished segment, or returns null for any other file. */
        fun of(fileName: String): SegmentTimes? {
            val (start, end) = NAME.matchEntire(fileName)?.destructured ?: return null
            val lengthMs = end.toLong() - start.toLong()
            // Older versions took the end from the clock, so it lies before the start when the clock was set back
            return SegmentTimes(start.toLong(), if (lengthMs > 0) lengthMs else USUAL_LENGTH_MS)
        }
    }
}

/**
 * Holds finished segments until the server accepts them.
 * The newest segment goes first so live footage arrives before the backlog, then the rest oldest first.
 */
class UploadQueue(private val dir: File, private val client: ServerClient) {
    private val worker = Executors.newSingleThreadExecutor()
    // The server refused these files themselves. They stay on the phone and are tried again after the next start
    private val refused = HashSet<String>()

    fun drainAsync() {
        worker.execute { drain() }
    }

    fun pendingCount(): Int = pending().size

    internal fun drain() {
        val files = pending().filter { it.name !in refused }
        if (files.isEmpty()) return
        val order = listOf(files.last()) + files.dropLast(1)
        for (file in order) {
            val times = SegmentTimes.of(file.name) ?: continue
            val result = try {
                client.uploadSegment(file, times.startMs, times.endMs)
            } catch (e: IOException) {
                UploadResult.TRY_LATER
            }
            when (result) {
                UploadResult.STORED -> file.delete()
                UploadResult.REFUSED -> refused.add(file.name)
                // The server has a problem or is unreachable, so the rest would fail too
                UploadResult.TRY_LATER -> return
            }
        }
    }

    private fun pending(): List<File> =
        dir.listFiles { f -> f.name.endsWith(".mp4") }
            ?.sortedBy { SegmentTimes.of(it.name)?.startMs ?: 0L }
            ?: emptyList()
}
