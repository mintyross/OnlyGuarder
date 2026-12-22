package dev.onlyguarder.guard

import java.io.File
import java.io.IOException
import java.util.TreeSet

/**
 * Keeps the highest-scoring frame of each motion event as a JPEG file until the server accepts it.
 * Files are named "<started_at_ms>.jpg" in [dir], so queued pictures survive an outage or a restart.
 * Only touched on the worker thread, apart from [shouldKeep] which is called on the analysis thread.
 */
class EventPictureQueue(private val dir: File, private val maxPending: Int = 100) {
    private val bestScores = HashMap<Long, Double>()
    private val pending = TreeSet<Long>()

    init {
        dir.mkdirs()
        val saved = dir.listFiles { file -> file.name.matches(Regex("\\d+\\.jpg")) }
            ?.mapNotNull { file -> file.name.removeSuffix(".jpg").toLongOrNull() }
            ?.sorted()
            ?: emptyList()
        for (startedAtMs in saved) pending.add(startedAtMs)
    }

    /** Returns true when [score] beats the best score seen so far for the event that started at [startedAtMs]. */
    @Synchronized fun shouldKeep(startedAtMs: Long, score: Double): Boolean {
        val best = bestScores[startedAtMs]
        if (best != null && score <= best) return false
        bestScores[startedAtMs] = score
        return true
    }

    /** Replaces the saved JPEG for [startedAtMs] with the frame that [shouldKeep] just accepted. */
    @Synchronized fun keep(startedAtMs: Long, jpeg: ByteArray) {
        val target = fileFor(startedAtMs)
        val temp = File(dir, "$startedAtMs.jpg.tmp")
        try {
            temp.writeBytes(jpeg)
            // Renaming replaces the previous peak frame in one step, so a crash never leaves a half-written picture
            if (!temp.renameTo(target)) {
                temp.delete()
                return
            }
        } catch (e: IOException) {
            temp.delete()
            return
        }
        pending.add(startedAtMs)
        bestScores.putIfAbsent(startedAtMs, 0.0)
        while (pending.size > maxPending) {
            remove(pending.first())
        }
    }

    /** The pending event start times, oldest first. */
    @Synchronized fun pendingStarts(): List<Long> = pending.toList()

    fun fileFor(startedAtMs: Long): File = File(dir, "$startedAtMs.jpg")

    /** Deletes the queued picture for one event after the server has accepted it. */
    @Synchronized fun remove(startedAtMs: Long) {
        pending.remove(startedAtMs)
        bestScores.remove(startedAtMs)
        fileFor(startedAtMs).delete()
    }

    /** Drops every queued picture, for example when the phone is removed from the server. */
    @Synchronized fun clear() {
        for (startedAtMs in pending.toList()) remove(startedAtMs)
        bestScores.clear()
    }
}
