package dev.onlyguarder.viewer

import android.os.Build
import org.json.JSONObject
import java.io.IOException
import kotlin.concurrent.thread

/** Why a pairing did not work. The message is meant for the person. */
class PairingProblem(message: String) : IOException(message)

/**
 * Pairs this phone with the home, and keeps a connection to the introducer while the app is open. [onChange]
 * is called on other threads whenever [status] has changed.
 */
class PairedHome(private val store: HomeStore, private val appName: String, private val onChange: () -> Unit) {
    private var connection: HomeConnection? = null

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
        if (connection != null || !isPaired) return
        status = CONNECTING
        val next = HomeConnection { status = it }
        connection = next
        thread(name = "paired-home", isDaemon = true) {
            val key = store.pairedKey?.let(PhoneKey::load)
            val introducer = store.introducer
            val id = store.pairedId
            if (key == null || introducer == null || id == null) {
                next.say("The key of this phone is gone. Pair the phone again.")
            } else {
                next.run { time -> IntroducerLine(introducer, Pairing.devicePath(key, introducer, id, time), appName, isEncrypted(introducer)) }
            }
        }
    }

    @Synchronized
    fun stop() {
        connection?.stop()
        connection = null
    }

    @Synchronized
    fun networkChanged() {
        connection?.networkChanged()
    }

    // Pairing

    fun cancelPairing() {
        isCancelled = true
        pairingLine?.let { runCatching { it.close() } }
    }

    /**
     * Pairs this phone with the home of this code, and returns when it is done. [waiting] is called when the
     * home has answered and a person must press Add there. Without a known home, the home of the code becomes it.
     */
    fun pair(link: String, waiting: () -> Unit) {
        val pairing = Pairing.ofLink(link, allowLocal = BuildConfig.DEBUG)
            ?: throw PairingProblem("This is not a code for this app. Make one in the viewer, under My security.")
        val key = PhoneKey.create()
        var done = false
        isCancelled = false
        try {
            val name = "Android phone (${Build.MODEL}), OnlyGuarder Viewer".take(60)
            val current = try {
                IntroducerLine(pairing.introducer, "/device?pairing=${pairing.number}", appName, isEncrypted(pairing.introducer))
            } catch (_: IOException) {
                throw PairingProblem("There is no connection. Check that this phone is on the internet, and try again.")
            }
            pairingLine = current
            current.use {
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
                store.paired(pairing.introducer, result.getString("id"), key.name)
                if (store.key == null) learnHome(serverKey, result)
                done = true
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
        store.forgetPairing()
        PhoneKey.keepOnly(null)
        status = "This phone is not paired."
    }

    private fun isEncrypted(introducer: String) = !(BuildConfig.DEBUG && introducer.startsWith("127.0.0.1:"))

    private companion object {
        const val CONNECTING = "Paired. Connecting…"
    }
}
