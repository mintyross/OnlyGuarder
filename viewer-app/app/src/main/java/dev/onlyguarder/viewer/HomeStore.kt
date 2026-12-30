package dev.onlyguarder.viewer

import android.content.Context
import java.io.File

/** What the app remembers about the home. It lies in the app's private storage and is excluded from backups. */
class HomeStore(context: Context) : HomeMemory {
    private val values = context.getSharedPreferences("home", Context.MODE_PRIVATE)
    private val screensFile = File(context.filesDir, "viewer.html")

    /** The usual address first, then the second one, if there is one */
    override var addresses: List<String>
        get() = values.getString("addresses", "").orEmpty().lines().filter { it.isNotEmpty() }
        set(list) = values.edit().putString("addresses", list.joinToString("\n")).apply()

    /** The public key of the home server, learned at the first contact */
    override var key: String?
        get() = values.getString("key", null)
        set(key) = values.edit().putString("key", key).apply()

    override var cookies: String
        get() = values.getString("cookies", "").orEmpty()
        set(text) = values.edit().putString("cookies", text).apply()

    override var outsideCookies: String
        get() = values.getString("outside_cookies", "").orEmpty()
        set(text) = values.edit().putString("outside_cookies", text).apply()

    // The pairing: the introducer, the number it knows this phone by, and the name of the key in the key store

    val introducer: String? get() = values.getString("introducer", null)
    val pairedId: String? get() = values.getString("paired_id", null)
    val pairedKey: String? get() = values.getString("paired_key", null)

    /** Written before the old key is deleted, so an interruption cannot leave a pairing without its key. */
    fun paired(introducer: String, id: String, key: String) {
        values.edit().putString("introducer", introducer).putString("paired_id", id).putString("paired_key", key).commit()
    }

    fun forgetPairing() {
        values.edit().remove("introducer").remove("paired_id").remove("paired_key").commit()
    }

    /** Whether this phone was asked once if it should get alerts */
    var offeredAlerts: Boolean
        get() = values.getBoolean("offered_alerts", false)
        set(done) = values.edit().putBoolean("offered_alerts", done).apply()

    /** Whether this phone was asked once if the app may look for home while the phone sleeps */
    var offeredBackground: Boolean
        get() = values.getBoolean("offered_background", false)
        set(done) = values.edit().putBoolean("offered_background", done).apply()

    /** The viewer page that the home server signed last */
    override var screens: ByteArray?
        get() = if (screensFile.exists()) screensFile.readBytes() else null
        set(page) {
            if (page == null) screensFile.delete() else screensFile.writeBytes(page)
        }
}
