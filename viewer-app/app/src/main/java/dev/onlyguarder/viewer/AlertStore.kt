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

    /** The silence of home that this phone has shown last, see [Silence.next] */
    var silence: Long
        get() = values.getLong("silence", 0)
        set(since) {
            values.edit().putLong("silence", since).commit()
        }

    /** Whether home knows that this app understands the offline alarm */
    var hasToldAboutAlarm: Boolean
        get() = values.getBoolean("told_about_alarm", false)
        set(done) {
            values.edit().putBoolean("told_about_alarm", done).commit()
        }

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
        change.commit()
        if (isShown && alert.title.isNotEmpty()) keepText(alert.id, alert.title, alert.text)
    }

    fun keepText(id: String, title: String, text: String) = synchronized(LOCK) {
        val kept = JSONObject().put("id", id).put("title", title).put("text", text)
        values.edit().putString("shown", JSONArray((listOf(kept) + shown().filter { it.getString("id") != id }).take(20)).toString()).commit()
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
