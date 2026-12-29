package dev.onlyguarder.viewer

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.math.BigInteger
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/** The server and the page for computers check the same example. */
class PairingTest {
    private val example = JSONObject(File("../../server/tests/pairing_example.json").readText())
    private val pairing = Pairing.ofLink(text("link"))!!
    private val device = text("device_key")

    private fun text(name: String) = example.getString(name)
    private fun sealed(name: String) = example.getJSONObject(name).getString("sealed")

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
    fun understandsTheServersExample() {
        assertEquals(text("introducer"), pairing.introducer)
        assertEquals(text("number"), pairing.number)
        assertEquals(text("server_key"), pairing.readWaiting(sealed("waiting"), device))
        val result = pairing.readResult(sealed("result"), device, text("server_key"))
        assertEquals(example.getJSONObject("connect").getString("id"), result.getString("id"))
        assertEquals("http://192.168.1.50:8000", HomeAddress.parse(result.getJSONArray("home").getString(0)))
    }

    @Test
    fun refusesChangedAnswersWrongSecretsAndOtherServers() {
        val data = P256.fromText(sealed("waiting"))
        data[data.size - 1] = (data.last().toInt() xor 1).toByte()
        val end = text("link").substringAfter("#")
        val wrongSecret = Pairing(text("introducer"), "A".repeat(22), end.drop(22))
        val otherIntroducer = Pairing("other.example.workers.dev", end.take(22), end.drop(22))
        val otherServer = Pairing(text("introducer"), end.take(22), "A".repeat(22))
        val wrong = listOf<() -> Any>(
            { pairing.readWaiting(P256.toText(data), device) },
            { pairing.readWaiting("", device) },
            { pairing.readWaiting("ä", device) },
            { pairing.readWaiting(sealed("result"), device) },
            { pairing.readWaiting(sealed("waiting"), text("server_key")) },
            { pairing.readResult(sealed("waiting"), device, text("server_key")) },
            { pairing.readResult(sealed("result"), device, device) },
            { wrongSecret.readWaiting(sealed("waiting"), device) },
            { otherIntroducer.readWaiting(sealed("waiting"), device) },
            { otherServer.readWaiting(sealed("waiting"), device) },
        )
        wrong.forEachIndexed { index, read -> assertThrows("number $index", Exception::class.java) { read() } }
    }

    @Test
    fun readsOnlyLinksOfThisKind() {
        val good = text("link")
        val end = good.substringAfter("#")
        val wrong = listOf(
            "", end, good.dropLast(1), good + "A", good.replace("https", "http"), good.replace(".workers.dev", ".example.com"),
            "https://evil.example.com/#$end", "https://a.b.workers.dev.evil.com/#$end", "https://user@a.b.workers.dev/#$end",
            "https://127.0.0.1:8799/#$end", "https://a.b.workers.dev/x#$end",
        )
        for (link in wrong) assertNull(link, Pairing.ofLink(link))
        assertNotNull(Pairing.ofLink(" $good\n"))
        assertNotNull(Pairing.ofLink("https://127.0.0.1:8799/#$end", allowLocal = true))
    }

    @Test
    fun signsLikeTheIntroducerExpects() {
        val connect = example.getJSONObject("connect")
        val textToSign = "onlyguarder-introducer-v1\ndevice\n${text("introducer")}\n${connect.getString("id")}\n${connect.getLong("time")}"
        assertTrue(P256.isSigned(device, connect.getString("signature"), textToSign))
        // Many keys and signatures, because short numbers appear only now and then
        repeat(300) {
            val key = TestKey()
            val path = Pairing.devicePath(key, text("introducer"), connect.getString("id"), connect.getLong("time"))
            val signature = path.substringAfter("signature=")
            assertEquals(86, signature.length)
            assertTrue(P256.isSigned(key.publicKey, signature, textToSign))
        }
        assertTrue(Regex("[A-Za-z0-9_-]+").matches(pairing.request(TestKey(), "Test phone")))
    }

    @Test
    fun turnsShortNumbersIntoAFullSignature() {
        val long = byteArrayOf(0x30, 7, 2, 1, 5, 2, 2, 0, 0x80.toByte())
        val short = P256.shortForm(long)
        assertEquals(64, short.size)
        assertEquals(BigInteger.valueOf(5), BigInteger(1, short.copyOf(32)))
        assertEquals(BigInteger.valueOf(0x80), BigInteger(1, short.copyOfRange(32, 64)))
    }
}
