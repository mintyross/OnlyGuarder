package dev.onlyguarder.viewer

import org.json.JSONObject
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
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
 * Carries the viewer's requests to the home server. Before a login leaves the phone, the server must prove
 * with its key that it is the known one, and it must do so again after every change of the network.
 */
class HomeServer(private val store: HomeStore, private val appName: String) {
    private val cookies = LoginCookies(store.cookies, { store.cookies = it })
    private val networkChanges = AtomicInteger()

    @Volatile
    private var provenAddress: String? = null

    fun networkChanged() {
        networkChanges.incrementAndGet()
        provenAddress = null
    }

    fun currentAddress(): String = provenAddress ?: store.addresses.firstOrNull().orEmpty()

    fun request(method: String, path: String, body: String? = null, range: String? = null): Answer {
        require(path.startsWith("/")) { "not a path of the viewer" }
        val address = provenAddress ?: synchronized(this) { provenAddress ?: findHome().first }
        return try {
            exchange(address, method, path, body, range, withLogin = true)
        } catch (error: IOException) {
            provenAddress = null
            throw NoAnswer().initCause(error)
        }
    }

    /** The viewer page, exactly as the home server signed it. It is loaded only when the server has a new one. */
    @Synchronized
    fun screens(): ByteArray {
        val (address, proof) = findHome()
        store.screens?.let { if (HomeProof.sha256(it) == proof.viewerSha256) return it }
        val page = try {
            exchange(address, "GET", "/").body.use { it.readBytes() }
        } catch (error: IOException) {
            throw NoAnswer().initCause(error)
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
                prove(address, store.key).key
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
        cookies.clear()
        store.key = null
        store.addresses = emptyList()
        store.screens = null
        networkChanged()
    }

    private fun findHome(): Pair<String, HomeProof> {
        val key = store.key ?: throw WrongServer()
        val changesBefore = networkChanges.get()
        var problem: IOException = NoAnswer()
        for (address in store.addresses) {
            try {
                val proof = prove(address, key)
                if (networkChanges.get() == changesBefore) provenAddress = address
                return address to proof
            } catch (error: IOException) {
                // A silent address says less than any other answer
                if (problem is NoAnswer) problem = error
            }
        }
        throw problem
    }

    private fun prove(address: String, knownKey: String?): HomeProof {
        val challenge = HomeProof.newChallenge()
        val (status, text) = try {
            exchange(address, "GET", "/app/proof?challenge=$challenge").let { it.status to it.text() }
        } catch (error: IOException) {
            throw NoAnswer().initCause(error)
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
        address: String, method: String, path: String, body: String? = null, range: String? = null, withLogin: Boolean = false,
    ): Answer {
        val connection = URL(address + path).openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.connectTimeout = 5_000
        // Some answers take long, for example a download that must be prepared first
        connection.readTimeout = if (withLogin) 180_000 else 10_000
        connection.instanceFollowRedirects = false
        connection.useCaches = false
        connection.setRequestProperty("User-Agent", appName)
        // Without this, Android asks for a compressed answer, and lengths and ranges no longer match
        connection.setRequestProperty("Accept-Encoding", "identity")
        if (withLogin) cookies.header()?.let { connection.setRequestProperty("Cookie", it) }
        range?.let { connection.setRequestProperty("Range", it) }
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body.toByteArray()) }
        }
        val status = connection.responseCode
        val headers = connection.headerFields.filterKeys { it != null }
        val stream = (if (status >= 400) connection.errorStream else connection.inputStream) ?: "".byteInputStream()
        val answer = Answer(status, connection.responseMessage?.ifBlank { null } ?: "Answer", headers, stream)
        if (withLogin) cookies.read(answer.all("Set-Cookie"))
        return answer
    }

    private fun HomeProblem.initCause(error: IOException): HomeProblem = apply { (this as Throwable).initCause(error) }
}
