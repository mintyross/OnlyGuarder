package dev.onlyguarder.viewer

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** A small server on this computer plays the introducer, and keeps every connection it gets. */
class HomeConnectionTest {
    private val server = ServerSocket(0)
    private val accepted = LinkedBlockingQueue<Socket>()
    private val said = LinkedBlockingQueue<String>()
    private val times = LinkedBlockingQueue<Long>()

    init {
        thread(isDaemon = true) {
            runCatching {
                while (true) {
                    val socket = server.accept()
                    val lines = generateSequence { readLine(socket) }.takeWhile { it.isNotEmpty() }.toList()
                    val key = lines.first { it.startsWith("Sec-WebSocket-Key: ") }.substringAfter(": ")
                    val answer = MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray())
                    val accept = Base64.getEncoder().encodeToString(answer)
                    socket.getOutputStream().write("HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: $accept\r\n\r\n".toByteArray())
                    accepted.add(socket)
                }
            }
        }
    }

    @After
    fun close() = server.close()

    private fun readLine(socket: Socket): String {
        val line = StringBuilder()
        while (true) {
            val char = socket.getInputStream().read()
            if (char < 0 || char == '\n'.code) return line.trimEnd('\r').toString()
            line.append(char.toChar())
        }
    }

    private fun connect() = IntroducerLine("127.0.0.1:${server.localPort}", "/device", "Test/1", encrypted = false)

    private fun HomeConnection.begin(connect: (Long) -> IntroducerLine = { time -> times.add(time); connect() }) =
        thread(isDaemon = true) { run(connect) }

    private fun <T> LinkedBlockingQueue<T>.next(): T = poll(5, TimeUnit.SECONDS) ?: throw AssertionError("nothing came")

    private fun Thread.hasEnded(): Boolean {
        join(5_000)
        return !isAlive
    }

    private fun Socket.say(text: String) = getOutputStream().run { write(byteArrayOf(0x81.toByte(), text.length.toByte()) + text.toByteArray()) }

    private fun Socket.isClosedByApp(): Boolean {
        soTimeout = 5_000
        return runCatching { getInputStream().read() < 0 }.getOrElse { it !is java.net.SocketTimeoutException }
    }

    private fun Socket.isOpen(): Boolean {
        soTimeout = 300
        return runCatching { getInputStream().read() }.exceptionOrNull() is java.net.SocketTimeoutException
    }

    @Test
    fun aConnectionThatWasLeftWhileItWasMadeDoesNotTouchTheNextOne() {
        val isConnecting = CountDownLatch(1)
        val mayGoOn = CountDownLatch(1)
        val oldSaid = LinkedBlockingQueue<String>()
        val old = HomeConnection { oldSaid.add(it) }
        val oldThread = old.begin { isConnecting.countDown(); mayGoOn.await(); connect() }
        assertTrue(isConnecting.await(5, TimeUnit.SECONDS))
        old.stop()

        val new = HomeConnection { said.add(it) }
        val newThread = new.begin()
        val newSocket = accepted.next()
        newSocket.say(CONNECTED)
        assertEquals("Paired and connected to your home.", said.next())

        mayGoOn.countDown()
        assertTrue("the old one is closed", accepted.next().isClosedByApp())
        assertTrue(oldThread.hasEnded())
        assertNull(oldSaid.poll())
        assertTrue("the new one stays open", newSocket.isOpen())
        newSocket.say("{\"type\":\"home\",\"silent\":true,\"since\":null}")
        assertEquals("Your home is silent.", said.next())
        new.stop()
        assertTrue(newSocket.isClosedByApp())
        assertTrue(newThread.hasEnded())
    }

    @Test
    fun stopEndsAPauseAndNothingIsSaidAfterIt() {
        val connection = HomeConnection { said.add(it) }
        val running = connection.begin { throw IOException("no internet") }
        assertEquals(NO_CONNECTION, said.next())
        connection.stop()
        connection.say("late")
        running.join(1_000)
        assertTrue(!running.isAlive)
        assertNull(said.poll())
    }

    @Test
    fun aNetworkThatComesDuringATryIsUsedAtOnce() {
        val tries = LinkedBlockingQueue<Int>()
        val connection = HomeConnection { said.add(it) }
        var count = 0
        val running = connection.begin {
            tries.add(++count)
            if (count == 1) connection.networkChanged()
            throw IOException("the old network is gone")
        }
        assertEquals(1, tries.next())
        // The first pause would take two seconds
        assertEquals(2, tries.poll(1, TimeUnit.SECONDS))
        assertNull(tries.poll(1, TimeUnit.SECONDS))
        connection.networkChanged()
        assertEquals(3, tries.poll(500, TimeUnit.MILLISECONDS))
        connection.stop()
        assertTrue(running.hasEnded())
    }

    @Test
    fun aWrongClockAndAUsedTimeAreCorrected() {
        val connection = HomeConnection { said.add(it) }
        val running = connection.begin()
        val hour = 3_600_000L
        val now = System.currentTimeMillis()
        accepted.next().run { say("{\"type\":\"refused\",\"error\":\"time\",\"now\":${now + hour}}"); close() }
        times.next()
        assertTrue(times.next() >= now + hour)
        accepted.next().run { say("{\"type\":\"refused\",\"error\":\"used\",\"newer_than\":${now + 2 * hour}}"); close() }
        assertEquals(now + 2 * hour + 1, times.next())
        accepted.next().say(CONNECTED)
        assertEquals("Paired and connected to your home.", said.next())
        connection.stop()
        assertTrue(running.hasEnded())
    }

    @Test
    fun aRemovedPhoneStopsTrying() {
        val ways = listOf<(Socket) -> Unit>(
            { it.say("{\"type\":\"refused\",\"error\":\"unknown\"}") },
            { it.getOutputStream().write(byteArrayOf(0x88.toByte(), 2, (4004 shr 8).toByte(), (4004 and 0xff).toByte())) },
        )
        for (way in ways) {
            val running = HomeConnection { said.add(it) }.begin()
            way(accepted.next())
            assertEquals(HomeConnection.REMOVED, said.next())
            assertTrue(running.hasEnded())
        }
    }

    @Test
    fun messagesGoThroughInBothDirectionsAndAnEndIsTold() {
        val heard = LinkedBlockingQueue<String>()
        val connection = HomeConnection({ heard.add(it.getString("type")) }) { said.add(it) }
        assertTrue(!connection.send("too early"))
        val running = connection.begin()
        val socket = accepted.next()
        socket.say(CONNECTED)
        assertEquals("home", heard.next())
        socket.say("{\"type\":\"from_home\",\"data\":\"x\"}")
        socket.say("{\"type\":\"home_missing\"}")
        assertEquals(listOf("from_home", "home_missing"), listOf(heard.next(), heard.next()))

        assertTrue(connection.send("shown"))
        val frame = socket.getInputStream().run {
            soTimeoutOf(socket)
            read()
            val size = read() and 0x7f
            val mask = ByteArray(4) { read().toByte() }
            String(ByteArray(size) { (read() xor mask[it % 4].toInt()).toByte() })
        }
        assertEquals("to_home shown", org.json.JSONObject(frame).run { "${getString("type")} ${getString("data")}" })

        socket.close()
        assertEquals("lost", heard.next())
        assertTrue(!connection.send("too late"))
        connection.stop()
        assertTrue(running.hasEnded())
        assertNull(heard.poll())
    }

    private fun soTimeoutOf(socket: Socket) {
        socket.soTimeout = 5_000
    }

    private companion object {
        const val CONNECTED = "{\"type\":\"home\",\"silent\":false}"
        const val NO_CONNECTION = "Paired, but there is no connection from outside at the moment."
    }
}
