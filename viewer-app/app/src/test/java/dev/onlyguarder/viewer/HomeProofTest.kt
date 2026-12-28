package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The server's tests check the same example, so both sides agree on the signed text. */
class HomeProofTest {
    private val example = JSONObject(File("../../server/tests/app_proof_example.json").readText())
    private val challenge = example.getString("challenge")

    private fun proof(key: String = text("key"), hash: String = text("viewer_sha256"), signature: String = text("signature")) =
        HomeProof(key, hash, signature)

    private fun text(name: String) = example.getString(name)

    /** Changes one letter in the middle, where every bit counts. */
    private fun changed(text: String) = text.replaceRange(20, 21, if (text[20] == 'b') "c" else "b")

    @Test
    fun acceptsTheServersExample() = assertTrue(proof().isValid(challenge))

    @Test
    fun refusesEveryChange() {
        assertFalse(proof().isValid(changed(challenge)))
        assertFalse(proof(hash = changed(text("viewer_sha256"))).isValid(challenge))
        assertFalse(proof(signature = changed(text("signature"))).isValid(challenge))
        assertFalse(proof(key = changed(text("key"))).isValid(challenge))
    }

    @Test
    fun refusesNonsense() {
        for (bad in listOf("", "ä", "AAAA", "A".repeat(86), "A".repeat(87))) {
            assertFalse(proof(signature = bad).isValid(challenge))
            assertFalse(proof(key = bad).isValid(challenge))
        }
    }

    @Test
    fun recognisesThePage() = assertEquals(text("viewer_sha256"), HomeProof.sha256(text("page").toByteArray()))

    @Test
    fun everyChallengeIsNewAndHasTheFormTheServerExpects() {
        val first = HomeProof.newChallenge()
        assertTrue(Regex("[A-Za-z0-9_-]{43}").matches(first))
        assertNotEquals(first, HomeProof.newChallenge())
    }
}
