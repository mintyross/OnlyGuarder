package dev.onlyguarder.pushtest

import android.content.Context
import android.util.Base64
import org.json.JSONObject
import java.io.File
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.SecureRandom
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.PKCS8EncodedKeySpec
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Keeps the keys and results of the test. A real app should protect the private key with the Android Keystore. */
class Store(context: Context) {

    private val prefs = context.getSharedPreferences("push", Context.MODE_PRIVATE)
    private val logFile = File(context.filesDir, "log.txt")
    private val subscriptionFile = File(context.filesDir, "subscription.json")

    init {
        if (!prefs.contains("private")) {
            val pair = KeyPairGenerator.getInstance("EC").run {
                initialize(ECGenParameterSpec("secp256r1"))
                generateKeyPair()
            }
            prefs.edit()
                .putString("private", encode(pair.private.encoded))
                .putString("public", encode(WebPushCrypto.encodePoint(pair.public as ECPublicKey)))
                .putString("auth", encode(ByteArray(16).also { SecureRandom().nextBytes(it) }))
                .commit()
        }
    }

    val privateKey: PrivateKey
        get() = KeyFactory.getInstance("EC").generatePrivate(PKCS8EncodedKeySpec(decode("private")))
    val publicPoint: ByteArray get() = decode("public")
    val auth: ByteArray get() = decode("auth")
    val subscription: String? get() = subscriptionFile.takeIf { it.exists() }?.readText()
    val log: String get() = logFile.takeIf { it.exists() }?.readText().orEmpty()

    fun saveToken(token: String) {
        val keys = JSONObject().put("p256dh", prefs.getString("public", "")).put("auth", prefs.getString("auth", ""))
        subscriptionFile.writeText(
            JSONObject().put("endpoint", "https://fcm.googleapis.com/fcm/send/$token").put("keys", keys).toString()
        )
    }

    fun addLog(line: String) {
        val time = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.ROOT).format(Date())
        logFile.appendText("$time  $line\n")
    }

    private fun encode(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

    private fun decode(name: String): ByteArray =
        Base64.decode(prefs.getString(name, ""), Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
}
