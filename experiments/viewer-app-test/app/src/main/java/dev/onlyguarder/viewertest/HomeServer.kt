package dev.onlyguarder.viewertest

import java.io.InputStream
import java.net.CookieManager
import java.net.HttpURLConnection
import java.net.URL

class Answer(val status: Int, val reason: String, val headers: Map<String, String>, val body: InputStream) {
    fun header(name: String): String? = headers.entries.firstOrNull { it.key.equals(name, ignoreCase = true) }?.value
}

/** Carries the viewer's requests to the home server. The login cookie stays here, out of the page's reach. */
class HomeServer(private val address: String) {
    private val cookies = CookieManager()

    fun request(method: String, path: String, body: String? = null, range: String? = null): Answer {
        require(path.startsWith("/")) { "not a path of the viewer" }
        val url = URL(address + path)
        val connection = url.openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.connectTimeout = 10_000
        connection.readTimeout = 30_000
        connection.instanceFollowRedirects = false
        for ((name, values) in cookies.get(url.toURI(), emptyMap())) values.forEach { connection.addRequestProperty(name, it) }
        // Without this, Android asks for a compressed answer, and lengths and ranges no longer match
        connection.setRequestProperty("Accept-Encoding", "identity")
        range?.let { connection.setRequestProperty("Range", it) }
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body.toByteArray()) }
        }
        val status = connection.responseCode
        cookies.put(url.toURI(), connection.headerFields.filterKeys { it != null })
        val headers = connection.headerFields.filterKeys { it != null && !it.equals("Set-Cookie", ignoreCase = true) }
            .mapValues { it.value.joinToString(", ") }
        val stream = (if (status >= 400) connection.errorStream else connection.inputStream) ?: "".byteInputStream()
        return Answer(status, connection.responseMessage?.ifBlank { null } ?: "Answer", headers, stream)
    }
}
