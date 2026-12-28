package dev.onlyguarder.viewer

import org.json.JSONArray
import org.json.JSONObject

/** Finds the Viewer's own releases. The project also publishes the Guard, whose tags and files look different. */
data class ViewerRelease(val versionName: String, val versionCode: Long, val apkUrl: String) {
    companion object {
        private const val APK_NAME = "OnlyGuarder-Viewer.apk"
        private val TAG = Regex("app-v((\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3}))")

        /** Returns the newest Viewer release in GitHub's list of releases, whatever their order is. */
        fun newest(json: String, downloads: String): ViewerRelease? {
            val releases = JSONArray(json)
            return (0 until releases.length()).mapNotNull { parse(releases.getJSONObject(it), downloads) }.maxByOrNull { it.versionCode }
        }

        private fun parse(release: JSONObject, downloads: String): ViewerRelease? {
            if (release.optBoolean("prerelease", true) || release.optBoolean("draft", true)) return null
            val tag = release.optString("tag_name")
            val (name, major, minor, patch) = TAG.matchEntire(tag)?.destructured ?: return null
            val assets = release.optJSONArray("assets") ?: return null
            val url = (0 until assets.length()).map { assets.getJSONObject(it) }
                .firstOrNull { it.optString("name") == APK_NAME }?.optString("browser_download_url")
            if (url != "$downloads/$tag/$APK_NAME") return null
            return ViewerRelease(name, major.toLong() * 1_000_000 + minor.toLong() * 1_000 + patch.toLong(), url)
        }

        /** Says whether a downloaded file is a newer version of the installed app. A null means it could not be read. */
        fun isUpdate(filePackage: String?, fileVersion: Long?, installedPackage: String, installedVersion: Long): Boolean =
            filePackage == installedPackage && fileVersion != null && fileVersion > installedVersion
    }
}
