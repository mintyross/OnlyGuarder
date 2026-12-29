package dev.onlyguarder.viewer

import org.json.JSONObject
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/** The key of this phone. The private half can be used, but nobody can read it out. */
interface DeviceKey {
    val publicKey: String
    fun sign(text: String): String
}

/**
 * The rules of pairing for a phone. server/app/pairing.py describes them, and the tests of both check
 * server/tests/pairing_example.json. Everything that is not as it should be ends in an exception.
 */
class Pairing(val introducer: String, secret: String, private val fingerprint: String) {
    val number: String
    private val toServer: ByteArray
    private val toDevice: ByteArray

    init {
        val start = hmac(CONTEXT.toByteArray(), P256.fromText(secret))
        // One round of HKDF gives 32 bytes, and no part needs more
        fun part(name: String) = hmac(start, "$name\n$introducer".toByteArray() + 1)
        number = P256.toText(part("number").copyOf(16))
        toServer = part("to server")
        toDevice = part("to device")
    }

    fun request(key: DeviceKey, name: String): String {
        val body = JSONObject().put("key", key.publicKey).put("kind", "phone").put("name", name).toString()
        val message = JSONObject().put("body", body).put("signature", key.sign(signedText("request", key.publicKey, body)))
        val nonce = ByteArray(NONCE_BYTES).also { SecureRandom().nextBytes(it) }
        return P256.toText(nonce + aes(Cipher.ENCRYPT_MODE, toServer, "request", nonce).doFinal(message.toString().toByteArray()))
    }

    /** Reads the server's first message and returns the server's key, which the code has announced. */
    fun readWaiting(sealed: String, deviceKey: String): String = read("waiting", sealed, deviceKey, null).getString("key")

    fun readResult(sealed: String, deviceKey: String, serverKey: String): JSONObject = read("result", sealed, deviceKey, serverKey)

    private fun read(name: String, sealed: String, deviceKey: String, serverKey: String?): JSONObject {
        val data = P256.fromText(sealed)
        require(data.size > NONCE_BYTES) { "too short" }
        val plain = aes(Cipher.DECRYPT_MODE, toDevice, name, data.copyOf(NONCE_BYTES)).doFinal(data, NONCE_BYTES, data.size - NONCE_BYTES)
        val message = JSONObject(String(plain))
        val body = message.getString("body")
        val signer = serverKey ?: JSONObject(body).getString("key")
        require(fingerprintOf(signer) == fingerprint) { "another server" }
        require(P256.isSigned(signer, message.getString("signature"), signedText(name, deviceKey, body))) { "wrong signature" }
        return JSONObject(body)
    }

    private fun signedText(name: String, deviceKey: String, body: String) = "$CONTEXT\n$name\n$number\n$deviceKey\n$body"

    companion object {
        private const val CONTEXT = "onlyguarder-pairing-v1"
        private const val NONCE_BYTES = 12
        private val LINK = Regex("https://([a-z0-9.:-]+)/#([A-Za-z0-9_-]{22})([A-Za-z0-9_-]{22})")
        // Only addresses at Cloudflare are accepted, like on the home server
        private val INTRODUCER = Regex("[a-z0-9-]{1,63}\\.[a-z0-9-]{1,63}\\.workers\\.dev")
        private val LOCAL_INTRODUCER = Regex("127\\.0\\.0\\.1:\\d{1,5}")

        /** Reads the link of a QR code, and returns null for every other text. */
        fun ofLink(link: String, allowLocal: Boolean = false): Pairing? {
            val (host, secret, fingerprint) = LINK.matchEntire(link.trim())?.destructured ?: return null
            if (!INTRODUCER.matches(host) && !(allowLocal && LOCAL_INTRODUCER.matches(host))) return null
            return runCatching { Pairing(host, secret, fingerprint) }.getOrNull()
        }

        fun fingerprintOf(publicKey: String): String =
            P256.toText(MessageDigest.getInstance("SHA-256").digest(P256.fromText(publicKey)).copyOf(16))

        /** The address of a paired device at the introducer, see introducer/src/device.js. */
        fun devicePath(key: DeviceKey, introducer: String, id: String, time: Long): String =
            "/device?id=$id&time=$time&signature=" + key.sign("onlyguarder-introducer-v1\ndevice\n$introducer\n$id\n$time")

        private fun hmac(key: ByteArray, data: ByteArray): ByteArray =
            Mac.getInstance("HmacSHA256").run { init(SecretKeySpec(key, "HmacSHA256")); doFinal(data) }

        private fun aes(mode: Int, key: ByteArray, name: String, nonce: ByteArray): Cipher =
            Cipher.getInstance("AES/GCM/NoPadding").apply {
                init(mode, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
                updateAAD(name.toByteArray())
            }
    }
}
