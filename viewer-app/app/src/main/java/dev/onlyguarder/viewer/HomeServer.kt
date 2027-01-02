package dev.onlyguarder.viewer

import org.json.JSONObject
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.util.concurrent.atomic.AtomicInteger

class Answer(val status: Int, val reason: String, private val headers: Map<String, List<String>>, val body: InputStream) {
    fun all(name: String): List<String> = headers.filterKeys { it.equals(name, ignoreCase = true) }.values.flatten()
    fun header(name: String): String? = all(name).firstOrNull()
    fun text(): String = body.bufferedReader().use { it.readText() }
}

/** Why the app shows none of the viewer's screens. The message is meant for the person. */
sealed class HomeProblem(message: String) : IOException(message)
class NoAnswer : HomeProblem("Your home does not answer. Check that this phone is on your home Wi-Fi and that the server is running.")
class WrongServer : HomeProblem("The device at this address is not your home server, so nothing was sent to it. This happens on another Wi-Fi, or after the server was set up again from the beginning.")
class ServerTooOld : HomeProblem("Your home server is too old for this app. On a computer, open the viewer and update the server in the settings.")
class ServerWithoutKey : HomeProblem("The home server cannot use its key. Restart the server. If that does not help, look at its log.")
class ScreensChanged : HomeProblem("The screens did not arrive as your home server signed them, so they are not shown.")

/**
 * Home did not answer in this network, and the way from outside did not work either. [isSilent] when nobody said why.
 * [isLasting] when it does not go away by itself, unlike a home server that starts again after an update.
 */
class OutsideProblem(message: String, val isSilent: Boolean = false, val isLasting: Boolean = false) : HomeProblem(message)

/** What the app remembers about the home and its logins */
interface HomeMemory {
    var addresses: List<String>
    var key: String?
    var cookies: String

    /** The login from outside, apart from the one at home. The server accepts each only on its own way */
    var outsideCookies: String
    var screens: ByteArray?
}

/**
 * Carries the viewer's requests to the home server, in the network at home or through [outside]. Before a login leaves the
 * phone, the server must prove with its key that it is the known one, and it must do so again after every change of the
 * network. Home always comes first: the second way begins only when home does not answer within [homeWaitMs].
 */
class HomeServer(
    private val store: HomeMemory,
    private val appName: String,
    private val outside: OutsideWay? = null,
    private val homeWaitMs: () -> Int = { USUAL_WAIT_MS },
) {
    /** How the home server is reached. [address] is null on the way from outside. */
    private class Way(val address: String?) {
        val isOutside get() = address == null
    }

    private val homeCookies = LoginCookies(store.cookies, { store.cookies = it })
    private val outsideCookies = LoginCookies(store.outsideCookies, { store.outsideCookies = it })
    private val networkChanges = AtomicInteger()

    @Volatile
    private var way: Way? = null

    /** Why the way from outside did not work, and until when it is not tried again. The page asks every few seconds */
    @Volatile
    private var failure: Pair<HomeProblem, Long>? = null
    private val failures = AtomicInteger()

    /** Whether the open page came from outside, or null before the first one */
    @Volatile
    var pageIsOutside: Boolean? = null
        private set

    /** Called on other threads when home does not answer, and the search from outside begins. */
    @Volatile
    var onSearchOutside: () -> Unit = {}

    /** Called on other threads when the open page belongs to the other way. Its login does not count here, so it must load again. */
    @Volatile
    var onOtherWay: (isOutside: Boolean) -> Unit = {}

    fun networkChanged() {
        networkChanges.incrementAndGet()
        forgetWay()
    }

    /** The next request looks for home again, and then from outside. From every thread. */
    fun forgetWay() {
        way = null
        tryAgain()
        outside?.end()
    }

    /** A person wants to try again, so the pause after a failure ends. */
    fun tryAgain() {
        failures.set(0)
        failure = null
    }

    fun currentAddress(): String = way?.address ?: store.addresses.firstOrNull().orEmpty()

    fun request(method: String, path: String, body: String? = null, range: String? = null): Answer {
        require(path.startsWith("/")) { "not a path of the viewer" }
        var isSecondTry = false
        while (true) {
            val current = way ?: findWay()
            noteWayOfPage(current)
            try {
                return exchange(current, method, path, body, range, withLogin = true)
            } catch (error: IOException) {
                if (way === current) way = null
                // The way may have ended while the phone slept or changed its network. Only a question may be asked twice
                if (isSecondTry || method != "GET" || error is HomeProblem || error is SocketTimeoutException) throw error as? HomeProblem ?: NoAnswer().initCause(error)
                isSecondTry = true
            }
        }
    }

    private fun noteWayOfPage(current: Way) {
        val isOther = synchronized(networkChanges) { (pageIsOutside == !current.isOutside).also { if (it) pageIsOutside = current.isOutside } }
        if (isOther) onOtherWay(current.isOutside)
    }

    /** The viewer page, exactly as the home server signed it. It is loaded only when the server has a new one. */
    @Synchronized
    fun screens(): ByteArray {
        val (current, proof) = way?.takeIf { it.isOutside }?.let { runCatching { it to prove(it, store.key) }.getOrNull() } ?: search()
        pageIsOutside = current.isOutside
        store.screens?.let { if (HomeProof.sha256(it) == proof.viewerSha256) return it }
        val page = try {
            exchange(current, "GET", "/").body.use { it.readBytes() }
        } catch (error: IOException) {
            throw error as? HomeProblem ?: NoAnswer().initCause(error)
        }
        if (HomeProof.sha256(page) != proof.viewerSha256) throw ScreensChanged()
        store.screens = page
        return page
    }

    /** Checks new addresses and keeps them. Without a known key, the server that answers now becomes the home. */
    @Synchronized
    fun learn(addresses: List<String>) {
        var problem: IOException = NoAnswer()
        val keys = addresses.mapNotNull { address ->
            try {
                prove(Way(address), store.key).key
            } catch (error: WrongServer) {
                throw error
            } catch (error: IOException) {
                if (problem is NoAnswer) problem = error
                null
            }
        }.distinct()
        if (keys.isEmpty()) throw problem
        if (keys.size > 1) throw WrongServer()
        store.key = keys.single()
        store.addresses = addresses
        networkChanged()
    }

    @Synchronized
    fun forgetHome() {
        homeCookies.clear()
        outsideCookies.clear()
        store.key = null
        store.addresses = emptyList()
        store.screens = null
        pageIsOutside = null
        networkChanged()
    }

    @Synchronized
    private fun findWay(): Way = way ?: search().first

    private fun search(): Pair<Way, HomeProof> {
        val key = store.key ?: throw WrongServer()
        while (true) {
            val changesBefore = networkChanges.get()
            val isSame = { networkChanges.get() == changesBefore }
            var problem: HomeProblem = NoAnswer()
            val canGoOutside = outside?.isPossible == true
            val wait = if (canGoOutside) homeWaitMs() else USUAL_WAIT_MS
            for (address in store.addresses) {
                try {
                    val found = Way(address)
                    val proof = prove(found, key, wait)
                    if (isSame()) way = found
                    return found to proof
                } catch (error: HomeProblem) {
                    // A silent address says less than any other answer
                    if (problem is NoAnswer) problem = error
                }
            }
            if (!canGoOutside) throw problem
            failure?.let { (reason, until) -> if (System.nanoTime() < until) throw reason }
            try {
                return searchOutside(key).also {
                    if (isSame()) way = it.first
                    failures.set(0)
                }
            } catch (error: HomeProblem) {
                // In another network, both ways are looked for again
                if (!isSame()) continue
                val isAtHome = problem is ServerTooOld || problem is ServerWithoutKey
                val reason = if (error is OutsideProblem && error.isSilent && isAtHome) problem else error
                val pause = AGAIN_AFTER_S[minOf(failures.getAndIncrement(), AGAIN_AFTER_S.size - 1)]
                failure = reason to System.nanoTime() + pause * 1_000_000_000
                throw reason
            }
        }
    }

    private fun searchOutside(key: String): Pair<Way, HomeProof> {
        onSearchOutside()
        val found = Way(null)
        return try {
            found to prove(found, key)
        } catch (_: NoAnswer) {
            // An older line can have died without a word. The second try opens a new one
            outside!!.end()
            found to prove(found, key)
        }
    }

    private fun prove(way: Way, knownKey: String?, connectMs: Int = USUAL_WAIT_MS): HomeProof {
        val challenge = HomeProof.newChallenge()
        val (status, text) = try {
            exchange(way, "GET", "/app/proof?challenge=$challenge", connectMs = connectMs).let { it.status to it.text() }
        } catch (error: IOException) {
            throw error as? HomeProblem ?: NoAnswer().initCause(error)
        }
        if (status == 404) throw ServerTooOld()
        if (status == 503) throw ServerWithoutKey()
        val proof = try {
            JSONObject(text).run { HomeProof(getString("key"), getString("viewer_sha256"), getString("signature")) }
        } catch (_: Exception) {
            throw WrongServer()
        }
        if (status != 200 || !proof.isValid(challenge) || (knownKey != null && proof.key != knownKey)) throw WrongServer()
        return proof
    }

    private fun exchange(
        way: Way, method: String, path: String, body: String? = null, range: String? = null, withLogin: Boolean = false, connectMs: Int = USUAL_WAIT_MS,
    ): Answer {
        val cookies = if (way.isOutside) outsideCookies else homeCookies
        val headers = LinkedHashMap<String, String>()
        headers["User-Agent"] = appName
        // Without this, Android asks for a compressed answer, and lengths and ranges no longer match
        headers["Accept-Encoding"] = "identity"
        if (withLogin) cookies.header()?.let { headers["Cookie"] = it }
        range?.let { headers["Range"] = it }
        if (body != null) headers["Content-Type"] = "application/json"
        // Some answers take long, for example a download that must be prepared first
        val readMs = if (withLogin) 180_000 else maxOf(2 * connectMs, LEAST_READ_MS)
        val answer = if (way.address == null) {
            // Without this, the line service at home could try passwords in the name of this phone
            if (withLogin && method == "POST" && path in LOGINS) headers += outside!!.loginProof()
            outside!!.exchange(method, path, headers, body?.toByteArray(), readMs.toLong())
        } else {
            exchangeAtHome(way.address, method, path, headers, body, connectMs, readMs)
        }
        if (withLogin) cookies.read(answer.all("Set-Cookie"))
        return answer
    }

    private fun exchangeAtHome(
        address: String, method: String, path: String, headers: Map<String, String>, body: String?, connectMs: Int, readMs: Int,
    ): Answer {
        val connection = URL(address + path).openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.connectTimeout = connectMs
        connection.readTimeout = readMs
        connection.instanceFollowRedirects = false
        connection.useCaches = false
        for ((name, value) in headers) connection.setRequestProperty(name, value)
        if (body != null) {
            connection.doOutput = true
            connection.outputStream.use { it.write(body.toByteArray()) }
        }
        val status = connection.responseCode
        val received = connection.headerFields.filterKeys { it != null }
        val stream = (if (status >= 400) connection.errorStream else connection.inputStream) ?: "".byteInputStream()
        return Answer(status, connection.responseMessage?.ifBlank { null } ?: "Answer", received, stream)
    }

    private fun HomeProblem.initCause(error: IOException): HomeProblem = apply { (this as Throwable).initCause(error) }

    private companion object {
        const val USUAL_WAIT_MS = 5_000
        const val LEAST_READ_MS = 3_000
        val LOGINS = setOf("/login", "/login/fingerprint")
        // Each try from outside uses the introducer, whose free allowance the alerts need too
        val AGAIN_AFTER_S = longArrayOf(15, 30, 60, 300)
    }
}
