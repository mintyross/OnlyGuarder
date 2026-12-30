package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.Timeout
import java.io.File
import java.io.IOException
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.concurrent.Callable
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/** A phone's key, and what was signed with it. */
class SigningKey : DeviceKey {
    private val pair = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
    val signed = CopyOnWriteArrayList<String>()
    override val publicKey: String = P256.keyText(pair.public)

    override fun sign(text: String): String = Signature.getInstance("SHA256withECDSA").run {
        signed.add(text)
        initSign(pair.private)
        update(text.toByteArray())
        P256.toText(P256.shortForm(sign()))
    }
}

/**
 * The introducer and the home behind it. [how] is what the introducer says about the home, and [answer] makes the body of
 * home's answer to a request, or null for silence. The direct connections lead to [port].
 */
class FakeWayOutside(private val port: Int, val key: HomeKey = HomeKey.HOME) : Introducer {
    var how = listOf(JSONObject("""{"type":"home","silent":false,"since":null}"""))
    var answer: (JSONObject) -> JSONObject? = { JSONObject().put("to", it.getLong("time")).put("answer", "answer 0") }
    var signer: HomeKey = key
    var afterSending: () -> Unit = {}
    var worksDirectly = true
    val requests = CopyOnWriteArrayList<JSONObject>()
    val lines = CopyOnWriteArrayList<FakeLinks>()
    var inside = 0
    private var hear: (JSONObject) -> Unit = {}

    override fun enter(hear: (JSONObject) -> Unit) {
        inside++
        this.hear = hear
        how.forEach(hear)
    }

    override fun leave() { inside-- }

    fun say(text: String) = hear(JSONObject(text))

    override fun send(data: String): Boolean {
        val body = JSONObject(JSONObject(data).getString("body"))
        requests.add(body)
        afterSending()
        val reply = answer(body)?.toString() ?: return true
        val signature = signer.sign("onlyguarder-remote-v1\nconnected\nphone-1\n$reply")
        val message = JSONObject().put("name", "connected").put("body", reply).put("signature", signature)
        hear(JSONObject().put("type", "from_home").put("data", message.toString()))
        return true
    }

    inner class FakeLinks(private val events: Links.Events) : Links {
        // Everything from home goes to the app as messages, as the web view does it
        private val line = FakeLine(port).also { it.toPhone = events::took }
        val offered = CopyOnWriteArrayList<Int>()
        val accepted = CopyOnWriteArrayList<String>()

        @Volatile
        var isClosed = false

        override fun offer(number: Int) {
            offered.add(number)
            events.offered(number, "offer $number")
        }

        override fun accept(number: Int, answer: String) {
            accepted.add(answer)
            if (worksDirectly) events.opened(number) else events.ended(number, false)
        }

        override fun put(message: ByteArray) {
            if (message[0].toInt() == Tunnel.OFFER) events.took(FakeLine.message(Tunnel.ANSWER, message[4].toInt(), 0, "answer".toByteArray()))
            else line.put(message)
        }

        fun breakOff() = events.ended(2, true)

        override fun close() { isClosed = true }
    }

    fun links(events: Links.Events): Links = FakeLinks(events).also(lines::add)
}

class OutsideTest {
    @get:Rule
    val limit: Timeout = Timeout.seconds(60)

    private val web = FakeWeb(HomeKey.HOME) { asked, out ->
        FakeWeb.answer(out, if (asked.path == "/remote/challenge") """{"challenge":"abc"}""".toByteArray() else "hello".toByteArray())
    }
    private val way = FakeWayOutside(web.port)
    private val key = SigningKey()
    private var phone: PairedPhone? = PairedPhone(key, "phone-1", HomeKey.HOME.text)
    private val outside = Outside({ phone }, way, way::links, Outside.Waits(300, 300, 300, 300))

    @After
    fun close() {
        outside.end()
        web.close()
    }

    private fun ask() = outside.exchange("GET", "/x", emptyMap(), null, 3_000).text()
    private fun problem() = assertThrows(OutsideProblem::class.java) { ask() }.message

    @Test
    fun opensOneLineForManyRequests() {
        val workers = Executors.newFixedThreadPool(8)
        assertEquals(List(20) { "hello" }, workers.invokeAll(List(20) { Callable { ask() } }).map { it.get() })
        workers.shutdown()
        assertEquals(1, way.requests.size)
        assertEquals("offer 0", way.requests[0].getString("offer"))
        assertEquals(listOf(0, 1, 2, 3), way.lines.single().offered)
        assertEquals("answer 0", way.lines.single().accepted[0])
        assertEquals("the connection to the introducer is given back", 0, way.inside)
    }

    @Test
    fun saysWhyThereIsNoWay() {
        way.how = emptyList()
        assertEquals(Outside.NO_INTERNET, problem())
        way.how = listOf(JSONObject("""{"type":"home","silent":true,"since":null}"""))
        assertEquals("Your home is silent.", problem())
        way.how = listOf(JSONObject("""{"type":"home","silent":true,"since":${System.currentTimeMillis() - 60_000}}"""))
        assertTrue(problem()!!.startsWith("Your home has been silent since "))
        way.how = listOf(JSONObject("""{"type":"refused","error":"unknown"}"""))
        assertEquals(HomeConnection.REMOVED, problem())
        assertTrue("home was not asked", way.requests.isEmpty())
        way.how = listOf(JSONObject("""{"type":"home","silent":false,"since":null}"""))
        way.answer = { null }
        assertEquals(Outside.NO_ANSWER, problem())
        way.afterSending = { way.say("""{"type":"home_missing"}""") }
        assertEquals(Outside.HOME_MISSING, problem())
        way.afterSending = {}
        for ((reason, words) in mapOf(
            "off" to Outside.TURNED_OFF, "account" to Outside.NO_SECOND_FACTOR, "busy" to Outside.BUSY, "not ready" to Outside.NOT_READY,
        )) {
            way.answer = { JSONObject().put("to", it.getLong("time")).put("refused", reason) }
            assertEquals(words, problem())
        }
        way.answer = { JSONObject().put("to", it.getLong("time")).put("answer", "answer 0") }
        way.worksDirectly = false
        assertEquals(Outside.NO_DIRECT_WAY, problem())
        phone = null
        assertEquals(HomeConnection.REMOVED, problem())
        assertTrue("nothing stays open", way.lines.all { it.isClosed })
    }

    @Test
    fun usesTheTimeOfHomeWhenTheClocksDiffer() {
        val ahead = 3_600_000L
        way.answer = { asked ->
            val answer = JSONObject().put("to", asked.getLong("time"))
            if (asked.getLong("time") < System.currentTimeMillis() + ahead / 2) answer.put("refused", "time").put("now", System.currentTimeMillis() + ahead)
            else answer.put("answer", "answer 0")
        }
        assertEquals("hello", ask())
        way.answer = { JSONObject().put("to", it.getLong("time")).put("refused", "time").put("now", 5) }
        outside.end()
        assertEquals(Outside.WRONG_CLOCK, problem())
    }

    @Test
    fun everyRequestHasALaterTime() {
        way.answer = { null }
        repeat(3) { problem() }
        val times = way.requests.map { it.getLong("time") }
        assertEquals(times.distinct().sorted(), times)
    }

    @Test
    fun believesOnlyTheKnownHome() {
        way.signer = HomeKey.OTHER
        assertEquals(Outside.NO_ANSWER, problem())
        way.signer = way.key
        way.answer = { JSONObject().put("to", it.getLong("time") - 1).put("answer", "answer 0") }
        assertEquals("the answer to an older request", Outside.NO_ANSWER, problem())
    }

    @Test
    fun sendsNothingWhenTheServerInsideIsAnother() {
        val other = FakeWeb(HomeKey.OTHER) { _, out -> FakeWeb.answer(out, ByteArray(0)) }
        val way = FakeWayOutside(other.port)
        val outside = Outside({ phone }, way, way::links, Outside.Waits(300, 300, 300, 300))
        val problem = assertThrows(OutsideProblem::class.java) { outside.exchange("GET", "/x", emptyMap(), null, 3_000) }
        assertEquals(Outside.FALSE_SERVER, problem.message)
        assertTrue(other.asked.isEmpty())
        assertTrue(way.lines.single().isClosed)
        other.close()
    }

    @Test
    fun asksAgainOnceWhenTheIntroducerWasLost() {
        var isFirst = true
        way.answer = { asked -> if (isFirst) null else JSONObject().put("to", asked.getLong("time")).put("answer", "answer 0") }
        way.afterSending = {
            if (way.requests.size == 1) {
                way.say("""{"type":"lost"}""")
                way.say("""{"type":"home","silent":false,"since":null}""")
            } else {
                isFirst = false
            }
        }
        assertEquals("hello", ask())
        assertEquals(2, way.requests.size)
    }

    @Test
    fun aLineThatBreaksIsReplaced() {
        assertEquals("hello", ask())
        way.lines[0].breakOff()
        assertTrue(way.lines[0].isClosed)
        assertEquals("hello", ask())
        assertEquals(2, way.lines.size)
    }

    @Test
    fun anOpeningCanBeStopped() {
        val outside = Outside({ phone }, way, way::links, Outside.Waits(20_000, 20_000, 20_000, 20_000))
        way.answer = { null }
        thread { Thread.sleep(200); outside.end() }
        val began = System.nanoTime()
        assertThrows(IOException::class.java) { outside.exchange("GET", "/x", emptyMap(), null, 3_000) }
        assertTrue(System.nanoTime() - began < 5_000_000_000)
    }

    @Test
    fun aLoginIsSignedByThePhone() {
        val proof = outside.loginProof()
        assertEquals("abc", proof["X-OnlyGuarder-Challenge"])
        val text = "onlyguarder-remote-v1\nlogin\nphone-1\nabc"
        assertTrue(P256.isSigned(key.publicKey, proof.getValue("X-OnlyGuarder-Signature"), text))
    }

    /** The server's tests check the same example, so both sides agree on the signed texts. */
    @Test
    fun signsWhatTheServerExpects() {
        val example = JSONObject(File("../../server/tests/remote_example.json").readText())
        val id = example.getString("device_id")
        val time = example.getLong("time")
        val message = JSONObject(OutsideMessages.connect(key, id, time, "v=0\r\n"))
        assertEquals("connect", message.getString("name"))
        val body = message.getString("body")
        // The order in the body is free, so only the frame around it is compared
        assertEquals(example.getString("connect_text").replace(example.getString("connect_body"), body), key.signed.last())
        assertEquals(JSONObject(example.getString("connect_body")).toString(), JSONObject(body).toString())
        OutsideMessages.loginProof(key, id, example.getString("challenge"))
        assertEquals(example.getString("login_text"), key.signed.last())
        val serverKey = example.getString("server_key")
        val connected = example.getString("connected")
        assertEquals(example.getString("answer"), OutsideMessages.connected(serverKey, id, time, connected)!!.getString("answer"))
        assertNull(OutsideMessages.connected(serverKey, id, time + 1, connected))
        assertNull(OutsideMessages.connected(serverKey, "another", time, connected))
        assertNull(OutsideMessages.connected(HomeKey.HOME.text, id, time, connected))
        assertNull(OutsideMessages.connected(serverKey, id, time, "{}"))
    }
}
