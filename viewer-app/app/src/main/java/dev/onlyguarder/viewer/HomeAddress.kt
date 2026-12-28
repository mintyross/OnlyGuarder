package dev.onlyguarder.viewer

import java.net.URI

/** Turns what a person types into the address of the home server. */
object HomeAddress {
    private const val USUAL_PORT = 8000
    private val HOME_ENDINGS = listOf(".local", ".lan", ".home", ".internal", ".home.arpa", ".fritz.box", ".ts.net")

    /** Returns for example "http://192.168.1.50:8000", or null when the text is no usable address. */
    fun parse(text: String): String? {
        val typed = text.trim().trimEnd('/')
        if (typed.isEmpty() || typed.any { it.isWhitespace() }) return null
        val uri = runCatching { URI(if ("://" in typed) typed else "http://$typed") }.getOrNull() ?: return null
        val scheme = uri.scheme?.lowercase()
        val host = uri.host?.lowercase() ?: return null
        if (scheme != "http" && scheme != "https") return null
        if (uri.userInfo != null || uri.query != null || uri.fragment != null || !uri.path.isNullOrEmpty()) return null
        if (uri.port == 0 || uri.port > 65535) return null
        // Without encryption, a login may only travel inside the home or through Tailscale
        if (scheme == "http" && !isHome(host)) return null
        val port = if (uri.port == -1 && scheme == "http") USUAL_PORT else uri.port
        return "$scheme://$host" + if (port == -1) "" else ":$port"
    }

    private fun isHome(host: String): Boolean {
        if (host.startsWith("[")) {
            val address = host.trim('[', ']')
            return address == "::1" || Regex("(f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):.*").matches(address)
        }
        val numbers = Regex("(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})").matchEntire(host)
            ?.groupValues?.drop(1)?.map { it.toInt() }
        if (numbers != null) {
            val (first, second) = numbers
            return numbers.all { it <= 255 } && when (first) {
                10, 127 -> true
                172 -> second in 16..31
                192 -> second == 168
                169 -> second == 254
                100 -> second in 64..127 // Tailscale
                else -> false
            }
        }
        // A name without a dot can only be a device in the home network
        return ('.' !in host && host.any { it.isLetter() }) || HOME_ENDINGS.any { host.endsWith(it) }
    }
}
