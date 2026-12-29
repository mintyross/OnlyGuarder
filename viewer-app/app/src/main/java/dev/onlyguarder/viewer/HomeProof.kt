package dev.onlyguarder.viewer

import java.security.MessageDigest
import java.security.SecureRandom

/** The home server's answer to a challenge. server/app/keys.py describes the signed text. */
class HomeProof(val key: String, val viewerSha256: String, private val signature: String) {

    /** Says whether the owner of [key] signed this answer for this challenge. */
    fun isValid(challenge: String): Boolean = P256.isSigned(key, signature, "onlyguarder-viewer-app-v1\n$challenge\n$viewerSha256")

    companion object {
        fun newChallenge(): String = P256.toText(ByteArray(32).also { SecureRandom().nextBytes(it) })

        fun sha256(data: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }
    }
}
