package dev.onlyguarder.viewer

import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.SecureRandom
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.PKCS8EncodedKeySpec

/** An alert that the home server has signed for this phone. */
class Alert(val id: String, val kind: String, val title: String, val text: String, val sentAt: Long, val wantsAnswer: Boolean)

/** The keys that belong to one address at Google. All three are base64url. */
class PushKeys(val privateKey: String, val publicKey: String, val secret: String) {
    fun decrypt(message: ByteArray): String {
        val key = KeyFactory.getInstance("EC").generatePrivate(PKCS8EncodedKeySpec(P256.fromText(privateKey)))
        return String(WebPushCrypto.decrypt(message, key, P256.fromText(publicKey), P256.fromText(secret)))
    }

    fun toJson(): JSONObject = JSONObject().put("private", privateKey).put("public", publicKey).put("secret", secret)

    companion object {
        fun create(): PushKeys {
            val pair = KeyPairGenerator.getInstance("EC").run { initialize(ECGenParameterSpec("secp256r1")); generateKeyPair() }
            val secret = ByteArray(16).also(SecureRandom()::nextBytes)
            return PushKeys(P256.toText(pair.private.encoded), P256.toText(WebPushCrypto.encodePoint(pair.public as ECPublicKey)), P256.toText(secret))
        }

        fun ofJson(json: JSONObject) = PushKeys(json.getString("private"), json.getString("public"), json.getString("secret"))
    }
}

/** The form of the messages between this phone and its home. server/app/alerts.py describes all of them. */
object AlertMessages {
    private fun signedText(name: String, id: String, body: String) = "onlyguarder-alerts-v1\n$name\n$id\n$body"

    /** What this phone says. */
    fun sign(key: DeviceKey, id: String, name: String, body: JSONObject): String {
        val text = body.toString()
        return JSONObject().put("name", name).put("body", text).put("signature", key.sign(signedText(name, id, text))).toString()
    }

    /** What the home has answered, or null when it did not come from this home or is meant for another phone. */
    fun read(serverKey: String, id: String, data: String): Pair<String, JSONObject>? = runCatching {
        val message = JSONObject(data)
        val name = message.getString("name")
        val body = message.getString("body")
        if (P256.isSigned(serverKey, message.getString("signature"), signedText(name, id, body))) name to JSONObject(body) else null
    }.getOrNull()

    /** The alert and the keys that opened it, or null when it did not come from this home or is meant for another phone. */
    fun open(message: ByteArray, keys: List<PushKeys>, serverKey: String, id: String): Pair<Alert, PushKeys>? {
        for (key in keys) {
            val text = runCatching { key.decrypt(message) }.getOrNull() ?: continue
            return runCatching {
                val signed = JSONObject(text)
                val body = signed.getString("body")
                if (!P256.isSigned(serverKey, signed.getString("signature"), signedText("alert", id, body))) return null
                val alert = JSONObject(body).run {
                    Alert(getString("id"), getString("kind"), getString("title"), getString("text"), getLong("sent_at"), getBoolean("confirm"))
                }
                alert to key
            }.getOrNull()
        }
        return null
    }
}

/** Why something about the alerts did not work. The message is meant for the person. */
class AlertProblem(message: String, val isRemoved: Boolean = false, val isPassing: Boolean = false) : Exception(message)

fun JSONArray.texts(): List<String> = (0 until length()).map { getString(it) }
