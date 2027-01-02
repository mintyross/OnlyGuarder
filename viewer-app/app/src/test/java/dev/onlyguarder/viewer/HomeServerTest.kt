package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.Timeout
import java.io.IOException
import java.io.OutputStream
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.concurrent.thread

/** The two ways to the home, and the change between them. */
class HomeServerTest {
    @get:Rule
    val limit: Timeout = Timeout.seconds(60)

    private class Memory : HomeMemory {
        override var addresses = emptyList<String>()
        override var key: String? = HomeKey.HOME.text
        override var cookies = ""
        override var outsideCookies = ""
        override var screens: ByteArray? = null
    }

    private val page = "<head>the viewer".toByteArray()

    /** Answers as the home server does. The same one is behind both ways, but each has its own login. */
    private inner class Home(name: String, encrypted: Boolean, private val key: HomeKey = HomeKey.HOME) : AutoCloseable {
        var status = "200 OK"
        val web = FakeWeb(if (encrypted) key else null) { asked, out -> reply(asked, out, name) }
        val address = "http://127.0.0.1:${web.port}"
        val asked get() = web.asked.filter { !it.path.startsWith("/app/proof") }

        private fun reply(asked: Asked, out: OutputStream, name: String) {
            when (asked.path.substringBefore('?')) {
                "/app/proof" -> {
                    val hash = HomeProof.sha256(page)
                    val signature = key.sign("onlyguarder-viewer-app-v1\n${asked.path.substringAfter("challenge=")}\n$hash")
                    FakeWeb.answer(out, JSONObject().put("key", key.text).put("viewer_sha256", hash).put("signature", signature).toString().toByteArray(), status)
                }
                "/" -> FakeWeb.answer(out, page)
                "/login" -> FakeWeb.answer(out, "{}".toByteArray(), "200 OK", "Set-Cookie: session=$name; Max-Age=1000")
                "/gone" -> Unit
                else -> FakeWeb.answer(out, name.toByteArray())
            }
        }

        override fun close() = web.close()
    }

    private inner class Way(private val home: Home) : OutsideWay {
        override var isPossible = true
        var problem: IOException? = null
        var during: () -> Unit = {}
        var tries = 0
        val ends = CopyOnWriteArrayList<Unit>()
        private var line: HomeHttps? = null

        override fun exchange(method: String, path: String, headers: Map<String, String>, body: ByteArray?, timeoutMs: Long): Answer {
            if (line == null) {
                tries++
                during()
                problem?.let { throw it }
                val fake = FakeLine(home.web.port)
                val tunnel = Tunnel(fake::put).also { fake.tunnel = it }
                line = HomeHttps(HomeKey.HOME.text, tunnel::open)
            }
            return line!!.exchange(method, path, headers, body, timeoutMs)
        }

        override fun loginProof() = mapOf("X-OnlyGuarder-Challenge" to "c", "X-OnlyGuarder-Signature" to "s")

        override fun end() {
            ends.add(Unit)
            line?.close()
            line = null
        }
    }

    private val near = Home("near", encrypted = false)
    private val far = Home("far", encrypted = true)
    private val way = Way(far)
    private val memory = Memory().apply { addresses = listOf(near.address) }
    private val changes = CopyOnWriteArrayList<Boolean>()
    private val server = HomeServer(memory, "Test/1", way) { 500 }.apply { onOtherWay = { changes.add(it) } }

    @After
    fun close() {
        way.end()
        near.close()
        far.close()
    }

    private fun leaveHome() {
        memory.addresses = listOf("http://127.0.0.1:1")
        server.networkChanged()
    }

    private fun comeHome() {
        memory.addresses = listOf(near.address)
        server.networkChanged()
    }

    private fun name() = server.request("GET", "/name").text()

    @Test
    fun homeComesFirst() {
        assertArrayEquals(page, server.screens())
        assertEquals("near", name())
        assertEquals(0, way.tries)
        assertEquals(false, server.pageIsOutside)
    }

    @Test
    fun goesOutsideAndComesBack() {
        server.screens()
        assertEquals("near", name())
        leaveHome()
        assertEquals("far", name())
        assertEquals("far", name())
        assertEquals("the line is used again", 1, way.tries)
        assertEquals(listOf(true), changes)
        assertArrayEquals(page, server.screens())
        comeHome()
        assertEquals("near", name())
        assertEquals(listOf(true, false), changes)
        assertTrue(way.ends.size >= 2)
    }

    @Test
    fun eachWayHasItsOwnLogin() {
        server.request("POST", "/login", "{}").text()
        name()
        leaveHome()
        name()
        server.request("POST", "/login", "{}").text()
        name()
        assertEquals("session=near", near.asked.last().headers["cookie"])
        assertEquals(listOf(null, null, "session=far"), far.asked.map { it.headers["cookie"] })
        assertNull(near.asked[0].headers["x-onlyguarder-signature"])
        assertEquals(listOf(null, "s", null), far.asked.map { it.headers["x-onlyguarder-signature"] })
        // A login with a fingerprint needs the proof of the phone too, and its challenge does not
        server.request("GET", "/login/fingerprint").text()
        server.request("POST", "/login/fingerprint", "{}").text()
        assertEquals(listOf(null, "s"), far.asked.takeLast(2).map { it.headers["x-onlyguarder-signature"] })
        assertTrue("near" in memory.cookies && "far" !in memory.cookies)
        assertTrue("far" in memory.outsideCookies && "near" !in memory.outsideCookies)
        server.forgetHome()
        assertEquals("", memory.cookies + memory.outsideCookies)
        assertNull(memory.key)
    }

    @Test
    fun aFailureIsKeptForAMoment() {
        way.problem = OutsideProblem(Outside.TURNED_OFF)
        leaveHome()
        val first = assertThrows(OutsideProblem::class.java) { name() }
        assertSame(first, assertThrows(OutsideProblem::class.java) { name() })
        assertEquals(1, way.tries)
        server.tryAgain()
        assertThrows(OutsideProblem::class.java) { name() }
        assertEquals(2, way.tries)
        way.problem = null
        comeHome()
        assertEquals("near", name())
    }

    @Test
    fun homeSaysMoreThanASilentIntroducer() {
        near.status = "404 Not Found"
        way.problem = OutsideProblem(Outside.NO_ANSWER, isSilent = true)
        assertThrows(ServerTooOld::class.java) { name() }
        server.tryAgain()
        way.problem = OutsideProblem(Outside.TURNED_OFF)
        assertThrows(OutsideProblem::class.java) { name() }
    }

    @Test
    fun aNewNetworkDuringTheSearchBeginsItAgain() {
        way.problem = OutsideProblem(Outside.NO_INTERNET)
        way.during = { way.during = {}; comeHome() }
        leaveHome()
        assertEquals("near", name())
        assertEquals(1, way.tries)
    }

    @Test
    fun anotherDeviceAtTheAddressOfHomeGetsNoLogin() {
        server.request("POST", "/login", "{}").text()
        val stranger = Home("stranger", encrypted = false, key = HomeKey.OTHER)
        memory.addresses = listOf(stranger.address)
        server.networkChanged()
        assertEquals("far", name())
        assertTrue(stranger.asked.isEmpty())
        way.isPossible = false
        server.networkChanged()
        assertThrows(WrongServer::class.java) { name() }
        stranger.close()
    }

    @Test
    fun aLineThatDiedUnnoticedIsReplacedOnce() {
        leaveHome()
        name()
        far.web.endConnections()
        Thread.sleep(300)
        assertEquals("far", name())
        assertThrows(IOException::class.java) { server.request("POST", "/gone", "{}") }
        assertEquals("a change is never sent twice", 1, far.asked.count { it.path == "/gone" })
        assertThrows(IOException::class.java) { server.request("GET", "/gone") }
        assertTrue("a question is repeated, but not forever", far.asked.count { it.method == "GET" && it.path == "/gone" } in 2..4)
    }

    @Test
    fun withoutAPairingThereIsOnlyHome() {
        way.isPossible = false
        leaveHome()
        assertThrows(NoAnswer::class.java) { name() }
        assertEquals(0, way.tries)
        assertFalse(changes.any())
    }

    @Test
    fun manyRequestsSearchOnlyOnce() {
        leaveHome()
        val names = CopyOnWriteArrayList<String>()
        List(8) { thread { names.add(name()) } }.forEach { it.join() }
        assertEquals(List(8) { "far" }, names)
        assertEquals(1, way.tries)
    }
}
