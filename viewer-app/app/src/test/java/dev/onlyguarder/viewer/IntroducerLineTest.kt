package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.DataInputStream
import java.io.IOException
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.CompletableFuture
import kotlin.concurrent.thread

/** A small server on this computer plays the introducer, byte by byte. */
class IntroducerLineTest {
    private val server = ServerSocket(0)
    private val greeting = CompletableFuture<List<String>>()

    @After
    fun close() = server.close()

    private fun connect(status: String = "101 Switching Protocols", accept: (String) -> String = { it }, talk: (Socket, DataInputStream) -> Unit = { _, _ -> }): IntroducerLine {
        thread(isDaemon = true) {
            runCatching {
                val socket = server.accept()
                val input = DataInputStream(socket.getInputStream())
                val lines = generateSequence { @Suppress("DEPRECATION") input.readLine() }.takeWhile { it.isNotEmpty() }.toList()
                greeting.complete(lines)
                val key = lines.first { it.startsWith("Sec-WebSocket-Key: ") }.substringAfter(": ")
                val answer = MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray())
                val accepted = accept(Base64.getEncoder().encodeToString(answer))
                socket.getOutputStream().write("HTTP/1.1 $status\r\nsec-websocket-accept: $accepted\r\n\r\n".toByteArray())
                talk(socket, input)
            }
        }
        return IntroducerLine("127.0.0.1:${server.localPort}", "/device?x=1", "Test/1", encrypted = false)
    }

    private fun Socket.say(vararg bytes: Int, text: String = "") =
        getOutputStream().write(bytes.map { it.toByte() }.toByteArray() + text.toByteArray())

    private fun DataInputStream.frame(): Pair<Int, String> {
        val kind = readUnsignedByte()
        val short = readUnsignedByte()
        assertTrue("hidden behind a mask", short and 0x80 != 0)
        val size = if (short and 0x7f == 126) readUnsignedShort() else short and 0x7f
        val mask = ByteArray(4).also(::readFully)
        val data = ByteArray(size).also(::readFully)
        return kind to String(ByteArray(size) { (data[it].toInt() xor mask[it % 4].toInt()).toByte() })
    }

    @Test
    fun readsMessagesInOneAndInSeveralPieces() {
        val long = JSONObject().put("type", "ä".repeat(3000)).toString()
        val size = long.toByteArray().size
        connect { socket, _ ->
            socket.say(0x81, 14, text = "{\"type\":\"one\"}")
            socket.say(0x01, 8, text = "{\"type\":")
            // A ping may come between two pieces
            socket.say(0x89, 2, text = "hi")
            socket.say(0x80, 6, text = "\"two\"}")
            socket.say(0x81, 4, text = "pong")
            socket.say(0x81, 126, size shr 8, size and 0xff, text = long)
        }.use { line ->
            assertEquals("one", line.next()!!.getString("type"))
            assertEquals("two", line.next()!!.getString("type"))
            assertEquals("ä".repeat(3000), line.next()!!.getString("type"))
        }
        assertEquals("GET /device?x=1 HTTP/1.1", greeting.get().first())
        assertTrue("User-Agent: Test/1" in greeting.get())
    }

    @Test
    fun sendsHiddenMessagesAndAnswersPingAndClose() {
        val heard = CompletableFuture<List<Pair<Int, String>>>()
        connect { socket, input ->
            val messages = listOf(input.frame(), input.frame())
            socket.say(0x89, 2, text = "hi")
            val pong = input.frame()
            socket.say(0x88, 9, 4004 shr 8, 4004 and 0xff, text = "removed")
            heard.complete(messages + pong + input.frame())
        }.use { line ->
            line.send(JSONObject().put("a", 1))
            line.send(JSONObject().put("b", "x".repeat(500)))
            assertNull(line.next())
            assertEquals(4004, line.closedWith)
        }
        val (first, second, pong, close) = heard.get()
        assertEquals(0x81 to "{\"a\":1}", first)
        assertEquals(0x81 to "{\"b\":\"${"x".repeat(500)}\"}", second)
        assertEquals(0x8a to "hi", pong)
        assertEquals(0x88, close.first)
    }

    @Test
    fun refusesOtherServersAndDamagedMessages() {
        assertThrows(IOException::class.java) { connect(status = "429 Too Many Requests") }
        assertThrows(IOException::class.java) { connect(accept = { "wrong" }) }
        // A masked message, one that is too long, and an end in the middle
        val damaged = listOf(intArrayOf(0x81, 0x82, 0, 0, 0, 0, 1, 1), intArrayOf(0x81, 127, 0, 0, 0, 1, 0, 0, 0, 0), intArrayOf(0x81, 20, 1))
        for (bytes in damaged) connect { socket, _ -> socket.say(*bytes); socket.shutdownOutput() }.use { line ->
            assertThrows(IOException::class.java) { line.next() }
        }
    }
}
