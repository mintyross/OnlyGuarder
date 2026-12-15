package dev.onlyguarder.guard

import android.util.Log
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.io.IOException

/**
 * Keeps motion events the server has not accepted yet, so a stop or restart does not lose them.
 * The whole list is written to one small file, and the file is replaced in one step on every change.
 */
object PendingEvents {
    private const val TAG = "PendingEvents"
    private const val FILE_NAME = "pending_events.json"

    fun load(dir: File): MutableList<MotionEventRecord> {
        val file = File(dir, FILE_NAME)
        if (!file.exists()) return mutableListOf()
        return try {
            val array = JSONArray(file.readText())
            MutableList(array.length()) { i ->
                val item = array.getJSONObject(i)
                MotionEventRecord(
                    startedAtMs = item.getLong("started_at_ms"),
                    endedAtMs = item.getLong("ended_at_ms"),
                    score = item.getDouble("score"),
                )
            }
        } catch (e: JSONException) {
            // A damaged file must not stop the service from starting
            Log.w(TAG, "Saved motion events could not be read")
            mutableListOf()
        } catch (e: IOException) {
            Log.w(TAG, "Saved motion events could not be read")
            mutableListOf()
        }
    }

    fun save(dir: File, events: Collection<MotionEventRecord>) {
        val array = JSONArray()
        for (event in events) {
            array.put(
                JSONObject()
                    .put("started_at_ms", event.startedAtMs)
                    .put("ended_at_ms", event.endedAtMs)
                    .put("score", event.score)
            )
        }
        try {
            val temp = File(dir, "$FILE_NAME.tmp")
            temp.writeText(array.toString())
            // Renaming replaces the old file in one step, so a crash never leaves a half-written list
            temp.renameTo(File(dir, FILE_NAME))
        } catch (e: IOException) {
            Log.w(TAG, "Motion events could not be saved")
        }
    }
}
