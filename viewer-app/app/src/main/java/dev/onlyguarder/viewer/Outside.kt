package dev.onlyguarder.viewer

import org.json.JSONObject
import java.io.Closeable
import java.io.IOException
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** The direct connections of one line, each with a number from 0. No function waits. */
interface Links : Closeable {
    fun offer(number: Int)
    fun accept(number: Int, answer: String)

    /** Sends a message through the connection with the least waiting. */
    fun put(message: ByteArray)

    /** Called on other threads. */
    interface Events {
        fun offered(number: Int, sdp: String)
        fun opened(number: Int)
        fun ended(number: Int, wasOpen: Boolean)
        fun took(message: ByteArray)
    }
}

/** The connection to the introducer, as far as the way from outside needs it. */
interface Introducer {
    /** [hear] gets what the introducer says, on other threads, and first how the home is as soon as that is known. */
    fun enter(hear: (JSONObject) -> Unit)
    fun leave()
    fun send(data: String): Boolean
}

/** The pairing of this phone. */
class PairedPhone(val key: DeviceKey, val id: String, val serverKey: String)

/** The second way to the home server, used when home does not answer in the network of the phone. */
interface OutsideWay {
    val isPossible: Boolean

    /** Sends a request to the home server, and opens the line before that if there is none. Waits, so not on the main thread. */
    fun exchange(method: String, path: String, headers: Map<String, String>, body: ByteArray?, timeoutMs: Long): Answer

    /** The headers that a login from outside needs. */
    fun loginProof(): Map<String, String>

    /** Ends the line, and an opening that is still going on. From every thread, and without waiting. */
    fun end()
}

/** Opens a line to the home through the introducer, and keeps it until it breaks or [end] is called. */
class Outside(
    private val phone: () -> PairedPhone?,
    private val introducer: Introducer,
    private val makeLinks: (Links.Events) -> Links,
    private val waits: Waits = Waits(),
) : OutsideWay {
    /** In milliseconds */
    class Waits(val introducer: Long = 10_000, val offer: Long = 5_000, val answer: Long = 15_000, val direct: Long = 15_000)

    /** Something that the opening waits for */
    private sealed class News {
        class Said(val message: JSONObject) : News()
        class Offered(val sdp: String) : News()
        object Opened : News()
        object NoDirectWay : News()
        object Ended : News()
    }

    private inner class Line(phone: PairedPhone) : Links.Events {
        val news = LinkedBlockingQueue<News>()
        private val links = makeLinks(this)
        private val tunnel = Tunnel(links::put) { number, sdp -> if (sdp != null) links.accept(number, sdp) }
        val https = HomeHttps(phone.serverKey, tunnel::open)

        @Volatile
        var hasEnded = false
            private set

        init {
            links.offer(0)
        }

        fun accept(answer: String) = links.accept(0, answer)

        override fun offered(number: Int, sdp: String) {
            if (number == 0) news.add(News.Offered(sdp)) else tunnel.offer(number, sdp)
        }

        override fun opened(number: Int) {
            if (number != 0) return
            news.add(News.Opened)
            // The others make it faster, and nothing waits for them
            for (more in 1 until LINKS) links.offer(more)
        }

        /** One that never worked is only missing. One that worked has perhaps lost pieces, so the whole line ends. */
        override fun ended(number: Int, wasOpen: Boolean) {
            if (wasOpen) end() else if (number == 0) news.add(News.NoDirectWay)
        }

        override fun took(message: ByteArray) = tunnel.take(message)

        fun end() {
            hasEnded = true
            news.add(News.Ended)
            tunnel.end()
            https.close()
            links.close()
        }
    }

    // Held while a line is opened, so several requests wait for the same one
    private val opening = Any()

    @Volatile
    private var line: Line? = null
    private var isReady = false
    private var lastTime = 0L

    override val isPossible: Boolean get() = phone() != null

    override fun end() {
        line?.end()
    }

    override fun exchange(method: String, path: String, headers: Map<String, String>, body: ByteArray?, timeoutMs: Long): Answer {
        val line = openLine()
        try {
            return line.https.exchange(method, path, headers, body, timeoutMs)
        } catch (error: IOException) {
            if (!SecureStream.isFalseKey(error)) throw error
            line.end()
            throw OutsideProblem(FALSE_SERVER, isLasting = true).apply { initCause(error) }
        }
    }

    override fun loginProof(): Map<String, String> {
        val known = phone() ?: throw OutsideProblem(HomeConnection.REMOVED, isLasting = true)
        val answer = exchange("GET", "/remote/challenge", emptyMap(), null, CHALLENGE_WAIT_MS)
        val text = answer.text()
        if (answer.status != 200) throw IOException("no challenge")
        return OutsideMessages.loginProof(known.key, known.id, runCatching { JSONObject(text).getString("challenge") }.getOrElse { throw IOException("no challenge") })
    }

    private fun openLine(): Line = synchronized(opening) {
        line?.takeIf { isReady && !it.hasEnded }?.let { return it }
        val known = phone() ?: throw OutsideProblem(HomeConnection.REMOVED, isLasting = true)
        isReady = false
        line?.end()
        // It looks for the addresses of the phone while the introducer is asked how the home is
        val next = Line(known)
        line = next
        try {
            introducer.enter { next.news.add(News.Said(it)) }
            try {
                next.accept(ask(next, known))
            } finally {
                introducer.leave()
            }
            waitFor(next, waits.direct) { it is News.Opened } ?: throw OutsideProblem(NO_DIRECT_WAY, isLasting = true)
            isReady = true
            return next
        } catch (problem: Throwable) {
            next.end()
            throw problem
        }
    }

    /** The next news that [matters], or null when the time is over. */
    private fun waitFor(line: Line, ms: Long, matters: (News) -> Boolean): News? {
        val until = System.nanoTime() + ms * 1_000_000
        while (true) {
            val news = line.news.poll(maxOf(0, until - System.nanoTime()), TimeUnit.NANOSECONDS) ?: return null
            when {
                news is News.Ended -> throw IOException("the line has ended")
                news is News.NoDirectWay -> throw OutsideProblem(NO_DIRECT_WAY, isLasting = true)
                news is News.Said && news.message.optString("type") == "refused" && news.message.optString("error") == "unknown" -> throw OutsideProblem(HomeConnection.REMOVED, isLasting = true)
                matters(news) -> return news
            }
        }
    }

    /** Returns the answer of home to the offer of the first connection. */
    private fun ask(line: Line, phone: PairedPhone): String {
        var offer: String? = null
        var clockDifference = 0L
        var wasLost = false

        fun waitForHome() {
            val said = waitFor(line, waits.introducer) { news ->
                if (news is News.Offered) offer = news.sdp
                news is News.Said && news.message.optString("type") == "home"
            } as News.Said? ?: throw OutsideProblem(NO_INTERNET)
            if (said.message.optBoolean("silent")) throw OutsideProblem(HomeConnection.silentSince(said.message.optLong("since", 0).takeIf { it > 0 }))
        }

        waitForHome()
        while (true) {
            val sdp = offer ?: (waitFor(line, waits.offer) { it is News.Offered } as News.Offered?)?.sdp ?: throw OutsideProblem(NO_DIRECT_WAY, isLasting = true)
            offer = sdp
            val time = maxOf(System.currentTimeMillis() + clockDifference, lastTime + 1)
            lastTime = time
            var answer: JSONObject? = null
            val isSent = introducer.send(OutsideMessages.connect(phone.key, phone.id, time, sdp))
            val said = if (!isSent) null else waitFor(line, waits.answer) { news ->
                val message = (news as? News.Said)?.message
                when (message?.optString("type")) {
                    "from_home" -> {
                        answer = OutsideMessages.connected(phone.serverKey, phone.id, time, message.optString("data"))
                        answer != null
                    }
                    "home_missing", "lost" -> true
                    else -> false
                }
            }
            val type = (said as News.Said?)?.message?.optString("type")
            if (type == "home_missing") throw OutsideProblem(HOME_MISSING)
            if (!isSent || type == "lost") {
                // The connection to the introducer broke off. It comes back by itself, and home is asked once more
                if (wasLost) throw OutsideProblem(NO_INTERNET)
                wasLost = true
                waitForHome()
                continue
            }
            val body = answer ?: throw OutsideProblem(NO_ANSWER, isSilent = true)
            body.optString("answer").ifEmpty { null }?.let { return it }
            when (body.optString("refused")) {
                "off" -> throw OutsideProblem(TURNED_OFF, isLasting = true)
                "account" -> throw OutsideProblem(NO_SECOND_FACTOR, isLasting = true)
                "busy" -> throw OutsideProblem(BUSY, isLasting = true)
                "time" -> {
                    if (clockDifference != 0L) throw OutsideProblem(WRONG_CLOCK)
                    clockDifference = (body.optLong("now", 0) - System.currentTimeMillis()).takeIf { it != 0L } ?: 1
                    lastTime = 0
                }
                else -> throw OutsideProblem(NOT_READY)
            }
        }
    }

    companion object {
        private const val LINKS = 4
        private const val CHALLENGE_WAIT_MS = 10_000L
        const val NO_INTERNET = "There is no way to your home at the moment. Check that this phone is on the internet."
        const val HOME_MISSING = "Your home is not connected at the moment. Try again later."
        const val NO_DIRECT_WAY = "This network does not allow a direct connection. Try another Wi-Fi or mobile data."
        const val TURNED_OFF = "Video from outside is turned off. An admin can turn it on at home."
        const val NO_ANSWER = "Your home did not answer. Try again in a moment. If it stays like this, your home server is too old for this. Update it at home."
        const val NOT_READY = "Your home server is not ready for video from outside. Try again in a minute."
        const val BUSY = "Too many other phones are connected from outside. Try again when one of them has left the app."
        const val NO_SECOND_FACTOR = "From outside, your account needs a second factor. Set it up at home, under My security."
        const val WRONG_CLOCK = "The clock of this phone does not match the one at home. Set it right, or try again in a few minutes."
        const val FALSE_SERVER = "What answered from outside was not your home server, so nothing was sent to it."
    }
}
