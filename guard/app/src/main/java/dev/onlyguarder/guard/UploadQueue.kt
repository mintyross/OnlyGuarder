package dev.onlyguarder.guard

import java.io.File
import java.io.IOException
import java.util.concurrent.Executors

/**
 * Holds finished segments until the server accepts them.
 * The newest segment goes first so live footage arrives before the backlog, then the rest oldest first.
 * File names are "<startMs>_<endMs>.mp4".
 */
class UploadQueue(private val dir: File, private val client: ServerClient) {
    private val worker = Executors.newSingleThreadExecutor()

    fun drainAsync() {
        worker.execute { drain() }
    }

    fun pendingCount(): Int = pending().size

    private fun drain() {
        val files = pending()
        if (files.isEmpty()) return
        val order = listOf(files.last()) + files.dropLast(1)
        for (file in order) {
            val (startMs, endMs) = parseTimes(file) ?: continue
            val accepted = try {
                client.uploadSegment(file, startMs, endMs)
            } catch (e: IOException) {
                false
            }
            // Stop at the first failure. The server is unreachable, so the rest would fail too.
            if (!accepted) return
            file.delete()
        }
    }

    private fun pending(): List<File> =
        dir.listFiles { f -> f.name.endsWith(".mp4") }
            ?.sortedBy { parseTimes(it)?.first ?: 0L }
            ?: emptyList()

    private fun parseTimes(file: File): Pair<Long, Long>? {
        val parts = file.nameWithoutExtension.split('_')
        if (parts.size != 2) return null
        val start = parts[0].toLongOrNull() ?: return null
        val end = parts[1].toLongOrNull() ?: return null
        return start to end
    }
}
