package dev.onlyguarder.guard

import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONException
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

/** The camera name and room saved on the server, with the rooms the owner can choose from. */
data class GuardSetup(val label: String, val roomId: Int?, val rooms: List<Pair<Int, String>>)

/** What the server wants from this phone. A null means that the server did not say. */
data class HeartbeatControl(
    val sensitivity: MotionSensitivity?,
    val previewFps: Float,
    val recording: Boolean?,
    val resolution: WantedResolution?,
)

/** The recording size that the viewer asks for, or null inside when it asks for none. */
data class WantedResolution(val value: VideoResolution?)

/** What became of an uploaded segment. REFUSED means that the server does not want this file, whenever it is sent. */
enum class UploadResult { STORED, REFUSED, TRY_LATER }

/**
 * The server refused the device token, which happens when the owner removed this phone.
 * It is an IOException so existing callers keep the data queued, and the heartbeat checks for it to clear the pairing.
 */
class DeviceRemovedException : IOException("The server no longer accepts this phone")

/** Sends segments and heartbeats to the server with the device token. */
class ServerClient(private val config: GuardConfig) {

    /**
     * Sends a segment. One that the server already stored counts as stored.
     * Throws IOException when the server is unreachable, so the caller keeps the segment queued.
     */
    fun uploadSegment(file: File, startedAtMs: Long, endedAtMs: Long): UploadResult {
        val boundary = "OnlyGuarder-${UUID.randomUUID()}"
        val reply = post("/guards/${config.guardId}/segments", "multipart/form-data; boundary=$boundary") { out ->
            writeField(out, boundary, "started_at", seconds(startedAtMs))
            writeField(out, boundary, "ended_at", seconds(endedAtMs))
            writeFile(out, boundary, file)
            out.writeBytes("--$boundary--\r\n")
        }
        return when (reply.code) {
            in 200..299 -> UploadResult.STORED
            400, 413, 422 -> UploadResult.REFUSED
            else -> UploadResult.TRY_LATER
        }
    }

    /**
     * Sends battery, queue and recording state and returns current server controls. Throws IOException when unreachable.
     */
    fun sendHeartbeat(battery: Int, queueSize: Int, recording: Boolean, moving: Boolean): HeartbeatControl {
        val body = """{"battery": $battery, "queue_size": $queueSize, "recording": $recording, "moving": $moving}"""
        val reply = post("/guards/${config.guardId}/heartbeat", "application/json") { out ->
            out.writeBytes(body)
        }
        if (reply.code !in 200..299) return HeartbeatControl(null, SnapshotSender.DEFAULT_FPS, null, null)
        val json = JSONObject(reply.body)
        val name = json.optString("motion_sensitivity", "")
        val sensitivity = MotionSensitivity.values().firstOrNull { it.name.equals(name, ignoreCase = true) }
        val previewFps = json.optDouble("preview_fps", SnapshotSender.DEFAULT_FPS.toDouble())
            .toFloat().coerceIn(SnapshotSender.MIN_FPS, SnapshotSender.MAX_FPS)
        val wantsRecording = if (json.isNull("recording")) null else json.getBoolean("recording")
        return HeartbeatControl(sensitivity, previewFps, wantsRecording, resolutionOf(json))
    }

    private fun resolutionOf(json: JSONObject): WantedResolution? {
        if (!json.has("resolution")) return null
        if (json.isNull("resolution")) return WantedResolution(null)
        // A size that this version does not know is no request
        return VideoResolution.values().firstOrNull { it.name == json.optString("resolution") }?.let(::WantedResolution)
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
     * Sends one JPEG picture for the live preview. Returns the rate the server wants now, which rises while
     * someone watches, or null when it did not say. Throws IOException when the server is unreachable.
     */
    fun sendSnapshot(jpeg: ByteArray): Float? {
        val reply = post("/guards/${config.guardId}/snapshot", "image/jpeg", keepOpen = true) { out ->
            out.write(jpeg)
        }
        if (reply.code !in 200..299) return null
        val fps = try {
            JSONObject(reply.body).optDouble("preview_fps")
        } catch (e: JSONException) {
            return null
        }
        return if (fps.isNaN()) null else fps.toFloat()
    }

    /**
     * Sends the strongest-movement frame of an event. The server stores it under the event's start time,
     * so sending the same event again replaces the picture rather than creating a duplicate.
     * Throws IOException when the server is unreachable.
     */
    fun sendEventPicture(startedAtMs: Long, jpeg: ByteArray): Boolean {
        return send("/guards/${config.guardId}/events/${seconds(startedAtMs)}/picture", "image/jpeg") { out ->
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

    /** Reads the saved camera name, its room and the rooms the server has. Throws IOException when the server cannot be reached or refuses. */
    fun fetchSetup(): GuardSetup {
        val reply = get("/guards/${config.guardId}/setup")
        if (reply.code !in 200..299) throw IOException("The server refused the setup (HTTP ${reply.code})")
        val json = JSONObject(reply.body)
        val rooms = json.getJSONArray("rooms")
        return GuardSetup(
            label = json.optString("label", ""),
            roomId = if (json.isNull("room_id")) null else json.getInt("room_id"),
            rooms = (0 until rooms.length()).map { index ->
                val room = rooms.getJSONObject(index)
                room.getInt("id") to room.getString("name")
            },
        )
    }

    /**
     * Saves the camera name and, when changeRoom is true, the room (null means no room).
     * A null label and an unchanged room are left out of the request, so the saved values stay.
     * Returns true when the server accepted it. Throws IOException when the server is unreachable.
     */
    fun sendSetup(label: String?, changeRoom: Boolean, roomId: Int?): Boolean {
        val fields = JSONObject()
        if (label != null) fields.put("label", label)
        if (changeRoom) fields.put("room_id", roomId ?: JSONObject.NULL)
        return post("/guards/${config.guardId}/setup", "application/json", method = "PUT") { out ->
            // Unlike writeBytes, this keeps letters outside of English
            out.write(fields.toString().toByteArray(Charsets.UTF_8))
        }.code in 200..299
    }

    private class Reply(val code: Int, val body: String)

    // A GET has no body, so it does not open an output stream the way post does
    private fun get(path: String): Reply {
        val connection = URL(config.serverUrl + path).openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.connectTimeout = 10_000
        connection.readTimeout = 60_000
        connection.setRequestProperty("X-Guard-Token", config.deviceToken)
        try {
            return replyOf(connection)
        } finally {
            connection.disconnect()
        }
    }

    private fun replyOf(connection: HttpURLConnection): Reply {
        val code = connection.responseCode
        // Error replies have no input stream, so the error stream is read for them
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val body = stream?.bufferedReader()?.use { it.readText() } ?: ""
        if (code == HTTP_UNAUTHORIZED) {
            // A router or another program at this address can also ask for a login, which says nothing about this phone
            throw if (isRemoval(body)) DeviceRemovedException() else IOException("Another device answers at the server's address")
        }
        return Reply(code, body)
    }

    private fun isRemoval(body: String): Boolean = try {
        JSONObject(body).optString("detail") in REMOVALS
    } catch (e: JSONException) {
        false
    }

    private fun send(
        path: String,
        contentType: String,
        method: String = "POST",
        writeBody: (DataOutputStream) -> Unit,
    ): Boolean = post(path, contentType, method, writeBody = writeBody).code in 200..299

    private fun post(
        path: String,
        contentType: String,
        method: String = "POST",
        // Pictures follow each other quickly, so their connection is reused instead of opened each time
        keepOpen: Boolean = false,
        writeBody: (DataOutputStream) -> Unit,
    ): Reply {
        val connection = URL(config.serverUrl + path).openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.doOutput = true
        connection.connectTimeout = 10_000
        connection.readTimeout = 60_000
        connection.setRequestProperty("X-Guard-Token", config.deviceToken)
        connection.setRequestProperty("Content-Type", contentType)
        var finished = false
        try {
            DataOutputStream(connection.outputStream).use(writeBody)
            return replyOf(connection).also { finished = true }
        } finally {
            if (!keepOpen || !finished) connection.disconnect()
        }
    }

    private companion object {
        const val HTTP_UNAUTHORIZED = 401
        // The answers of check_guard in server/app/main.py
        val REMOVALS = setOf("guard removed", "invalid device token")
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
