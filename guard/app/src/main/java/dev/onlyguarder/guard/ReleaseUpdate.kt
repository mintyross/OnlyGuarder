package dev.onlyguarder.guard

import org.json.JSONArray
import org.json.JSONObject

data class GuardRelease(val tag: String, val apkUrl: String, val notes: String, val versionCode: Long)

/** Finds the Guard's own releases. The project also publishes other apps, whose tags and files look different. */
object ReleaseUpdate {
    const val RELEASES_URL = "https://api.github.com/repos/mintyross/OnlyGuarder/releases?per_page=100"
    private const val APK_NAME = "OnlyGuarder.apk"
    private const val DOWNLOADS = "https://github.com/mintyross/OnlyGuarder/releases/download"

    fun versionCode(tag: String): Long? {
        val match = Regex("v(\\d+)\\.(\\d+)\\.(\\d+)").matchEntire(tag) ?: return null
        val (major, minor, patch) = match.destructured
        return major.toLongOrNull()?.times(1_000_000L)
            ?.plus(minor.toLongOrNull()?.times(1_000L) ?: return null)
            ?.plus(patch.toLongOrNull() ?: return null)
    }

    /** Returns the newest Guard release in GitHub's list of releases, whatever their order is. */
    fun parseNewest(json: String): GuardRelease? {
        val releases = JSONArray(json)
        return (0 until releases.length()).mapNotNull { parse(releases.getJSONObject(it)) }.maxByOrNull { it.versionCode }
    }

    private fun parse(release: JSONObject): GuardRelease? {
        if (release.optBoolean("prerelease", true) || release.optBoolean("draft", true)) return null
        val tag = release.optString("tag_name")
        val code = versionCode(tag) ?: return null
        val assets = release.optJSONArray("assets") ?: return null
        val apk = (0 until assets.length()).map { assets.getJSONObject(it) }
            .firstOrNull { it.optString("name") == APK_NAME } ?: return null
        val url = apk.optString("browser_download_url")
        if (url != "$DOWNLOADS/$tag/$APK_NAME") return null
        return GuardRelease(tag, url, release.optString("body"), code)
    }

    /** The notes as plain sentences, without the marks and the link that GitHub adds. */
    fun plainNotes(notes: String): String = notes.lines()
        .filterNot { it.contains("Full Changelog") || it.trimStart('#', '*', ' ').startsWith("What's Changed") }
        .joinToString("\n") { line -> line.trim().replace("**", "").replace(Regex("^#+ *"), "").replace(Regex("^[*-] +"), "\u2022 ") }
        .replace(Regex("\n{3,}"), "\n\n").trim()

    /** Says whether a downloaded file is a newer version of the installed app. A null means it could not be read. */
    fun isUpdate(filePackage: String?, fileVersion: Long?, installedPackage: String, installedVersion: Long): Boolean =
        filePackage == installedPackage && fileVersion != null && fileVersion > installedVersion
}
