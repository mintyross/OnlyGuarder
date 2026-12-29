package dev.onlyguarder.viewer

/**
 * The pages of Cloudflare that the viewer needs for the setup of the introducer. The viewer only names one, so no page can
 * make the app open another address.
 */
object Cloudflare {
    fun address(page: String): String? = when (page) {
        "approval" -> "https://dash.cloudflare.com/oauth2/device/verify"
        "account" -> "https://dash.cloudflare.com/"
        else -> null
    }
}
