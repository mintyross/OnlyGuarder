package dev.onlyguarder.viewer

import android.content.Context
import android.os.Build
import org.json.JSONObject
import java.io.IOException

/** Why a pairing did not work. The message is meant for the person. */
class PairingProblem(message: String) : IOException(message)

/**
 * Pairs this phone with the home, and uses the connection to the introducer while the app is open. [onChange]
 * is called on other threads whenever [status] has changed.
 */
class PairedHome(private val context: Context, private val store: HomeStore, private val onChange: () -> Unit) {
    private var user: HomeLine.User? = null

    @Volatile
    private var pairingLine: IntroducerLine? = null

    @Volatile
    private var isCancelled = false

    val isPaired: Boolean get() = store.pairedId != null

    @Volatile
    var status: String = if (isPaired) CONNECTING else "This phone is not paired."
        private set(text) {
            field = text
            onChange()
        }

    // The connection of a paired phone

    @Synchronized
    fun start() {
        if (user != null || !isPaired) return
        status = CONNECTING
        user = HomeLine.User(onStatus = { status = it }).also { HomeLine.enter(context, it) }
    }

    @Synchronized
    fun stop() {
        user?.let(HomeLine::leave)
        user = null
    }

    // Pairing

    fun cancelPairing() {
        isCancelled = true
        pairingLine?.let { runCatching { it.close() } }
    }

    /**
     * Pairs this phone with the home of this code, and returns when it is done. [waiting] is called when the
     * home has answered and a person must press Add there. Without a known home, the home of the code becomes it.
     * Returns whether home wants to send alerts to this phone, or null when it did not say so.
     */
    fun pair(link: String, waiting: () -> Unit): Boolean? {
        val pairing = Pairing.ofLink(link, allowLocal = BuildConfig.DEBUG)
            ?: throw PairingProblem("This is not a code for this app. Make one in the viewer, under My security.")
        val key = PhoneKey.create()
        var done = false
        isCancelled = false
        try {
            val name = "Android phone (${Build.MODEL}), OnlyGuarder Viewer".take(60)
            val current = try {
                IntroducerLine(pairing.introducer, "/device?pairing=${pairing.number}", HomeLine.appName, HomeLine.isEncrypted(pairing.introducer))
            } catch (_: IOException) {
                throw PairingProblem("There is no connection. Check that this phone is on the internet, and try again.")
            }
            pairingLine = current
            return current.use {
                val sealed = pairing.request(key, name)
                it.send(JSONObject().put("type", "pairing").put("data", sealed))
                val serverKey = pairing.readWaiting(nextSealed(it), key.publicKey)
                if (store.key != null && store.key != serverKey) {
                    throw PairingProblem("This code belongs to another home. To change to it, first choose \"Forget this home\".")
                }
                waiting()
                val result = pairing.readResult(nextSealed(it), key.publicKey, serverKey)
                if (result.optBoolean("refused")) throw PairingProblem("This phone was not added, because somebody pressed Refuse.")
                stop()
                HomeLine.close()
                // The alerts belonged to the old pairing
                AlertStore(context).clear()
                store.paired(pairing.introducer, result.getString("id"), key.name)
                if (store.key == null) learnHome(serverKey, result)
                done = true
                if (result.has("alerts")) result.getBoolean("alerts") else null
            }
        } catch (problem: PairingProblem) {
            throw problem
        } catch (_: IOException) {
            throw PairingProblem(if (isCancelled) "The pairing was cancelled." else "The connection was lost. Make a new code and try again.")
        } catch (_: Exception) {
            throw PairingProblem("The answer did not come from your home, so this phone was not paired. Make a new code.")
        } finally {
            pairingLine = null
            PhoneKey.keepOnly(store.pairedKey)
            if (!done) onChange()
        }
    }

    private fun learnHome(serverKey: String, result: JSONObject) {
        store.key = serverKey
        val sent = result.optJSONArray("home")
        store.addresses = (0 until (sent?.length() ?: 0)).mapNotNull { HomeAddress.parse(sent!!.optString(it)) }.distinct().take(2)
    }

    private fun nextSealed(line: IntroducerLine): String {
        while (true) {
            val message = line.next() ?: throw PairingProblem("The code has ended. Make a new one.")
            when (message.optString("type")) {
                "pairing" -> return message.getString("data")
                "refused" -> throw PairingProblem(
                    if (message.optString("error") == "code used") {
                        "Code already used. Another device was faster. If that was not you, press Refuse in the viewer and make a new code."
                    } else {
                        "This code is too old or was replaced. Make a new one."
                    }
                )
            }
        }
    }

    fun forget() {
        stop()
        HomeLine.close()
        AlertStore(context).clear()
        store.forgetPairing()
        PhoneKey.keepOnly(null)
        status = "This phone is not paired."
    }

    private companion object {
        const val CONNECTING = "Paired. Connecting…"
    }
}
