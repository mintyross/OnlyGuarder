package dev.onlyguarder.guard

import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.util.Log
import java.io.File
import java.nio.ByteBuffer

/** Copies the part of several recordings between two times into one MP4, without re-encoding. */
object ClipCutter {
    private const val TAG = "ClipCutter"

    // One video key frame at the highest resolution fits well inside this
    private const val BUFFER_BYTES = 4 shl 20

    /**
     * Writes the clip from [fromMs] to [toMs] into [out]. Returns the real start and end of the clip in
     * epoch milliseconds, or null when there is no video to write.
     * Video can only start at a key frame, so the clip starts at the key frame before [fromMs].
     * That can be a little earlier than asked, depending on how often the phone writes key frames.
     */
    fun cut(segments: List<BufferedSegment>, fromMs: Long, toMs: Long, out: File): Pair<Long, Long>? {
        val ordered = segments.sortedBy { it.startMs }
        if (ordered.isEmpty()) return null

        val muxer = try {
            MediaMuxer(out.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        } catch (e: Exception) {
            Log.w(TAG, "Could not open the clip file", e)
            return null
        }

        var videoTrack = -1
        var audioTrack = -1
        val probe = MediaExtractor()
        try {
            probe.setDataSource(ordered.first().path)
            for (i in 0 until probe.trackCount) {
                val format = probe.getTrackFormat(i)
                val mime = format.getString(MediaFormat.KEY_MIME) ?: continue
                if (mime.startsWith("video/") && videoTrack < 0) {
                    videoTrack = muxer.addTrack(format)
                } else if (mime.startsWith("audio/") && audioTrack < 0) {
                    audioTrack = muxer.addTrack(format)
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Could not read the first recording", e)
        } finally {
            probe.release()
        }
        if (videoTrack < 0) {
            muxer.release()
            out.delete()
            return null
        }

        muxer.start()
        var originUs = -1L
        var lastAbsoluteUs = 0L
        val info = MediaCodec.BufferInfo()
        val buffer = ByteBuffer.allocate(BUFFER_BYTES)
        try {
            for (segment in ordered) {
                if (!ClipPlanner.overlaps(segment, fromMs, toMs)) continue
                val extractor = MediaExtractor()
                try {
                    extractor.setDataSource(segment.path)
                    val targets = HashMap<Int, Int>()
                    for (i in 0 until extractor.trackCount) {
                        val mime = extractor.getTrackFormat(i).getString(MediaFormat.KEY_MIME) ?: continue
                        val target = when {
                            mime.startsWith("video/") -> videoTrack
                            mime.startsWith("audio/") -> audioTrack
                            else -> -1
                        }
                        if (target >= 0) {
                            targets[i] = target
                            extractor.selectTrack(i)
                        }
                    }
                    val seekUs = maxOf(0L, fromMs - segment.startMs) * 1000
                    extractor.seekTo(seekUs, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)

                    while (true) {
                        buffer.clear()
                        val size = extractor.readSampleData(buffer, 0)
                        if (size < 0) break
                        val target = targets[extractor.sampleTrackIndex]
                        val absoluteUs = segment.startMs * 1000 + extractor.sampleTime
                        if (absoluteUs >= toMs * 1000) break
                        if (target == null) {
                            extractor.advance()
                            continue
                        }
                        if (originUs < 0) originUs = absoluteUs
                        val ptsUs = maxOf(0L, absoluteUs - originUs)
                        val keyFrame = extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0
                        info.set(0, size, ptsUs, if (keyFrame) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0)
                        muxer.writeSampleData(target, buffer, info)
                        lastAbsoluteUs = maxOf(lastAbsoluteUs, absoluteUs)
                        extractor.advance()
                    }
                } finally {
                    extractor.release()
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Clip was cut short", e)
        } finally {
            try {
                muxer.stop()
            } catch (e: IllegalStateException) {
                Log.w(TAG, "Clip had no data to finish")
            }
            muxer.release()
        }

        if (originUs < 0) {
            out.delete()
            return null
        }
        return Pair(originUs / 1000, lastAbsoluteUs / 1000)
    }
}
