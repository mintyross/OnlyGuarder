package dev.onlyguarder.guard

import org.junit.Assert.*
import org.junit.Test

class ReleaseUpdateTest {
    @Test fun parsesOnlyStableReleaseWithOfficialApk() {
        val json = """{"tag_name":"v0.2.0","prerelease":false,"draft":false,"body":"notes","assets":[{"name":"OnlyGuarder.apk","browser_download_url":"https://github.com/mintyross/OnlyGuarder/releases/download/v0.2.0/OnlyGuarder.apk"}]}"""
        val release = ReleaseUpdate.parseLatest(json)!!
        assertEquals(2_000L, release.versionCode)
        assertEquals("notes", release.notes)
    }

    @Test fun rejectsPrereleaseAndForeignDownload() {
        val prerelease = """{"tag_name":"v0.2.0","prerelease":true,"assets":[{"name":"app.apk","browser_download_url":"https://github.com/mintyross/OnlyGuarder/releases/download/v0.2.0/app.apk"}]}"""
        assertNull(ReleaseUpdate.parseLatest(prerelease))
        val foreign = """{"tag_name":"v0.2.0","prerelease":false,"draft":false,"assets":[{"name":"app.apk","browser_download_url":"https://bad.example/app.apk"}]}"""
        assertNull(ReleaseUpdate.parseLatest(foreign))
    }
}
