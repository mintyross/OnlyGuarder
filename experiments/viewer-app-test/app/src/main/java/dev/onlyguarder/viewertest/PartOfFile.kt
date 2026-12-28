package dev.onlyguarder.viewertest

import java.io.FilterInputStream
import java.io.InputStream

/**
 * A part of a file for the web view. The web view takes every stream for the whole file: it asks for the size
 * and then skips to the start of the part. The server's answer already begins there, so that skip does nothing.
 */
class PartOfFile(part: InputStream, private val start: Long, private val fileSize: Long) : FilterInputStream(part) {
    private var skipped = 0L
    private var reading = false

    override fun available(): Int = if (reading) super.available() else fileSize.coerceAtMost(Int.MAX_VALUE.toLong()).toInt()

    override fun skip(count: Long): Long {
        if (reading || skipped >= start) return super.skip(count)
        return count.coerceIn(0, start - skipped).also { skipped += it }
    }

    override fun read(): Int {
        reading = true
        return super.read()
    }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
        reading = true
        return super.read(buffer, offset, length)
    }

    companion object {
        /** Reads a header such as "bytes 1000-1999/24781141". */
        fun of(body: InputStream, contentRange: String?): InputStream {
            val match = Regex("bytes (\\d+)-\\d+/(\\d+)").matchEntire(contentRange.orEmpty()) ?: return body
            return PartOfFile(body, match.groupValues[1].toLong(), match.groupValues[2].toLong())
        }
    }
}
