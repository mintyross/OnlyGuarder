package dev.onlyguarder.pushtest

import java.math.BigInteger
import java.nio.ByteBuffer
import java.security.AlgorithmParameters
import java.security.KeyFactory
import java.security.PrivateKey
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECParameterSpec
import java.security.spec.ECPoint
import java.security.spec.ECPublicKeySpec
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/** Decrypts Web Push messages (RFC 8291, content coding aes128gcm from RFC 8188). */
object WebPushCrypto {

    private const val POINT_SIZE = 65
    private const val HEADER_SIZE = 16 + 4 + 1 + POINT_SIZE

    val curve: ECParameterSpec = AlgorithmParameters.getInstance("EC").run {
        init(ECGenParameterSpec("secp256r1"))
        getParameterSpec(ECParameterSpec::class.java)
    }

    fun encodePoint(key: ECPublicKey): ByteArray =
        byteArrayOf(4) + fixed(key.w.affineX) + fixed(key.w.affineY)

    fun decrypt(body: ByteArray, privateKey: PrivateKey, publicPoint: ByteArray, auth: ByteArray): ByteArray {
        require(body.size > HEADER_SIZE + 16) { "message is too short" }
        val buffer = ByteBuffer.wrap(body)
        val salt = ByteArray(16).also { buffer.get(it) }
        val recordSize = buffer.int
        require(buffer.get().toInt() == POINT_SIZE) { "unexpected sender key" }
        val senderPoint = ByteArray(POINT_SIZE).also { buffer.get(it) }
        val sealed = ByteArray(buffer.remaining()).also { buffer.get(it) }
        require(sealed.size <= recordSize) { "only single-record messages are supported" }

        val shared = KeyAgreement.getInstance("ECDH").run {
            init(privateKey)
            doPhase(decodePoint(senderPoint), true)
            generateSecret()
        }
        val keyInfo = "WebPush: info\u0000".toByteArray() + publicPoint + senderPoint
        val inputKey = hkdf(auth, shared, keyInfo, 32)
        val contentKey = hkdf(salt, inputKey, "Content-Encoding: aes128gcm\u0000".toByteArray(), 16)
        val nonce = hkdf(salt, inputKey, "Content-Encoding: nonce\u0000".toByteArray(), 12)

        val padded = Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.DECRYPT_MODE, SecretKeySpec(contentKey, "AES"), GCMParameterSpec(128, nonce))
            doFinal(sealed)
        }
        val end = padded.indexOfLast { it.toInt() != 0 }
        require(end >= 0 && padded[end].toInt() == 2) { "wrong padding" }
        return padded.copyOf(end)
    }

    private fun decodePoint(point: ByteArray): ECPublicKey {
        require(point[0].toInt() == 4) { "compressed keys are not supported" }
        val x = BigInteger(1, point.copyOfRange(1, 33))
        val y = BigInteger(1, point.copyOfRange(33, 65))
        val p = (curve.curve.field as java.security.spec.ECFieldFp).p
        val right = x.pow(3).add(curve.curve.a.multiply(x)).add(curve.curve.b).mod(p)
        require(x < p && y < p && y.multiply(y).mod(p) == right) { "sender key is not on the curve" }
        return KeyFactory.getInstance("EC").generatePublic(ECPublicKeySpec(ECPoint(x, y), curve)) as ECPublicKey
    }

    private fun fixed(value: BigInteger): ByteArray {
        val bytes = value.toByteArray().dropWhile { it.toInt() == 0 }.toByteArray()
        return ByteArray(32 - bytes.size) + bytes
    }

    /** HKDF-SHA256 for outputs of at most one hash block. */
    private fun hkdf(salt: ByteArray, input: ByteArray, info: ByteArray, size: Int): ByteArray =
        hmac(hmac(salt, input), info + 1).copyOf(size)

    private fun hmac(key: ByteArray, data: ByteArray): ByteArray =
        Mac.getInstance("HmacSHA256").run {
            init(SecretKeySpec(key, "HmacSHA256"))
            doFinal(data)
        }
}
