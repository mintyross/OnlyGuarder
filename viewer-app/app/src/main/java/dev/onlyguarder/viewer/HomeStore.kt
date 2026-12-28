package dev.onlyguarder.viewer

import android.content.Context
import java.io.File

/** What the app remembers about the home. It lies in the app's private storage and is excluded from backups. */
class HomeStore(context: Context) {
    private val values = context.getSharedPreferences("home", Context.MODE_PRIVATE)
    private val screensFile = File(context.filesDir, "viewer.html")

    /** The usual address first, then the second one, if there is one */
    var addresses: List<String>
        get() = values.getString("addresses", "").orEmpty().lines().filter { it.isNotEmpty() }
        set(list) = values.edit().putString("addresses", list.joinToString("\n")).apply()

    /** The public key of the home server, learned at the first contact */
    var key: String?
        get() = values.getString("key", null)
        set(key) = values.edit().putString("key", key).apply()

    var cookies: String
        get() = values.getString("cookies", "").orEmpty()
        set(text) = values.edit().putString("cookies", text).apply()

    /** The viewer page that the home server signed last */
    var screens: ByteArray?
        get() = if (screensFile.exists()) screensFile.readBytes() else null
        set(page) {
            if (page == null) screensFile.delete() else screensFile.writeBytes(page)
        }
}
