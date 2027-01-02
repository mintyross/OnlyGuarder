package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class FingerprintTest {
    private val example = JSONObject(File("../../server/tests/fingerprint_example.json").readText())
    private val serverKey = example.getString("server_key")
    private val challenge = example.getString("challenge")

    /** The server's tests check the same example, so both sides agree on the signed texts. */
    @Test
    fun signsWhatTheServerExpects() {
        for (name in listOf("add", "login")) {
            val text = FingerprintMessages.signedText(name, serverKey, challenge)!!
            assertEquals(example.getString("${name}_text"), text)
            assertTrue(P256.isSigned(example.getString("key"), example.getString("${name}_signature"), text))
        }
        assertFalse(P256.isSigned(example.getString("key"), example.getString("add_signature"), example.getString("login_text")))
    }

    /** The page brings both, so neither may turn the signed text into another message. */
    @Test
    fun signsNothingElse() {
        for ((name, asked) in listOf("remove" to challenge, "login\nx" to challenge, "login" to "short", "login" to "$challenge\n", "login" to "")) {
            assertNull(FingerprintMessages.signedText(name, serverKey, asked))
        }
    }
}
