package dev.onlyguarder.viewer

/**
 * The cookies of the home server. They belong to the server and not to its address, so a login stays valid
 * when the phone reaches the same home through its second address.
 */
class LoginCookies(saved: String, private val save: (String) -> Unit, private val now: () -> Long = System::currentTimeMillis) {
    private class Cookie(val value: String, val endsAt: Long)

    private val cookies = sortedMapOf<String, Cookie>()

    init {
        for (line in saved.lines()) {
            val parts = line.split('\t')
            if (parts.size == 3) cookies[parts[0]] = Cookie(parts[1], parts[2].toLongOrNull() ?: 0)
        }
    }

    /** The text for the Cookie header, or null without a valid cookie. */
    @Synchronized
    fun header(): String? =
        cookies.filterValues { it.endsAt > now() }.map { "${it.key}=${it.value.value}" }.joinToString("; ").ifEmpty { null }

    /** Reads the Set-Cookie headers of an answer. */
    @Synchronized
    fun read(headers: List<String>) {
        if (headers.isEmpty()) return
        for (header in headers) {
            val parts = header.split(';').map { it.trim() }
            val name = parts[0].substringBefore('=').trim()
            val value = parts[0].substringAfter('=', "").trim().removeSurrounding("\"")
            if (name.isEmpty() || '\t' in header) continue
            val seconds = parts.firstOrNull { it.startsWith("max-age=", ignoreCase = true) }?.substringAfter('=')?.toLongOrNull()
            // The home server gives every cookie a lifetime. One without it is not kept
            if (seconds == null || seconds <= 0 || value.isEmpty()) cookies.remove(name)
            else cookies[name] = Cookie(value, now() + seconds * 1000)
        }
        save(cookies.entries.joinToString("\n") { "${it.key}\t${it.value.value}\t${it.value.endsAt}" })
    }

    @Synchronized
    fun clear() {
        cookies.clear()
        save("")
    }
}
