package dev.onlyguarder.viewer

import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.Timeout
import java.io.IOException
import java.io.OutputStream
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import kotlin.random.Random

/** The real encryption against a server on this computer, through a line that mixes up the pieces. */
class HomeHttpsTest {
    @get:Rule
    val limit: Timeout = Timeout.seconds(60)

    private val video = Random(4).nextBytes(3_000_000)
    private val web = FakeWeb(HomeKey.HOME, ::reply)
    private val line = FakeLine(web.port)
    private val tunnel = Tunnel(line::put).also { line.tunnel = it }
    private val https = HomeHttps(HomeKey.HOME.text, tunnel::open)

    @After
    fun close() {
        https.close()
        web.close()
    }

    private fun reply(asked: Asked, out: OutputStream) {
        when (asked.path) {
            "/video" -> FakeWeb.answer(out, video, "206 Partial Content", "Content-Type: video/mp4", "Set-Cookie: a=1", "set-cookie: b=2")
            "/parts" -> {
                out.write("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n".toByteArray())
                for (from in 0 until 100_000 step 30_000) {
                    val part = video.copyOfRange(from, minOf(from + 30_000, 100_000))
                    out.write("${part.size.toString(16)}\r\n".toByteArray() + part + "\r\n".toByteArray())
                }
                out.write("0\r\n\r\n".toByteArray())
            }
            "/short" -> {
                out.write("HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n".toByteArray() + ByteArray(500))
                web.endConnections()
            }
            "/no-length" -> out.write("HTTP/1.1 200 OK\r\n\r\nhello".toByteArray())
            "/gone" -> Unit
            else -> FakeWeb.answer(out, "${asked.method} ${asked.body}".toByteArray())
        }
    }

    private fun ask(path: String, method: String = "GET", body: String? = null, timeoutMs: Long = 5_000) =
        https.exchange(method, path, mapOf("X-Test" to "yes"), body?.toByteArray(), timeoutMs)

    @Test
    fun aLongVideoArrivesWholeAndInOrder() {
        val answer = ask("/video")
        assertEquals(206, answer.status)
        assertEquals("Partial Content", answer.reason)
        assertEquals("video/mp4", answer.header("Content-Type"))
        assertEquals(listOf("a=1", "b=2"), answer.all("Set-Cookie"))
        assertArrayEquals(video, answer.body.readBytes())
    }

    @Test
    fun usesAStreamAgain() {
        assertEquals("GET ", ask("/a").text())
        assertEquals("POST {\"x\":\"ä\"}", ask("/b", "POST", "{\"x\":\"ä\"}").text())
        assertEquals("DELETE ", ask("/c", "DELETE").text())
        assertArrayEquals(video.copyOf(100_000), ask("/parts").body.readBytes())
        assertEquals("GET ", ask("/d").text())
        assertEquals(1, web.connections.get())
        assertEquals("yes", web.asked[0].headers["x-test"])
        assertEquals("0", web.asked[2].headers["content-length"])
    }

    @Test
    fun manyRequestsAtOnce() {
        val workers = Executors.newFixedThreadPool(24)
        val answers = workers.invokeAll(List(48) { Callable { ask("/parts").body.readBytes().contentEquals(video.copyOf(100_000)) } })
        assertTrue(answers.all { it.get() })
        assertTrue(web.connections.get() <= 16)
        workers.shutdown()
    }

    @Test
    fun aVideoThatIsCutInTheMiddleNeverLooksComplete() {
        val body = ask("/video").body
        body.readNBytes(500_000)
        line.cutAfter = 0
        tunnel.end()
        assertThrows(IOException::class.java) { body.readBytes() }
        assertThrows(IOException::class.java) { ask("/a") }
    }

    @Test
    fun anAnswerThatHomeEndsEarlyNeverLooksComplete() {
        val body = ask("/short").body
        assertThrows(IOException::class.java) { body.readBytes() }
    }

    @Test
    fun stoppingAnAnswerEndsItsStreamAtOnce() {
        val answer = ask("/video")
        answer.body.readNBytes(100)
        answer.body.close()
        assertEquals(listOf(1), line.closed)
        // Home may have sent only what was allowed ahead
        assertTrue(line.sentPieces.get() < 100)
        assertEquals("GET ", ask("/a").text())
        assertThrows(IOException::class.java) { if (answer.body.read() < 0) throw IOException("ended") }
    }

    @Test
    fun sendsNothingToAServerWithAnotherKey() {
        val other = FakeWeb(HomeKey.OTHER, ::reply)
        val line = FakeLine(other.port)
        val tunnel = Tunnel(line::put).also { line.tunnel = it }
        val problem = assertThrows(IOException::class.java) {
            HomeHttps(HomeKey.HOME.text, tunnel::open).exchange("POST", "/login", emptyMap(), "secret".toByteArray(), 5_000)
        }
        assertTrue(SecureStream.isFalseKey(problem))
        assertTrue(other.asked.isEmpty())
        other.close()
    }

    @Test
    fun asksOnlyAQuestionAgainWhenHomeClosedAnUnusedStream() {
        ask("/a").text()
        web.endConnections()
        Thread.sleep(300)
        assertEquals("GET ", ask("/b").text())
        web.endConnections()
        Thread.sleep(300)
        assertThrows(IOException::class.java) { ask("/c", "POST", "x") }
        assertEquals(0, web.asked.count { it.path == "/c" })
        // On a new stream, no answer is no answer
        assertThrows(IOException::class.java) { ask("/gone") }
        assertEquals(1, web.asked.count { it.path == "/gone" })
    }

    @Test
    fun refusesAnswersThatNobodyCanCheck() {
        assertThrows(IOException::class.java) { ask("/no-length") }
        assertThrows(IllegalArgumentException::class.java) { ask("/a\r\nX: y") }
    }
}
