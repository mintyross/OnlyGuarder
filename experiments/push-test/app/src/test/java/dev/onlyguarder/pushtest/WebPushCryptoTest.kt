package dev.onlyguarder.pushtest

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.math.BigInteger
import java.security.KeyFactory
import java.security.spec.ECPrivateKeySpec
import java.util.Base64

/** Uses the published example of RFC 8291, section 5. */
class WebPushCryptoTest {

    private fun decode(text: String): ByteArray = Base64.getUrlDecoder().decode(text)

    private val privateKey = KeyFactory.getInstance("EC").generatePrivate(
        ECPrivateKeySpec(BigInteger(1, decode("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94")), WebPushCrypto.curve)
    )
    private val publicPoint =
        decode("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4")
    private val auth = decode("BTBZMqHH6r4Tts7J_aSIgg")
    private val body = decode(
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml" +
            "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT" +
            "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )

    @Test
    fun decryptsThePublishedExample() {
        val text = String(WebPushCrypto.decrypt(body, privateKey, publicPoint, auth))
        assertEquals("When I grow up, I want to be a watermelon", text)
    }

    @Test
    fun rejectsAChangedMessage() {
        val changed = body.copyOf().also { it[it.size - 1] = (it[it.size - 1] + 1).toByte() }
        assertThrows(Exception::class.java) { WebPushCrypto.decrypt(changed, privateKey, publicPoint, auth) }
    }

    @Test
    fun decryptsAMessageFromTheSender() {
        val sample = javaClass.getResource("/sender-sample.txt")!!.readText().trim()
        val text = String(WebPushCrypto.decrypt(decode(sample), privateKey, publicPoint, auth))
        assertArrayEquals("Movement, Kitchen \u2713".toByteArray(), text.toByteArray())
    }
}
