package dev.onlyguarder.viewer

import android.content.Context
import android.os.Build
import org.json.JSONObject
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * The only connection of the app to the introducer. The open app, alerts and the checks share it, because the
 * introducer closes a connection when the same phone makes another one.
 */
object HomeLine {
    /** Both are called on other threads and must not wait. */
    class User(val onStatus: (String) -> Unit = {}, val onMessage: (JSONObject) -> Unit = {})

    val appName = "OnlyGuarderViewer/${BuildConfig.VERSION_NAME} (Android ${Build.VERSION.RELEASE})"
    private const val STAYS_OPEN_MS = 3_000L
    private val users = CopyOnWriteArrayList<User>()
    private val timer = Executors.newSingleThreadScheduledExecutor { run -> Thread(run, "home-line").apply { isDaemon = true } }
    private var connection: HomeConnection? = null

    // Not behind the lock of this object, because the connection reports while it holds its own
    @Volatile
    private var status: String? = null

    @Volatile
    private var home: JSONObject? = null

    @Synchronized
    fun enter(context: Context, user: User) {
        users.add(user)
        if (connection == null) {
            begin(HomeStore(context.applicationContext))
        } else {
            status?.let(user.onStatus)
            home?.let(user.onMessage)
        }
    }

    /** The connection stays for a moment, so that alerts that follow quickly can use it too. */
    @Synchronized
    fun leave(user: User) {
        users.remove(user)
        val left = connection ?: return
        if (users.isEmpty()) timer.schedule({ closeIfUnused(left) }, STAYS_OPEN_MS, TimeUnit.MILLISECONDS)
    }

    @Synchronized
    private fun closeIfUnused(left: HomeConnection) {
        if (users.isEmpty() && connection === left) close()
    }

    @Synchronized
    fun close() {
        connection?.stop()
        connection = null
        status = null
        home = null
    }

    @Synchronized
    private fun hasEnded(ended: HomeConnection) {
        if (connection === ended) close()
    }

    @Synchronized
    fun networkChanged() {
        connection?.networkChanged()
    }

    /** Ends a pause between two tries, for a person who waits. */
    @Synchronized
    fun hurry() {
        connection?.hurry()
    }

    fun send(data: String): Boolean = synchronized(this) { connection }?.send(data) ?: false

    /** Says something to the introducer itself. */
    fun tell(message: JSONObject): Boolean = synchronized(this) { connection }?.tellIntroducer(message) ?: false

    private fun begin(store: HomeStore) {
        val next = HomeConnection(
            onMessage = { message ->
                home = message.takeIf { it.optString("type") == "home" } ?: home.takeUnless { message.optString("type") in listOf("lost", "refused") }
                for (user in users) user.onMessage(message)
            },
            report = { text ->
                status = text
                for (user in users) user.onStatus(text)
            },
        )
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
            hasEnded(next)
        }
    }

    /** For the way from outside, see Outside.kt. */
    class ForOutside(private val context: Context) : Introducer {
        private var user: User? = null

        override fun enter(hear: (JSONObject) -> Unit) {
            leave()
            user = User(onMessage = hear).also { enter(context, it) }
            hurry()
        }

        override fun leave() {
            user?.let(::leave)
            user = null
        }

        override fun send(data: String): Boolean = HomeLine.send(data)
    }

    fun isEncrypted(introducer: String) = !(BuildConfig.DEBUG && introducer.startsWith("127.0.0.1:"))
}
