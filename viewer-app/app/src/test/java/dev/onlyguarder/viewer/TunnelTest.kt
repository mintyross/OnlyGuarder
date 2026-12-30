package dev.onlyguarder.viewer

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.Timeout
import java.io.IOException
import java.net.SocketTimeoutException
import java.nio.ByteBuffer
import kotlin.concurrent.thread
import kotlin.random.Random

class TunnelTest {
    @get:Rule
    val limit: Timeout = Timeout.seconds(60)

    private val sent = ArrayList<ByteArray>()
    private val answers = ArrayList<Pair<Int, String?>>()
    private val tunnel = Tunnel({ synchronized(sent) { sent.add(it) } }) { number, sdp -> answers.add(number to sdp) }

    private fun home(kind: Int, id: Int, number: Int, data: ByteArray = ByteArray(0)) = tunnel.take(FakeLine.message(kind, id, number, data))
    private fun kindsSent() = sent.map { it[0].toInt() }
    private fun numberOf(message: ByteArray) = ByteBuffer.wrap(message).getInt(5)

    @Test
    fun putsPiecesInOrder() {
        val file = Random(1).nextBytes(900_000)
        val stream = tunnel.open()
        val pieces = file.toList().chunked(Tunnel.PIECE).mapIndexed { number, piece -> number to piece.toByteArray() }
        val messages = pieces.map { { home(Tunnel.DATA, 1, it.first, it.second) } } + { home(Tunnel.CLOSE, 1, pieces.size) }
        for (message in messages.shuffled(Random(2))) message()
        assertArrayEquals(file, stream.input.readBytes())
    }

    @Test
    fun aMissingPieceIsNeverPassedOver() {
        val stream = tunnel.open().apply { timeoutMs = 200 }
        home(Tunnel.DATA, 1, 0, byteArrayOf(1))
        home(Tunnel.DATA, 1, 2, byteArrayOf(3))
        home(Tunnel.CLOSE, 1, 3)
        assertEquals(1, stream.input.read())
        assertThrows(SocketTimeoutException::class.java) { stream.input.read() }
        home(Tunnel.DATA, 1, 1, byteArrayOf(2))
        assertArrayEquals(byteArrayOf(2, 3), stream.input.readBytes())
    }

    @Test
    fun aPieceThatComesTwiceCountsOnce() {
        val stream = tunnel.open()
        repeat(2) { home(Tunnel.DATA, 1, 0, byteArrayOf(1)) }
        home(Tunnel.CLOSE, 1, 1)
        assertArrayEquals(byteArrayOf(1), stream.input.readBytes())
    }

    @Test
    fun aStreamThatHomeGivesUpBreaksOff() {
        val stream = tunnel.open()
        home(Tunnel.DATA, 1, 0, byteArrayOf(1))
        home(Tunnel.CLOSE, 1, 0)
        assertEquals(1, stream.input.read())
        assertThrows(IOException::class.java) { stream.input.read() }
    }

    @Test
    fun theEndOfTheLineWakesEveryReader() {
        val streams = List(3) { tunnel.open() }
        val problems = java.util.concurrent.LinkedBlockingQueue<Throwable>()
        val readers = streams.map { thread { runCatching { it.input.read() }.onFailure(problems::add) } }
        Thread.sleep(100)
        tunnel.end()
        readers.forEach { it.join(2_000) }
        assertEquals(3, problems.size)
        assertTrue(problems.none { it is SocketTimeoutException })
        assertThrows(IOException::class.java) { tunnel.open() }
    }

    @Test
    fun closingTellsHomeAtOnceAndOnlyOnce() {
        val stream = tunnel.open()
        home(Tunnel.DATA, 1, 0, ByteArray(10))
        stream.close()
        stream.close()
        assertEquals(listOf(Tunnel.CLOSE), kindsSent())
        assertThrows(IOException::class.java) { stream.input.read() }
        assertThrows(IOException::class.java) { stream.output.write(1) }
        // What was still on its way
        home(Tunnel.DATA, 1, 1, ByteArray(10))
    }

    @Test
    fun allowsMoreOnlyForWhatWasRead() {
        val stream = tunnel.open()
        for (number in 0 until 10) home(Tunnel.DATA, 1, number, ByteArray(Tunnel.PIECE))
        assertTrue(sent.isEmpty())
        stream.input.readNBytes(99_999)
        assertTrue(sent.isEmpty())
        stream.input.readNBytes(1)
        assertEquals(listOf(Tunnel.ALLOW), kindsSent())
        assertEquals(100_000, ByteBuffer.wrap(sent[0]).getInt(Tunnel.HEAD))
    }

    @Test
    fun moreThanWasAllowedDoesNotFillTheMemory() {
        val stream = tunnel.open()
        for (number in 1..200) home(Tunnel.DATA, 1, number, ByteArray(Tunnel.PIECE))
        assertThrows(IOException::class.java) { stream.input.read() }
    }

    @Test
    fun splitsWhatItSends() {
        val data = Random(3).nextBytes(40_000)
        tunnel.open().output.write(data)
        assertEquals(listOf(0, 1, 2), sent.map(::numberOf))
        assertArrayEquals(data, sent.flatMap { it.drop(Tunnel.HEAD) }.toByteArray())
    }

    @Test
    fun bringsOffersAndAnswersForMoreConnections() {
        tunnel.offer(2, "offer")
        assertEquals("offer", String(sent.single().copyOfRange(Tunnel.HEAD, sent.single().size)))
        home(Tunnel.ANSWER, 2, 0, "answer".toByteArray())
        home(Tunnel.ANSWER, 3, 0)
        assertEquals(listOf(2 to "answer", 3 to null), answers)
    }

    @Test
    fun ignoresNonsense() {
        tunnel.take(ByteArray(0))
        tunnel.take(ByteArray(3))
        home(77, 1, 0)
        home(Tunnel.DATA, 99, 0, ByteArray(5))
    }
}
