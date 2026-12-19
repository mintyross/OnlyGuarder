package dev.onlyguarder.guard

import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

/** Sends segments and heartbeats to the server with the device token. */
class ServerClient(private val config: GuardConfig) {

    /**
     * Returns true when the server accepted the segment, including a retry it already stored.
     * Throws IOException when the server is unreachable, so the caller keeps the segment queued.
     */
    fun uploadSegment(file: File, startedAtMs: Long, endedAtMs: Long): Boolean {
        val boundary = "OnlyGuarder-${UUID.randomUUID()}"
        return send("/guards/${config.guardId}/segments", "multipart/form-data; boundary=$boundary") { out ->
            writeField(out, boundary, "started_at", seconds(startedAtMs))
            writeField(out, boundary, "ended_at", seconds(endedAtMs))
            writeFile(out, boundary, file)
            out.writeBytes("--$boundary--\r\n")
        }
    }

    /**
     * Sends the battery, queue and recording state. Returns the motion sensitivity the admin panel has set,
     * or null when the server did not send one. Throws IOException when the server is unreachable.
     */
    fun sendHeartbeat(battery: Int, queueSize: Int, recording: Boolean, moving: Boolean): MotionSensitivity? {
        val body = """{"battery": $battery, "queue_size": $queueSize, "recording": $recording, "moving": $moving}"""
        val reply = post("/guards/${config.guardId}/heartbeat", "application/json") { out ->
            out.writeBytes(body)
        }
        if (reply.code !in 200..299) return null
        val name = JSONObject(reply.body).optString("motion_sensitivity", "")
        return MotionSensitivity.values().firstOrNull { it.name.equals(name, ignoreCase = true) }
    }

    /**
     * Returns true when the server accepted the event. Throws IOException when the server is unreachable.
     */
    fun sendMotionEvent(event: MotionEventRecord): Boolean {
        val score = String.format(Locale.US, "%.4f", event.score)
        val body = """{"started_at": ${seconds(event.startedAtMs)}, "ended_at": ${seconds(event.endedAtMs)}, "score": $score}"""
        return send("/guards/${config.guardId}/events", "application/json") { out ->
            out.writeBytes(body)
        }
    }

    /**
     * Reports a movement of the phone. Sending the same start again updates its end on the server,
     * and only the first report raises an alert. Throws IOException when the server is unreachable.
     */
    fun sendMovement(startedAtMs: Long, endedAtMs: Long): Boolean {
        val body = """{"started_at": ${seconds(startedAtMs)}, "ended_at": ${seconds(endedAtMs)}}"""
        return send("/guards/${config.guardId}/movements", "application/json") { out ->
            out.writeBytes(body)
        }
    }

    /**
     * Sends one JPEG picture for the live preview. Returns true when the server accepted it.
     * Throws IOException when the server is unreachable.
     */
    fun sendSnapshot(jpeg: ByteArray): Boolean {
        return send("/guards/${config.guardId}/snapshot", "image/jpeg") { out ->
            out.write(jpeg)
        }
    }

    /**
     * Sets the sensitivity of this phone on the server and returns the HTTP status code.
     * A code outside 200..299 means the server answered but refused the change.
     * Throws IOException when the server is unreachable.
     */
    fun sendSensitivity(level: MotionSensitivity): Int {
        val body = """{"motion_sensitivity": "${level.name.lowercase(Locale.US)}"}"""
        return post("/guards/${config.guardId}/sensitivity", "application/json", method = "PUT") { out ->
            out.writeBytes(body)
        }.code
    }

    private class Reply(val code: Int, val body: String)

    private fun send(
        path: String,
        contentType: String,
        method: String = "POST",
        writeBody: (DataOutputStream) -> Unit,
    ): Boolean = post(path, contentType, method, writeBody).code in 200..299

    private fun post(
        path: String,
        contentType: String,
        method: String = "POST",
        writeBody: (DataOutputStream) -> Unit,
    ): Reply {
        val connection = URL(config.serverUrl + path).openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.doOutput = true
        connection.connectTimeout = 10_000
        connection.readTimeout = 60_000
        connection.setRequestProperty("X-Guard-Token", config.deviceToken)
        connection.setRequestProperty("Content-Type", contentType)
        try {
            DataOutputStream(connection.outputStream).use(writeBody)
            val code = connection.responseCode
            // Error replies have no input stream, so the error stream is read for them
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() } ?: ""
            return Reply(code, body)
        } finally {
            connection.disconnect()
        }
    }

    // The server reads times in seconds. Locale.US keeps the decimal point on every phone.
    private fun seconds(ms: Long): String = String.format(Locale.US, "%.3f", ms / 1000.0)

    private fun writeField(out: DataOutputStream, boundary: String, name: String, value: String) {
        out.writeBytes("--$boundary\r\n")
        out.writeBytes("Content-Disposition: form-data; name=\"$name\"\r\n\r\n")
        out.writeBytes("$value\r\n")
    }

    private fun writeFile(out: DataOutputStream, boundary: String, file: File) {
        out.writeBytes("--$boundary\r\n")
        out.writeBytes("Content-Disposition: form-data; name=\"file\"; filename=\"${file.name}\"\r\n")
        out.writeBytes("Content-Type: video/mp4\r\n\r\n")
        file.inputStream().use { input -> input.copyTo(out) }
        out.writeBytes("\r\n")
    }
}
