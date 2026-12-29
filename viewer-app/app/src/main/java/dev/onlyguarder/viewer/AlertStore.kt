package dev.onlyguarder.viewer

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/** What the app remembers about its alerts. It lies in the app's private storage and is excluded from backups. */
class AlertStore(context: Context) {
    private val values = context.applicationContext.getSharedPreferences("alerts", Context.MODE_PRIVATE)

    val isOn: Boolean get() = values.getBoolean("on", false)

    /** When the last message from home arrived, in milliseconds */
    val heardAt: Long get() = values.getLong("heard_at", 0)

    /** The newest keys first. The ones before them stay until the new address has worked. */
    val keys: List<PushKeys>
        get() = JSONArray(values.getString("keys", "[]")).let { list -> (0 until list.length()).map { PushKeys.ofJson(list.getJSONObject(it)) } }

    /** Alerts that were shown while home could not be told */
    val unconfirmed: List<String> get() = JSONArray(values.getString("unconfirmed", "[]")).texts()

    fun addKeys(new: PushKeys) = saveKeys((listOf(new) + keys).take(3))

    private fun saveKeys(keys: List<PushKeys>) {
        values.edit().putString("keys", JSONArray(keys.map { it.toJson() }).toString()).commit()
    }

    fun turnedOn(keys: PushKeys) {
        saveKeys(listOf(keys))
        values.edit().putBoolean("on", true).commit()
    }

    fun clear() {
        values.edit().clear().commit()
    }

    // Two alerts can arrive at once, and every one makes its own store, so the lock belongs to all of them

    fun heard(alert: Alert, isShown: Boolean) = synchronized(LOCK) {
        val change = values.edit().putLong("heard_at", System.currentTimeMillis())
        if (isShown && alert.wantsAnswer) change.putString("unconfirmed", JSONArray((unconfirmed - alert.id + alert.id).takeLast(20)).toString())
        if (isShown && alert.title.isNotEmpty()) {
            val text = JSONObject().put("id", alert.id).put("title", alert.title).put("text", alert.text)
            change.putString("shown", JSONArray((listOf(text) + shown().filter { it.getString("id") != alert.id }).take(20)).toString())
        }
        change.commit()
    }

    fun confirmed(ids: List<String>) = synchronized(LOCK) {
        values.edit().putString("unconfirmed", JSONArray(unconfirmed - ids.toSet()).toString()).commit()
    }

    private fun shown(): List<JSONObject> = JSONArray(values.getString("shown", "[]")).let { list -> (0 until list.length()).map(list::getJSONObject) }

    /** The words of an alert whose notification was tapped. */
    fun textOf(id: String): String? = shown().firstOrNull { it.getString("id") == id }?.let { "${it.getString("title")}\n${it.getString("text")}" }

    private companion object {
        val LOCK = Any()
    }
}
