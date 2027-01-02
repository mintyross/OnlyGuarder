package dev.onlyguarder.viewer

import android.annotation.TargetApi
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import org.json.JSONObject
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/** What the phone signs for a login with a fingerprint. server/app/fingerprint.py describes it. */
object FingerprintMessages {
    private val CHALLENGE = Regex("[A-Za-z0-9_-]{43}")

    /** Null for everything that the home server would not ask for. */
    fun signedText(name: String, serverKey: String, challenge: String): String? =
        if (name !in listOf("add", "login") || !CHALLENGE.matches(challenge)) null
        else "onlyguarder-fingerprint-v1\n$name\n$serverKey\n$challenge"
}

/**
 * The key for the login with a fingerprint. It lies in Android's key store, never leaves it, and signs only directly after
 * Android has recognised the person. Android ends it when a finger is added to the phone. The app never sees a fingerprint.
 *
 * The page hears {"key", "signature"}, {"problem"} with words for the person, or {} when the person did not want to.
 */
object Fingerprint {
    private const val STORE = "AndroidKeyStore"
    private const val NAME = "fingerprint-"
    private const val CHANGED = "The fingerprints of this phone have changed. Log in with your password, and turn the fingerprint login on again."
    private const val FAILED = "The fingerprint did not work. Use your password."

    private fun store() = KeyStore.getInstance(STORE).apply { load(null) }

    private fun names(store: KeyStore) = store.aliases().toList().filter { it.startsWith(NAME) }.sorted()

    /** "off" when this phone cannot do it, "none" before it was turned on, and "ready" after that. From every thread. */
    fun state(context: Context): String = when {
        Build.VERSION.SDK_INT < 28 || !isPossible(context) -> "off"
        runCatching { names(store()).isNotEmpty() }.getOrDefault(false) -> "ready"
        else -> "none"
    }

    fun forget() = keepOnly(null)

    private fun keepOnly(name: String?) {
        runCatching { store().let { store -> names(store).filter { it != name }.forEach(store::deleteEntry) } }
    }

    @Suppress("DEPRECATION", "MissingPermission")
    @TargetApi(28)
    private fun isPossible(context: Context): Boolean = runCatching {
        when {
            Build.VERSION.SDK_INT >= 30 ->
                context.getSystemService(BiometricManager::class.java).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) == BiometricManager.BIOMETRIC_SUCCESS
            Build.VERSION.SDK_INT >= 29 ->
                context.getSystemService(BiometricManager::class.java).canAuthenticate() == BiometricManager.BIOMETRIC_SUCCESS
            else -> context.packageManager.hasSystemFeature(PackageManager.FEATURE_FINGERPRINT) &&
                context.getSystemService(android.hardware.fingerprint.FingerprintManager::class.java).hasEnrolledFingerprints()
        }
    }.getOrDefault(false)

    @TargetApi(28)
    private fun create(): String {
        val name = "$NAME${System.currentTimeMillis()}"
        val rules = KeyGenParameterSpec.Builder(name, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .setUserAuthenticationRequired(true)
            .setInvalidatedByBiometricEnrollment(true)
        // Every signature needs the finger again. Before Android 11, this is the rule without any further word
        if (Build.VERSION.SDK_INT >= 30) rules.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
        KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, STORE).run {
            initialize(rules.build())
            generateKeyPair()
        }
        return name
    }

    /** With "add", a new key takes the place of an earlier one, but only after the finger was recognised. */
    @TargetApi(28)
    fun ask(activity: Activity, name: String, serverKey: String, challenge: String, answer: (JSONObject) -> Unit) {
        val adds = name == "add"
        val text = FingerprintMessages.signedText(name, serverKey, challenge) ?: return answer(problem(FAILED))
        var keyName: String? = null
        val giveUp = { words: String ->
            if (adds) keyName?.let { made -> runCatching { store().deleteEntry(made) } }
            answer(if (words.isEmpty()) JSONObject() else problem(words))
        }
        try {
            val used = if (adds) create() else names(store()).lastOrNull() ?: return answer(problem(FAILED))
            keyName = used
            val store = store()
            val publicKey = P256.keyText(store.getCertificate(used).publicKey)
            val signature = Signature.getInstance("SHA256withECDSA").apply { initSign(store.getKey(used, null) as PrivateKey) }
            show(activity, adds, signature, onDone = { unlocked ->
                runCatching {
                    unlocked.update(text.toByteArray())
                    JSONObject().put("key", publicKey).put("signature", P256.toText(P256.shortForm(unlocked.sign())))
                }.onSuccess {
                    if (adds) keepOnly(used)
                    answer(it)
                }.onFailure { giveUp(FAILED) }
            }, onEnd = giveUp)
        } catch (_: KeyPermanentlyInvalidatedException) {
            forget()
            answer(problem(CHANGED))
        } catch (_: Exception) {
            giveUp(FAILED)
        }
    }

    private fun problem(words: String) = JSONObject().put("problem", words)

    @TargetApi(28)
    private fun show(activity: Activity, adds: Boolean, signature: Signature, onDone: (Signature) -> Unit, onEnd: (String) -> Unit) {
        val onMain = activity.mainExecutor
        val prompt = BiometricPrompt.Builder(activity)
            .setTitle(if (adds) "Turn on the fingerprint login" else "Log in to OnlyGuarder")
            .setNegativeButton(if (adds) "Cancel" else "Use the password", onMain) { _, _ -> onEnd("") }
        if (Build.VERSION.SDK_INT >= 30) prompt.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
        prompt.build().authenticate(
            BiometricPrompt.CryptoObject(signature), CancellationSignal(), onMain,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    result.cryptoObject?.signature?.let(onDone) ?: onEnd(FAILED)
                }

                override fun onAuthenticationError(code: Int, words: CharSequence?) {
                    val isOwnWish = code == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED || code == BiometricPrompt.BIOMETRIC_ERROR_CANCELED
                    onEnd(if (isOwnWish) "" else words?.toString().orEmpty().ifEmpty { FAILED })
                }
            },
        )
    }
}
