package dev.onlyguarder.viewer

import org.json.JSONObject
import java.text.DateFormat
import java.util.Date
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/**
 * Keeps a connection to the introducer from [run] until [stop]. It works only once: every time the app is opened
 * makes a new one, so one that is still ending can never close or replace the connection of the next.
 * [report] gets the texts for the person, on the thread of [run], and nothing after [stop] has returned. [onMessage]
 * gets the messages for the app in the same way, and {"type":"lost"} when a connection has ended.
 */
class HomeConnection(private val onMessage: (JSONObject) -> Unit = {}, private val report: (String) -> Unit) {
    private val lock = ReentrantLock()
    private val woken = lock.newCondition()
    private var line: IntroducerLine? = null
    private var isStopped = false
    private var isNetworkNew = false

    fun stop() = lock.withLock {
        isStopped = true
        endLine()
    }

    /** Another network has new ways, so the old connection is given up at once. */
    fun networkChanged() = lock.withLock {
        isNetworkNew = true
        endLine()
    }

    /** Somebody waits for the connection, so a pause between two tries ends now. */
    fun hurry() = lock.withLock {
        if (line == null) isNetworkNew = true
        woken.signalAll()
    }

    private fun endLine() {
        line?.let { runCatching { it.close() } }
        woken.signalAll()
    }

    fun say(text: String) = lock.withLock { if (!isStopped) report(text) }

    private fun tell(message: JSONObject) = lock.withLock { if (!isStopped) onMessage(message) }

    private fun endAsRemoved() {
        say(REMOVED)
        tell(JSONObject().put("type", "refused").put("error", "unknown"))
    }

    /** Passes a text on to the home, from every thread. Returns false without a connection. */
    fun send(data: String): Boolean = tellIntroducer(JSONObject().put("type", "to_home").put("data", data))

    /** Says something to the introducer itself, from every thread. Returns false without a connection. */
    fun tellIntroducer(message: JSONObject): Boolean {
        val current = lock.withLock { line } ?: return false
        return runCatching { current.send(message) }.isSuccess
    }

    private fun isWanted() = lock.withLock { !isStopped }

    private fun pause(seconds: Long) = lock.withLock {
        // A network that came while the last try was still running must not wait for the end of the pause
        if (!isStopped && !isNetworkNew) woken.await(seconds, TimeUnit.SECONDS)
    }

    /** Returns after [stop], or when the home has removed this phone. [connect] gets the time to sign. */
    fun run(connect: (Long) -> IntroducerLine) {
        var failures = 0
        var clockDifference = 0L
        var newerThan = 0L
        while (isWanted()) {
            var again = false
            lock.withLock { isNetworkNew = false }
            try {
                // Every signature must have a later time than the last one
                val time = maxOf(System.currentTimeMillis() + clockDifference, newerThan + 1)
                connect(time).use { current ->
                    // When the app was left while this connection was being made, the loop ends at once and closes it
                    lock.withLock { line = current }
                    while (isWanted()) {
                        val message = current.next() ?: break
                        when (message.optString("type")) {
                            "home" -> {
                                failures = 0
                                say(describe(message))
                                tell(message)
                            }
                            "from_home", "home_missing" -> tell(message)
                            "refused" -> when (message.optString("error")) {
                                "time" -> if (clockDifference == 0L) {
                                    clockDifference = message.getLong("now") - System.currentTimeMillis()
                                    again = true
                                }
                                "used" -> if (message.getLong("newer_than") > newerThan) {
                                    newerThan = message.getLong("newer_than")
                                    again = true
                                }
                                "unknown" -> { endAsRemoved(); return }
                            }
                        }
                    }
                    if (current.closedWith == CLOSED_REMOVED) { endAsRemoved(); return }
                }
            } catch (_: Exception) {
                // Without internet, or a damaged answer. Both are tried again
            } finally {
                lock.withLock { line = null }
                tell(JSONObject().put("type", "lost"))
            }
            if (again) continue
            say("Paired, but there is no connection from outside at the moment.")
            pause(PAUSES_S[minOf(failures++, PAUSES_S.size - 1)])
        }
    }

    private fun describe(message: JSONObject): String {
        if (!message.getBoolean("silent")) return "Paired and connected to your home."
        return silentSince(if (message.isNull("since")) null else message.getLong("since"))
    }

    companion object {
        private const val CLOSED_REMOVED = 4004
        const val REMOVED = "This phone was removed. To use it again, pair it again at home."
        private val PAUSES_S = longArrayOf(2, 5, 15, 60, 300)

        fun silentSince(since: Long?): String {
            if (since == null) return "Your home is silent."
            val isRecent = System.currentTimeMillis() - since < 20 * 3_600_000L
            val format = if (isRecent) DateFormat.getTimeInstance(DateFormat.SHORT) else DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT)
            return "Your home has been silent since ${format.format(Date(since))}."
        }
    }
}
