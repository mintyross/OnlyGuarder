package dev.onlyguarder.viewer

import java.math.BigInteger
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/** The home server's answer to a challenge. server/app/keys.py describes the signed text. */
class HomeProof(val key: String, val viewerSha256: String, private val signature: String) {

    /** Says whether the owner of [key] signed this answer for this challenge. */
    fun isValid(challenge: String): Boolean = try {
        val point = DECODER.decode(key)
        val short = DECODER.decode(signature)
        if (point.size != 65 || point[0] != 4.toByte() || short.size != 64) {
            false
        } else {
            Signature.getInstance("SHA256withECDSA").run {
                initVerify(KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(P256_KEY_START + point)))
                update("onlyguarder-viewer-app-v1\n$challenge\n$viewerSha256".toByteArray())
                verify(longForm(short))
            }
        }
    } catch (_: Exception) {
        false
    }

    /** Java reads a signature only as a list of two numbers, not as 64 plain bytes. */
    private fun longForm(short: ByteArray): ByteArray {
        val numbers = listOf(short.copyOfRange(0, 32), short.copyOfRange(32, 64)).map { half ->
            val number = BigInteger(1, half)
            // Some versions of Java accept a signature of zeros for every text
            require(number.signum() > 0)
            number.toByteArray().let { byteArrayOf(2, it.size.toByte()) + it }
        }
        val content = numbers[0] + numbers[1]
        return byteArrayOf(0x30, content.size.toByte()) + content
    }

    companion object {
        private val DECODER = Base64.getUrlDecoder()

        // What stands in front of the point when a P-256 key is written in the X.509 form
        private val P256_KEY_START = "3059301306072a8648ce3d020106082a8648ce3d030107034200"
            .chunked(2).map { it.toInt(16).toByte() }.toByteArray()

        fun newChallenge(): String =
            Base64.getUrlEncoder().withoutPadding().encodeToString(ByteArray(32).also { SecureRandom().nextBytes(it) })

        fun sha256(data: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }
    }
}
