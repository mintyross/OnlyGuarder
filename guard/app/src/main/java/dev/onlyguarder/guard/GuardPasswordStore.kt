package dev.onlyguarder.guard

import android.content.Context
import android.util.Base64
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/** Stores a salted PBKDF2 hash for the local app lock. The password itself is never persisted. */
object GuardPasswordStore {
    private const val PREFS = "guard_screen_lock"
    private const val SALT_KEY = "salt"
    private const val HASH_KEY = "hash"
    private const val MIN_PASSWORD_LENGTH = 8
    private const val SALT_BYTES = 16
    private const val HASH_BITS = 256
    private const val ITERATIONS = 120_000
    private const val KDF = "PBKDF2WithHmacSHA1"

    fun hasPassword(context: Context): Boolean {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return !prefs.getString(SALT_KEY, null).isNullOrBlank() &&
            !prefs.getString(HASH_KEY, null).isNullOrBlank()
    }

    /** Saves only a random salt and a PBKDF2 hash. Passwords must be at least eight characters. */
    fun setPassword(context: Context, password: String) {
        check(!hasPassword(context)) { "A screen-lock password is already set." }
        require(password.length >= MIN_PASSWORD_LENGTH) {
            "Password must be at least $MIN_PASSWORD_LENGTH characters."
        }

        val salt = ByteArray(SALT_BYTES).also(SecureRandom()::nextBytes)
        val hash = derive(password, salt)
        val saved = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(SALT_KEY, Base64.encodeToString(salt, Base64.NO_WRAP))
            .putString(HASH_KEY, Base64.encodeToString(hash, Base64.NO_WRAP))
            .commit()
        salt.fill(0)
        hash.fill(0)
        check(saved) { "Could not save the screen-lock password hash." }
    }

    fun verifyPassword(context: Context, password: String): Boolean {
        // Some phones throw an error for an empty password
        if (password.isEmpty()) return false
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val encodedSalt = prefs.getString(SALT_KEY, null) ?: return false
        val encodedHash = prefs.getString(HASH_KEY, null) ?: return false
        val salt = try {
            Base64.decode(encodedSalt, Base64.NO_WRAP)
        } catch (_: IllegalArgumentException) {
            return false
        }
        val expected = try {
            Base64.decode(encodedHash, Base64.NO_WRAP)
        } catch (_: IllegalArgumentException) {
            salt.fill(0)
            return false
        }
        if (salt.size != SALT_BYTES || expected.size * 8 != HASH_BITS) {
            salt.fill(0)
            expected.fill(0)
            return false
        }

        val actual = derive(password, salt)
        val matches = MessageDigest.isEqual(expected, actual)
        salt.fill(0)
        expected.fill(0)
        actual.fill(0)
        return matches
    }

    private fun derive(password: String, salt: ByteArray): ByteArray {
        val chars = password.toCharArray()
        val spec = PBEKeySpec(chars, salt, ITERATIONS, HASH_BITS)
        chars.fill('\u0000')
        return try {
            SecretKeyFactory.getInstance(KDF).generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }
}
