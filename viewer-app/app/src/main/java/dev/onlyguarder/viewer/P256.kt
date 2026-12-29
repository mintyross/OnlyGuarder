package dev.onlyguarder.viewer

import java.math.BigInteger
import java.security.KeyFactory
import java.security.PublicKey
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/** Keys and signatures in the short forms that the home server, the introducer and browsers use. */
object P256 {
    private val DECODER = Base64.getUrlDecoder()
    private val ENCODER = Base64.getUrlEncoder().withoutPadding()

    // What stands in front of the point when a P-256 key is written in the X.509 form
    private val KEY_START = "3059301306072a8648ce3d020106082a8648ce3d030107034200"
        .chunked(2).map { it.toInt(16).toByte() }.toByteArray()

    fun toText(data: ByteArray): String = ENCODER.encodeToString(data)

    fun fromText(text: String): ByteArray = DECODER.decode(text)

    /** The uncompressed point, 65 bytes, which is the end of the X.509 form. */
    fun keyText(key: PublicKey): String = toText(key.encoded.also { require(it.size == KEY_START.size + 65) }.takeLast(65).toByteArray())

    /** Says whether the owner of [key] signed [text]. Everything that is no key or no signature is a no. */
    fun isSigned(key: String, signature: String, text: String): Boolean = try {
        val point = fromText(key)
        val short = fromText(signature)
        if (point.size != 65 || point[0] != 4.toByte() || short.size != 64) {
            false
        } else {
            Signature.getInstance("SHA256withECDSA").run {
                initVerify(KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(KEY_START + point)))
                update(text.toByteArray())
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

    /** The way back: two numbers, each with its length in front, become 64 plain bytes. */
    fun shortForm(long: ByteArray): ByteArray {
        val firstSize = long[3].toInt()
        val numbers = listOf(long.copyOfRange(4, 4 + firstSize), long.copyOfRange(6 + firstSize, long.size))
        return numbers.map { number ->
            val digits = number.dropWhile { it == 0.toByte() }
            ByteArray(32 - digits.size) + digits
        }.reduce(ByteArray::plus)
    }
}
