package dev.onlyguarder.guard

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
import androidx.annotation.RequiresApi
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator

/**
 * The second way through the lock of the app. The password always stays the first one.
 * A key in Android's key store works only directly after Android has recognised the person, and the lock opens only when
 * the key has worked. Android ends the key when a finger is added to the phone, so whoever knows only the code of the phone
 * cannot open the lock with a finger of their own. The app never sees a fingerprint.
 */
object GuardFingerprint {
    private const val STORE = "AndroidKeyStore"
    private const val KEY = "screen-lock-fingerprint"
    private const val CIPHER = "AES/GCM/NoPadding"
    private const val CHANGED = "The fingerprints of this phone have changed. Use the password, and turn this on again under Device."
    private const val FAILED = "The fingerprint did not work. Use the password."

    private fun store() = KeyStore.getInstance(STORE).apply { load(null) }

    /** Null when this phone cannot do it, and otherwise whether it is turned on. */
    fun state(context: Context): Boolean? =
        if (Build.VERSION.SDK_INT < 28 || !isPossible(context)) null
        else runCatching { store().containsAlias(KEY) }.getOrDefault(false)

    fun turnOff() {
        runCatching { store().deleteEntry(KEY) }
    }

    @Suppress("DEPRECATION", "MissingPermission")
    @RequiresApi(28)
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

    @RequiresApi(28)
    private fun create() {
        val rules = KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_ENCRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setUserAuthenticationRequired(true)
            .setInvalidatedByBiometricEnrollment(true)
        // Every use needs the finger again. Before Android 11, this is the rule without any further word
        if (Build.VERSION.SDK_INT >= 30) rules.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
        KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE).run {
            init(rules.build())
            generateKey()
        }
    }

    /**
     * Android asks for the finger. With [turnsOn], a new key is made for it, which is kept only when the finger was recognised.
     * [onEnd] gets null when it was, and otherwise why not, which is empty when the person did not want to.
     * Nothing in here may end the app, because recording would end with it.
     */
    fun ask(activity: Activity, turnsOn: Boolean, cancel: CancellationSignal, onEnd: (String?) -> Unit) {
        if (Build.VERSION.SDK_INT < 28) return onEnd(FAILED)
        val giveUp = { words: String ->
            if (turnsOn) turnOff()
            onEnd(words)
        }
        try {
            if (turnsOn) create()
            val cipher = Cipher.getInstance(CIPHER).apply { init(Cipher.ENCRYPT_MODE, store().getKey(KEY, null)) }
            show(activity, turnsOn, cipher, cancel) { unlocked, words ->
                when {
                    unlocked == null -> giveUp(words)
                    runCatching { unlocked.doFinal(ByteArray(16)) }.isSuccess -> onEnd(null)
                    else -> giveUp(FAILED)
                }
            }
        } catch (_: KeyPermanentlyInvalidatedException) {
            turnOff()
            onEnd(CHANGED)
        } catch (_: Exception) {
            giveUp(FAILED)
        }
    }

    @RequiresApi(28)
    private fun show(activity: Activity, turnsOn: Boolean, cipher: Cipher, cancel: CancellationSignal, onEnd: (Cipher?, String) -> Unit) {
        val onMain = activity.mainExecutor
        val prompt = BiometricPrompt.Builder(activity)
            .setTitle(if (turnsOn) "Turn on the fingerprint" else "Unlock OnlyGuarder")
            .setNegativeButton(if (turnsOn) "Cancel" else "Use the password", onMain) { _, _ -> onEnd(null, "") }
        if (Build.VERSION.SDK_INT >= 30) prompt.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
        prompt.build().authenticate(
            BiometricPrompt.CryptoObject(cipher), cancel, onMain,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) = onEnd(result.cryptoObject?.cipher, FAILED)

                override fun onAuthenticationError(code: Int, words: CharSequence?) {
                    val isOwnWish = code == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED || code == BiometricPrompt.BIOMETRIC_ERROR_CANCELED
                    onEnd(null, if (isOwnWish) "" else words?.toString().orEmpty().ifEmpty { FAILED })
                }
            },
        )
    }
}
