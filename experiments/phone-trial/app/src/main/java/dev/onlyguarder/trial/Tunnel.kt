package dev.onlyguarder.trial

import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/**
 * Many streams over a few connections. Every message begins with its kind, the stream and its number in that stream,
 * so the pieces can take any connection and are put in order here. home.py holds the other end.
 */
class Tunnel(private val put: (ByteArray) -> Unit) {
    private val streams = ConcurrentHashMap<Int, Stream>()
    private val last = AtomicInteger()

    fun open(): Socket = last.incrementAndGet().let { id -> Stream(id).also { streams[id] = it } }

    fun take(message: ByteArray) {
        val head = ByteBuffer.wrap(message)
        val kind = head.get().toInt()
        val stream = streams[head.getInt()] ?: return
        stream.take(head.getInt(), if (kind == CLOSE) null else message.copyOfRange(HEAD, message.size))
    }

    private fun send(kind: Int, stream: Int, number: Int, data: ByteArray = ByteArray(0)) =
        put(ByteBuffer.allocate(HEAD + data.size).put(kind.toByte()).putInt(stream).putInt(number).put(data).array())

    /** Looks like a connection to the server, so Android's own TLS can run over it. */
    private inner class Stream(private val id: Int) : Socket() {
        private val lock = Object()
        private val early = HashMap<Int, ByteArray?>()
        private val ready = ArrayDeque<ByteArray>()
        private var next = 0
        private var at = 0
        private var used = 0
        private var sent = 0
        private var ended = false
        private var shut = false

        /** A piece from home, or null for the end */
        fun take(number: Int, data: ByteArray?) = synchronized(lock) {
            early[number] = data
            while (early.containsKey(next)) {
                val piece = early.remove(next++)
                if (piece == null) ended = true else ready.add(piece)
            }
            lock.notifyAll()
        }

        private val input = object : InputStream() {
            override fun read(): Int = ByteArray(1).let { if (read(it, 0, 1) < 0) -1 else it[0].toInt() and 255 }

            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                var allow = 0
                val count = synchronized(lock) {
                    // A piece that came too early wakes this up too, so the time is counted from the start
                    val until = System.nanoTime() + READ_TIMEOUT_MS * 1_000_000
                    while (ready.isEmpty() && !ended && !shut) {
                        val left = (until - System.nanoTime()) / 1_000_000
                        if (left <= 0) throw IOException("home is silent")
                        lock.wait(left)
                    }
                    if (shut) throw IOException("closed")
                    val piece = ready.firstOrNull() ?: return -1
                    val count = minOf(length, piece.size - at)
                    piece.copyInto(buffer, offset, at, at + count)
                    at += count
                    if (at == piece.size) { ready.removeFirst(); at = 0 }
                    used += count
                    if (used >= ALLOW_AGAIN) { allow = used; used = 0 }
                    count
                }
                // Home sends only as much as was allowed, so a paused video does not fill the memory
                if (allow > 0) send(ALLOW, id, 0, ByteBuffer.allocate(4).putInt(allow).array())
                return count
            }

            override fun available(): Int = synchronized(lock) { ready.sumOf { it.size } - at }
        }

        private val output = object : OutputStream() {
            override fun write(byte: Int) = write(byteArrayOf(byte.toByte()), 0, 1)

            override fun write(buffer: ByteArray, offset: Int, length: Int) {
                for (from in offset until offset + length step PIECE)
                    send(DATA, id, sent++, buffer.copyOfRange(from, minOf(from + PIECE, offset + length)))
            }
        }

        override fun getInputStream(): InputStream = input
        override fun getOutputStream(): OutputStream = output
        override fun isConnected() = true
        override fun isBound() = true
        override fun isClosed() = shut
        override fun getInetAddress(): InetAddress = InetAddress.getByAddress("home", byteArrayOf(0, 0, 0, 0))
        override fun getPort() = 443
        override fun setSoTimeout(timeout: Int) {}
        override fun getSoTimeout() = 0
        override fun setTcpNoDelay(on: Boolean) {}

        override fun close() {
            synchronized(lock) {
                if (shut) return
                shut = true
                ready.clear()
                lock.notifyAll()
            }
            streams.remove(id)
            // At once, also when pieces are still on their way, so that a jump does not wait for them
            send(CLOSE, id, 0)
        }
    }

    private companion object {
        const val DATA = 0
        const val CLOSE = 1
        const val ALLOW = 2
        const val HEAD = 9
        const val PIECE = 16_000
        const val ALLOW_AGAIN = 100_000
        const val READ_TIMEOUT_MS = 20_000L
    }
}
