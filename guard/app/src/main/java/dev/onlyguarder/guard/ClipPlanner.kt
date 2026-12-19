package dev.onlyguarder.guard

/** A finished one-minute recording kept on the phone until the clips that need it are cut. */
data class BufferedSegment(val path: String, val startMs: Long, val endMs: Long)

/**
 * A motion event that becomes a clip. It opens when the motion starts and closes when the motion stops.
 * [startMs] can move forward when a long motion is cut in parts.
 */
class ClipJob(var startMs: Long) {
    var endMs: Long? = null
}

/** Decides which buffered recordings a clip needs, when a clip is ready, and which recordings can be deleted. */
object ClipPlanner {
    // A clip begins and ends this long around the motion
    const val PAD_MS = 1_000L

    // A motion that runs longer is cut in parts, so the phone does not keep hours of recordings
    const val MAX_CLIP_MS = 300_000L

    fun clipStart(job: ClipJob): Long = job.startMs - PAD_MS

    /** A closed job is ready when the recordings reach one second past its end, or when recording has stopped. */
    fun isReady(job: ClipJob, latestEndMs: Long?, stopping: Boolean): Boolean {
        val end = job.endMs ?: return false
        if (stopping) return true
        return latestEndMs != null && latestEndMs >= end + PAD_MS
    }

    /** An open job that has run longer than [MAX_CLIP_MS] is cut up to the latest recording. */
    fun needsSplit(job: ClipJob, latestEndMs: Long?): Boolean =
        job.endMs == null && latestEndMs != null && latestEndMs - job.startMs > MAX_CLIP_MS

    fun overlaps(segment: BufferedSegment, fromMs: Long, toMs: Long): Boolean =
        segment.startMs < toMs && segment.endMs > fromMs

    /**
     * Returns the recordings that no job needs. The newest recording is always kept,
     * because the start of a motion that is still being detected can be in it.
     */
    fun segmentsToDelete(segments: List<BufferedSegment>, jobs: List<ClipJob>): List<BufferedSegment> {
        val newest = segments.maxByOrNull { it.endMs }
        return segments.filter { segment ->
            segment != newest && jobs.none { job ->
                overlaps(segment, clipStart(job), job.endMs ?: Long.MAX_VALUE)
            }
        }
    }
}
