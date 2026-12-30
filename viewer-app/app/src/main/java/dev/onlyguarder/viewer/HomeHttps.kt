package dev.onlyguarder.viewer

import java.io.BufferedInputStream
import java.io.Closeable
import java.io.IOException
import java.io.InputStream

/**
 * HTTPS through a line from outside, with only what the home server needs. [open] begins a new stream. Streams are used
 * again, because the encryption of a new one costs several trips to the home and back.
 */
class HomeHttps(knownKey: String, private val open: () -> Tunnel.Stream) : Closeable {
    private class Way(val stream: SecureStream) {
        val input = BufferedInputStream(stream.input, 32_768)
        var usedAt = 0L
        var isUsedAgain = false
    }

    private val context = SecureStream.contextFor(knownKey)
    private val lock = Object()
    private val idle = ArrayDeque<Way>()
    private val all = HashSet<Way>()
    private var beginning = 0
    private var isClosed = false

    /** The body of the answer must be read to its end or closed. */
    fun exchange(method: String, path: String, headers: Map<String, String>, body: ByteArray?, timeoutMs: Long): Answer {
        require((path + headers.values.joinToString("")).none { it < ' ' || it > '~' }) { "a sign that does not belong in a request" }
        while (true) {
            val way = nextWay(timeoutMs)
            var hasAnswered = false
            try {
                way.stream.timeoutMs = timeoutMs
                val lines = listOf("$method $path HTTP/1.1", "Host: home") + headers.map { "${it.key}: ${it.value}" } +
                    (if (body != null || method != "GET") listOf("Content-Length: ${body?.size ?: 0}") else emptyList()) + listOf("", "")
                way.stream.output.write(lines.joinToString("\r\n").toByteArray(Charsets.ISO_8859_1) + (body ?: ByteArray(0)))
                way.input.mark(1)
                if (way.input.read() < 0) throw IOException("home ended the connection")
                way.input.reset()
                hasAnswered = true
                return read(way)
            } catch (error: Throwable) {
                drop(way)
                // Home may have closed an unused stream at the same moment. Only a question may be asked twice
                val mayRepeat = error is IOException && way.isUsedAgain && !hasAnswered && method == "GET"
                if (!mayRepeat || synchronized(lock) { isClosed }) throw error
            }
        }
    }

    private fun nextWay(timeoutMs: Long): Way {
        synchronized(lock) {
            val until = System.nanoTime() + SLOT_WAIT_MS * 1_000_000
            while (true) {
                if (isClosed) throw IOException("the line has ended")
                while (true) {
                    val way = idle.removeLastOrNull() ?: break
                    if (System.nanoTime() - way.usedAt < IDLE_MS * 1_000_000) return way.apply { isUsedAgain = true }
                    all.remove(way)
                    way.stream.close()
                }
                if (all.size + beginning < MOST) break
                val left = (until - System.nanoTime()) / 1_000_000
                if (left <= 0) throw IOException("too many requests at once")
                lock.wait(left)
            }
            beginning++
        }
        var stream: SecureStream? = null
        try {
            stream = SecureStream(open(), SecureStream.engineOf(context))
            stream.timeoutMs = minOf(timeoutMs, BEGIN_MS)
            stream.begin()
            return Way(stream).also { way ->
                synchronized(lock) {
                    if (isClosed) throw IOException("the line has ended")
                    all.add(way)
                }
            }
        } catch (error: Throwable) {
            stream?.close()
            throw error
        } finally {
            synchronized(lock) { beginning--; lock.notifyAll() }
        }
    }

    private fun drop(way: Way) {
        way.stream.close()
        synchronized(lock) { all.remove(way); lock.notifyAll() }
    }

    private fun giveBack(way: Way) = synchronized(lock) {
        way.usedAt = System.nanoTime()
        if (isClosed) way.stream.close() else idle.addLast(way)
        lock.notifyAll()
    }

    private fun line(input: InputStream): String {
        val line = StringBuilder()
        while (line.length < MOST_LINE) {
            when (val byte = input.read()) {
                -1 -> throw IOException("the answer ended too early")
                10 -> return line.trimEnd('\r').toString()
                else -> line.append(byte.toChar())
            }
        }
        throw IOException("the answer is not understood")
    }

    private fun read(way: Way): Answer {
        val first = line(way.input).split(' ', limit = 3)
        val status = first.getOrNull(1)?.toIntOrNull()
        if (!first[0].startsWith("HTTP/1.") || status == null || status !in 200..599) throw IOException("the answer is not understood")
        val headers = LinkedHashMap<String, MutableList<String>>()
        var count = 0
        while (true) {
            val line = line(way.input).ifEmpty { null } ?: break
            if (++count > MOST_HEADERS || ':' !in line) throw IOException("the answer is not understood")
            headers.getOrPut(line.substringBefore(':').trim().lowercase()) { ArrayList() }.add(line.substringAfter(':').trim())
        }
        fun header(name: String) = headers[name]?.firstOrNull()?.lowercase()
        val isKept = header("connection") != "close"
        val length = header("content-length")
        val body = when {
            status == 204 || status == 304 -> Body(way, isKept, 0)
            header("transfer-encoding") == "chunked" -> Body(way, isKept, null)
            length != null -> Body(way, isKept, length.toLongOrNull()?.takeIf { it >= 0 } ?: throw IOException("the answer is not understood"))
            // Without a length, nobody could say whether the answer is complete
            else -> throw IOException("the answer has no length")
        }
        return Answer(status, first.getOrNull(2)?.ifBlank { null } ?: "Answer", headers, body)
    }

    /** With [length], the plain body. Without it, home sends parts that each begin with their own length. */
    private inner class Body(private val way: Way, private val isKept: Boolean, length: Long?) : InputStream() {
        private val inParts = length == null
        private var left = length ?: 0
        private var isFirst = true

        @Volatile
        private var isDone = false

        init {
            if (length == 0L) finish()
        }

        private fun finish() {
            isDone = true
            if (isKept) giveBack(way) else drop(way)
        }

        private fun nextPart() {
            if (!isFirst && line(way.input).isNotEmpty()) throw IOException("the answer is not understood")
            isFirst = false
            val size = line(way.input).substringBefore(';').trim()
            left = size.takeIf { it.length in 1..12 }?.toLongOrNull(16)?.takeIf { it >= 0 } ?: throw IOException("the answer is not understood")
            if (left > 0) return
            var count = 0
            while (line(way.input).isNotEmpty()) if (++count > MOST_HEADERS) throw IOException("the answer is not understood")
            finish()
        }

        override fun read(): Int = ByteArray(1).let { if (read(it, 0, 1) < 0) -1 else it[0].toInt() and 255 }

        @Synchronized
        override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
            if (isDone) return -1
            if (length == 0) return 0
            try {
                if (left == 0L) nextPart()
                if (isDone) return -1
                val count = way.input.read(buffer, offset, minOf(length.toLong(), left).toInt())
                // An answer that breaks off must never look complete
                if (count < 0) throw IOException("the answer ended too early")
                left -= count
                if (left == 0L && !inParts) finish()
                return count
            } catch (error: Throwable) {
                close()
                throw error
            }
        }

        override fun available(): Int = if (isDone) 0 else minOf(left, way.input.available().toLong()).toInt()

        /** Before the end, this tells home to stop. A short rest that is already here costs less than a new stream. */
        override fun close() {
            if (isDone) return
            if (!inParts && left <= way.input.available()) {
                runCatching { while (left > 0) left -= way.input.skip(left).also { if (it <= 0) throw IOException("nothing left") } }
                    .onSuccess { return finish() }
            }
            isDone = true
            drop(way)
        }
    }

    override fun close() {
        val open = synchronized(lock) {
            isClosed = true
            lock.notifyAll()
            idle.clear()
            all.toList().also { all.clear() }
        }
        for (way in open) way.stream.close()
    }

    private companion object {
        // Home allows 32
        const val MOST = 16
        const val SLOT_WAIT_MS = 20_000L
        const val BEGIN_MS = 20_000L
        // Home keeps an unused stream for 60 seconds
        const val IDLE_MS = 40_000L
        const val MOST_LINE = 16_000
        const val MOST_HEADERS = 100
    }
}
