package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/** The server checks the same example. */
class AlertMessagesTest {
    private val example = JSONObject(File("../../server/tests/alert_example.json").readText())
    private val keys = PushKeys(text("push_private_key"), text("push_public_key"), text("push_secret"))
    private val id = text("device_id")

    private fun text(name: String) = example.getString(name)

    private fun open(message: String, keys: List<PushKeys> = listOf(this.keys), id: String = this.id) =
        AlertMessages.open(P256.fromText(message), keys, text("server_key"), id)

    private class TestKey : DeviceKey {
        private val pair = KeyPairGenerator.getInstance("EC").run { initialize(ECGenParameterSpec("secp256r1")); generateKeyPair() }
        override val publicKey = P256.keyText(pair.public)
        override fun sign(text: String): String = Signature.getInstance("SHA256withECDSA").run {
            initSign(pair.private)
            update(text.toByteArray())
            P256.toText(P256.shortForm(sign()))
        }
    }

    @Test
    fun opensTheServersAlertAlsoWithNewerKeysInFront() {
        val message = example.getJSONObject("alert").getString("message")
        val content = example.getJSONObject("alert").getJSONObject("content")
        val (alert, opened) = open(message, listOf(PushKeys.create(), keys))!!
        assertEquals(keys.publicKey, opened.publicKey)
        assertEquals(content.getString("title"), alert.title)
        assertEquals(content.getString("text"), alert.text)
        assertEquals(content.getLong("sent_at"), alert.sentAt)
        assertEquals("alert", alert.kind)
        assertTrue(alert.wantsAnswer)
    }

    @Test
    fun refusesWhatIsNotFromHomeOrNotForThisPhone() {
        val message = example.getJSONObject("alert").getString("message")
        for (name in listOf("alert_for_another_phone", "alert_from_another_server", "alert_changed")) assertNull(name, open(text(name)))
        assertNull(open(message, id = "another"))
        assertNull(open(message, listOf(PushKeys.create())))
        assertNull(open(message, emptyList()))
        assertNull(open(""))
        assertNull(open(message.dropLast(8)))
    }

    @Test
    fun readsTheAnswersOfHome() {
        val (name, body) = AlertMessages.read(text("server_key"), id, example.getJSONObject("from_server").toString())!!
        assertEquals("info", name)
        assertTrue(body.getBoolean("wanted"))
        assertNull(AlertMessages.read(text("server_key"), "another", example.getJSONObject("from_server").toString()))
        assertNull(AlertMessages.read(text("device_key"), id, example.getJSONObject("from_server").toString()))
        assertNull(AlertMessages.read(text("server_key"), id, example.getJSONObject("from_server").put("name", "saved").toString()))
        for (wrong in listOf("", "[]", "{}", "x")) assertNull(AlertMessages.read(text("server_key"), id, wrong))
    }

    @Test
    fun signsAsTheServerExpectsIt() {
        val said = example.getJSONObject("from_phone")
        assertNotNull(AlertMessages.read(text("device_key"), id, said.toString()))
        val key = TestKey()
        val (name, body) = AlertMessages.read(key.publicKey, id, AlertMessages.sign(key, id, "shown", JSONObject().put("time", 5)))!!
        assertEquals("shown", name)
        assertEquals(5, body.getInt("time"))
    }

    @Test
    fun keysSurviveBeingStored() {
        val stored = PushKeys.ofJson(JSONObject(keys.toJson().toString()))
        assertNotNull(open(example.getJSONObject("alert").getString("message"), listOf(stored)))
        assertEquals(65, P256.fromText(PushKeys.create().publicKey).size)
    }

    // The conversation. This phone and its home have one key each

    private val phoneKey = TestKey()
    private val homeKey = TestKey()
    private val sent = mutableListOf<Pair<String, JSONObject>>()

    private fun talk(answers: MutableList<Any> = mutableListOf()): HomeTalk {
        lateinit var talk: HomeTalk
        talk = HomeTalk(phoneKey, homeKey.publicKey, id) { data ->
            sent += AlertMessages.read(phoneKey.publicKey, id, data)!!
            when (val answer = answers.removeFirstOrNull()) {
                is String -> talk.hear(JSONObject().put("type", answer))
                is Pair<*, *> -> talk.hear(fromHome(answer.first as String, answer.second as JSONObject))
            }
            true
        }
        return talk
    }

    private fun fromHome(name: String, body: JSONObject, key: DeviceKey = homeKey) =
        JSONObject().put("type", "from_home").put("data", AlertMessages.sign(key, id, name, body))

    @Test
    fun asksAgainWithALaterTimeWhenHomeKnowsOne() {
        val later = System.currentTimeMillis() + 3_600_000
        val refused = JSONObject().put("refused", "time").put("newer_than", later)
        val answer = talk(mutableListOf("saved" to refused, "saved" to JSONObject())).ask("off", JSONObject(), "saved")
        assertTrue(!answer.has("refused"))
        assertEquals(listOf("off", "off"), sent.map { it.first })
        assertTrue(sent[1].second.getLong("time") > later)
    }

    @Test
    fun leavesOutWhatIsNotTheAnswer() {
        val talk = talk()
        talk.hear(fromHome("saved", JSONObject().put("from", "a stranger"), TestKey()))
        talk.hear(fromHome("info", JSONObject()))
        talk.hear(fromHome("saved", JSONObject().put("from", "home")))
        assertEquals("home", talk.answer("saved", 1)!!.getString("from"))
        assertNull(talk.answer("saved", 0))
    }

    @Test
    fun saysWhyThereIsNoAnswer() {
        val missing = assertThrows(AlertProblem::class.java) { talk(mutableListOf("home_missing")).ask("ask", JSONObject(), "info") }
        assertTrue(missing.isPassing)
        val removed = talk().apply { hear(JSONObject().put("type", "refused").put("error", "unknown")) }
        assertTrue(assertThrows(AlertProblem::class.java) { removed.waitForHome(1) }.isRemoved)
        assertNull(talk().apply { hear(JSONObject().put("type", "lost")) }.waitForHome(0))
        val without = HomeTalk(phoneKey, homeKey.publicKey, id) { false }
        assertEquals(HomeTalk.NO_CONNECTION, assertThrows(AlertProblem::class.java) { without.ask("ask", JSONObject(), "info") }.message)
    }
}
