package dev.onlyguarder.viewer

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.DataInputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.net.ssl.SSLParameters
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/**
 * One WebSocket connection to the introducer (RFC 6455), with only what it needs: text messages, pings and
 * a close. Android has no WebSocket of its own. [encrypted] is false only for an introducer in a test.
 */
class IntroducerLine(host: String, path: String, appName: String, encrypted: Boolean = true) : Closeable {
    private val socket: Socket = Socket()
    private val stream: Socket
    private val input: DataInputStream
    private val random = SecureRandom()

    /** Why the introducer closed the connection, or 0 */
    @Volatile
    var closedWith = 0
        private set

    init {
        try {
            val name = host.substringBefore(':')
            val port = host.substringAfter(':', "443").toInt()
            socket.connect(InetSocketAddress(name, port), CONNECT_MS)
            socket.soTimeout = CONNECT_MS
            stream = if (encrypted) encrypt(name, port) else socket
            stream.soTimeout = CONNECT_MS
            input = DataInputStream(stream.getInputStream().buffered())
            greet(host, path, appName)
            stream.soTimeout = QUIET_MS
        } catch (error: Throwable) {
            socket.close()
            throw error
        }
    }

    private fun encrypt(name: String, port: Int): Socket {
        val secure = (SSLSocketFactory.getDefault() as SSLSocketFactory).createSocket(socket, name, port, true) as SSLSocket
        // Without this, Java accepts a valid certificate of any other name
        secure.sslParameters = secure.sslParameters.apply<SSLParameters> { endpointIdentificationAlgorithm = "HTTPS" }
        // Android 8 and 9 do not look at the limit of the socket below, and would wait for a silent server forever
        secure.soTimeout = CONNECT_MS
        secure.startHandshake()
        return secure
    }

    private fun greet(host: String, path: String, appName: String) {
        val key = Base64.getEncoder().encodeToString(ByteArray(16).also(random::nextBytes))
        val lines = listOf(
            "GET $path HTTP/1.1", "Host: $host", "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13",
            "Sec-WebSocket-Key: $key", "User-Agent: $appName", "", "",
        )
        stream.getOutputStream().run { write(lines.joinToString("\r\n").toByteArray()); flush() }
        val answer = generateSequence { readLine() }.takeWhile { it.isNotEmpty() }.take(100).toList()
        val status = answer.firstOrNull()?.split(' ')?.getOrNull(1)
        if (status != "101") throw IOException("the introducer answered $status")
        val expected = Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-1").digest("$key$ACCEPT".toByteArray()))
        val accepted = answer.firstOrNull { it.startsWith("Sec-WebSocket-Accept:", ignoreCase = true) }?.substringAfter(':')?.trim()
        if (accepted != expected) throw IOException("not a WebSocket")
    }

    private fun readLine(): String {
        val line = StringBuilder()
        while (line.length < 8_000) {
            val char = input.readUnsignedByte().toChar()
            if (char == '\n') return line.trimEnd('\r').toString()
            line.append(char)
        }
        throw IOException("the answer is too long")
    }

    fun send(message: JSONObject) = write(TEXT, message.toString().toByteArray())

    /** The next message, or null when the introducer has closed the connection. A dead connection is an exception. */
    fun next(): JSONObject? {
        val whole = ByteArrayOutputStream()
        while (true) {
            val first = waitForByte()
            val second = input.readUnsignedByte()
            val length = when (val short = second and 0x7f) {
                126 -> input.readUnsignedShort().toLong()
                127 -> input.readLong()
                else -> short.toLong()
            }
            // Only this side hides its messages behind a mask
            if (second and 0x80 != 0 || length < 0 || whole.size() + length > MAX_BYTES) throw IOException("a wrong message")
            val data = ByteArray(length.toInt()).also(input::readFully)
            when (first and 0x0f) {
                CONTINUED, TEXT -> {
                    whole.write(data)
                    if (first and 0x80 == 0) continue
                    val text = whole.toString("UTF-8")
                    whole.reset()
                    if (text != PONG_TEXT) return JSONObject(text)
                }
                CLOSE -> {
                    closedWith = if (data.size >= 2) (data[0].toInt() and 0xff shl 8) or (data[1].toInt() and 0xff) else 1005
                    runCatching { write(CLOSE, data.copyOf(minOf(2, data.size))) }
                    return null
                }
                PING -> write(PONG, data)
                PONG -> Unit
                else -> throw IOException("an unknown message")
            }
        }
    }

    /** Waits for the next message. After a quiet minute it asks whether the introducer is still there. */
    private fun waitForByte(): Int {
        try {
            return input.readUnsignedByte()
        } catch (_: SocketTimeoutException) {
            write(TEXT, PING_TEXT.toByteArray())
        }
        stream.soTimeout = CONNECT_MS
        return input.readUnsignedByte().also { stream.soTimeout = QUIET_MS }
    }

    @Synchronized
    private fun write(kind: Int, data: ByteArray) {
        val frame = ByteArrayOutputStream()
        frame.write(0x80 or kind)
        when {
            data.size < 126 -> frame.write(0x80 or data.size)
            data.size < 65_536 -> { frame.write(0x80 or 126); frame.write(data.size shr 8); frame.write(data.size and 0xff) }
            else -> throw IOException("too long")
        }
        val mask = ByteArray(4).also(random::nextBytes)
        frame.write(mask)
        frame.write(ByteArray(data.size) { (data[it].toInt() xor mask[it % 4].toInt()).toByte() })
        stream.getOutputStream().run { write(frame.toByteArray()); flush() }
    }

    /** Can be called from every thread, and ends a waiting [next] with an exception. */
    override fun close() = socket.close()

    private companion object {
        const val CONNECT_MS = 15_000
        const val QUIET_MS = 60_000
        const val MAX_BYTES = 64 * 1024
        const val ACCEPT = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        const val CONTINUED = 0
        const val TEXT = 1
        const val CLOSE = 8
        const val PING = 9
        const val PONG = 10
        // The introducer answers this text without waking its stored part, unlike a real ping of this side
        const val PING_TEXT = "ping"
        const val PONG_TEXT = "pong"
    }
}
