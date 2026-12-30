package dev.onlyguarder.viewer

import java.io.Closeable
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.SocketTimeoutException
import java.nio.ByteBuffer
import java.util.ArrayDeque
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/**
 * Many streams over a few direct connections. server/line/service.py describes the messages and holds the other end. The
 * pieces of a stream can take any connection and are put in order here. [put] sends one message and must not wait.
 * [answered] gets the answer for one more connection, or null when home could not make it.
 */
class Tunnel(private val put: (ByteArray) -> Unit, private val answered: (Int, String?) -> Unit = { _, _ -> }) {
    private val streams = ConcurrentHashMap<Int, Stream>()
    private val last = AtomicInteger()

    @Volatile
    private var hasEnded = false

    fun open(): Stream {
        val stream = Stream(last.incrementAndGet())
        streams[stream.id] = stream
        // Looked at after it is in the list, so that an end at the same moment cannot miss it
        if (hasEnded) {
            stream.breakOff()
            throw IOException("the line has ended")
        }
        return stream
    }

    /** Asks home for one more connection. The first one brings the others. */
    fun offer(number: Int, sdp: String) = send(OFFER, number, 0, sdp.toByteArray())

    /** A message from home, on any thread. */
    fun take(message: ByteArray) {
        if (message.size < HEAD) return
        val head = ByteBuffer.wrap(message)
        val kind = head.get().toInt()
        val id = head.getInt()
        val number = head.getInt()
        val data = message.copyOfRange(HEAD, message.size)
        when (kind) {
            DATA -> streams[id]?.take(number, data)
            CLOSE -> streams[id]?.take(number, null)
            ANSWER -> answered(id, String(data).ifEmpty { null })
        }
    }

    /** The connections are gone. Pieces are missing for good, so every open stream breaks off. */
    fun end() {
        hasEnded = true
        for (stream in streams.values.toList()) stream.breakOff()
    }

    private fun send(kind: Int, id: Int, number: Int, data: ByteArray = ByteArray(0)) {
        if (!hasEnded) put(ByteBuffer.allocate(HEAD + data.size).put(kind.toByte()).putInt(id).putInt(number).put(data).array())
    }

    /** For one reader and one writer. [close] works from every thread. */
    inner class Stream internal constructor(internal val id: Int) : Closeable {
        private val lock = Object()
        private val early = HashMap<Int, ByteArray?>()
        private val ready = ArrayDeque<ByteArray>()
        private var next = 0
        private var at = 0
        private var waiting = 0
        private var used = 0
        private var sent = 0
        private var hasEnded = false
        private var isBroken = false
        private var isShut = false

        /** How long a read waits for the next piece */
        @Volatile
        var timeoutMs = 20_000L

        /** A piece from home, or null for the end, which has a number too. */
        internal fun take(number: Int, data: ByteArray?) = synchronized(lock) {
            if (isShut || hasEnded) return
            when {
                number >= next -> {
                    if (number !in early) waiting += data?.size ?: 0
                    early.putIfAbsent(number, data)
                }
                // Home has given up this stream in the middle
                data == null -> isBroken = true
            }
            while (early.containsKey(next)) {
                val piece = early.remove(next++)
                if (piece == null) hasEnded = true else if (piece.isNotEmpty()) ready.add(piece)
            }
            // Home may send only what was allowed. More would fill the memory of the phone
            if (waiting > MOST_WAITING || early.size > MOST_EARLY) isBroken = true
            lock.notifyAll()
        }

        internal fun breakOff() = synchronized(lock) {
            isBroken = true
            lock.notifyAll()
        }

        val input = object : InputStream() {
            override fun read(): Int = ByteArray(1).let { if (read(it, 0, 1) < 0) -1 else it[0].toInt() and 255 }

            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                if (length == 0) return 0
                var allow = 0
                val count = synchronized(lock) {
                    // A piece that came too early wakes this up too, so the time is counted from the start
                    val until = System.nanoTime() + timeoutMs * 1_000_000
                    while (ready.isEmpty() && !hasEnded && !isShut && !isBroken) {
                        val left = (until - System.nanoTime()) / 1_000_000
                        if (left <= 0) throw SocketTimeoutException("home is silent")
                        lock.wait(left)
                    }
                    if (isShut) throw IOException("closed")
                    if (ready.isEmpty()) {
                        if (hasEnded) return -1
                        throw IOException("the line broke off")
                    }
                    val piece = ready.first
                    val count = minOf(length, piece.size - at)
                    piece.copyInto(buffer, offset, at, at + count)
                    at += count
                    if (at == piece.size) { ready.removeFirst(); at = 0 }
                    waiting -= count
                    used += count
                    if (used >= ALLOW_AGAIN) { allow = used; used = 0 }
                    count
                }
                // Home sends only as much as was allowed, so a paused video does not fill the memory
                if (allow > 0) send(ALLOW, id, 0, ByteBuffer.allocate(4).putInt(allow).array())
                return count
            }

            override fun available(): Int = synchronized(lock) { ready.sumOf { it.size } - at }

            override fun close() = this@Stream.close()
        }

        val output = object : OutputStream() {
            override fun write(byte: Int) = write(byteArrayOf(byte.toByte()), 0, 1)

            override fun write(buffer: ByteArray, offset: Int, length: Int) {
                for (from in offset until offset + length step PIECE) {
                    synchronized(lock) { if (isShut || isBroken || hasEnded) throw IOException("closed") }
                    send(DATA, id, sent++, buffer.copyOfRange(from, minOf(from + PIECE, offset + length)))
                }
            }

            override fun close() = this@Stream.close()
        }

        override fun close() {
            val mustTell = synchronized(lock) {
                if (isShut) return
                isShut = true
                early.clear()
                ready.clear()
                lock.notifyAll()
                !hasEnded
            }
            streams.remove(id)
            // At once, also when pieces are still on their way, so that a jump does not wait for them
            if (mustTell) send(CLOSE, id, 0)
        }
    }

    companion object {
        const val DATA = 0
        const val CLOSE = 1
        const val ALLOW = 2
        const val OFFER = 3
        const val ANSWER = 4
        const val HEAD = 9
        const val PIECE = 16_000
        const val ALLOW_AGAIN = 100_000
        // Home sends at most 1 MB ahead and one piece more. The rest is room
        private const val MOST_WAITING = 1_500_000
        private const val MOST_EARLY = 10_000
    }
}
