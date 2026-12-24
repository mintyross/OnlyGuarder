package dev.onlyguarder.guard

import org.json.JSONObject

data class GuardRelease(val tag: String, val apkUrl: String, val notes: String, val versionCode: Long)

object ReleaseUpdate {
    fun versionCode(tag: String): Long? {
        val match = Regex("^v?(\\d+)\\.(\\d+)\\.(\\d+)$").matchEntire(tag.trim()) ?: return null
        val (major, minor, patch) = match.destructured
        return major.toLongOrNull()?.times(1_000_000L)
            ?.plus(minor.toLongOrNull()?.times(1_000L) ?: return null)
            ?.plus(patch.toLongOrNull() ?: return null)
    }

    fun parseLatest(json: String): GuardRelease? {
        val release = JSONObject(json)
        if (release.optBoolean("prerelease", true) || release.optBoolean("draft", true)) return null
        val tag = release.optString("tag_name")
        val code = versionCode(tag) ?: return null
        val assets = release.optJSONArray("assets") ?: return null
        val apk = (0 until assets.length()).map { assets.getJSONObject(it) }
            .firstOrNull { it.optString("name").endsWith(".apk", ignoreCase = true) } ?: return null
        val url = apk.optString("browser_download_url")
        if (!url.startsWith("https://github.com/mintyross/OnlyGuarder/releases/download/")) return null
        return GuardRelease(tag, url, release.optString("body"), code)
    }
}
