package dev.onlyguarder.viewer

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/** A key in Android's key store. It never leaves the phone, also not in a backup. */
class PhoneKey private constructor(val name: String) : DeviceKey {
    private val entry = store().getEntry(name, null) as KeyStore.PrivateKeyEntry
    override val publicKey: String = P256.keyText(entry.certificate.publicKey)

    override fun sign(text: String): String = Signature.getInstance("SHA256withECDSA").run {
        initSign(entry.privateKey as PrivateKey)
        update(text.toByteArray())
        P256.toText(P256.shortForm(sign()))
    }

    companion object {
        private const val STORE = "AndroidKeyStore"
        private const val PAIRING = "pairing-"

        private fun store() = KeyStore.getInstance(STORE).apply { load(null) }

        fun create(): PhoneKey {
            val name = "$PAIRING${System.currentTimeMillis()}"
            KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, STORE).run {
                initialize(
                    KeyGenParameterSpec.Builder(name, KeyProperties.PURPOSE_SIGN)
                        .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                        .setDigests(KeyProperties.DIGEST_SHA256).build()
                )
                generateKeyPair()
            }
            return PhoneKey(name)
        }

        fun load(name: String): PhoneKey? = runCatching { PhoneKey(name) }.getOrNull()

        /** Deletes all keys of pairings except this one, also those of a pairing that was interrupted. */
        fun keepOnly(name: String?) {
            val store = store()
            store.aliases().toList().filter { it.startsWith(PAIRING) && it != name }.forEach(store::deleteEntry)
        }
    }
}
