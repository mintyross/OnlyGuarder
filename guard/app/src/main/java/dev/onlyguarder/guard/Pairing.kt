package dev.onlyguarder.guard

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** Exchanges a six-digit pairing code for this phone's device token. */
object Pairing {

    /** The server answered and refused the request. The message is safe to show to the user. */
    class Rejected(message: String) : Exception(message)

    /**
     * Returns the device token. Throws [Rejected] when the server refuses the code or the guard id,
     * and IOException when the server cannot be reached. Call this off the main thread.
     */
    fun complete(serverUrl: String, guardId: String, pairingCode: String): String {
        val body = JSONObject()
            .put("guard_id", guardId)
            .put("code", pairingCode)
            .toString()

        val connection = URL(serverUrl.trimEnd('/') + "/pairing/complete").openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.connectTimeout = 10_000
        connection.readTimeout = 20_000
        connection.setRequestProperty("Content-Type", "application/json")
        try {
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            val status = connection.responseCode
            if (status != HttpURLConnection.HTTP_OK) throw Rejected(messageFor(status))
            val reply = connection.inputStream.bufferedReader().use { it.readText() }
            return JSONObject(reply).getString("device_token")
        } finally {
            connection.disconnect()
        }
    }

    // Each refusal gets its own message, so the user knows whether to re-check the code or wait
    private fun messageFor(status: Int): String = when (status) {
        HttpURLConnection.HTTP_UNAUTHORIZED -> "The code is wrong or has expired. Ask the server owner for a new one."
        429 -> "Too many wrong codes. Wait ten minutes, then try again."
        422 -> "The guard id is not valid. Use letters, digits, dashes or underscores."
        else -> "The server refused the request (status $status)."
    }
}
