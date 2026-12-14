package dev.onlyguarder.guard

import java.io.DataOutputStream
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale
import java.util.UUID

/**
 * Uploads one finished segment to the server as multipart form data.
 * Throws IOException when the server is unreachable, so the caller keeps the segment queued.
 */
class SegmentUploader(
    private val serverUrl: String,
    private val guardId: String,
    private val deviceToken: String,
) {
    /** Returns true when the server accepted the segment, including a retry it already stored. */
    fun upload(file: File, startedAtMs: Long, endedAtMs: Long): Boolean {
        val boundary = "OnlyGuarder-${UUID.randomUUID()}"
        val connection = URL("$serverUrl/guards/$guardId/segments").openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.connectTimeout = 10_000
        connection.readTimeout = 60_000
        connection.setRequestProperty("X-Guard-Token", deviceToken)
        connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")

        try {
            DataOutputStream(connection.outputStream).use { out ->
                // The server reads times in seconds, and Locale.US keeps the decimal point
                writeField(out, boundary, "started_at", String.format(Locale.US, "%.3f", startedAtMs / 1000.0))
                writeField(out, boundary, "ended_at", String.format(Locale.US, "%.3f", endedAtMs / 1000.0))
                writeFile(out, boundary, file)
                out.writeBytes("--$boundary--\r\n")
            }
            return connection.responseCode in 200..299
        } finally {
            connection.disconnect()
        }
    }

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
