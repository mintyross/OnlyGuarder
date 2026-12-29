package dev.onlyguarder.viewer

import org.json.JSONObject
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * One conversation with the home through the introducer, for one thread. [hear] gets everything that the introducer
 * says, on any thread, and [send] passes a text on to the home and says whether there was a connection for it.
 */
class HomeTalk(private val key: DeviceKey, private val serverKey: String, private val id: String, private val send: (String) -> Boolean) {
    private val heard = LinkedBlockingQueue<JSONObject>()

    fun hear(message: JSONObject) {
        heard.add(message)
    }

    private fun next(ends: Long): JSONObject? = heard.poll(maxOf(0, ends - System.nanoTime()), TimeUnit.NANOSECONDS)

    /** Waits for the connection. Returns what the introducer knows about the home, or null when there is no way to it. */
    fun waitForHome(seconds: Long): JSONObject? {
        val ends = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
        while (true) {
            val message = next(ends) ?: return null
            when (message.optString("type")) {
                "home" -> return message
                "refused" -> throw AlertProblem(HomeConnection.REMOVED, isRemoved = true)
            }
        }
    }

    fun say(name: String, body: JSONObject): Boolean = send(AlertMessages.sign(key, id, name, body.put("time", nextTime())))

    /** Waits for this answer. Other messages in between, also those with a wrong signature, are left out. */
    fun answer(name: String, seconds: Long): JSONObject? {
        val ends = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
        while (true) {
            val message = next(ends) ?: return null
            when (message.optString("type")) {
                "from_home" -> AlertMessages.read(serverKey, id, message.optString("data"))?.let { (said, body) -> if (said == name) return body }
                "home_missing" -> throw AlertProblem(HOME_MISSING, isPassing = true)
                "refused" -> throw AlertProblem(HomeConnection.REMOVED, isRemoved = true)
            }
        }
    }

    fun ask(name: String, body: JSONObject, answer: String): JSONObject {
        if (!say(name, body)) throw AlertProblem(NO_CONNECTION, isPassing = true)
        val said = answer(answer, ANSWER_S)
            ?: throw AlertProblem("Your home does not answer. Update the server, and then run the setup again in the viewer, under Outside connection.", isPassing = true)
        // Home accepts only later times than before, also when the clock of this phone was changed
        if (said.optString("refused") != "time") return said
        if (lastTime >= said.getLong("newer_than") + 1) return said
        lastTime = said.getLong("newer_than")
        body.remove("time")
        return ask(name, body, answer)
    }

    companion object {
        const val NO_CONNECTION = "There is no connection to your home at the moment. Try again later."
        const val HOME_MISSING = "Your home is not connected at the moment. Try again later."
        private const val ANSWER_S = 10L
        private var lastTime = 0L

        @Synchronized
        private fun nextTime(): Long = maxOf(System.currentTimeMillis(), lastTime + 1).also { lastTime = it }
    }
}
